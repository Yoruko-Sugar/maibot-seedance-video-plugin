"""视频生成业务编排、上下文续作、权限和额度控制。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Dict
import asyncio

from .apimart_client import ApiMartClient
from .errors import AccessDeniedError, ApiMartError, ApiMartSubmitUnknownError, JobNotFoundError, UsageLimitError
from .jobs import VideoJobManager
from .models import GenerationRequest, ImageWithRole, VideoOperation
from .prompt_planner import PromptPlanningService
from .storage import VideoRepository


class VideoService:
    """所有 Command、Tool 与公开 API 共用的业务入口。"""

    def __init__(
        self,
        plugin: Any,
        repository: VideoRepository,
        client: ApiMartClient,
        planner: PromptPlanningService,
        jobs: VideoJobManager,
    ) -> None:
        self.plugin = plugin
        self.repository = repository
        self.client = client
        self.planner = planner
        self.jobs = jobs
        self._submit_lock = asyncio.Lock()

    def is_admin(self, user_id: str) -> bool:
        return user_id in {str(value) for value in self.plugin.config.permissions.global_admin_ids}

    def ensure_access(self, *, user_id: str, group_id: str, is_group: bool) -> None:
        config = self.plugin.config
        if is_group and not config.plugin.allow_group_chat:
            raise AccessDeniedError("本插件当前不允许在群聊中使用")
        if not is_group and not config.plugin.allow_private_chat:
            raise AccessDeniedError("本插件当前不允许在私聊中使用")
        groups = {str(value) for value in config.permissions.group_whitelist}
        if is_group and groups and group_id not in groups:
            raise AccessDeniedError("当前群不在视频插件允许列表中")
        if self.is_admin(user_id):
            return
        mode = str(config.permissions.access_mode)
        if mode == "admin_only":
            raise AccessDeniedError("视频插件当前仅限全局管理员使用")
        if mode == "whitelist" and user_id not in {str(value) for value in config.permissions.user_whitelist}:
            raise AccessDeniedError("当前账号不在视频插件白名单中")

    async def submit(
        self,
        request: GenerationRequest,
        *,
        platform: str,
        stream_id: str,
        group_id: str,
        requester_id: str,
        triggering_message_id: str = "",
        optimize_prompt: bool = True,
    ) -> tuple[Dict[str, Any], bool]:
        self.ensure_access(user_id=requester_id, group_id=group_id, is_group=bool(group_id))
        existing = self.repository.get_job_by_trigger(stream_id, triggering_message_id)
        if existing is not None:
            return existing, False
        request = self.resolve_source(request, stream_id=stream_id, requester_id=requester_id)
        request = await self.planner.optimize(request, enabled=optimize_prompt)
        request.validate(max_prompt_chars=int(self.plugin.config.limits.max_prompt_chars))
        async with self._submit_lock:
            self._check_usage_limits(stream_id, requester_id)
            job, created = self.repository.create_job(
                request=request,
                platform=platform,
                stream_id=stream_id,
                group_id=group_id,
                requester_id=requester_id,
                triggering_message_id=triggering_message_id,
            )
            if not created:
                return job, False
            self.repository.mark_submitting(str(job["id"]))
            self.plugin.ctx.logger.info(
                "开始提交视频任务：job=%s operation=%s stream=%s user=%s",
                job["short_id"],
                request.operation.value,
                stream_id,
                requester_id,
            )
            try:
                vendor_task_id = await self.client.submit(request)
            except ApiMartSubmitUnknownError as exc:
                self.repository.mark_failed(
                    str(job["id"]), status="submit_unknown", error_type="submit_unknown", error_message=str(exc)
                )
                raise
            except ApiMartError as exc:
                self.repository.mark_failed(
                    str(job["id"]),
                    status="failed",
                    error_type=exc.error_type or type(exc).__name__,
                    error_message=str(exc),
                )
                raise
            self.repository.mark_submitted(str(job["id"]), vendor_task_id)
            submitted = self.repository.get_job(str(job["id"]))
            if submitted is None:
                raise RuntimeError("提交成功后无法读取本地视频任务")
            self.plugin.ctx.logger.info(
                "供应商视频任务已创建：job=%s vendor_task=%s",
                job["short_id"],
                vendor_task_id,
            )
            self.jobs.schedule(str(job["id"]))
            return submitted, True

    def resolve_source(self, request: GenerationRequest, *, stream_id: str, requester_id: str) -> GenerationRequest:
        """解析续作、延长和编辑所引用的历史任务。"""

        if request.operation not in {
            VideoOperation.CONTINUE_FROM_LAST_FRAME,
            VideoOperation.EXTEND_VIDEO,
            VideoOperation.EDIT_VIDEO,
        } or request.has_media:
            return request
        source = (
            self.get_job(request.source_job_id)
            if request.source_job_id
            else self.repository.latest_completed_job(stream_id, requester_id)
        )
        if source is None:
            raise JobNotFoundError("没有找到可用于续作的视频，请引用视频或提供任务 ID")
        if str(source["stream_id"]) != stream_id and not self.is_admin(requester_id):
            raise AccessDeniedError("不能使用其他聊天流的视频任务")
        results = self.repository.get_results(str(source["id"]))
        if not results:
            raise JobNotFoundError("来源任务没有可用的视频结果")
        result = results[0]
        request.source_job_id = str(source["id"])
        if request.operation == VideoOperation.CONTINUE_FROM_LAST_FRAME:
            last_frame_url = str(result.get("last_frame_url") or "")
            if last_frame_url:
                request.image_with_roles = [ImageWithRole(last_frame_url, "first_frame")]
                if "@图片1" not in request.prompt:
                    request.prompt = f"以@图片1为首帧，连续衔接上一段视频。{request.prompt}"
                request.size = "adaptive"
                return request
            request.operation = VideoOperation.EXTEND_VIDEO
            request.extend_direction = "backward"
        request.video_urls = [str(result["video_url"])]
        request.size = "adaptive"
        if request.operation == VideoOperation.EDIT_VIDEO:
            request.duration = -1
            if "@视频1" not in request.prompt:
                request.prompt = f"编辑@视频1：{request.prompt}"
        elif request.operation == VideoOperation.EXTEND_VIDEO and "@视频1" not in request.prompt:
            direction = "向前延长" if request.extend_direction == "forward" else "向后延长"
            request.prompt = f"{direction}@视频1：{request.prompt}"
        return request

    def get_job(self, identifier: str) -> Dict[str, Any]:
        job = self.repository.get_job(identifier)
        if job is None:
            raise JobNotFoundError("找不到指定视频任务")
        return job

    def _check_usage_limits(self, stream_id: str, requester_id: str) -> None:
        limits = self.plugin.config.limits
        if self.repository.count_active_stream_jobs(stream_id) >= int(limits.max_active_jobs_per_stream):
            raise UsageLimitError("当前聊天已有视频任务正在生成，请等待完成")
        if self.is_admin(requester_id):
            return
        cooldown = int(limits.user_cooldown_seconds)
        latest = self.repository.latest_user_created_at(requester_id)
        if cooldown > 0 and latest:
            remaining = cooldown - int((datetime.now(timezone.utc) - datetime.fromisoformat(latest)).total_seconds())
            if remaining > 0:
                raise UsageLimitError(f"请等待 {remaining} 秒后再提交视频任务")
        daily_limit = int(limits.daily_jobs_per_user)
        if daily_limit > 0:
            now = datetime.now(timezone.utc)
            day_start = (
                now - timedelta(hours=now.hour, minutes=now.minute, seconds=now.second, microseconds=now.microsecond)
            ).isoformat()
            used = self.repository.count_user_jobs_since(requester_id, day_start)
            if used >= daily_limit:
                raise UsageLimitError(f"今天的视频任务额度已用完（{used}/{daily_limit}）")

