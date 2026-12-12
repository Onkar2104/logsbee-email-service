"""Create a short-lived RS256 test token using a registered service private key."""

import argparse
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt


def parse_lifetime_seconds(value: str) -> int:
    """Validate that a requested token lifetime is between one minute and one hour."""
    lifetime_seconds = int(value)
    if not 60 <= lifetime_seconds <= 3600:
        raise argparse.ArgumentTypeError("Lifetime must be between 60 and 3600 seconds")
    return lifetime_seconds


def create_argument_parser() -> argparse.ArgumentParser:
    """Build the local token creation command argument parser."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-key-path", type=Path, required=True)
    parser.add_argument("--key-id", required=True)
    parser.add_argument("--issuer", required=True)
    parser.add_argument("--audience", default="logsbee-email-service")
    parser.add_argument("--subject", required=True)
    parser.add_argument("--product", required=True)
    parser.add_argument("--permission", action="append", required=True)
    parser.add_argument("--lifetime-seconds", type=parse_lifetime_seconds, default=300)
    return parser


def main() -> None:
    """Sign and print one short-lived service token."""
    arguments = create_argument_parser().parse_args()
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "iss": arguments.issuer,
            "aud": arguments.audience,
            "sub": arguments.subject,
            "iat": now,
            "nbf": now,
            "exp": now + timedelta(seconds=arguments.lifetime_seconds),
            "product": arguments.product,
            "permissions": arguments.permission,
        },
        arguments.private_key_path.read_bytes(),
        algorithm="RS256",
        headers={"kid": arguments.key_id},
    )
    print(token)


if __name__ == "__main__":
    main()

