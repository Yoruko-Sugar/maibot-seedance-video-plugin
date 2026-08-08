"""从显式 URL、当前消息和引用消息解析 Seedance 参考素材。"""

from __future__ import annotations

from base64 import b64decode
from binascii import Error as Base64Error
from hashlib import sha256
from typing import Any, Dict, List, Tuple
import re

from .apimart_client import ApiMartClient
from .errors import MediaResolutionError


URL_PATTERN = re.compile(r"https://[^\s<>\]\[()]+", re.IGNORECASE)
ASSET_PATTERN = re.compile(r"asset://[A-Za-z0-9._:-]+", re.IGNORECASE)
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tiff", ".gif", ".heic", ".heif"}
VIDEO_SUFFIXES = {".mp4", ".mov"}
AUDIO_SUFFIXES = {".wav", ".mp3"}


class MediaResolver:
    """读取当前或被引用消息中的媒体组件，并上传内嵌图片。"""

    def __init__(self, plugin: Any, client: ApiMartClient) -> None:
        self.plugin = plugin
        self.client = client

    async def resolve(
        self,
        *,
        text: str = "",
        message: Dict[str, Any] | None = None,
        triggering_message_id: str = "",
        source_message_id: str = "",
        stream_id: str = "",
    ) -> Dict[str, List[str]]:
        images: List[str] = []
        videos: List[str] = []
        audios: List[str] = []
        embedded_images: List[Tuple[bytes, str, str]] = []
        for url in URL_PATTERN.findall(text):
            self._append_by_suffix(url.rstrip(".,，。！？"), images, videos, audios)
        images.extend(ASSET_PATTERN.findall(text))

        current = message or await self._fetch_message(triggering_message_id, stream_id)
        self._extract_components(current, images, videos, audios, embedded_images)
        target_id = source_message_id.strip() or self.reply_target_id(current)
        if target_id:
            quoted = await self._fetch_message(target_id, stream_id)
            if not quoted:
                raise MediaResolutionError("无法读取被引用的媒体消息")
            self._extract_components(quoted, images, videos, audios, embedded_images)

        uploaded_hashes: set[str] = set()
        for content, filename, content_type in embedded_images:
            digest = sha256(content).hexdigest()
            if digest in uploaded_hashes:
                continue
            uploaded_hashes.add(digest)
            images.append(await self.client.upload_image(content, filename=filename, content_type=content_type))
        return {
            "image_urls": list(dict.fromkeys(images)),
            "video_urls": list(dict.fromkeys(videos)),
            "audio_urls": list(dict.fromkeys(audios)),
        }

    async def _fetch_message(self, message_id: str, stream_id: str) -> Dict[str, Any]:
        if not message_id.strip():
            return {}
        try:
            message = await self.plugin.ctx.message.get_by_id(
                message_id=message_id,
                chat_id=stream_id,
                stream_id=stream_id,
                include_binary_data=True,
            )
        except Exception as exc:
            raise MediaResolutionError(f"读取素材消息失败：{exc}") from exc
        return message if isinstance(message, dict) else {}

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
            else:
                target = str(data or "").strip()
            if target:
                return target
        return ""

    def _extract_components(
        self,
        value: Any,
        images: List[str],
        videos: List[str],
        audios: List[str],
        embedded_images: List[Tuple[bytes, str, str]],
        inherited_type: str = "",
    ) -> None:
        if isinstance(value, list):
            for item in value:
                self._extract_components(item, images, videos, audios, embedded_images, inherited_type)
            return
        if not isinstance(value, dict):
            return
        media_type = str(
            value.get("type") or value.get("component_type") or value.get("message_type") or inherited_type
        ).lower()
        node_has_url = False
        for key, item in value.items():
            if isinstance(item, (dict, list)):
                self._extract_components(item, images, videos, audios, embedded_images, media_type)
                continue
            if not isinstance(item, str) or not item.startswith(("https://", "asset://")):
                continue
            node_has_url = True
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
        if media_type in {"image", "emoji"} and not node_has_url:
            encoded = str(value.get("binary_data_base64") or "").strip()
            if encoded:
                embedded_images.append(self._decode_image(encoded))

    @staticmethod
    def _decode_image(encoded: str) -> Tuple[bytes, str, str]:
        if ";base64," in encoded:
            encoded = encoded.split(";base64,", 1)[1]
        try:
            content = b64decode(encoded, validate=True)
        except (Base64Error, ValueError) as exc:
            raise MediaResolutionError("消息中的图片 Base64 数据无效") from exc
        if len(content) > 20 * 1024 * 1024:
            raise MediaResolutionError("参考图片超过 API Mart 20MB 上传限制")
        formats = (
            (b"\xff\xd8\xff", "reference.jpg", "image/jpeg"),
            (b"\x89PNG\r\n\x1a\n", "reference.png", "image/png"),
            (b"GIF87a", "reference.gif", "image/gif"),
            (b"GIF89a", "reference.gif", "image/gif"),
        )
        for signature, filename, content_type in formats:
            if content.startswith(signature):
                return content, filename, content_type
        if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
            return content, "reference.webp", "image/webp"
        raise MediaResolutionError("参考图片格式不受支持，请使用 JPEG、PNG、WebP 或 GIF")

    @staticmethod
    def _append_by_suffix(url: str, images: List[str], videos: List[str], audios: List[str]) -> None:
        clean = url.split("?", 1)[0].lower()
        suffix = "." + clean.rsplit(".", 1)[-1] if "." in clean.rsplit("/", 1)[-1] else ""
        if url.startswith("asset://") or suffix in IMAGE_SUFFIXES:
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
