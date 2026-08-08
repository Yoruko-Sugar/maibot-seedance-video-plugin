from config_models import SeedanceVideoPluginConfig


def test_default_config_matches_minimax_h3_constraints() -> None:
    config = SeedanceVideoPluginConfig()

    assert config.apimart.model == "MiniMax-H3"
    assert config.generation.resolution == "768P"
    assert config.generation.size == "16:9"
    assert config.generation.ffmpeg_executable == ""
    assert config.delivery.video_mode == "file_url"
