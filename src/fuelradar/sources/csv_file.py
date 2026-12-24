"""Джерело: CSV-файл із цінами (роздільник «;»)."""

import csv
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from ..errors import SourceError


class CsvSource:
    name = "csv"

    def __init__(self, path: Path, delimiter: str = ";") -> None:
        self._path = path
        self._delimiter = delimiter

    def read(self) -> Iterator[dict[str, Any]]:
        try:
            handle = self._path.open(encoding="utf-8-sig", newline="")
        except OSError as exc:
            raise SourceError(f"cannot open {self._path}") from exc
        with handle as f:
            try:
                for row in csv.DictReader(f, delimiter=self._delimiter):
                    yield dict(row)
            except (csv.Error, UnicodeDecodeError) as exc:
                raise SourceError(f"cannot read {self._path}") from exc
