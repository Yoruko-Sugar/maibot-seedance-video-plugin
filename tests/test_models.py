from __future__ import annotations

import pytest

from seedance_video.models import GenerationRequest, ImageWithRole, VideoOperation, VideoResult


def test_text_to_video_payload_uses_h3_fields() -> None:
    request = GenerationRequest(prompt="雨夜街道", duration=8, size="9:16")
    request.validate()

    payload = request.to_payload(model="MiniMax-H3")

    assert payload == {
        "model": "MiniMax-H3",
        "prompt": "雨夜街道",
        "resolution": "768P",
        "duration": 8,
        "watermark": False,
        "aspect_ratio": "9:16",
    }


def test_h3_rejects_unsupported_resolution() -> None:
    request = GenerationRequest(prompt="测试", resolution="720p")

    with pytest.raises(ValueError, match="仅支持 768P 或 2K"):
        request.validate()


def test_h3_rejects_duration_over_15_seconds() -> None:
    request = GenerationRequest(prompt="测试", duration=16)

    with pytest.raises(ValueError, match="4–15 秒"):
        request.validate()


def test_first_last_frame_omits_aspect_ratio() -> None:
    request = GenerationRequest(
        prompt="从@图片1过渡到@图片2",
        operation=VideoOperation.FIRST_LAST_FRAME,
        image_with_roles=[
            ImageWithRole("https://example.com/first.png", "first_frame"),
            ImageWithRole("https://example.com/last.png", "last_frame"),
        ],
        size="adaptive",
    )
    request.validate()

    payload = request.to_payload(model="MiniMax-H3")

    assert "aspect_ratio" not in payload


def test_first_last_frame_requires_two_roles() -> None:
    request = GenerationRequest(
        prompt="从@图片1过渡到@图片2",
        operation=VideoOperation.FIRST_LAST_FRAME,
        image_with_roles=[ImageWithRole("https://example.com/first.png", "first_frame")],
        size="adaptive",
    )

    with pytest.raises(ValueError, match="必须提供 last_frame"):
        request.validate()


def test_h3_rejects_frame_and_reference_media_mix() -> None:
    request = GenerationRequest(
        prompt="从@图片1开始，参考@视频1",
        operation=VideoOperation.FIRST_FRAME,
        image_with_roles=[ImageWithRole("https://example.com/first.png", "first_frame")],
        video_urls=["https://example.com/reference.mp4"],
        size="adaptive",
    )

    with pytest.raises(ValueError, match="不能与参考图片、视频或音频混用"):
        request.validate()


def test_h3_rejects_audio_only_reference() -> None:
    request = GenerationRequest(
        prompt="参考@音频1生成视频",
        operation=VideoOperation.REFERENCE_TO_VIDEO,
        audio_urls=["https://example.com/reference.mp3"],
    )

    with pytest.raises(ValueError, match="参考音频不能单独使用"):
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
