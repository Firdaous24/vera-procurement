"""Encryption of the few secrets kept in the database.

The key never goes into the database, so a copy of the database alone does not
give access to the mailbox. It comes from EVA_SECRET_KEY or, by default, from a
file created beside the database.
"""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

PREFIX = "enc:v1:"
KEY_FILE_NAME = "secret.key"


class UnreadableSecretError(RuntimeError):
    """Raised when a stored secret was written with another key."""


class SecretBox:
    """Encrypt and decrypt short texts."""

    def __init__(self, database_path: Path) -> None:
        self._key_file = Path(database_path).parent / KEY_FILE_NAME

    def seal(self, text: str) -> str:
        return PREFIX + self._cipher(create=True).encrypt(text.encode()).decode()

    def open(self, stored: str) -> str:
        """Return the secret. A value written before encryption is returned as it is."""

        if not stored.startswith(PREFIX):
            return stored
        try:
            return self._cipher(create=False).decrypt(stored[len(PREFIX) :].encode()).decode()
        except (InvalidToken, FileNotFoundError) as exc:
            raise UnreadableSecretError(
                "The stored secret cannot be read with the current key."
            ) from exc

    def _cipher(self, *, create: bool) -> Fernet:
        configured = os.getenv("EVA_SECRET_KEY", "").strip()
        if configured and configured != "change_me":
            # Any long text is accepted: it is turned into a key of the right size.
            digest = hashlib.sha256(configured.encode()).digest()
            return Fernet(base64.urlsafe_b64encode(digest))
        if create and not self._key_file.exists():
            self._create_key_file()
        return Fernet(self._key_file.read_bytes().strip())

    def _create_key_file(self) -> None:
        self._key_file.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(self._key_file, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            return  # Another request has just created it.
        with os.fdopen(descriptor, "wb") as file:
            file.write(Fernet.generate_key())
