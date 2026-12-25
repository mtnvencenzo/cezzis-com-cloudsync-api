"""Account auth event recorded event for login/registration messages published to the shared app-logs topic."""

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
_MESSAGE_STOP_KEYS = ("event_id", "event_type")


class AccountAuthEventRecordedEvent(IIntegrationEvent, GenericQuery[bool]):
    """Event triggered when an account auth message (login succeeded / registered) arrives from the queue."""

    raw_payload: dict[str, Any] = Field(...)


@Mediator.handler
class AccountAuthEventRecordedEventCommandHandler:
    """Handler for AccountAuthEventRecordedEvent - emits one INFO OTel log record per account auth message.

    Both ``account.login.succeeded`` and ``account.registered`` messages share this handler; the
    discriminator travels in the payload's ``event_type`` field. Fields are carried as log-record
    attributes, and the record timestamp is the message's ``occurred_at``.
    """

    @inject
    def __init__(self) -> None:
        """Initialize the handler."""
        self.logger = logging.getLogger("account_auth_event_recorded_event_command_handler")
        self._otel_logger = get_logger("account_auth_event_recorded_event_command_handler")

    async def handle(self, event: AccountAuthEventRecordedEvent) -> bool:
        """Emit one INFO log record for the auth message; malformed payloads are logged and dropped."""

        try:
            message = self._extract_message(event.raw_payload)
        except Exception as ex:
            self.logger.exception("Malformed account auth event payload; dropping message", exc_info=ex)
            return False

        record = {
            "event_type": message.get("event_type"),
            "source": message.get("source"),
            "subject_id": message.get("subject_id"),
            "client_id": message.get("client_id"),
            "auth_method": message.get("auth_method"),
            "user_agent": message.get("user_agent"),
            "locale": message.get("locale"),
        }
        self._otel_logger.emit(
            severity_number=SeverityNumber.INFO,
            severity_text="INFO",
            timestamp=recorded_at_nanoseconds(message.get("occurred_at")),
            observed_timestamp=time.time_ns(),
            attributes=to_otel_attributes(record),
        )

        self.logger.info("Account auth event processed successfully")

        return True

    @staticmethod
    def _extract_message(raw_payload: dict[str, Any]) -> dict[str, Any]:
        """Unwrap any CloudEvent envelope and normalize the message keys to snake_case."""

        if not isinstance(raw_payload, dict):
            raise ValueError("Account auth event payload must be a JSON object")

        body = unwrap_cloud_event(raw_payload, _MESSAGE_STOP_KEYS)
        message = {normalize_key(key): value for key, value in body.items()}
        if message.get("event_type") is None:
            raise ValueError("Account auth event payload is missing the 'eventType' field")

        return message
