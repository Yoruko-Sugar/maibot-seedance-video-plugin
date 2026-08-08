from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from seedance_video.delivery import DeliveryService, send_succeeded


class Repository:
    def __init__(self) -> None:
        self.status = ""
        self.attempts: list[dict[str, Any]] = []

    def get_job(self, job_id: str) -> dict[str, Any]:
        return {
            "id": job_id,
            "short_id": "vid_ABC",
            "stream_id": "stream",
            "summary": "测试视频",
            "request_json": '{"duration":5,"resolution":"720p","size":"9:16","output_format":"mp4"}',
        }

    def get_results(self, job_id: str) -> list[dict[str, Any]]:
        return [
            {
                "result_index": 1,
                "video_url": "https://example.com/video.mp4",
                "last_frame_url": "",
                "mime_type": "video/mp4",
                "duration": 5,
            }
        ]

    def set_delivery_status(self, job_id: str, status: str) -> None:
        self.status = status

    def record_delivery_attempt(self, **kwargs: Any) -> None:
        self.attempts.append(kwargs)


class Send:
    def __init__(self, accepted: bool = True) -> None:
        self.accepted = accepted
        self.custom_calls: list[tuple[str, Any, str]] = []

    async def text(self, text: str, stream_id: str) -> bool:
        return True

    async def custom(self, kind: str, content: Any, stream_id: str) -> dict[str, Any]:
        self.custom_calls.append((kind, content, stream_id))
        return {"success": self.accepted, "data": {"message_id": "123"}}


def plugin(send: Send) -> SimpleNamespace:
    return SimpleNamespace(
        config=SimpleNamespace(
            delivery=SimpleNamespace(
                send_report=True,
                send_last_frame=False,
                video_mode="file_url",
                mov_as_file=True,
                base64_max_bytes=1024,
                download_timeout_seconds=30,
            )
        ),
        ctx=SimpleNamespace(send=send),
    )


@pytest.mark.asyncio
async def test_video_file_send_is_verified_and_recorded() -> None:
    repository = Repository()
    send = Send()
    delivery = DeliveryService(plugin(send), repository, SimpleNamespace())

    await delivery.deliver_job("job")

    assert send.custom_calls[0][0] == "file"
    assert repository.status == "delivered"
    assert repository.attempts[0]["success"] is True
    assert repository.attempts[0]["platform_message_id"] == "123"


@pytest.mark.asyncio
async def test_adapter_rejection_marks_delivery_failed() -> None:
    repository = Repository()
    delivery = DeliveryService(plugin(Send(accepted=False)), repository, SimpleNamespace())

    with pytest.raises(RuntimeError, match="未接受视频消息"):
        await delivery.deliver_job("job")

    assert repository.status == "failed"
    assert repository.attempts[0]["success"] is False


def test_send_succeeded_requires_structured_success() -> None:
    assert send_succeeded({"success": True}) is True
    assert send_succeeded({"message_id": "123"}) is False
