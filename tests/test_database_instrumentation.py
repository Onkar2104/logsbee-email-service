"""Tests for bounded database performance telemetry."""

from app.database.instrumentation import classify_statement


def test_statement_labels_are_fixed_and_do_not_include_query_data() -> None:
    statement = (
        "UPDATE service_request_limits SET request_count = request_count + 1 "
        "WHERE service_client_id = 'sensitive-client-value'"
    )

    assert classify_statement(statement) == "service_rate_limit"
    assert "sensitive-client-value" not in classify_statement(statement)


def test_statement_classifier_covers_database_operation_groups() -> None:
    statements = {
        "SELECT * FROM service_public_keys": "service_authentication",
        "INSERT INTO queued_emails": "email_queue",
        "UPDATE email_attempts": "email_attempts",
        "SELECT * FROM provider_circuits": "provider_circuits",
        "INSERT INTO provider_events": "provider_events",
        "SELECT * FROM suppressed_recipients": "recipient_suppression",
        "UPDATE worker_heartbeats": "worker_heartbeat",
        "SELECT 1": "other",
    }

    for statement, expected in statements.items():
        assert classify_statement(statement) == expected
