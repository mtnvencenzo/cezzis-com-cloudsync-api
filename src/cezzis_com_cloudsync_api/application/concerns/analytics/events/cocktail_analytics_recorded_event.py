"""Cocktail analytics recorded event for batched search query / cocktail hit entries from the Cocktails API."""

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

_BATCH_STOP_KEYS = ("entries",)


class CocktailAnalyticsRecordedEvent(IIntegrationEvent, GenericQuery[bool]):
    """Event triggered when a batch of cocktail analytics entries arrives from the Cocktails API."""

    raw_payload: dict[str, Any] = Field(...)


@Mediator.handler
class CocktailAnalyticsRecordedEventCommandHandler:
    """Handler for CocktailAnalyticsRecordedEvent - emits one OTel log record per analytics entry.

    Each entry is emitted as a single OpenTelemetry log record whose fields are carried as log-record
    attributes (not a JSON body), so Elastic receives structured fields that can be queried and
    aggregated directly in Kibana. The batch envelope produced by the .NET publisher arrives
    wrapped in a Dapr CloudEvent envelope, so the handler peels the wrapping and matches
    envelope and entry keys case-insensitively, re-emitting them with stable snake_case
    attribute names.
    """

    @inject
    def __init__(self) -> None:
        """Initialize the handler."""
        self.logger = logging.getLogger("cocktail_analytics_recorded_event_command_handler")
        self._otel_logger = get_logger("cocktail_analytics_recorded_event_command_handler")

    async def handle(self, event: CocktailAnalyticsRecordedEvent) -> bool:
        """Emit one log record per analytics entry carried by the batch."""

        try:
            entries = self._extract_entries(event.raw_payload)
        except Exception as ex:
            self.logger.exception("Malformed cocktail analytics batch payload; dropping batch", exc_info=ex)
            return False

        malformed_count = 0
        for entry in entries:
            if isinstance(entry, dict):
                self._log_entry(entry)
            else:
                malformed_count += 1

        if malformed_count:
            self.logger.warning("Dropped %d malformed entry/entries from cocktail analytics batch", malformed_count)

        self.logger.info(
            "Cocktail analytics batch processed successfully",
            extra={"entries_emitted": len(entries) - malformed_count, "entries_dropped": malformed_count},
        )

        return True

    @staticmethod
    def _extract_entries(raw_payload: dict[str, Any]) -> list[Any]:
        """Pull the entries list out of the batch envelope, tolerating any casing of the envelope keys and any CloudEvent wrapping."""

        if not isinstance(raw_payload, dict):
            raise ValueError("Cocktail analytics batch payload must be a JSON object")

        batch = unwrap_cloud_event(raw_payload, _BATCH_STOP_KEYS)
        normalized_payload = {normalize_key(key): value for key, value in batch.items()}
        entries = normalized_payload.get("entries")
        if entries is None:
            raise ValueError("Cocktail analytics batch payload is missing the 'entries' collection")
        if not isinstance(entries, list):
            raise ValueError("Cocktail analytics batch 'entries' must be a list")

        return entries

    def _log_entry(self, entry: dict[str, Any]) -> None:
        """Emit a single analytics entry as one OTel log record with stable snake_case attribute names.

        The entry fields are carried as OTel log-record attributes rather than a JSON body so Elastic
        receives them as structured fields for Kibana dashboards and aggregations. ``None`` values are
        dropped (dashboards treat absent fields as null) and any non-scalar value is coerced with
        ``str()`` so it remains a valid OTel attribute value.
        """

        normalized_entry = {normalize_key(key): value for key, value in entry.items()}
        record = {
            "event_type": normalized_entry.get("event_type"),
            "locale": normalized_entry.get("locale"),
            "accept_language": normalized_entry.get("accept_language"),
            "user_agent": normalized_entry.get("user_agent"),
            "search_text": normalized_entry.get("search_text"),
            "result_count": normalized_entry.get("result_count"),
            "cocktail_id": normalized_entry.get("cocktail_id"),
            "request_path_query": normalized_entry.get("request_path_query"),
            "user_id": normalized_entry.get("user_id"),
            "recorded_at": normalized_entry.get("recorded_at"),
        }
        attributes = to_otel_attributes(record)
        self._otel_logger.emit(
            severity_number=SeverityNumber.INFO,
            severity_text="INFO",
            timestamp=recorded_at_nanoseconds(normalized_entry.get("recorded_at")),
            observed_timestamp=time.time_ns(),
            attributes=attributes,
        )
