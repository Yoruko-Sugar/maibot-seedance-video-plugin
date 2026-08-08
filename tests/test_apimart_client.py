from __future__ import annotations

from types import SimpleNamespace
import json

import httpx
import pytest

from seedance_video.apimart_client import ApiMartClient
from seedance_video.errors import ApiMartPaymentRequiredError, ApiMartProtocolError
from seedance_video.models import GenerationRequest


def config() -> SimpleNamespace:
    return SimpleNamespace(
        base_url="https://api.apimart.ai",
        api_key="secret",
        model="doubao-seedance-2.5",
        connect_timeout_seconds=10,
        request_timeout_seconds=30,
    )


@pytest.mark.asyncio
async def test_submit_extracts_task_id() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/videos/generations"
        assert json.loads(request.content)["model"] == "doubao-seedance-2.5"
        return httpx.Response(200, json={"code": 200, "data": [{"status": "submitted", "task_id": "task_1"}]})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        assert await client.submit(GenerationRequest(prompt="测试")) == "task_1"
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_upload_image_uses_multipart_and_returns_url() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/uploads/images"
        assert request.headers["authorization"] == "Bearer secret"
        assert request.headers["content-type"].startswith("multipart/form-data;")
        assert b"reference.png" in request.content
        return httpx.Response(200, json={"url": "https://upload.apimart.ai/reference.png"})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        url = await client.upload_image(b"image-content", filename="reference.png", content_type="image/png")
    finally:
        await client.close()

    assert url == "https://upload.apimart.ai/reference.png"


@pytest.mark.asyncio
async def test_processing_is_valid_status() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "data": {"status": "processing", "progress": 63}})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        snapshot = await client.get_task("task_1")
    finally:
        await client.close()

    assert snapshot.status == "processing"
    assert snapshot.progress == 63


@pytest.mark.asyncio
async def test_completed_video_result_is_parsed() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {
                    "status": "completed",
                    "progress": 100,
                    "result": {
                        "videos": [
                            {
                                "url": "https://example.com/video.mp4",
                                "last_frame_url": "https://example.com/last.png",
                            }
                        ]
                    },
                },
            },
        )

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        snapshot = await client.get_task("task_1")
    finally:
        await client.close()

    assert snapshot.status == "completed"
    assert snapshot.videos[0].url.endswith("video.mp4")
    assert snapshot.videos[0].last_frame_url.endswith("last.png")


@pytest.mark.asyncio
async def test_completed_without_result_is_preserved_for_grace_polling() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "data": {"status": "completed", "progress": 100}})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        snapshot = await client.get_task("task_1")
    finally:
        await client.close()

    assert snapshot.status == "completed"
    assert snapshot.videos == []


@pytest.mark.asyncio
async def test_unknown_status_is_protocol_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": 200, "data": {"status": "rendering"}})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ApiMartProtocolError, match="未知供应商任务状态"):
            await client.get_task("task_1")
    finally:
        await client.close()


@pytest.mark.asyncio
async def test_402_maps_to_payment_error() -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(402, json={"error": {"message": "余额不足", "type": "payment_required"}})

    client = ApiMartClient(config(), transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ApiMartPaymentRequiredError, match="余额不足"):
            await client.submit(GenerationRequest(prompt="测试"))
    finally:
        await client.close()
