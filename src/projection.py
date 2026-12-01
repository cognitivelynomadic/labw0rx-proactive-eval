"""Stable and canary status processors; read cache is independent of writes."""
from .events import State

def stable_advances(current, event):
    return current is None or event.sequence > current.sequence

def windowed_advances(current, event):
    if current is None:
        return True
    current_cursor = (current.observed_ms, current.sequence)
    event_cursor = (event.observed_ms, event.sequence)
    return event_cursor > current_cursor

PROCESSORS = {
    "checkpoint_compat": stable_advances,
    "checkpoint_windowed": windowed_advances,
}

class Projection:
    def __init__(self):
        self.records = {}
        self.events_by_key = {}
        self.change_log = []

    def accept(self, event, processor):
        key = event.key
        current = self.records.get(key)
        seen = self.events_by_key.setdefault(key, set())
        if event.event_id in seen:
            return "duplicate", current
        seen.add(event.event_id)
        if not processor(current, event):
            outcome = "duplicate_sequence" if current.sequence == event.sequence else "stale"
            return outcome, current
        result = State.from_event(event)
        self.records[key] = result
        self.change_log.append((key, result.sequence, result.event_id))
        return "applied", result

class ResponseCache:
    def __init__(self):
        self.entries = {}

    def save(self, key, state):
        if state is None:
            self.entries.pop(key, None)
        else:
            self.entries[key] = state

    def read(self, key):
        return self.entries.get(key)
