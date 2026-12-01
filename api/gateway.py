"""Dispatch synthetic public event names to the internally owned services."""
from services.cartons import quote_bulk_units
from services.hold import is_reserved

def dispatch(event, data):
    if event == "receiving.readiness":
        return is_reserved(data["occurred_s"], data["expires_s"])
    if event == "catalog.bundle":
        return quote_bulk_units(data["units"], data["per_carton"])
    raise KeyError(event)
