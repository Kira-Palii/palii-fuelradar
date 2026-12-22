from pathlib import Path

import pytest

from fuelradar.config import Settings, load_settings, mask
from fuelradar.errors import ConfigError


def test_secret_is_masked() -> None:
    assert mask("super-secret-token-4417") == "*******************4417"
    assert mask("abc") == "****"
    assert mask("") == "****"


@pytest.mark.usefixtures("clean_env")
def test_defaults() -> None:
    settings = Settings()

    assert settings.log_level == "INFO"
    assert settings.batch_size == 500
    assert settings.db_path == Path("data/fuelradar.db")
    assert settings.api_token == ""


@pytest.mark.usefixtures("clean_env")
def test_environment_overrides_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("BATCH_SIZE", "100")

    settings = load_settings()

    assert settings.log_level == "DEBUG"  # регістр приведено
    assert settings.batch_size == 100


@pytest.mark.usefixtures("clean_env")
def test_env_file_is_read(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("LOG_LEVEL=WARNING\n", encoding="utf-8")

    assert load_settings().log_level == "WARNING"


@pytest.mark.usefixtures("clean_env")
@pytest.mark.parametrize(
    "name, value", [("LOG_LEVEL", "LOUD"), ("BATCH_SIZE", "0"), ("BATCH_SIZE", "many")]
)
def test_invalid_value_raises_config_error(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str
) -> None:
    monkeypatch.setenv(name, value)

    with pytest.raises(ConfigError, match=name.lower()):
        load_settings()
