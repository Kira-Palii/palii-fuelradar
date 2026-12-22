from pathlib import Path

import pytest

ENV_NAMES = ("API_BASE_URL", "API_TOKEN", "DB_PATH", "LOG_LEVEL", "BATCH_SIZE")


@pytest.fixture
def clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Порожнє середовище без .env: налаштування беруться зі значень за замовчуванням."""
    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
