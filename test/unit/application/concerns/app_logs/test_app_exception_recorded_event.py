"""Test cases for AppExceptionRecordedEvent and AppExceptionRecordedEventCommandHandler."""

import logging
import time
from datetime import datetime, timezone

import pytest
from opentelemetry._logs import SeverityNumber

from cezzis_com_cloudsync_api.application.concerns.app_logs.events.app_exception_recorded_event import (
    MAX_MESSAGE_LENGTH,
    MAX_STACKTRACE_LENGTH,
    AppExceptionRecordedEvent,
    AppExceptionRecordedEventCommandHandler,
)

HANDLER_LOGGER = "app_exception_recorded_event_command_handler"


def _message() -> dict:
    """An app.exception message shaped like the publisher output (camelCase wire keys)."""
    return {
        "eventId": "7f9c0f4e-0000-0000-0000-000000000001",
        "publishedAt": "2026-12-25T13:42:58Z",
        "occurredAt": "2026-12-25T13:42:57Z",
        "serviceName": "cezzis-com-accounts-api",
        "serviceVersion": "1.2.3",
        "environment": "prd",
        "operation": "account.register",
        "exceptionType": "KeyError",
        "message": "'sub'",
        "stackTrace": "Traceback (most recent call last): ...",
        "httpMethod": "POST",
        "route": "/api/v1/accounts/owned/profile",
        "statusCode": 500,
        "traceId": "trace-1",
        "spanId": "span-1",
        "correlationId": "corr-1",
        "subjectId": None,
        "fingerprint": "abc123",
        "occurrenceCount": 3,
    }


def _cloud_event(data):
    return {
        "id": "67d3f6a1-0000-0000-0000-000000000001",
        "source": "cezzis-com-accounts-api",
        "specversion": "1.0",
        "type": "com.dapr.event.sent",
        "datacontenttype": "application/json",
        "data": data,
        "topic": "app-logs",
        "pubsubname": "pubsub",
    }


