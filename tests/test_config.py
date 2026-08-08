import pytest

from config_models import SeedanceVideoPluginConfig


def test_default_config_matches_minimax_h3_constraints() -> None:
    config = SeedanceVideoPluginConfig()

    assert config.plugin.config_version == "0.2.2"
    assert config.apimart.model == "MiniMax-H3"
    assert config.generation.resolution == "768P"
    assert config.generation.size == "16:9"
    assert config.generation.ffmpeg_executable == ""
    assert config.delivery.message_type == "video"
    assert config.delivery.transfer_mode == "url"


@pytest.mark.parametrize("legacy_resolution", ["480p", "720p"])
def test_legacy_seedance_config_is_migrated(legacy_resolution: str) -> None:
    config = SeedanceVideoPluginConfig.model_validate(
        {
            "plugin": {"config_version": "0.1.3"},
            "apimart": {"model": "doubao-seedance-2.5"},
            "generation": {"resolution": legacy_resolution},
        }
    )

    assert config.apimart.model == "MiniMax-H3"
    assert config.generation.resolution == "768P"


def test_unknown_model_is_not_silently_migrated() -> None:
    with pytest.raises(ValueError, match="MiniMax-H3"):
        SeedanceVideoPluginConfig.model_validate({"apimart": {"model": "unknown-model"}})
