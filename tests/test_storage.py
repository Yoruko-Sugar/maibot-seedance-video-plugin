from __future__ import annotations

from pathlib import Path

from seedance_video.models import GenerationRequest, TaskSnapshot, VideoResult
from seedance_video.storage import VideoRepository


def test_repository_persists_job_result_and_latest_continuation_source(tmp_path: Path) -> None:
    repository = VideoRepository(tmp_path / "video.sqlite3")
    try:
        job, created = repository.create_job(
            request=GenerationRequest(prompt="测试视频", summary="测试"),
            platform="qq",
            stream_id="stream",
            group_id="group",
            requester_id="user",
            triggering_message_id="message",
        )
        assert created is True
        repository.mark_submitted(str(job["id"]), "task_1")
        repository.complete_job(
            str(job["id"]),
            TaskSnapshot(
                status="completed",
                progress=100,
                videos=[
                    VideoResult(
                        url="https://example.com/video.mp4",
                        last_frame_url="https://example.com/last.png",
                    )
                ],
            ),
        )

        latest = repository.latest_completed_job("stream", "user")
        results = repository.get_results(str(job["id"]))

        assert latest is not None
        assert latest["short_id"].startswith("vid_")
        assert results[0]["last_frame_url"].endswith("last.png")
    finally:
        repository.close()


def test_triggering_message_is_idempotent(tmp_path: Path) -> None:
    repository = VideoRepository(tmp_path / "video.sqlite3")
    request = GenerationRequest(prompt="测试")
    try:
        first, first_created = repository.create_job(
            request=request,
            platform="qq",
            stream_id="stream",
            group_id="group",
            requester_id="user",
            triggering_message_id="same",
        )
        second, second_created = repository.create_job(
            request=request,
            platform="qq",
            stream_id="stream",
            group_id="group",
            requester_id="user",
            triggering_message_id="same",
        )
        assert first_created is True
        assert second_created is False
        assert first["id"] == second["id"]
    finally:
        repository.close()

