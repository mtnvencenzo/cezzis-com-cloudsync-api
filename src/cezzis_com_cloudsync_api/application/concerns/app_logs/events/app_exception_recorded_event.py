"""App exception recorded event for exceptions published by any Cezzis app through the shared app-logs topic."""

import logging
import time
from typing import Any

from injector import inject
from mediatr import GenericQuery, Mediator
from opentelemetry._logs import SeverityNumber, get_logger
from pydantic import Field

from cezzis_com_cloudsync_api.application.concerns.integrations.events.integration_event import IIntegrationEvent
from cezzis_com_cloudsync_api.application.concerns.shared.otel_log_payloads import (
    normalize_key,
    recorded_at_nanoseconds,
    to_otel_attributes,
    unwrap_cloud_event,
)

# A raw (unwrapped) message carries one of these; a CloudEvent envelope carries neither.
_MESSAGE_STOP_KEYS = ("event_id", "exception_type")

# Defensive limits; publishers already truncate to the same sizes.
MAX_MESSAGE_LENGTH = 2048
MAX_STACKTRACE_LENGTH = 8192


def _truncate(value: Any, max_length: int) -> Any:
    """Coerce a non-null value to ``str`` and cut it to ``max_length`` characters."""
    if value is None:
        return None
    return str(value)[:max_length]


class AppExceptionRecordedEvent(IIntegrationEvent, GenericQuery[bool]):
    """Event triggered when an app exception message arrives from the app-exceptions queue."""

    raw_payload: dict[str, Any] = Field(...)


@Mediator.handler
class AppExceptionRecordedEventCommandHandler:
    """Handler for AppExceptionRecordedEvent - emits one ERROR OTel log record per exception message.

    The message fields are carried as log-record attributes (OTel semantic-convention names such as
    ``exception.type`` and ``http.route``) so Elastic receives structured fields. The message arrives
    wrapped in a Dapr CloudEvent envelope, so the handler peels the wrapping and matches keys
    case-insensitively. The record timestamp is the message's ``occurred_at``.
    """

    @inject
    def __init__(self) -> None:
        """Initialize the handler."""
        self.logger = logging.getLogger("app_exception_recorded_event_command_handler")
        self._otel_logger = get_logger("app_exception_recorded_event_command_handler")

    async def handle(self, event: AppExceptionRecordedEvent) -> bool:
        """Emit one ERROR log record for the exception message; malformed payloads are logged and dropped."""

        try:
            message = self._extract_message(event.raw_payload)
        except Exception as ex:
            self.logger.exception("Malformed app exception payload; dropping message", exc_info=ex)
            return False

        record = {
            "service.name": message.get("service_name"),
            "service.version": message.get("service_version"),
            "deployment.environment": message.get("environment"),
            "exception.type": message.get("exception_type"),
            "exception.message": _truncate(message.get("message"), MAX_MESSAGE_LENGTH),
            "exception.stacktrace": _truncate(message.get("stack_trace"), MAX_STACKTRACE_LENGTH),
            "http.request.method": message.get("http_method"),
            "http.route": message.get("route"),
            "http.response.status_code": message.get("status_code"),
            "trace_id": message.get("trace_id"),
            "span_id": message.get("span_id"),
            "correlation_id": message.get("correlation_id"),
            "operation": message.get("operation"),
            "fingerprint": message.get("fingerprint"),
            "occurrence_count": message.get("occurrence_count"),
            "subject_id": message.get("subject_id"),
        }
        self._otel_logger.emit(
            severity_number=SeverityNumber.ERROR,
            severity_text="ERROR",
            timestamp=recorded_at_nanoseconds(message.get("occurred_at")),
            observed_timestamp=time.time_ns(),
            attributes=to_otel_attributes(record),
        )

        self.logger.info("App exception processed successfully")

        return True

    @staticmethod
    def _extract_message(raw_payload: dict[str, Any]) -> dict[str, Any]:
        """Unwrap any CloudEvent envelope and normalize the message keys to snake_case."""

        if not isinstance(raw_payload, dict):
            raise ValueError("App exception payload must be a JSON object")

        body = unwrap_cloud_event(raw_payload, _MESSAGE_STOP_KEYS)
        message = {normalize_key(key): value for key, value in body.items()}
        if message.get("exception_type") is None:
            raise ValueError("App exception payload is missing the 'exceptionType' field")

        return message
