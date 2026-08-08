"""视频结果和尾帧发送。"""

from __future__ import annotations

from base64 import b64encode
from typing import Any, Dict
from urllib.parse import urlparse
import re

from .apimart_client import ApiMartClient
from .storage import VideoRepository


INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def send_succeeded(result: Any) -> bool:
    """兼容 SDK bool 与结构化发送结果。"""

    if isinstance(result, dict):
        return bool(result.get("success", False))
    return bool(result)


def platform_message_id(result: Any) -> str:
    """从结构化发送结果中提取平台消息 ID。"""

    if not isinstance(result, dict):
        return ""
    data = result.get("data")
    if isinstance(data, dict):
        return str(data.get("message_id") or data.get("id") or "")
    return str(result.get("message_id") or result.get("id") or "")


class DeliveryService:
    """把已持久化视频发送到目标聊天流。"""

    def __init__(self, plugin: Any, repository: VideoRepository, client: ApiMartClient) -> None:
        self.plugin = plugin
        self.repository = repository
        self.client = client

    async def deliver_job(self, job_id: str, *, stream_id: str = "") -> None:
        job = self.repository.get_job(job_id)
        if job is None:
            raise KeyError("视频任务不存在")
        target_stream = stream_id.strip() or str(job["stream_id"])
        results = self.repository.get_results(str(job["id"]))
        if not results:
            raise RuntimeError("视频任务已完成，但没有可发送的结果")
        self.repository.set_delivery_status(str(job["id"]), "delivering")
        try:
            if self.plugin.config.delivery.send_report:
                report = self._build_report(job, results[0])
                if not send_succeeded(await self.plugin.ctx.send.text(report, target_stream)):
                    raise RuntimeError("视频完成报告发送失败")
            for result in results:
                await self._send_video(job, result, target_stream)
                if self.plugin.config.delivery.send_last_frame and str(result.get("last_frame_url") or ""):
                    await self._send_last_frame(str(result["last_frame_url"]), target_stream)
            self.repository.set_delivery_status(str(job["id"]), "delivered")
        except Exception:
            self.repository.set_delivery_status(str(job["id"]), "failed")
            raise

    async def _send_video(self, job: Dict[str, Any], result: Dict[str, Any], stream_id: str) -> None:
        url = str(result.get("video_url") or "").strip()
        if not url:
            raise RuntimeError("供应商结果没有 video_url")
        message_type = str(self.plugin.config.delivery.message_type)
        transfer_mode = str(self.plugin.config.delivery.transfer_mode)
        mime_type = str(result.get("mime_type") or "video/mp4")
        suffix = ".mov" if mime_type == "video/quicktime" or _url_suffix(url) == ".mov" else ".mp4"
        if suffix == ".mov" and self.plugin.config.delivery.mov_as_file:
            message_type = "file"
        mode = f"{message_type}_{transfer_mode}"
        filename = self._build_filename(job, suffix)
        try:
            if mode == "video_url":
                send_result = await self.plugin.ctx.send.custom("video", {"url": url}, stream_id)
            elif mode == "file_url":
                send_result = await self.plugin.ctx.send.custom(
                    "file",
                    {"url": url, "name": filename, "mime_type": mime_type},
                    stream_id,
                )
            elif mode in {"video_base64", "file_base64"}:
                video_bytes, response_mime = await self.client.download(
                    url,
                    max_bytes=int(self.plugin.config.delivery.base64_max_bytes),
                    timeout_seconds=float(self.plugin.config.delivery.download_timeout_seconds),
                )
                encoded = b64encode(video_bytes).decode("ascii")
                if mode == "video_base64":
                    send_result = await self.plugin.ctx.send.custom(
                        "video",
                        {"binary_data_base64": encoded},
                        stream_id,
                    )
                else:
                    send_result = await self.plugin.ctx.send.custom(
                        "file",
                        {
                            "url": f"base64://{encoded}",
                            "name": filename,
                            "size": len(video_bytes),
                            "mime_type": response_mime or mime_type,
                        },
                        stream_id,
                    )
            else:
                raise ValueError(f"不支持的视频发送模式：{mode}")
            if not send_succeeded(send_result):
                raise RuntimeError("平台适配器未接受视频消息")
            self.repository.record_delivery_attempt(
                job_id=str(job["id"]),
                result_index=int(result["result_index"]),
                delivery_mode=mode,
                success=True,
                platform_message_id=platform_message_id(send_result),
            )
        except Exception as exc:
            self.repository.record_delivery_attempt(
                job_id=str(job["id"]),
                result_index=int(result["result_index"]),
                delivery_mode=mode,
                success=False,
                error_message=str(exc),
            )
            raise

    async def _send_last_frame(self, url: str, stream_id: str) -> None:
        image_bytes, _ = await self.client.download(
            url,
            max_bytes=int(self.plugin.config.delivery.base64_max_bytes),
            timeout_seconds=float(self.plugin.config.delivery.download_timeout_seconds),
        )
        if not send_succeeded(await self.plugin.ctx.send.image(b64encode(image_bytes).decode("ascii"), stream_id)):
            raise RuntimeError("视频尾帧发送失败")

    @staticmethod
    def _build_report(job: Dict[str, Any], result: Dict[str, Any]) -> str:
        lines = ["✅ 视频生成完成", f"内容：{job.get('summary') or '未命名视频'}"]
        try:
            request = __import__("json").loads(str(job.get("request_json") or "{}"))
        except ValueError:
            request = {}
        duration = result.get("duration") or request.get("duration") or "自动"
        lines.append(
            f"规格：{duration} 秒｜{request.get('resolution', '768P')}｜"
            f"{request.get('size', '16:9')}｜带音轨"
        )
        return "\n".join(lines)

    @staticmethod
    def _build_filename(job: Dict[str, Any], suffix: str) -> str:
        title = str(job.get("summary") or job.get("short_id") or "video")
        safe_title = INVALID_FILENAME_CHARS.sub("_", title).strip(" ._")[:80] or "video"
        return f"{safe_title}_{job['short_id']}{suffix}"


def _url_suffix(url: str) -> str:
    path = urlparse(url).path.lower()
    return ".mov" if path.endswith(".mov") else ".mp4"
