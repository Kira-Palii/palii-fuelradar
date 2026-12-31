"""Токени доступу: у базі лежить лише відбиток, сам токен показується один раз."""

import hashlib
import secrets


def new_token() -> str:
    return secrets.token_urlsafe(24)


def hash_token(token: str) -> str:
    """SHA-256 у шістнадцятковому вигляді: 64 символи, рівно стільки, скільки вміщує колонка."""
    return hashlib.sha256(token.encode()).hexdigest()
