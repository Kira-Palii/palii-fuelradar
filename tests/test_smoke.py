import pytest

from fuelradar.cli import main


def test_main_prints_banner(capsys: pytest.CaptureFixture[str]) -> None:
    main()

    assert "FuelRadar" in capsys.readouterr().out
