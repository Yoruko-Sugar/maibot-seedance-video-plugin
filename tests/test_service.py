from __future__ import annotations

from types import SimpleNamespace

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


def service() -> VideoService:
    plugin = SimpleNamespace(
        config=SimpleNamespace(permissions=SimpleNamespace(global_admin_ids=[])),
    )
    return VideoService(plugin, Repository(), None, None, None)  # type: ignore[arg-type]


def test_continuation_prefers_saved_last_frame() -> None:
    request = GenerationRequest(prompt="人物继续走进车站", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)

    resolved = service().resolve_source(request, stream_id="stream", requester_id="user")

    assert resolved.operation == VideoOperation.CONTINUE_FROM_LAST_FRAME
    assert resolved.image_with_roles[0].role == "first_frame"
    assert resolved.image_with_roles[0].url.endswith("last.png")
    assert "@图片1" in resolved.prompt


def test_continuation_falls_back_to_backward_extension_without_last_frame() -> None:
    repository = Repository()
    repository.get_results = lambda job_id: [  # type: ignore[method-assign]
        {"video_url": "https://example.com/source.mp4", "last_frame_url": ""}
    ]
    plugin = SimpleNamespace(config=SimpleNamespace(permissions=SimpleNamespace(global_admin_ids=[])))
    video_service = VideoService(plugin, repository, None, None, None)  # type: ignore[arg-type]
    request = GenerationRequest(prompt="继续前进", operation=VideoOperation.CONTINUE_FROM_LAST_FRAME)

    resolved = video_service.resolve_source(request, stream_id="stream", requester_id="user")

    assert resolved.operation == VideoOperation.EXTEND_VIDEO
    assert resolved.extend_direction == "backward"
    assert resolved.video_urls == ["https://example.com/source.mp4"]

