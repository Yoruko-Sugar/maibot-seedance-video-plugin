import pytest

from seedance_video.commands import VideoCommandRouter


def test_parse_generation_options() -> None:
    prompt, options = VideoCommandRouter._parse_options(
        "雨夜街道 --时长 8 --比例 9:16 --分辨率 2K --水印 开"
    )

    assert prompt == "雨夜街道"
    assert options == {
        "optimize": True,
        "duration": 8,
        "size": "9:16",
        "resolution": "2K",
        "watermark": True,
    }


def test_job_id_is_optional_for_continuation() -> None:
    assert VideoCommandRouter._pop_job_id("vid_ABCD 继续走进车站") == ("vid_ABCD", "继续走进车站")
    assert VideoCommandRouter._pop_job_id("继续走进车站") == ("", "继续走进车站")


def test_seedance_only_options_are_rejected() -> None:
    with pytest.raises(ValueError, match="MiniMax H3 不支持参数 --声音"):
        VideoCommandRouter._parse_options("雨夜街道 --声音 关")
