"""MaiBot Seedance 视频工坊插件入口。"""

from __future__ import annotations

from typing import Any, ClassVar, Dict, Iterable, List

from maibot_sdk import (
    API,
    CONFIG_RELOAD_SCOPE_SELF,
    ON_MODEL_CONFIG_RELOAD,
    Command,
    MaiBotPlugin,
    PluginConfigBase,
    Tool,
)

from .config_models import SeedanceVideoPluginConfig
from .seedance_video.apimart_client import ApiMartClient
from .seedance_video.commands import HELP_RECORDS, CommandContext, VideoCommandRouter
from .seedance_video.delivery import DeliveryService, send_succeeded
from .seedance_video.errors import SeedanceVideoError
from .seedance_video.jobs import VideoJobManager
from .seedance_video.media_resolver import MediaResolver, bind_media_references
from .seedance_video.models import GenerationRequest, ImageWithRole, VideoOperation
from .seedance_video.prompt_planner import PromptPlanningService
from .seedance_video.service import VideoService
from .seedance_video.storage import VideoRepository


TOOL_DESCRIPTION = (
    "【唯一产物】动态视频文件。根据当前用户的明确要求生成、续作、延长或编辑视频，也可查询视频任务。"
    "付费生成在后台运行，完成后自动发送到当前聊天。\n\n"
    "【调用前提】用户最终明确想得到视频、动画、动态画面或 MV，或明确要求让图片动起来、续做/延长/编辑已有视频。"
    "必须依据最终产物判断，不能只因出现‘生成、制作、创作、图片、音乐’等词调用。\n"
    "【与其他媒体工具的边界】静态图片、照片、海报、封面交给生图工具；独立歌曲、音乐、歌词、音效交给声音工具。"
    "‘画一张专辑封面’不是视频；‘生成一首歌’不是视频；‘猫唱歌的视频’和‘让图片唱歌/动起来’是视频，"
    "需要视频内声音时设置 generate_audio=true，不要再调用声音工具。‘用这首歌做视频’只调用本工具并引用音频素材。\n"
    "【歧义处理】‘做一段雨夜氛围’等未说明最终媒介的请求不要调用，应先询问要图片、视频还是声音。"
    "‘写首歌并制作 MV’等多个独立付费产物不得同时创建任务，应先确认分步执行。默认一条消息只调用一个付费媒体生成工具。\n"
    "【操作选择】generate=文生视频；animate_image=让当前或引用图片动起来；reference_generate=参考图片/视频/音频做视频；"
    "continue_video=续做最近视频；extend_video=向前或向后延长；edit_video=修改已有视频。"
    "‘刚才的视频/上一段’不需要猜任务 ID，source_job_id 可留空。当前消息附件和引用素材由插件依据 msg_id 自动读取，"
    "不要猜 source_message_id。每次必须传当前提出请求的用户消息 msg_id，防止重复扣费。\n"
    "【禁止调用】只讨论、评价或询问能力；假设性表达；否定请求；转述他人请求；只有素材但没有生成要求；当前消息已成功创建任务。"
)

TOOL_PARAMETERS = {
    "action": {
        "type": "string",
        "enum": [
            "generate",
            "animate_image",
            "reference_generate",
            "continue_video",
            "extend_video",
            "edit_video",
            "get_status",
            "resend_result",
            "show_history",
            "show_help",
        ],
        "description": "按用户最终想得到的视频操作选择；不得用 generate 代替图片或独立音频生成。",
        "required": True,
    },
    "description": {"type": "string", "description": "完整保留用户对视频画面、动作、镜头和声音轨道的要求。"},
    "msg_id": {
        "type": "string",
        "description": "触发操作的当前用户消息 ID，用于阻止重复任务和重复发送。",
        "required": True,
    },
    "source_job_id": {"type": "string", "description": "明确指定的本地 vid_ 任务 ID，可为空。"},
    "source_message_id": {"type": "string", "description": "仅在用户明确给出素材消息 ID 时填写；普通附图或引用图片留空。"},
    "direction": {
        "type": "string",
        "enum": ["auto", "forward", "backward"],
        "description": "延长方向，向前为 forward，向后为 backward。",
    },
    "image_urls": {"type": "array", "description": "HTTPS 图片 URL 数组。"},
    "video_urls": {"type": "array", "description": "HTTPS 视频 URL 数组。"},
    "audio_urls": {"type": "array", "description": "HTTPS 音频 URL 数组。"},
    "duration": {"type": "integer", "description": "4–30 秒，自动时长使用 -1。"},
    "size": {"type": "string", "description": "adaptive、16:9、4:3、1:1、3:4、9:16 或 21:9。"},
    "resolution": {"type": "string", "enum": ["480p", "720p"], "description": "输出分辨率。"},
    "generate_audio": {"type": "boolean", "description": "是否生成视频内声音轨道；不代表生成一首可独立发送的歌曲。"},
    "watermark": {"type": "boolean", "description": "是否添加 AI 生成水印。"},
    "output_format": {"type": "string", "enum": ["mp4", "mov"], "description": "输出格式。"},
}


