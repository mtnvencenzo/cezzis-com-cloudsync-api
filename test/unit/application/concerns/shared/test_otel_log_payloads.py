"""Test cases for the shared OTel log payload helpers."""

from cezzis_com_cloudsync_api.application.concerns.shared.otel_log_payloads import unwrap_cloud_event


class TestUnwrapCloudEvent:
    """Test cases for unwrap_cloud_event stop-key handling."""

    def test_stops_at_any_configured_stop_key(self):
        """The unwrap stops at a payload carrying any stop key, even when it also has a data field."""
        payload = {"EventId": "e1", "data": {"inner": True}}

        assert unwrap_cloud_event(payload, ("event_id", "exception_type")) is payload

    def test_peels_envelope_until_stop_key(self):
        """Envelopes are peeled until the payload with the stop key is reached."""
        inner = {"entries": []}

        assert unwrap_cloud_event({"data": {"data": inner}}, ("entries",)) is inner

    def test_stop_keys_are_not_shared_between_callers(self):
        """A key that only stops one caller's unwrap keeps unwrapping for another."""
        payload = {"entries": [], "data": {"event_id": "e1"}}

        assert unwrap_cloud_event(payload, ("entries",)) is payload
        assert unwrap_cloud_event(payload, ("event_id",)) == {"event_id": "e1"}
