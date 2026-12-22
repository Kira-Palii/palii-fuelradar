"""Ієрархія винятків застосунку: один корінь, кілька конкретних нащадків."""


class FuelRadarError(Exception):
    """Базовий виняток застосунку."""


class SourceError(FuelRadarError):
    """Проблема з джерелом даних: файл, мережа, формат."""


class ParseError(SourceError):
    """Запис не вдалося розібрати."""


class StorageError(FuelRadarError):
    """Проблема зі сховищем: база даних недоступна або запит не виконався."""


class ConfigError(FuelRadarError):
    """Некоректна конфігурація застосунку."""
