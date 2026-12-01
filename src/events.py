"""Validated synthetic status feed messages and their effect records."""
from dataclasses import dataclass

STATES = frozenset({"queued", "dispatched", "cancelled", "delivered"})

@dataclass(frozen=True)
class Event:
    account: str
    shipment: str
    event_id: str
    sequence: int
    status: str
    observed_ms: int

    @classmethod
    def parse(cls, data):
        fields = ("account", "shipment", "event_id", "sequence", "status", "observed_ms")
        if not isinstance(data, dict) or not all(field in data for field in fields):
            raise ValueError("incomplete feed event")
        result = cls(*(data[field] for field in fields))
        for name in ("account", "shipment", "event_id"):
            value = getattr(result, name)
            if not isinstance(value, str) or not value or "/" in value:
                raise ValueError(f"invalid {name}")
        for name in ("sequence", "observed_ms"):
            value = getattr(result, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"invalid {name}")
        if not isinstance(result.status, str) or result.status not in STATES:
            raise ValueError("invalid shipment status")
        return result

    @property
    def key(self):
        return self.account, self.shipment

@dataclass(frozen=True)
class State:
    sequence: int
    status: str
    observed_ms: int
    event_id: str

    @classmethod
    def from_event(cls, event):
        return cls(event.sequence, event.status, event.observed_ms, event.event_id)

@dataclass(frozen=True)
class Receipt:
    lane: str
    sha: str
    disposition: str
    state: State
