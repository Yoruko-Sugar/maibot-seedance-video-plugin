from __future__ import annotations

from types import SimpleNamespace

import pytest

from seedance_video.models import GenerationRequest, VideoOperation
from seedance_video.service import VideoService


class Repository:
    def latest_completed_job(self, stream_id: str, requester_id: str) -> dict[str, str]:
        assert stream_id == "stream"
        assert requester_id == "user"
        return {"id": "source", "stream_id": "stream"}

    def get_results(self, job_id: str) -> list[dict[str, str]]:
        assert job_id == "source"
        return [
            {
                "video_url": "https://example.com/source.mp4",
                "last_frame_url": "https://example.com/last.png",
            }
        ]


def service(repository: Repository | None = None) -> VideoService:
    plugin = SimpleNamespace(config=SimpleNamespace(permissions=SimpleNamespace(global_admin_ids=[])))
    return VideoService(plugin, repository or Repository(), None, None, None)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_continuation_prefers_saved_last_frame() -> None:
    request = GenerationRequest(prompt="人物继续走进车站", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)

    resolved = await service().resolve_source(request, stream_id="stream", requester_id="user")

    assert resolved.operation == VideoOperation.CONTINUE_FROM_LAST_FRAME
    assert resolved.image_with_roles[0].role == "first_frame"
    assert resolved.image_with_roles[0].url.endswith("last.png")
    assert "@图片1" in resolved.prompt


@pytest.mark.asyncio
async def test_continuation_extracts_frame_when_provider_did_not_return_one() -> None:
    repository = Repository()
    repository.get_results = lambda job_id: [  # type: ignore[method-assign]
        {"video_url": "https://example.com/source.mp4", "last_frame_url": ""}
    ]
    video_service = service(repository)

    class Extractor:
        async def extract_and_upload(self, video_url: str) -> str:
            assert video_url.endswith("source.mp4")
            return "https://example.com/extracted.png"

    video_service.frame_extractor = Extractor()  # type: ignore[assignment]
    request = GenerationRequest(prompt="继续前进", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)

    resolved = await video_service.resolve_source(request, stream_id="stream", requester_id="user")

    assert resolved.image_with_roles[0].url.endswith("extracted.png")
    assert not resolved.video_urls
    assert resolved.size == "adaptive"
