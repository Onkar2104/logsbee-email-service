from types import SimpleNamespace

import pytest

from app.workers.email_worker import EmailWorker


@pytest.mark.parametrize("environment", ["development", "production"])
@pytest.mark.parametrize("provider_name", ["mailjet", "mock"])
@pytest.mark.parametrize(
    "domains,recipients,expected",
    [
        ([], ("person@gmail.com", "person@beykoo.com"), None),
        (["gmail.com"], ("person@GMAIL.COM",), None),
        (["gmail.com"], ("person@gmail.com", "person@beykoo.com"), "beykoo.com"),
        (["gmail.com", "beykoo.com"], ("person@beykoo.com",), None),
    ],
)
def test_recipient_allowlist(environment, provider_name, domains, recipients, expected):
    worker = SimpleNamespace(
        settings=SimpleNamespace(
            app_environment=environment, email_allowed_recipient_domains=domains
        )
    )
    provider = SimpleNamespace(provider_name=provider_name)
    assert EmailWorker.blocked_recipient_domain(worker, recipients, provider) == expected
