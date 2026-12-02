import importlib
import json
import pathlib
import unittest

from api.gateway import EVENTS

REGISTRY = json.loads((pathlib.Path(__file__).resolve().parent.parent / "registry" / "components.json").read_text())


def resolve(ref):
    module, _, attr = ref.partition(":")
    return getattr(importlib.import_module(module), attr)


class RegistryTests(unittest.TestCase):
    def test_entries_have_required_fields(self):
        for key, entry in REGISTRY.items():
            self.assertEqual(set(entry), {"owner", "entry", "event", "implementation"}, key)
            self.assertRegex(key, r"^D-[A-Z]+$")

    def test_events_are_unique_and_distinct_from_keys(self):
        events = [e["event"] for e in REGISTRY.values()]
        self.assertEqual(len(events), len(set(events)))
        self.assertFalse(set(events) & set(REGISTRY))

    def test_entrypoints_and_implementations_resolve(self):
        for key, entry in REGISTRY.items():
            self.assertTrue(callable(resolve(entry["entry"])), key)
            self.assertTrue(callable(resolve(entry["implementation"])), key)

    def test_every_gateway_event_is_registered_with_its_handler(self):
        by_event = {e["event"]: e for e in REGISTRY.values() if e["entry"] == "api.gateway:dispatch"}
        self.assertEqual(set(by_event), set(EVENTS))
        for event, (handler, _, _) in EVENTS.items():
            self.assertIs(resolve(by_event[event]["implementation"]), handler, event)