class SeedanceVideoPlugin(MaiBotPlugin):
    """自然语言与指令双入口的异步视频生成插件。"""

    config_model: ClassVar[type[PluginConfigBase]] = SeedanceVideoPluginConfig
    config_reload_subscriptions: ClassVar[Iterable[str]] = (ON_MODEL_CONFIG_RELOAD,)

    def __init__(self) -> None:
        super().__init__()
        self._available_model_tasks: List[str] = []
        self._repository: VideoRepository | None = None
        self._client: ApiMartClient | None = None
        self._delivery: DeliveryService | None = None
        self._jobs: VideoJobManager | None = None
        self._service: VideoService | None = None
        self._media_resolver: MediaResolver | None = None
        self._router: VideoCommandRouter | None = None
        self._readiness_error = "运行时尚未初始化"

    async def on_load(self) -> None:
        await self._refresh_model_tasks(validate=False)
        try:
            await self._initialize_runtime()
        except Exception as exc:
            self._readiness_error = f"初始化失败：{exc}"
            self.ctx.logger.error("Seedance 视频工坊初始化失败：%s", exc, exc_info=True)

    async def _initialize_runtime(self) -> None:
        self._readiness_error = "正在初始化"
        if not self.config.plugin.enabled:
            self._readiness_error = "插件已在配置中禁用"
            self.ctx.logger.warning("Seedance 视频工坊已在配置中禁用")
            return
        if not str(self.config.apimart.api_key).strip():
            self._readiness_error = "未配置 API Mart API Key，请在插件配置页填写并保存"
            self.ctx.logger.error("Seedance 视频工坊缺少 API Mart API Key，暂不初始化生成服务")
            return
        await self._refresh_model_tasks(validate=bool(self.config.prompt_optimizer.prompt_optimizer_enabled))
        client = ApiMartClient(self.config.apimart)
        try:
            repository = VideoRepository(self.ctx.paths.data_dir / "seedance_video.sqlite3")
        except Exception:
            await client.close()
            raise
        planner = PromptPlanningService(self)
        delivery = DeliveryService(self, repository, client)
        jobs = VideoJobManager(self, repository, client, delivery)
        service = VideoService(self, repository, client, planner, jobs)
        media_resolver = MediaResolver(self, client)
        self._repository = repository
        self._client = client
        self._delivery = delivery
        self._jobs = jobs
        self._service = service
        self._media_resolver = media_resolver
        self._router = VideoCommandRouter(self, repository, service, jobs, delivery, media_resolver)
        self._readiness_error = ""
        resumed = jobs.resume()
        self.ctx.logger.info(
            "Seedance 视频工坊已加载：data=%s resumed=%s optimizer_model=%s",
            self.ctx.paths.data_dir,
            resumed,
            self.config.prompt_optimizer.llm_task_name,
        )

    async def on_unload(self) -> None:
        await self._shutdown_runtime()

    async def _shutdown_runtime(self) -> None:
        if self._jobs is not None:
            await self._jobs.shutdown()
        if self._client is not None:
            await self._client.close()
        if self._repository is not None:
            self._repository.close()
        self._router = None
        self._media_resolver = None
        self._service = None
        self._jobs = None
        self._delivery = None
        self._client = None
        self._repository = None

    async def on_config_update(self, scope: str, config_data: dict[str, object], version: str) -> None:
        del config_data
        if scope in {CONFIG_RELOAD_SCOPE_SELF, ON_MODEL_CONFIG_RELOAD}:
            await self._refresh_model_tasks(validate=False)
        if scope == CONFIG_RELOAD_SCOPE_SELF:
            await self._shutdown_runtime()
            try:
                await self._initialize_runtime()
            except Exception as exc:
                self._readiness_error = f"配置更新后初始化失败：{exc}"
                self.ctx.logger.error("Seedance 视频工坊配置更新后初始化失败：%s", exc, exc_info=True)
        self.ctx.logger.info("Seedance 视频工坊配置已刷新：scope=%s version=%s", scope, version)

    async def _refresh_model_tasks(self, *, validate: bool) -> None:
        available = sorted(
            {str(task_name).strip() for task_name in await self.ctx.llm.get_available_models() if str(task_name).strip()}
        )
        self._available_model_tasks = available
        configured = str(self.config.prompt_optimizer.llm_task_name).strip()
        if validate and configured not in available:
            raise ValueError(
                f"提示词优化模型任务不可用：{configured or '<空>'}；当前可用任务：{', '.join(available) or '<无>'}"
            )

    def get_webui_config_schema(self, **kwargs: Any) -> Dict[str, Any]:
        schema = super().get_webui_config_schema(**kwargs)
        sections = schema.get("sections")
        if not isinstance(sections, dict):
            return schema
        section = sections.get("prompt_optimizer")
        if isinstance(section, dict):
            fields = section.get("fields")
            if isinstance(fields, dict):
                field = fields.get("llm_task_name")
                if isinstance(field, dict):
                    field["ui_type"] = "select"
                    field["choices"] = list(self._available_model_tasks) or ["utils"]
        return schema

    @Command(
        "seedance_video",
        description="Seedance 视频工坊全部指令入口",
        pattern=r"(?s)^/视频(?:\s.*)?$",
        timeout_ms=90000,
    )
    async def handle_video_command(self, **kwargs: Any) -> tuple[bool, str, bool]:
        stream_id = str(kwargs.get("stream_id") or "")
        if self._router is None:
            message = self._not_ready_message()
            await self.ctx.send.text(f"⚠️ {message}", stream_id)
            return False, message, True
        message = kwargs.get("message")
        context = CommandContext(
            stream_id=stream_id,
            platform=str(kwargs.get("platform") or ""),
            group_id=str(kwargs.get("group_id") or ""),
            user_id=str(kwargs.get("user_id") or ""),
            text=str(kwargs.get("text") or "").strip(),
            message=dict(message) if isinstance(message, dict) else {},
        )
        try:
            response = await self._router.execute(context)
            if response and not send_succeeded(await self.ctx.send.text(response, stream_id)):
                raise RuntimeError("指令结果发送失败")
            return True, response or "指令执行完成", True
        except (SeedanceVideoError, PermissionError, ValueError) as exc:
            self.ctx.logger.warning("视频指令未执行：%s", exc)
            await self.ctx.send.text(f"⚠️ {exc}", stream_id)
            return False, str(exc), True
        except Exception as exc:
            self.ctx.logger.error("视频指令执行失败：%s", exc, exc_info=True)
            await self.ctx.send.text("⚠️ 视频指令执行失败，请稍后重试。", stream_id)
            return False, "指令执行失败", True

    @Tool("video_workbench", description=TOOL_DESCRIPTION, parameters=TOOL_PARAMETERS)
    async def handle_video_workbench(self, **kwargs: Any) -> tuple[bool, str]:
        if not self.config.prompt_optimizer.semantic_tool_enabled:
            return False, "自然语言视频功能未启用"
        if self._service is None or self._repository is None or self._delivery is None or self._media_resolver is None:
            return False, self._not_ready_message()
        try:
            action = str(kwargs.get("action") or "")
            stream_id = str(kwargs.get("stream_id") or kwargs.get("chat_id") or "")
            user_id = str(kwargs.get("user_id") or "")
            if action in {"get_status", "resend_result", "show_history", "show_help"}:
                return await self._handle_read_action(action, stream_id, user_id, kwargs)
            request = await self._request_from_tool(action, stream_id, user_id, kwargs)
            job, created = await self._service.submit(
                request,
                platform=str(kwargs.get("platform") or ""),
                stream_id=stream_id,
                group_id=str(kwargs.get("group_id") or ""),
                requester_id=user_id,
                triggering_message_id=str(kwargs.get("msg_id") or kwargs.get("triggering_message_id") or ""),
                optimize_prompt=True,
            )
            if not created:
                return True, f"该消息已有视频任务 {job['short_id']}，无需重复创建"
            return True, f"已提交视频任务 {job['short_id']}，完成后会自动发送到当前聊天"
        except (SeedanceVideoError, PermissionError, ValueError) as exc:
            self.ctx.logger.warning("自然语言视频操作未执行：%s", exc)
            return False, str(exc)
        except Exception as exc:
            self.ctx.logger.error("自然语言视频操作失败：%s", exc, exc_info=True)
            return False, "视频操作执行失败"

    async def _handle_read_action(
        self, action: str, stream_id: str, user_id: str, kwargs: Dict[str, Any]
    ) -> tuple[bool, str]:
        if self._repository is None or self._delivery is None:
            return False, "视频插件未就绪"
        identifier = str(kwargs.get("source_job_id") or "").strip()
        job = self._repository.get_job(identifier) if identifier else self._repository.latest_user_job(stream_id, user_id)
        if action == "show_help":
            messages = [
                {
                    "user_id": "0",
                    "nickname": f"视频插件帮助｜{index}/{len(HELP_RECORDS)}",
                    "segments": [{"type": "text", "content": record}],
                }
                for index, record in enumerate(HELP_RECORDS, 1)
            ]
            await self.ctx.send.forward(messages, stream_id)
            return True, "已发送视频插件帮助"
        if action == "show_history":
            jobs = self._repository.list_stream_jobs(stream_id, page=1, page_size=10)
            text = "\n".join(f"{item['short_id']}｜{item['status']}｜{item.get('summary') or '未命名'}" for item in jobs)
            await self.ctx.send.text(text or "当前聊天暂无视频任务。", stream_id)
            return True, "已显示视频历史"
        if job is None:
            return False, "没有找到可操作的视频任务"
        if str(job["stream_id"]) != stream_id and not self._service.is_admin(user_id):
            return False, "不能访问其他聊天流的视频任务"
        if action == "resend_result":
            if str(job["status"]) != "completed":
                return False, "最近的视频任务尚未完成"
            await self._delivery.deliver_job(str(job["id"]), stream_id=stream_id)
            return True, f"已重发视频 {job['short_id']}"
        await self.ctx.send.text(
            f"🎬 视频任务 {job['short_id']}\n状态：{job['status']}\n进度：{job['progress']}%\n"
            f"内容：{job.get('summary') or '未命名视频'}",
            stream_id,
        )
        return True, f"已显示视频任务 {job['short_id']} 状态"

    async def _request_from_tool(
        self, action: str, stream_id: str, user_id: str, kwargs: Dict[str, Any]
    ) -> GenerationRequest:
        operation_map = {
            "generate": VideoOperation.TEXT_TO_VIDEO,
            "animate_image": VideoOperation.REFERENCE_TO_VIDEO,
            "reference_generate": VideoOperation.REFERENCE_TO_VIDEO,
            "continue_video": VideoOperation.CONTINUE_FROM_LAST_FRAME,
            "extend_video": VideoOperation.EXTEND_VIDEO,
            "edit_video": VideoOperation.EDIT_VIDEO,
        }
        if action not in operation_map:
            raise ValueError(f"不支持的视频操作：{action}")
        prompt = str(kwargs.get("description") or "").strip()
        if not prompt:
            raise ValueError("视频描述不能为空")
        generation = self.config.generation
        request = GenerationRequest(
            operation=operation_map[action],
            prompt=prompt,
            summary=prompt[:60],
            duration=int(kwargs.get("duration", generation.duration)),
            size=str(kwargs.get("size") or generation.size),
            resolution=str(kwargs.get("resolution") or generation.resolution),
            generate_audio=bool(kwargs.get("generate_audio", generation.generate_audio)),
            watermark=bool(kwargs.get("watermark", generation.watermark)),
            output_format=str(kwargs.get("output_format") or generation.output_format),
            return_last_frame=bool(generation.return_last_frame),
            web_search=bool(generation.web_search),
            source_job_id=str(kwargs.get("source_job_id") or ""),
            extend_direction=str(kwargs.get("direction") or "auto"),
            image_urls=_string_list(kwargs.get("image_urls")),
            video_urls=_string_list(kwargs.get("video_urls")),
            audio_urls=_string_list(kwargs.get("audio_urls")),
        )
        if self._media_resolver is not None:
            media = await self._media_resolver.resolve(
                text=prompt,
                triggering_message_id=str(kwargs.get("msg_id") or kwargs.get("triggering_message_id") or ""),
                source_message_id=str(kwargs.get("source_message_id") or ""),
                stream_id=stream_id,
            )
            request.image_urls.extend(media["image_urls"])
            request.video_urls.extend(media["video_urls"])
            request.audio_urls.extend(media["audio_urls"])
        request.image_urls = list(dict.fromkeys(request.image_urls))
        request.video_urls = list(dict.fromkeys(request.video_urls))
        request.audio_urls = list(dict.fromkeys(request.audio_urls))
        if action == "generate" and request.has_media:
            request.operation = VideoOperation.REFERENCE_TO_VIDEO
        if action == "animate_image" and not request.image_urls:
            raise ValueError("让图片动起来需要引用图片或提供图片 URL")
        if action in {"animate_image", "reference_generate"}:
            request.prompt = bind_media_references(
                request.prompt,
                {
                    "image_urls": request.image_urls,
                    "video_urls": request.video_urls,
                    "audio_urls": request.audio_urls,
                },
            )
        if action == "edit_video":
            request.size = "adaptive"
            request.duration = -1
        if action == "extend_video":
            request.size = "adaptive"
        if action == "continue_video" and request.has_media:
            if request.video_urls:
                request.operation = VideoOperation.EXTEND_VIDEO
                request.extend_direction = "backward"
                request.size = "adaptive"
                if "@视频1" not in request.prompt:
                    request.prompt = f"向后延长@视频1：{request.prompt}"
            elif request.image_urls:
                first_frame = request.image_urls.pop(0)
                request.image_with_roles = [ImageWithRole(first_frame, "first_frame")]
                request.size = "adaptive"
                if "@图片1" not in request.prompt:
                    request.prompt = f"以@图片1为首帧，连续衔接上一段视频。{request.prompt}"
        return request

    @API("video_generate", description="提交 Seedance 视频任务并返回本地任务 ID。", version="1", public=True)
    async def api_video_generate(self, prompt: str, stream_id: str, requester_id: str, **kwargs: Any) -> Dict[str, Any]:
        if self._service is None:
            return {"success": False, "error": self._not_ready_message()}
        try:
            parameters = dict(kwargs)
            parameters.update(action=str(kwargs.get("action") or "generate"), description=prompt)
            request = await self._request_from_tool(parameters["action"], stream_id, requester_id, parameters)
            job, created = await self._service.submit(
                request,
                platform=str(kwargs.get("platform") or ""),
                stream_id=stream_id,
                group_id=str(kwargs.get("group_id") or ""),
                requester_id=requester_id,
                triggering_message_id=str(kwargs.get("triggering_message_id") or ""),
                optimize_prompt=bool(kwargs.get("optimize_prompt", True)),
            )
            return {
                "success": True,
                "job_id": job["short_id"],
                "vendor_task_id": job["vendor_task_id"],
                "status": job["status"],
                "created": created,
            }
        except Exception as exc:
            self.ctx.logger.error("外部 API 提交视频任务失败：%s", exc, exc_info=True)
            return {"success": False, "error": str(exc)}

    @API("video_task_get", description="查询 Seedance 视频任务状态和结果。", version="1", public=True)
    async def api_video_task_get(self, task_id: str) -> Dict[str, Any]:
        if self._client is None:
            return {"success": False, "error": self._not_ready_message()}
        try:
            snapshot = await self._client.get_task(task_id)
            return {
                "success": True,
                "status": snapshot.status,
                "progress": snapshot.progress,
                "videos": [video.__dict__ for video in snapshot.videos],
                "error": snapshot.error_message,
            }
        except Exception as exc:
            self.ctx.logger.error("外部 API 查询视频任务失败：%s", exc, exc_info=True)
            return {"success": False, "error": str(exc)}

    def _not_ready_message(self) -> str:
        reason = self._readiness_error.strip() or "运行时服务未初始化"
        return f"视频插件未就绪：{reason}"


def _string_list(value: Any) -> List[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def create_plugin() -> SeedanceVideoPlugin:
    """创建插件实例。"""

    return SeedanceVideoPlugin()
