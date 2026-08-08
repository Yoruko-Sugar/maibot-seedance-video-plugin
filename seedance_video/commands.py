"""`/视频` 指令解析与响应。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, List
import json
import re

from .delivery import DeliveryService, send_succeeded
from .jobs import VideoJobManager
from .media_resolver import MediaResolver, bind_media_references
from .models import GenerationRequest, ImageWithRole, VideoOperation
from .service import VideoService
from .storage import VideoRepository


STATUS_LABELS = {
    "created": "已创建",
    "submitting": "正在提交",
    "submitted": "已提交",
    "pending": "排队中",
    "processing": "生成中",
    "result_pending": "结果同步中",
    "completed": "已完成",
    "failed": "生成失败",
    "cancelled": "已取消",
    "submit_unknown": "提交结果未知",
    "tracking_error": "跟踪异常",
    "tracking_timeout": "跟踪超时",
}

HELP_RECORDS = [
    "视频插件帮助大全\n所有付费任务提交后在后台运行，完成后自动发回当前聊天。也可以直接用自然语言提出请求。",
    "/视频 生成 <描述>\n生成一段视频。示例：/视频 生成 雨夜霓虹街道，一只橘猫低机位奔跑 --时长 8 --比例 9:16",
    "/视频 图生 <描述>\n同一条消息附图、引用图片或附 HTTPS 图片 URL，让图片动起来。",
    "/视频 首帧 <描述>\n引用一张图片作为严格首帧；比例自动使用 adaptive。",
    "/视频 首尾帧 <描述>\n引用含两张图片的消息或提供两个 URL，按出现顺序作为首帧和尾帧。",
    "/视频 续作 [任务ID] <描述>\n接着已完成视频继续做。省略 ID 时使用当前用户在本聊天最近完成的视频；优先尾帧续作。",
    "/视频 延长 <向前|向后> [任务ID] <描述>\n延长已有视频；也可引用一条视频消息。",
    "/视频 编辑 [任务ID] <描述>\n编辑已有视频，例如删除路人、替换背景；也可引用视频消息。",
    "/视频 参考 <描述>\n引用图片、视频或音频进行多模态参考生成。",
    "通用参数\n--时长 4..30|自动  --比例 16:9|4:3|1:1|3:4|9:16|21:9|自适应\n--分辨率 480p|720p  --声音 开|关  --水印 开|关  --格式 mp4|mov  --种子 <整数>  --优化 开|关",
    "/视频 状态 [任务ID]\n/视频 历史 [页码]\n/视频 结果 <任务ID>\n/视频 重发 <任务ID>",
    "自然语言示例\n“帮我做一段雨夜猫咪奔跑的视频”\n“让我引用的图片动起来”\n“接着刚才的视频继续做”\n“把上一段向后延长八秒”\n“删掉这个视频里的路人”\n“刚才的视频好了吗”\n“把上一段再发一下”",
]


@dataclass
class CommandContext:
    """执行一条视频指令所需的宿主上下文。"""

    stream_id: str
    platform: str
    group_id: str
    user_id: str
    text: str
    message: Dict[str, Any]


class VideoCommandRouter:
    """把中文指令路由到统一 VideoService。"""

    def __init__(
        self,
        plugin: Any,
        repository: VideoRepository,
        service: VideoService,
        jobs: VideoJobManager,
        delivery: DeliveryService,
        media_resolver: MediaResolver,
    ) -> None:
        self.plugin = plugin
        self.repository = repository
        self.service = service
        self.jobs = jobs
        self.delivery = delivery
        self.media_resolver = media_resolver

    async def execute(self, context: CommandContext) -> str:
        argument = context.text.removeprefix("/视频").strip()
        if not argument or argument == "帮助":
            await self._send_forward(context.stream_id, HELP_RECORDS, "视频插件帮助")
            return ""
        if argument.startswith("生成 "):
            return await self._submit_operation(context, VideoOperation.TEXT_TO_VIDEO, argument[3:].strip())
        if argument.startswith("图生 "):
            return await self._submit_operation(context, VideoOperation.REFERENCE_TO_VIDEO, argument[3:].strip())
        if argument.startswith("首尾帧 "):
            return await self._submit_operation(context, VideoOperation.FIRST_LAST_FRAME, argument[4:].strip())
        if argument.startswith("首帧 "):
            return await self._submit_operation(context, VideoOperation.FIRST_FRAME, argument[3:].strip())
        if argument.startswith("参考 "):
            return await self._submit_operation(context, VideoOperation.REFERENCE_TO_VIDEO, argument[3:].strip())
        if argument.startswith("续作 ") or argument == "续作":
            return await self._submit_continuation(context, argument.removeprefix("续作").strip())
        if argument.startswith("延长 "):
            return await self._submit_extend(context, argument[3:].strip())
        if argument.startswith("编辑 "):
            return await self._submit_edit(context, argument[3:].strip())
        if argument == "状态" or argument.startswith("状态 "):
            return self._status(context, argument.removeprefix("状态").strip())
        if argument == "历史" or argument.startswith("历史 "):
            await self._history(context, argument.removeprefix("历史").strip())
            return ""
        if argument.startswith("结果 "):
            return self._result(context, argument[3:].strip())
        if argument.startswith("重发 "):
            return await self._resend(context, argument[3:].strip())
        if argument == "管理 队列":
            await self._admin_queue(context)
            return ""
        if argument.startswith("管理 重查 "):
            return await self._admin_refresh(context, argument[6:].strip())
        raise ValueError("未知视频指令，请使用 /视频 帮助 查看完整用法")

    async def _submit_operation(self, context: CommandContext, operation: VideoOperation, argument: str) -> str:
        prompt, options = self._parse_options(argument)
        media = await self.media_resolver.resolve(
            text=argument,
            message=context.message,
            triggering_message_id=self._message_id(context.message),
            stream_id=context.stream_id,
        )
        request = self._base_request(operation, prompt, options)
        request.image_urls = media["image_urls"]
        request.video_urls = media["video_urls"]
        request.audio_urls = media["audio_urls"]
        if operation == VideoOperation.TEXT_TO_VIDEO and request.has_media:
            request.operation = VideoOperation.REFERENCE_TO_VIDEO
            request.prompt = bind_media_references(request.prompt, media)
        elif operation == VideoOperation.FIRST_FRAME:
            if len(request.image_urls) != 1:
                raise ValueError("首帧任务需要且只能提供一张图片")
            request.image_with_roles = [ImageWithRole(request.image_urls.pop(0), "first_frame")]
            request.size = "adaptive"
            request.prompt = f"以@图片1为首帧。{request.prompt}"
        elif operation == VideoOperation.FIRST_LAST_FRAME:
            if len(request.image_urls) != 2:
                raise ValueError("首尾帧任务需要且只能提供两张图片")
            request.image_with_roles = [
                ImageWithRole(request.image_urls[0], "first_frame"),
                ImageWithRole(request.image_urls[1], "last_frame"),
            ]
            request.image_urls = []
            request.size = "adaptive"
            request.prompt = f"从@图片1首帧自然过渡到@图片2尾帧。{request.prompt}"
        else:
            request.prompt = bind_media_references(request.prompt, media)
        if operation == VideoOperation.REFERENCE_TO_VIDEO and not request.has_media:
            raise ValueError("参考生成需要引用图片、视频或音频，或提供 HTTPS 素材 URL")
        return await self._submit(context, request, optimize=options["optimize"])

    async def _submit_continuation(self, context: CommandContext, argument: str) -> str:
        prompt, options = self._parse_options(argument)
        source_job_id, prompt = self._pop_job_id(prompt)
        if not prompt:
            raise ValueError("请描述下一段视频内容")
        request = self._base_request(VideoOperation.CONTINUE_FROM_LAST_FRAME, prompt, options)
        request.source_job_id = source_job_id
        return await self._submit(context, request, optimize=options["optimize"])

    async def _submit_extend(self, context: CommandContext, argument: str) -> str:
        prompt, options = self._parse_options(argument)
        parts = prompt.split(maxsplit=1)
        if not parts or parts[0] not in {"向前", "向后"}:
            raise ValueError("延长格式：/视频 延长 <向前|向后> [任务ID] <描述>")
        direction = "forward" if parts[0] == "向前" else "backward"
        prompt = parts[1] if len(parts) == 2 else "保持画面、声音和动作连续"
        source_job_id, prompt = self._pop_job_id(prompt)
        media = await self.media_resolver.resolve(text=argument, message=context.message, stream_id=context.stream_id)
        request = self._base_request(VideoOperation.EXTEND_VIDEO, prompt, options)
        request.source_job_id = source_job_id
        request.extend_direction = direction
        request.video_urls = media["video_urls"]
        request.size = "adaptive"
        request.prompt = bind_media_references(request.prompt, media)
        return await self._submit(context, request, optimize=options["optimize"])

    async def _submit_edit(self, context: CommandContext, argument: str) -> str:
        prompt, options = self._parse_options(argument)
        source_job_id, prompt = self._pop_job_id(prompt)
        if not prompt:
            raise ValueError("请描述需要编辑的内容")
        media = await self.media_resolver.resolve(text=argument, message=context.message, stream_id=context.stream_id)
        request = self._base_request(VideoOperation.EDIT_VIDEO, prompt, options)
        request.source_job_id = source_job_id
        request.video_urls = media["video_urls"]
        request.size = "adaptive"
        request.duration = -1
        request.prompt = bind_media_references(request.prompt, media)
        return await self._submit(context, request, optimize=options["optimize"])

    async def _submit(self, context: CommandContext, request: GenerationRequest, *, optimize: bool) -> str:
        job, created = await self.service.submit(
            request,
            platform=context.platform,
            stream_id=context.stream_id,
            group_id=context.group_id,
            requester_id=context.user_id,
            triggering_message_id=self._message_id(context.message),
            optimize_prompt=optimize and bool(self.plugin.config.prompt_optimizer.optimize_command_prompts),
        )
        if not created:
            return f"这条消息已经创建过任务：{job['short_id']}（{self._status_label(job)}）"
        request_data = json.loads(str(job["request_json"]))
        return (
            "🎬 视频任务已提交\n"
            f"内容：{job.get('summary') or request_data.get('prompt', '')[:60]}\n"
            f"规格：{request_data.get('duration')} 秒｜{request_data.get('resolution')}｜"
            f"{request_data.get('size')}｜{'有声' if request_data.get('generate_audio') else '无声'}"
        )

    def _base_request(self, operation: VideoOperation, prompt: str, options: Dict[str, Any]) -> GenerationRequest:
        if not prompt:
            raise ValueError("视频描述不能为空")
        generation = self.plugin.config.generation
        return GenerationRequest(
            operation=operation,
            prompt=prompt,
            summary=prompt[:60],
            duration=options.get("duration", int(generation.duration)),
            size=options.get("size", str(generation.size)),
            resolution=options.get("resolution", str(generation.resolution)),
            generate_audio=options.get("generate_audio", bool(generation.generate_audio)),
            watermark=options.get("watermark", bool(generation.watermark)),
            output_format=options.get("output_format", str(generation.output_format)),
            seed=options.get("seed"),
            return_last_frame=bool(generation.return_last_frame),
            web_search=bool(generation.web_search),
        )

    def _status(self, context: CommandContext, identifier: str) -> str:
        job = self._resolve_job(context, identifier)
        lines = [
            f"🎬 视频任务 {job['short_id']}",
            f"内容：{job.get('summary') or '未命名视频'}",
            f"类型：{job['operation']}",
            f"状态：{self._status_label(job)}",
            f"进度：{job['progress']}%",
            f"发送：{job['delivery_status']}",
        ]
        if job.get("error_message"):
            lines.append(f"原因：{job['error_message']}")
        return "\n".join(lines)

    async def _history(self, context: CommandContext, page_text: str) -> None:
        try:
            page = max(1, int(page_text or "1"))
        except ValueError as exc:
            raise ValueError("历史页码必须是整数") from exc
        jobs = self.repository.list_stream_jobs(context.stream_id, page=page, page_size=10)
        records = [
            f"{job['short_id']}\n内容：{job.get('summary') or '未命名视频'}\n"
            f"类型：{job['operation']}\n状态：{self._status_label(job)}\n创建：{job['created_at']}"
            for job in jobs
        ]
        await self._send_forward(context.stream_id, records or ["当前聊天暂无视频任务。"], f"视频历史｜第 {page} 页")

    def _result(self, context: CommandContext, identifier: str) -> str:
        job = self._resolve_job(context, identifier.strip())
        if str(job["status"]) != "completed":
            raise ValueError(f"任务尚未完成，当前状态：{self._status_label(job)}")
        results = self.repository.get_results(str(job["id"]))
        if not results:
            raise ValueError("任务没有视频结果")
        result = results[0]
        lines = [
            f"🎬 {job['short_id']}",
            f"内容：{job.get('summary') or '未命名视频'}",
            f"视频：{result['video_url']}",
        ]
        if result.get("last_frame_url"):
            lines.append(f"尾帧：{result['last_frame_url']}")
        return "\n".join(lines)

    async def _resend(self, context: CommandContext, identifier: str) -> str:
        job = self._resolve_job(context, identifier.strip())
        if str(job["status"]) != "completed":
            raise ValueError("只有已完成的任务可以重发")
        await self.delivery.deliver_job(str(job["id"]), stream_id=context.stream_id)
        return f"✅ 已重发视频 {job['short_id']}"

    async def _admin_queue(self, context: CommandContext) -> None:
        self._require_admin(context.user_id)
        records = [
            f"{job['short_id']}\n聊天流：{job['stream_id']}\n用户：{job['requester_id']}\n"
            f"状态：{self._status_label(job)}\n供应商任务：{job['vendor_task_id']}"
            for job in self.repository.list_resumable_jobs()
        ]
        await self._send_forward(context.stream_id, records or ["当前没有待跟踪任务。"], "视频任务队列")

    async def _admin_refresh(self, context: CommandContext, identifier: str) -> str:
        self._require_admin(context.user_id)
        job = self.service.get_job(identifier)
        await self.jobs.refresh_now(str(job["id"]))
        refreshed = self.service.get_job(str(job["id"]))
        return f"已重新查询 {job['short_id']}：{self._status_label(refreshed)}"

    def _resolve_job(self, context: CommandContext, identifier: str) -> Dict[str, Any]:
        job = self.service.get_job(identifier) if identifier else self.repository.latest_user_job(
            context.stream_id, context.user_id
        )
        if job is None:
            raise ValueError("当前聊天没有可查询的视频任务")
        if str(job["stream_id"]) != context.stream_id and not self.service.is_admin(context.user_id):
            raise PermissionError("不能访问其他聊天流的视频任务")
        return job

    def _require_admin(self, user_id: str) -> None:
        if not self.service.is_admin(user_id):
            raise PermissionError("此操作仅限全局管理员")

    async def _send_forward(self, stream_id: str, records: List[str], title: str) -> None:
        messages = [
            {
                "user_id": "0",
                "nickname": f"{title}｜{index}/{len(records)}",
                "segments": [{"type": "text", "content": record}],
            }
            for index, record in enumerate(records, 1)
        ]
        if not send_succeeded(await self.plugin.ctx.send.forward(messages, stream_id)):
            raise RuntimeError("聊天记录消息发送失败")

    @staticmethod
    def _parse_options(argument: str) -> tuple[str, Dict[str, Any]]:
        options: Dict[str, Any] = {"optimize": True}
        patterns = {
            "duration": r"--时长\s+(自动|-?\d+)",
            "size": r"--比例\s+(自适应|adaptive|16:9|4:3|1:1|3:4|9:16|21:9)",
            "resolution": r"--分辨率\s+(480p|720p)",
            "generate_audio": r"--声音\s+(开|关)",
            "watermark": r"--水印\s+(开|关)",
            "output_format": r"--格式\s+(mp4|mov)",
            "seed": r"--种子\s+(-?\d+)",
            "optimize": r"--优化\s+(开|关)",
        }
        cleaned = argument
        for name, pattern in patterns.items():
            match = re.search(pattern, cleaned, flags=re.IGNORECASE)
            if not match:
                continue
            value: Any = match.group(1)
            if name == "duration":
                value = -1 if value == "自动" else int(value)
            elif name == "size":
                value = "adaptive" if value == "自适应" else value
            elif name in {"generate_audio", "watermark", "optimize"}:
                value = value == "开"
            elif name == "seed":
                value = int(value)
            options[name] = value
            cleaned = f"{cleaned[: match.start()]} {cleaned[match.end() :]}"
        cleaned = URL_PATTERN.sub("", cleaned) if (URL_PATTERN := re.compile(r"https://[^\s]+")) else cleaned
        return " ".join(cleaned.split()), options

    @staticmethod
    def _pop_job_id(prompt: str) -> tuple[str, str]:
        parts = prompt.split(maxsplit=1)
        if parts and parts[0].lower().startswith("vid_"):
            return parts[0], parts[1] if len(parts) == 2 else ""
        return "", prompt

    @staticmethod
    def _message_id(message: Dict[str, Any]) -> str:
        message_info = message.get("message_info")
        if isinstance(message_info, dict):
            return str(message_info.get("message_id") or message.get("message_id") or "").strip()
        return str(message.get("message_id") or "").strip()

    @staticmethod
    def _status_label(job: Dict[str, Any]) -> str:
        status = str(job.get("status") or "")
        return STATUS_LABELS.get(status, status or "未知")
