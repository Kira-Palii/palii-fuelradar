"""Резервна копія SQLite: знімок робочої бази й відновлення з перевіркою цілісності."""

import sqlite3
from contextlib import closing
from pathlib import Path

from ..errors import StorageError


def _copy(source: Path, target: Path) -> None:
    """Online backup API: знімок узгоджений, навіть якщо в базу в цей час пишуть."""
    if not source.is_file():
        raise StorageError(f"файл не знайдено: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
            src.backup(dst)
    except sqlite3.Error as exc:
        raise StorageError(f"не вдалося скопіювати {source}") from exc


def check(path: Path) -> int:
    """Перевіряє цілісність файлу й повертає кількість цін у ньому."""
    if not path.is_file():
        raise StorageError(f"файл не знайдено: {path}")
    try:
        with closing(sqlite3.connect(path)) as connection:
            verdict = connection.execute("PRAGMA integrity_check").fetchone()[0]
            if verdict != "ok":
                raise StorageError(f"копію пошкоджено: {verdict}")
            return int(connection.execute("SELECT COUNT(*) FROM price_points").fetchone()[0])
    except sqlite3.Error as exc:
        raise StorageError(f"це не база FuelRadar: {path}") from exc


def backup(db_path: Path, target: Path) -> int:
    _copy(db_path, target)
    return check(target)


def restore(copy: Path, db_path: Path) -> int:
    """Спершу перевіряє копію: пошкоджений файл не зіпсує робочу базу."""
    check(copy)
    _copy(copy, db_path)
    return check(db_path)
