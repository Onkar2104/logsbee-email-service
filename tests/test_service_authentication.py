"""Tests for strict RS256 service token verification."""

import argparse
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.services.service_authentication import ServiceCredential, verify_service_token
from scripts.create_service_token import parse_lifetime_seconds


@pytest.fixture
def signing_keys() -> tuple[str, str]:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    private_pem = private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public_pem = (
        private_key.public_key()
        .public_bytes(
            serialization.Encoding.PEM,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        .decode()
    )
    return private_pem, public_pem


@pytest.fixture
def service_credential(signing_keys: tuple[str, str]) -> ServiceCredential:
    _, public_key = signing_keys
    return ServiceCredential(
        service_name="logsbee-user",
        issuer="logsbee-user",
        audience="logsbee-email-service",
        key_id="user-key-2026-01",
        public_key_pem=public_key,
        authorized_products=frozenset({"logsbee-user"}),
        authorized_permissions=frozenset({"email:send"}),
        is_active=True,
        is_key_active=True,
    )


def make_token(private_key: str, **claim_overrides: object) -> str:
    now = datetime.now(UTC)
    claims: dict[str, object] = {
        "iss": "logsbee-user",
        "aud": "logsbee-email-service",
        "sub": "user-registration",
        "iat": now,
        "nbf": now,
        "exp": now + timedelta(minutes=5),
        "product": "logsbee-user",
        "permissions": ["email:send"],
    }
    claims.update(claim_overrides)
    return jwt.encode(claims, private_key, algorithm="RS256", headers={"kid": "user-key-2026-01"})


def test_verify_service_token_returns_authorized_identity(
    signing_keys: tuple[str, str], service_credential: ServiceCredential
) -> None:
    token = make_token(signing_keys[0])

    identity = verify_service_token(token, service_credential)

    assert identity.service_name == "logsbee-user"
    assert identity.product == "logsbee-user"
    assert identity.permissions == frozenset({"email:send"})


def test_verify_service_token_rejects_wrong_product(
    signing_keys: tuple[str, str], service_credential: ServiceCredential
) -> None:
    token = make_token(signing_keys[0], product="docsbee")

    with pytest.raises(PermissionError, match="not authorized"):
        verify_service_token(token, service_credential)


def test_verify_service_token_rejects_inactive_service(
    signing_keys: tuple[str, str], service_credential: ServiceCredential
) -> None:
    token = make_token(signing_keys[0])
    inactive_credential = ServiceCredential(**{**service_credential.__dict__, "is_active": False})

    with pytest.raises(PermissionError, match="inactive"):
        verify_service_token(token, inactive_credential)


def test_verify_service_token_rejects_expired_token(
    signing_keys: tuple[str, str], service_credential: ServiceCredential
) -> None:
    token = make_token(signing_keys[0], exp=datetime.now(UTC) - timedelta(minutes=2))

    with pytest.raises(PermissionError, match="invalid or expired"):
        verify_service_token(token, service_credential)


@pytest.mark.parametrize("lifetime_seconds", ["59", "3601", "not-a-number"])
def test_parse_lifetime_seconds_rejects_out_of_range_values(lifetime_seconds: str) -> None:
    with pytest.raises((ValueError, argparse.ArgumentTypeError)):
        parse_lifetime_seconds(lifetime_seconds)
