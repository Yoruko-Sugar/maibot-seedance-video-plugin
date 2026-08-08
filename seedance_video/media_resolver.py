"""从显式 URL 和引用消息解析 Seedance 参考素材。"""

from __future__ import annotations

from typing import Any, Dict, List
import re

from .errors import MediaResolutionError


URL_PATTERN = re.compile(r"https://[^\s<>\]\[()]+", re.IGNORECASE)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".gif", ".heic", ".heif"}
VIDEO_SUFFIXES = {".mp4", ".mov"}
AUDIO_SUFFIXES = {".wav", ".mp3"}


class MediaResolver:
    """读取当前或被引用消息中的媒体组件。"""

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin

    async def resolve(
        self,
        *,
        text: str = "",
        message: Dict[str, Any] | None = None,
        source_message_id: str = "",
        stream_id: str = "",
    ) -> Dict[str, List[str]]:
        images: List[str] = []
        videos: List[str] = []
        audios: List[str] = []
        for url in URL_PATTERN.findall(text):
            self._append_by_suffix(url.rstrip(".,，。;；"), images, videos, audios)
        current = message or {}
        self._extract_components(current, images, videos, audios)
        target_id = source_message_id.strip() or self.reply_target_id(current)
        if target_id:
            quoted = await self.plugin.ctx.message.get_by_id(
                message_id=target_id,
                chat_id=stream_id,
                stream_id=stream_id,
            )
            if not isinstance(quoted, dict):
                raise MediaResolutionError("无法读取被引用的媒体消息")
            self._extract_components(quoted, images, videos, audios)
        return {
            "image_urls": list(dict.fromkeys(images)),
            "video_urls": list(dict.fromkeys(videos)),
            "audio_urls": list(dict.fromkeys(audios)),
        }

    @staticmethod
    def reply_target_id(message: Dict[str, Any]) -> str:
        direct = str(message.get("reply_to") or "").strip()
        if direct:
            return direct
        for segment in message.get("raw_message") or []:
            if not isinstance(segment, dict) or str(segment.get("type") or "").lower() != "reply":
                continue
            data = segment.get("data")
            if isinstance(data, dict):
                target = str(data.get("target_message_id") or data.get("id") or "").strip()
                if target:
                    return target
        return ""

    def _extract_components(
        self,
        value: Any,
        images: List[str],
        videos: List[str],
        audios: List[str],
        inherited_type: str = "",
    ) -> None:
        if isinstance(value, list):
            for item in value:
                self._extract_components(item, images, videos, audios, inherited_type)
            return
        if not isinstance(value, dict):
            return
        media_type = str(
            value.get("type") or value.get("component_type") or value.get("message_type") or inherited_type
        ).lower()
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                self._extract_components(item, images, videos, audios, media_type)
                continue
            if not isinstance(item, str) or not item.startswith("https://"):
                continue
            key_name = str(key).lower()
            if "image" in media_type or "image" in key_name:
                images.append(item)
            elif "video" in media_type or "video" in key_name:
                videos.append(item)
            elif any(token in media_type for token in ("audio", "voice", "record")) or any(
                token in key_name for token in ("audio", "voice")
            ):
                audios.append(item)
            elif key_name in {"url", "file", "src", "file_url"}:
                self._append_by_suffix(item, images, videos, audios)

    @staticmethod
    def _append_by_suffix(url: str, images: List[str], videos: List[str], audios: List[str]) -> None:
        clean = url.split("?", 1)[0].lower()
        suffix = "." + clean.rsplit(".", 1)[-1] if "." in clean.rsplit("/", 1)[-1] else ""
        if suffix in IMAGE_SUFFIXES:
            images.append(url)
        elif suffix in VIDEO_SUFFIXES:
            videos.append(url)
        elif suffix in AUDIO_SUFFIXES:
            audios.append(url)


def bind_media_references(prompt: str, media: Dict[str, List[str]]) -> str:
    """在用户未显式引用素材时附加稳定编号说明。"""

    references: List[str] = []
    if media["image_urls"] and "@图片" not in prompt:
        references.append("图片参考：" + "、".join(f"@图片{i}" for i in range(1, len(media["image_urls"]) + 1)))
    if media["video_urls"] and "@视频" not in prompt:
        references.append("视频参考：" + "、".join(f"@视频{i}" for i in range(1, len(media["video_urls"]) + 1)))
    if media["audio_urls"] and "@音频" not in prompt:
        references.append("音频参考：" + "、".join(f"@音频{i}" for i in range(1, len(media["audio_urls"]) + 1)))
    return f"{prompt}\n{'；'.join(references)}" if references else prompt
