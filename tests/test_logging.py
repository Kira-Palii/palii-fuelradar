import logging

import pytest

from fuelradar.logging_setup import NOISY_LOGGERS, setup


@pytest.fixture
def restore_levels() -> object:
    saved = {name: logging.getLogger(name).level for name in NOISY_LOGGERS}
    yield
    for name, level in saved.items():
        logging.getLogger(name).setLevel(level)


@pytest.mark.usefixtures("restore_levels")
def test_http_libraries_stay_quiet_even_in_debug() -> None:
    setup("DEBUG")

    for name in NOISY_LOGGERS:
        assert logging.getLogger(name).level == logging.WARNING
