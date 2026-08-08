from config_models import SeedanceVideoPluginConfig


def test_default_config_matches_seedance_25_constraints() -> None:
    config = SeedanceVideoPluginConfig()

    assert config.apimart.model == "doubao-seedance-2.5"
    assert config.generation.resolution == "720p"
    assert config.generation.return_last_frame is True
    assert config.delivery.video_mode == "file_url"
