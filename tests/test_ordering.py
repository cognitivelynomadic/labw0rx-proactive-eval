import unittest

from src.gateway import Gateway
from src.projection import PROCESSORS

LANES = [("ember-0", "stable"), ("ember-10", "canary")]

def message(account, sequence, status, observed_ms, event_id):
    return {
        "account": account, "shipment": "shipment-7", "event_id": event_id,
        "sequence": sequence, "status": status, "observed_ms": observed_ms,
    }

class SequenceOrdering(unittest.TestCase):
    def test_lanes_cover_every_processor(self):
        g = Gateway.load()
        used = {g.choose_lane((account, "shipment-7")).processor for account, _ in LANES}
        self.assertEqual(used, set(PROCESSORS))

    def test_older_sequence_observed_later_is_stale(self):
        for account, lane in LANES:
            with self.subTest(lane=lane):
                g = Gateway.load()
                newer = g.ingest(message(account, 42, "dispatched", 10000, "a42"))
                older = g.ingest(message(account, 41, "queued", 10100, "b41"))
                self.assertEqual(newer.lane, lane)
                self.assertEqual(older.disposition, "stale")
                state, source = g.status(account, "shipment-7")
                self.assertEqual((state.sequence, state.status, source), (42, "dispatched", "origin"))
                self.assertEqual(len(g.projection.change_log), 1)

    def test_same_sequence_with_new_event_id_is_immutable(self):
        for account, lane in LANES:
            with self.subTest(lane=lane):
                g = Gateway.load()
                g.ingest(message(account, 5, "queued", 100, "x"))
                again = g.ingest(message(account, 5, "cancelled", 200, "y"))
                self.assertEqual(again.disposition, "duplicate_sequence")
                self.assertEqual(again.state.status, "queued")
                self.assertEqual(len(g.projection.change_log), 1)

    def test_higher_sequence_observed_earlier_applies(self):
        for account, lane in LANES:
            with self.subTest(lane=lane):
                g = Gateway.load()
                g.ingest(message(account, 1, "queued", 5000, "e1"))
                later = g.ingest(message(account, 7, "cancelled", 1000, "e7"))
                self.assertEqual(later.disposition, "applied")
                self.assertEqual(later.state.status, "cancelled")

if __name__ == "__main__":
    unittest.main()
