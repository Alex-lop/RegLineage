"""Keyed pseudonymous identity linkage for secure analytics."""

from __future__ import annotations

import hashlib
import hmac


class IdentityTokenizer:
    algorithm = "HMAC-SHA256"

    def __init__(self, key: bytes) -> None:
        if len(key) < 32:
            raise ValueError("Tokenization key must contain at least 32 bytes")
        self._key = bytes(key)

    def tokenize_email(self, email: str) -> str:
        normalized = email.strip().casefold().encode("utf-8")
        digest = hmac.new(self._key, normalized, hashlib.sha256).hexdigest()
        return f"hmac-sha256:{digest}"
