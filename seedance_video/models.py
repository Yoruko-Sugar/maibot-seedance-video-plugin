"""视频请求、任务快照和结果领域模型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional
import json

from .errors import ApiMartProtocolError


VENDOR_IN_PROGRESS_STATUSES = {"submitted", "pending", "processing"}
VENDOR_TERMINAL_STATUSES = {"completed", "failed", "cancelled"}
ALLOWED_SIZES = {"adaptive", "16:9", "4:3", "1:1", "3:4", "9:16", "21:9"}
ALLOWED_RESOLUTIONS = {"480p", "720p"}
ALLOWED_OUTPUT_FORMATS = {"mp4", "mov"}


class VideoOperation(str, Enum):
    """供应商视频任务的业务语义。"""

    TEXT_TO_VIDEO = "text_to_video"
    REFERENCE_TO_VIDEO = "reference_to_video"
    FIRST_FRAME = "first_frame"
    FIRST_LAST_FRAME = "first_last_frame"
    CONTINUE_FROM_LAST_FRAME = "continue_from_last_frame"
    EDIT_VIDEO = "edit_video"
    EXTEND_VIDEO = "extend_video"


@dataclass
class ImageWithRole:
    """带 Seedance 角色语义的图片。"""

    url: str
    role: str

    def validate(self) -> None:
        if self.role not in {"first_frame", "last_frame", "reference_image"}:
            raise ValueError(f"不支持的图片角色：{self.role}")
        _validate_media_url(self.url)


@dataclass
class GenerationRequest:
    """规范化视频生成请求。"""

    prompt: str
    operation: VideoOperation = VideoOperation.TEXT_TO_VIDEO
    summary: str = ""
    duration: int = 5
    size: str = "adaptive"
    resolution: str = "720p"
    generate_audio: bool = True
    watermark: bool = False
    output_format: str = "mp4"
    seed: Optional[int] = None
    return_last_frame: bool = True
    web_search: bool = False
    image_urls: List[str] = field(default_factory=list)
    image_with_roles: List[ImageWithRole] = field(default_factory=list)
    video_urls: List[str] = field(default_factory=list)
    audio_urls: List[str] = field(default_factory=list)
    source_job_id: str = ""
    extend_direction: str = "auto"

    def validate(self, *, max_prompt_chars: int = 4000) -> None:
        """执行供应商约束和业务语义校验。"""

        self.prompt = self.prompt.strip()
        self.summary = self.summary.strip()
        if not self.prompt:
            raise ValueError("视频描述不能为空")
        if len(self.prompt) > max_prompt_chars:
            raise ValueError(f"视频描述不能超过 {max_prompt_chars} 个字符")
        if self.duration != -1 and not 4 <= self.duration <= 30:
            raise ValueError("视频时长必须为 4–30 秒，或使用 -1 自动时长")
        if self.size not in ALLOWED_SIZES:
            raise ValueError(f"不支持的视频比例：{self.size}")
        if self.resolution not in ALLOWED_RESOLUTIONS:
            raise ValueError("Seedance 2.5 仅支持 480p 或 720p")
        if self.output_format not in ALLOWED_OUTPUT_FORMATS:
            raise ValueError("视频格式仅支持 mp4 或 mov")
        if len(self.image_urls) + len(self.image_with_roles) > 30:
            raise ValueError("参考图片最多 30 张")
        if len(self.video_urls) > 10:
            raise ValueError("参考视频最多 10 个")
        if len(self.audio_urls) > 10:
            raise ValueError("参考音频最多 10 段")
        for url in [*self.image_urls, *self.video_urls, *self.audio_urls]:
            _validate_media_url(url)
        for image in self.image_with_roles:
            image.validate()
        roles = [image.role for image in self.image_with_roles]
        if roles.count("first_frame") > 1 or roles.count("last_frame") > 1:
            raise ValueError("首帧和尾帧各最多一张")
        self._validate_operation_constraints(roles)
        self._validate_prompt_references()

    def _validate_operation_constraints(self, roles: List[str]) -> None:
        if self.operation == VideoOperation.EDIT_VIDEO:
            if not self.video_urls:
                raise ValueError("编辑视频必须提供一个参考视频")
            if self.size != "adaptive" or self.duration != -1:
                raise ValueError("视频编辑必须使用自适应比例和自动时长")
        if self.operation == VideoOperation.EXTEND_VIDEO:
            if not self.video_urls:
                raise ValueError("延长视频必须提供一个参考视频")
            if self.size != "adaptive":
                raise ValueError("视频延长必须使用自适应比例")
            if self.extend_direction not in {"auto", "forward", "backward"}:
                raise ValueError("延长方向必须为 auto、forward 或 backward")
        if self.operation in {
            VideoOperation.FIRST_FRAME,
            VideoOperation.FIRST_LAST_FRAME,
            VideoOperation.CONTINUE_FROM_LAST_FRAME,
        }:
            if "first_frame" not in roles:
                raise ValueError("首帧或续作任务必须提供 first_frame")
            if self.size != "adaptive":
                raise ValueError("首帧和首尾帧任务必须使用自适应比例")
        if self.operation == VideoOperation.FIRST_LAST_FRAME and "last_frame" not in roles:
            raise ValueError("首尾帧任务必须提供 last_frame")
        if self.operation == VideoOperation.TEXT_TO_VIDEO and self.has_media:
            raise ValueError("纯文生视频请求不能包含参考素材")

    def _validate_prompt_references(self) -> None:
        import re

        counts = {
            "图片": len(self.image_urls) + len(self.image_with_roles),
            "视频": len(self.video_urls),
            "音频": len(self.audio_urls),
        }
        for kind, index_text in re.findall(r"@(图片|视频|音频)(\d+)", self.prompt):
            if int(index_text) < 1 or int(index_text) > counts[kind]:
                raise ValueError(f"提示词引用的 @{kind}{index_text} 不存在")

    @property
    def has_media(self) -> bool:
        return bool(self.image_urls or self.image_with_roles or self.video_urls or self.audio_urls)

    def to_payload(self, *, model: str) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": model,
            "prompt": self.prompt,
            "resolution": self.resolution,
            "size": self.size,
            "duration": self.duration,
            "generate_audio": self.generate_audio,
            "watermark": self.watermark,
            "output_format": self.output_format,
            "return_last_frame": self.return_last_frame,
        }
        if self.seed is not None:
            payload["seed"] = self.seed
        if self.image_urls:
            payload["image_urls"] = list(self.image_urls)
        if self.image_with_roles:
            payload["image_with_roles"] = [asdict(image) for image in self.image_with_roles]
        if self.video_urls:
            payload["video_urls"] = list(self.video_urls)
        if self.audio_urls:
            payload["audio_urls"] = list(self.audio_urls)
        if self.web_search:
            payload["tools"] = [{"type": "web_search"}]
        return payload

    def to_json(self) -> str:
        data = asdict(self)
        data["operation"] = self.operation.value
        return json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> GenerationRequest:
        values = dict(data)
        values["operation"] = VideoOperation(str(values.get("operation") or VideoOperation.TEXT_TO_VIDEO.value))
        values["image_with_roles"] = [
            item if isinstance(item, ImageWithRole) else ImageWithRole(**item)
            for item in values.get("image_with_roles", [])
        ]
        return cls(**values)


@dataclass
class VideoResult:
    """供应商返回的单个视频结果。"""

    url: str
    last_frame_url: str = ""
    duration: float = 0.0
    width: int = 0
    height: int = 0
    size_bytes: int = 0
    mime_type: str = "video/mp4"

    @classmethod
    def from_item(cls, item: Dict[str, Any]) -> VideoResult:
        raw_url = item.get("url") or item.get("video_url") or ""
        if isinstance(raw_url, list):
            raw_url = raw_url[0] if raw_url else ""
        last_frame = item.get("last_frame_url") or item.get("last_frame") or ""
        if isinstance(last_frame, dict):
            last_frame = last_frame.get("url") or ""
        if isinstance(last_frame, list):
            last_frame = last_frame[0] if last_frame else ""
        url = str(raw_url).strip()
        if not url:
            raise ApiMartProtocolError("视频结果缺少 url", error_type="protocol_error")
        mime_type = str(item.get("mime_type") or "")
        if not mime_type:
            mime_type = "video/quicktime" if url.lower().split("?")[0].endswith(".mov") else "video/mp4"
        return cls(
            url=url,
            last_frame_url=str(last_frame).strip(),
            duration=float(item.get("duration") or 0.0),
            width=int(item.get("width") or 0),
            height=int(item.get("height") or 0),
            size_bytes=int(item.get("size") or item.get("size_bytes") or 0),
            mime_type=mime_type,
        )


@dataclass
class TaskSnapshot:
    """规范化供应商任务查询结果。"""

    status: str
    progress: int = 0
    videos: List[VideoResult] = field(default_factory=list)
    error_message: str = ""
    response_shape: str = ""
    raw_data: Dict[str, Any] = field(default_factory=dict)


def _validate_media_url(url: str) -> None:
    value = str(url).strip()
    if not value.startswith(("https://", "asset://")):
        raise ValueError("参考素材必须使用 HTTPS URL 或 asset:// 私域素材 ID")

