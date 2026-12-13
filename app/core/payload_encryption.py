"""Authenticated encryption for persisted email content."""

import base64
import binascii
import hmac
import os
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.settings import Settings


class PayloadEncryption:
    """Versioned AES-256-GCM envelope bound to its email ID."""

    def __init__(
        self,
        key: str,
        *,
        active_key_id: int = 1,
        rotation_keys: str = "",
        index_key: str = "",
    ) -> None:
        keys = {1: decode_key(key)} if key else {}
        for entry in rotation_keys.split(","):
            if not entry.strip():
                continue
            version, separator, encoded_key = entry.strip().partition(":")
            if not separator or not version.isdecimal() or not 2 <= int(version) <= 255:
                raise ValueError("Rotation key IDs must be integers from 2 to 255")
            key_id = int(version)
            if key_id in keys:
                raise ValueError("Rotation key IDs must be unique")
            keys[key_id] = decode_key(encoded_key)
        if active_key_id not in keys:
            raise ValueError("The active email encryption key must be configured")
        self.active_key_id = active_key_id
        self._ciphers = {key_id: AESGCM(secret) for key_id, secret in keys.items()}
        self._digest_key = hmac.digest(
            decode_key(index_key or key), b"logsbee-email-idempotency", "sha256"
        )

    @classmethod
    def from_settings(cls, settings: Settings) -> "PayloadEncryption":
        return cls(
            settings.email_encryption_key,
            active_key_id=settings.email_encryption_active_key_id,
            rotation_keys=settings.email_encryption_rotation_keys,
            index_key=settings.email_index_key,
        )

    def digest(self, request: bytes) -> bytes:
        return hmac.digest(self._digest_key, request, "sha256")

    def recipient_digest(self, recipient: str) -> bytes:
        return self.digest(b"recipient-suppression\0" + recipient.strip().casefold().encode())

    def encrypt(self, email_id: UUID, payload: bytes) -> bytes:
        nonce = os.urandom(12)
        cipher = self._ciphers[self.active_key_id]
        return bytes([self.active_key_id]) + nonce + cipher.encrypt(nonce, payload, email_id.bytes)

    def decrypt(self, email_id: UUID, envelope: bytes) -> bytes:
        if len(envelope) < 29 or envelope[0] not in self._ciphers:
            raise ValueError("Unsupported email payload envelope")
        return self._ciphers[envelope[0]].decrypt(envelope[1:13], envelope[13:], email_id.bytes)


def decode_key(key: str) -> bytes:
    try:
        decoded = base64.b64decode(key, altchars=b"-_", validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("Email encryption and index keys must encode 32 bytes") from None
    if len(decoded) != 32:
        raise ValueError("Email encryption and index keys must encode 32 bytes")
    return decoded
