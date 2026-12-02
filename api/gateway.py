"""Dispatch public event names to the internally owned services.

``dispatch`` never raises: it returns ``{"ok": True, "result": ...}`` or
``{"ok": False, "error": {"code": ..., "message": ...}}``.
"""
import logging

from api.sessions import start_session
from services import orders
from services.catalog import _require_int, quote_bundle
from services.hold import is_reserved

logger = logging.getLogger(__name__)


def receiving_readiness(occurred_s, expires_s):
    return is_reserved(_require_int("occurred_s", occurred_s), _require_int("expires_s", expires_s))


# event -> (handler, required fields, optional fields)
EVENTS = {
    "session.start": (start_session, (), ()),
    "receiving.readiness": (receiving_readiness, ("occurred_s", "expires_s"), ()),
    "catalog.bundle": (quote_bundle, ("units", "per_box"), ()),
    "catalog.list": (orders.list_catalog, (), ()),
    "orders.place": (orders.place_order, ("sku", "quantity"), ("request_id",)),
    "orders.reserve": (orders.reserve_order, ("order_id", "expires_s"), ("request_id",)),
    "orders.ship": (orders.ship_order, ("order_id",), ("request_id",)),
    "orders.cancel": (orders.cancel_order, ("order_id",), ("request_id",)),
    "orders.status": (orders.order_status, ("order_id",), ()),
}


def _error(code, message):
    return {"ok": False, "error": {"code": code, "message": message}}


def _validate_payload(event, data, required, optional):
    if data is None:
        data = {}
    if not isinstance(data, dict):
        raise ValueError(f"data for {event} must be an object")
    missing = [name for name in required if name not in data]
    if missing:
        raise ValueError(f"{event} is missing required field(s): {', '.join(missing)}")
    unknown = sorted(name for name in data if name not in required and name not in optional)
    if unknown:
        raise ValueError(f"{event} does not accept field(s): {', '.join(map(str, unknown))}")
    return data


def dispatch(event, data=None, *, caller=None):
    if not isinstance(event, str):
        return _error("invalid_request", "event must be a string")
    if event not in EVENTS:
        return _error("unknown_event", f"unknown event {event!r}")
    is_order_event = event.startswith("orders.")
    if is_order_event and caller is None:
        return _error("unauthorized", "A valid session bearer token is required")
    handler, required, optional = EVENTS[event]
    try:
        kwargs = _validate_payload(event, data, required, optional)
        if is_order_event:
            return {"ok": True, "result": handler(**kwargs, owner=caller)}
        return {"ok": True, "result": handler(**kwargs)}
    except orders.OrderError as exc:
        return _error(exc.code, str(exc))
    except ValueError as exc:
        return _error("invalid_request", str(exc))
    except Exception:
        logger.exception("unhandled error while dispatching %s", event)
        return _error("internal_error", "an internal error occurred")
