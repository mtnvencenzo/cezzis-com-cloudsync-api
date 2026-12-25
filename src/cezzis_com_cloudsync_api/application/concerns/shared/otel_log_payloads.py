"""Shared helpers for turning Dapr input binding payloads into OTel log records."""

import json
import re
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from typing import Any

# Matches the boundary between a lower-case/digit and an upper-case letter, e.g. the "t|Type" in "EventType".
_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

# Upper bound on how many CloudEvent envelopes will be peeled off a payload so a
# pathological payload cannot cause unbounded work.
_MAX_CLOUD_EVENT_DEPTH = 4


def normalize_key(key: Any) -> str:
    """Normalize a wire key (PascalCase, camelCase or snake_case) to stable snake_case."""
    return _CAMEL_BOUNDARY.sub("_", str(key)).lower()


def unwrap_cloud_event(payload: dict[str, Any], stop_keys: Iterable[str]) -> dict[str, Any]:
    """Peel Dapr CloudEvent envelopes off an incoming payload.

    Every message Dapr publishes through a pubsub component is wrapped in a CloudEvent
    envelope (``specversion``/``type``/``data``/...), so the producer's message reaches this
    service nested under ``data`` rather than at the top level. The unwrap is bounded and stops
    at the first payload carrying any of ``stop_keys`` (compared after snake_case normalization),
    so unwrapped (raw) deliveries keep working unchanged. A ``data`` field that is a
    JSON-encoded string is decoded before further unwrapping.
    """
    stop = frozenset(stop_keys)
    current: Any = payload
    for _ in range(_MAX_CLOUD_EVENT_DEPTH):
        if not isinstance(current, dict):
            break
        normalized = {normalize_key(key): value for key, value in current.items()}
        if not stop.isdisjoint(normalized):
            break
        data = normalized.get("data")
        if data is None:
            break
        current = json.loads(data) if isinstance(data, str) else data

    return current if isinstance(current, dict) else payload


def recorded_at_nanoseconds(value: Any) -> int:
    """Parse a recorded-at wire value (ISO 8601, e.g. 2026-12-13T00:00:00Z) into OTel nanoseconds.

    The publisher stamps the time at capture time; using it as the log record's timestamp keeps
    Elastic's @timestamp aligned with when events actually happened rather than when CloudSync processed
    them (queue delays would otherwise smear events across the processing window). Naive timestamps are
    assumed UTC; anything missing or unparseable falls back to the current time.
    """
    if isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            parsed = None
        if parsed is not None:
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            nanos = int(parsed.timestamp() * 1_000_000_000)
            if nanos > 0:
                return nanos
    return time.time_ns()


def to_otel_attributes(record: dict[str, Any]) -> dict[str, Any]:
    """Build OTel log-record attributes: ``None`` values are dropped and non-scalars are coerced with ``str()``."""
    return {
        key: value if isinstance(value, (str, int, float)) else str(value)
        for key, value in record.items()
        if value is not None
    }
