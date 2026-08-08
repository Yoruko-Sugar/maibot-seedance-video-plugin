from __future__ import annotations

import pytest

from seedance_video.models import GenerationRequest, ImageWithRole, VideoOperation, VideoResult


def test_text_to_video_payload_uses_seedance_fields() -> None:
    request = GenerationRequest(prompt="雨夜街道", duration=8, size="9:16", return_last_frame=True)
    request.validate()

    payload = request.to_payload(model="doubao-seedance-2.5")

    assert payload["model"] == "doubao-seedance-2.5"
    assert payload["duration"] == 8
    assert payload["size"] == "9:16"
    assert payload["return_last_frame"] is True


def test_seedance_25_rejects_1080p() -> None:
    request = GenerationRequest(prompt="测试", resolution="1080p")

    with pytest.raises(ValueError, match="仅支持 480p 或 720p"):
        request.validate()


def test_edit_requires_adaptive_and_auto_duration() -> None:
    request = GenerationRequest(
        prompt="编辑@视频1：删除路人",
        operation=VideoOperation.EDIT_VIDEO,
        video_urls=["https://example.com/input.mp4"],
        size="16:9",
        duration=8,
    )

    with pytest.raises(ValueError, match="自适应比例和自动时长"):
        request.validate()


def test_first_last_frame_requires_two_roles() -> None:
    request = GenerationRequest(
        prompt="从@图片1过渡到@图片2",
        operation=VideoOperation.FIRST_LAST_FRAME,
        image_with_roles=[ImageWithRole("https://example.com/first.png", "first_frame")],
        size="adaptive",
    )

    with pytest.raises(ValueError, match="必须提供 last_frame"):
        request.validate()


def test_prompt_reference_must_exist() -> None:
    request = GenerationRequest(
        prompt="参考@图片2",
        operation=VideoOperation.REFERENCE_TO_VIDEO,
        image_urls=["https://example.com/one.png"],
    )

    with pytest.raises(ValueError, match="@图片2 不存在"):
        request.validate()


def test_video_result_accepts_url_list_and_last_frame_object() -> None:
    result = VideoResult.from_item(
        {
            "url": ["https://example.com/result.mp4"],
            "last_frame": {"url": "https://example.com/last.png"},
        }
    )

    assert result.url.endswith("result.mp4")
    assert result.last_frame_url.endswith("last.png")

