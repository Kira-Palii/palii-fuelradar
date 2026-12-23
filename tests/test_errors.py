import pytest

from fuelradar.errors import (
    ConfigError,
    FuelRadarError,
    ParseError,
    SourceError,
    StorageError,
)


@pytest.mark.parametrize("error_type", [SourceError, ParseError, StorageError, ConfigError])
def test_all_errors_share_one_root(error_type: type[Exception]) -> None:
    assert issubclass(error_type, FuelRadarError)


def test_parse_error_is_source_error() -> None:
    assert issubclass(ParseError, SourceError)


def test_original_cause_is_kept() -> None:
    with pytest.raises(ParseError) as info:
        try:
            int("abc")
        except ValueError as exc:
            raise ParseError("bad price") from exc

    assert isinstance(info.value.__cause__, ValueError)
