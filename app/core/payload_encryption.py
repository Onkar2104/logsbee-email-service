"""Authenticated encryption for persisted email content."""

import base64
import binascii
import hmac
import os
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class PayloadEncryption:
    """Versioned AES-256-GCM envelope bound to its email ID."""

    def __init__(self, key: str) -> None:
        try:
            key_bytes = base64.b64decode(key, altchars=b"-_", validate=True)
        except (ValueError, binascii.Error):
            raise ValueError("EMAIL_ENCRYPTION_KEY must encode 32 bytes") from None
        if len(key_bytes) != 32:
            raise ValueError("EMAIL_ENCRYPTION_KEY must encode 32 bytes")
        self._cipher = AESGCM(key_bytes)
        self._digest_key = hmac.digest(key_bytes, b"logsbee-email-idempotency", "sha256")

    def digest(self, request: bytes) -> bytes:
        return hmac.digest(self._digest_key, request, "sha256")

    def recipient_digest(self, recipient: str) -> bytes:
        return self.digest(b"recipient-suppression\0" + recipient.strip().casefold().encode())

    def encrypt(self, email_id: UUID, payload: bytes) -> bytes:
        nonce = os.urandom(12)
        return b"\x01" + nonce + self._cipher.encrypt(nonce, payload, email_id.bytes)

    def decrypt(self, email_id: UUID, envelope: bytes) -> bytes:
        if len(envelope) < 29 or envelope[0] != 1:
            raise ValueError("Unsupported email payload envelope")
        return self._cipher.decrypt(envelope[1:13], envelope[13:], email_id.bytes)
