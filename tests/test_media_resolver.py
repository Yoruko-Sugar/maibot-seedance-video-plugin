from __future__ import annotations

from base64 import b64encode
from types import SimpleNamespace

import pytest

from seedance_video.media_resolver import MediaResolver


PNG_DATA = b"\x89PNG\r\n\x1a\n" + b"test-image"


class FakeMessageCapability:
    def __init__(self, messages: dict[str, dict]) -> None:
        self.messages = messages
        self.calls: list[tuple[str, bool]] = []

    async def get_by_id(self, *, message_id: str, include_binary_data: bool, **kwargs: object) -> dict:
        del kwargs
        self.calls.append((message_id, include_binary_data))
        return self.messages[message_id]


class FakeClient:
    def __init__(self) -> None:
        self.uploads: list[bytes] = []

    async def upload_image(self, content: bytes, *, filename: str, content_type: str) -> str:
        assert filename == "reference.png"
        assert content_type == "image/png"
        self.uploads.append(content)
        return "https://upload.apimart.ai/reference.png"


@pytest.mark.asyncio
async def test_resolve_direct_image_from_triggering_message() -> None:
    message_capability = FakeMessageCapability(
        {
            "trigger": {
                "raw_message": [
                    {"type": "image", "binary_data_base64": b64encode(PNG_DATA).decode("ascii")},
                    {"type": "text", "data": "让它动起来"},
                ]
            }
        }
    )
    client = FakeClient()
    plugin = SimpleNamespace(ctx=SimpleNamespace(message=message_capability))
    resolver = MediaResolver(plugin, client)  # type: ignore[arg-type]

    result = await resolver.resolve(triggering_message_id="trigger", stream_id="stream")

    assert result["image_urls"] == ["https://upload.apimart.ai/reference.png"]
    assert client.uploads == [PNG_DATA]
    assert message_capability.calls == [("trigger", True)]


@pytest.mark.asyncio
async def test_resolve_image_from_replied_message() -> None:
    message_capability = FakeMessageCapability(
        {
            "trigger": {"reply_to": "quoted", "raw_message": [{"type": "text", "data": "做成视频"}]},
            "quoted": {"raw_message": [{"type": "image", "binary_data_base64": b64encode(PNG_DATA).decode("ascii")}]},
        }
    )
    client = FakeClient()
    plugin = SimpleNamespace(ctx=SimpleNamespace(message=message_capability))
    resolver = MediaResolver(plugin, client)  # type: ignore[arg-type]

    result = await resolver.resolve(triggering_message_id="trigger", stream_id="stream")

    assert result["image_urls"] == ["https://upload.apimart.ai/reference.png"]
    assert message_capability.calls == [("trigger", True), ("quoted", True)]


@pytest.mark.asyncio
async def test_public_image_url_does_not_upload_binary_copy() -> None:
    message_capability = FakeMessageCapability(
        {
            "trigger": {
                "raw_message": [
                    {
                        "type": "image",
                        "data": "https://example.com/reference.png",
                        "binary_data_base64": b64encode(PNG_DATA).decode("ascii"),
                    }
                ]
            }
        }
    )
    client = FakeClient()
    plugin = SimpleNamespace(ctx=SimpleNamespace(message=message_capability))
    resolver = MediaResolver(plugin, client)  # type: ignore[arg-type]

    result = await resolver.resolve(triggering_message_id="trigger", stream_id="stream")

    assert result["image_urls"] == ["https://example.com/reference.png"]
    assert client.uploads == []
