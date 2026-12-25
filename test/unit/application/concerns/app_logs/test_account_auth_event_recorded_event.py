"""Test cases for AccountAuthEventRecordedEvent and AccountAuthEventRecordedEventCommandHandler."""

import json
import logging
from datetime import datetime, timezone

import pytest
from opentelemetry._logs import SeverityNumber

from cezzis_com_cloudsync_api.application.concerns.app_logs.events.account_auth_event_recorded_event import (
    AccountAuthEventRecordedEvent,
    AccountAuthEventRecordedEventCommandHandler,
)

HANDLER_LOGGER = "account_auth_event_recorded_event_command_handler"


def _login_message() -> dict:
    return {
        "eventId": "uuid5",
        "eventType": "account.login.succeeded",
        "occurredAt": "2026-12-25T13:42:57Z",
        "source": "zitadel",
        "subjectId": "user-1",
        "clientId": "client-1",
        "authMethod": "passkey",
        "userAgent": "Mozilla/5.0",
        "locale": "en",
    }


def _registered_message() -> dict:
    return {
        "eventId": "guid",
        "eventType": "account.registered",
        "occurredAt": "2026-12-25T13:42:57Z",
        "source": "accounts-api",
        "subjectId": "user-2",
        "locale": "en",
    }


def _cloud_event(data):
    return {"id": "c1", "specversion": "1.0", "type": "com.dapr.event.sent", "data": data, "topic": "app-logs"}


class TestAccountAuthEventRecordedEventCommandHandler:
    """Test cases for AccountAuthEventRecordedEventCommandHandler."""

    @pytest.mark.anyio
    async def test_handle_login_succeeded_emits_info_record(self, otel_log_records):
        """Test that a login message maps all fields to snake_case attributes at INFO severity."""
        handler = AccountAuthEventRecordedEventCommandHandler()

        assert await handler.handle(AccountAuthEventRecordedEvent(raw_payload=_login_message())) is True

        assert len(otel_log_records) == 1
        log_record = otel_log_records[0].log_record
        assert log_record.severity_number == SeverityNumber.INFO
        assert log_record.severity_text == "INFO"
        assert dict(log_record.attributes) == {
            "event_type": "account.login.succeeded",
            "source": "zitadel",
            "subject_id": "user-1",
            "client_id": "client-1",
            "auth_method": "passkey",
            "user_agent": "Mozilla/5.0",
            "locale": "en",
        }
        expected = int(datetime(2026, 12, 25, 13, 42, 57, tzinfo=timezone.utc).timestamp() * 1_000_000_000)
        assert log_record.timestamp == expected

    @pytest.mark.anyio
    async def test_handle_registered_drops_absent_fields(self, otel_log_records):
        """Test that a registration message (no client/auth method/user agent) omits those attributes."""
        handler = AccountAuthEventRecordedEventCommandHandler()

        assert await handler.handle(AccountAuthEventRecordedEvent(raw_payload=_registered_message())) is True

        attributes = otel_log_records[0].log_record.attributes
        assert attributes["event_type"] == "account.registered"
        assert attributes["subject_id"] == "user-2"
        for absent in ("client_id", "auth_method", "user_agent"):
            assert absent not in attributes

    @pytest.mark.anyio
    @pytest.mark.parametrize("as_string", [False, True])
    async def test_handle_unwraps_cloud_event(self, as_string, otel_log_records):
        """Test that CloudEvent envelopes (object or JSON-string data) are peeled before mapping."""
        handler = AccountAuthEventRecordedEventCommandHandler()
        data = _login_message()
        envelope = _cloud_event(json.dumps(data) if as_string else data)

        assert await handler.handle(AccountAuthEventRecordedEvent(raw_payload=envelope)) is True

        assert otel_log_records[0].log_record.attributes["event_type"] == "account.login.succeeded"

    @pytest.mark.anyio
    @pytest.mark.parametrize("payload", [{"eventId": "e1"}, {"data": "{not json"}, {"data": 42}])
    async def test_handle_malformed_payload_returns_false_and_emits_nothing(self, payload, caplog, otel_log_records):
        """Test that malformed payloads are logged and dropped without emitting a record."""
        handler = AccountAuthEventRecordedEventCommandHandler()

        with caplog.at_level(logging.ERROR, logger=HANDLER_LOGGER):
            result = await handler.handle(AccountAuthEventRecordedEvent(raw_payload=payload))

        assert result is False
        assert otel_log_records == []
        assert any("Malformed account auth event payload" in r.getMessage() for r in caplog.records)
