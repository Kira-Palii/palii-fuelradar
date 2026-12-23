import logging

import pytest

from fuelradar.cli import main


@pytest.mark.usefixtures("clean_env")
def test_main_prints_banner(capsys: pytest.CaptureFixture[str]) -> None:
    main([])

    assert "FuelRadar" in capsys.readouterr().out


@pytest.mark.usefixtures("clean_env")
def test_token_is_masked_in_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setenv("API_TOKEN", "super-secret-token-4417")
    caplog.set_level(logging.INFO)

    main([])

    assert "super-secret" not in caplog.text
    assert "4417" in caplog.text


@pytest.mark.usefixtures("clean_env")
def test_invalid_config_gives_exit_code_1(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LOG_LEVEL", "LOUD")

    with pytest.raises(SystemExit) as info:
        main([])

    assert info.value.code == 1


@pytest.mark.usefixtures("clean_env")
def test_unknown_log_level_argument_is_rejected() -> None:
    with pytest.raises(SystemExit) as info:
        main(["--log-level", "LOUD"])

    assert info.value.code == 2  # так argparse завершується при неправильному аргументі