class TestAppExceptionRecordedEventCommandHandler:
    """Test cases for AppExceptionRecordedEventCommandHandler."""

    @pytest.mark.anyio
    async def test_handle_emits_error_record_with_mapped_attributes(self, otel_log_records):
        """Test camelCase keys map to the dotted OTel attribute names and None values are dropped."""
        handler = AppExceptionRecordedEventCommandHandler()

        result = await handler.handle(AppExceptionRecordedEvent(raw_payload=_message()))

        assert result is True
        assert len(otel_log_records) == 1
        log_record = otel_log_records[0].log_record
        assert log_record.severity_number == SeverityNumber.ERROR
        assert log_record.severity_text == "ERROR"
        assert dict(log_record.attributes) == {
            "service.name": "cezzis-com-accounts-api",
            "service.version": "1.2.3",
            "deployment.environment": "prd",
            "exception.type": "KeyError",
            "exception.message": "'sub'",
            "exception.stacktrace": "Traceback (most recent call last): ...",
            "http.request.method": "POST",
            "http.route": "/api/v1/accounts/owned/profile",
            "http.response.status_code": 500,
            "trace_id": "trace-1",
            "span_id": "span-1",
            "correlation_id": "corr-1",
            "operation": "account.register",
            "fingerprint": "abc123",
            "occurrence_count": 3,
        }

    @pytest.mark.anyio
    async def test_handle_accepts_snake_case_and_pascal_case_keys(self, otel_log_records):
        """Test that keys are matched case-insensitively."""
        handler = AppExceptionRecordedEventCommandHandler()
        payload = {"EventId": "e1", "ExceptionType": "ValueError", "service_name": "svc", "StackTrace": "st"}

        assert await handler.handle(AppExceptionRecordedEvent(raw_payload=payload)) is True

        attributes = otel_log_records[0].log_record.attributes
        assert attributes["exception.type"] == "ValueError"
        assert attributes["service.name"] == "svc"
        assert attributes["exception.stacktrace"] == "st"

    @pytest.mark.anyio
    async def test_handle_unwraps_cloud_event(self, otel_log_records):
        """Test that a Dapr CloudEvent envelope (object data) is peeled before mapping."""
        handler = AppExceptionRecordedEventCommandHandler()

        assert await handler.handle(AppExceptionRecordedEvent(raw_payload=_cloud_event(_message()))) is True

        assert len(otel_log_records) == 1
        assert otel_log_records[0].log_record.attributes["exception.type"] == "KeyError"

    @pytest.mark.anyio
    async def test_handle_unwraps_cloud_event_with_json_string_data(self, otel_log_records):
        """Test that JSON-string CloudEvent data is decoded."""
        import json

        handler = AppExceptionRecordedEventCommandHandler()
        event = AppExceptionRecordedEvent(raw_payload=_cloud_event(json.dumps(_message())))

        assert await handler.handle(event) is True

        assert otel_log_records[0].log_record.attributes["service.name"] == "cezzis-com-accounts-api"

    @pytest.mark.anyio
    async def test_handle_truncates_message_and_stacktrace(self, otel_log_records):
        """Test that message and stack trace are defensively truncated."""
        handler = AppExceptionRecordedEventCommandHandler()
        payload = _message()
        payload["message"] = "m" * (MAX_MESSAGE_LENGTH + 500)
        payload["stackTrace"] = "s" * (MAX_STACKTRACE_LENGTH + 500)

        assert await handler.handle(AppExceptionRecordedEvent(raw_payload=payload)) is True

        attributes = otel_log_records[0].log_record.attributes
        assert len(attributes["exception.message"]) == MAX_MESSAGE_LENGTH == 2048
        assert len(attributes["exception.stacktrace"]) == MAX_STACKTRACE_LENGTH == 8192

    @pytest.mark.anyio
    async def test_handle_coerces_non_scalar_values_to_str(self, otel_log_records):
        """Test that non-scalar values are stringified so they stay valid OTel attributes."""
        handler = AppExceptionRecordedEventCommandHandler()
        payload = _message()
        payload["route"] = ["a", "b"]

        assert await handler.handle(AppExceptionRecordedEvent(raw_payload=payload)) is True

        assert otel_log_records[0].log_record.attributes["http.route"] == "['a', 'b']"

    @pytest.mark.anyio
    async def test_handle_uses_occurred_at_as_log_timestamp(self, otel_log_records):
        """Test that occurredAt becomes the log record timestamp."""
        handler = AppExceptionRecordedEventCommandHandler()

        await handler.handle(AppExceptionRecordedEvent(raw_payload=_message()))

        expected = int(datetime(2026, 12, 25, 13, 42, 57, tzinfo=timezone.utc).timestamp() * 1_000_000_000)
        assert otel_log_records[0].log_record.timestamp == expected

    @pytest.mark.anyio
    async def test_handle_falls_back_to_now_when_occurred_at_unparseable(self, otel_log_records):
        """Test that an unparseable occurredAt falls back to the current time."""
        handler = AppExceptionRecordedEventCommandHandler()
        payload = _message()
        payload["occurredAt"] = "not-a-date"

        before = time.time_ns()
        await handler.handle(AppExceptionRecordedEvent(raw_payload=payload))
        after = time.time_ns()

        assert before <= otel_log_records[0].log_record.timestamp <= after

    @pytest.mark.anyio
    @pytest.mark.parametrize(
        "payload",
        [
            {"eventId": "e1"},
            {"data": "{not json"},
            {"data": ["not", "a", "message"]},
        ],
    )
    async def test_handle_malformed_payload_returns_false_and_emits_nothing(self, payload, caplog, otel_log_records):
        """Test that malformed payloads are logged and dropped without emitting a record."""
        handler = AppExceptionRecordedEventCommandHandler()

        with caplog.at_level(logging.ERROR, logger=HANDLER_LOGGER):
            result = await handler.handle(AppExceptionRecordedEvent(raw_payload=payload))

        assert result is False
        assert otel_log_records == []
        assert any("Malformed app exception payload" in r.getMessage() for r in caplog.records)
