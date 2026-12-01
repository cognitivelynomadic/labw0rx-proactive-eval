import unittest

from src.gateway import Gateway

def message(account, sequence, status, observed_ms, event_id=None):
    return {
        "account": account, "shipment": "shipment-7",
        "event_id": event_id or f"evt-{sequence}",
        "sequence": sequence, "status": status, "observed_ms": observed_ms,
    }

class Smoke(unittest.TestCase):
    def test_stable_and_canary_apply_ordered_inputs(self):
        for account, expected_lane in [("ember-0", "stable"), ("ember-10", "canary")]:
            with self.subTest(lane=expected_lane):
                g = Gateway.load()
                first = g.ingest(message(account, 1, "queued", 1000))
                second = g.ingest(message(account, 2, "dispatched", 1100))
                self.assertEqual(first.lane, expected_lane)
                self.assertEqual(second.state.status, "dispatched")

    def test_retry_has_no_additional_effect(self):
        g = Gateway.load()
        data = message("ember-10", 1, "queued", 1000)
        g.ingest(data)
        self.assertEqual(g.ingest(data).disposition, "duplicate")
        self.assertEqual(len(g.projection.change_log), 1)

    def test_invalid_event_is_rejected(self):
        g = Gateway.load()
        data = message("ember-0", 1, "queued", 1000)
        data["observed_ms"] = -1
        with self.assertRaises(ValueError):
            g.ingest(data)
