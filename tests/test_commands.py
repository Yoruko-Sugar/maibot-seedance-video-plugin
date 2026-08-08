from seedance_video.commands import VideoCommandRouter


def test_parse_generation_options() -> None:
    prompt, options = VideoCommandRouter._parse_options(
        "雨夜街道 --时长 8 --比例 9:16 --分辨率 720p --声音 关 --水印 开 --格式 mov --种子 42"
    )

    assert prompt == "雨夜街道"
    assert options == {
        "optimize": True,
        "duration": 8,
        "size": "9:16",
        "resolution": "720p",
        "generate_audio": False,
        "watermark": True,
        "output_format": "mov",
        "seed": 42,
    }


def test_job_id_is_optional_for_continuation() -> None:
    assert VideoCommandRouter._pop_job_id("vid_ABCD 继续走进车站") == ("vid_ABCD", "继续走进车站")
    assert VideoCommandRouter._pop_job_id("继续走进车站") == ("", "继续走进车站")

