"""In-memory order ledger for fidget toys.

Every mutation validates fully before touching state, so a failure never
partially applies. Mutations accept an optional caller-supplied
``request_id``; replaying it returns the original result without
re-applying effects.
"""
import collections
import copy
import json
import threading
import time

from services.catalog import _require_int, demo_catalog, quote_bundle
from services.hold import is_reserved

MAX_REQUEST_ID_LENGTH = 128
MAX_QUANTITY = 10_000
MAX_HOLD_SECONDS = 15 * 60
REPLAY_CACHE_SIZE = 10_000


class OrderError(ValueError):
    """A well-formed request that the ledger cannot apply."""

    code = "order_error"


class NotFound(OrderError):
    code = "not_found"


class InsufficientStock(OrderError):
    code = "insufficient_stock"


class InvalidState(OrderError):
    code = "invalid_state"


class IdempotencyConflict(OrderError):
    code = "idempotency_conflict"


def _require_str(name, value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty string")
    return value


def _validate_request_id(request_id):
    if request_id is None:
        return None
    _require_str("request_id", request_id)
    if len(request_id) > MAX_REQUEST_ID_LENGTH:
        raise ValueError(f"request_id must be at most {MAX_REQUEST_ID_LENGTH} characters")
    return request_id


class OrderLedger:
    def __init__(self, products=None, clock=None):
        self._clock = clock or (lambda: int(time.time()))
        self._lock = threading.RLock()
        self._products = {}
        for item in demo_catalog() if products is None else copy.deepcopy(list(products)):
            stock = _require_int("stock", item["stock"])
            quote_bundle(0, item["per_box"])
            if stock < 0:
                raise ValueError("stock must be zero or greater")
            if item["sku"] in self._products:
                raise ValueError(f"duplicate sku {item['sku']!r}")
            meta = {k: v for k, v in item.items() if k != "stock"}
            self._products[item["sku"]] = dict(meta, received=stock, available=stock, reserved=0, shipped=0)
        self._orders = {}
        self._next_id = 1
        self._replays = collections.OrderedDict()

    # -- reads -----------------------------------------------------------

    def list_catalog(self):
        with self._lock:
            self._release_expired()
            return [self._product_view(p) for p in self._products.values()]

    def status(self, order_id, *, owner):
        with self._lock:
            self._release_expired()
            return self._order_view(self._get_order(order_id, owner))

    def inventory(self):
        """Raw per-SKU counters, for invariant checks and diagnostics."""
        with self._lock:
            self._release_expired()
            return {
                sku: {k: p[k] for k in ("received", "available", "reserved", "shipped")}
                for sku, p in self._products.items()
            }

    # -- mutations -------------------------------------------------------

    def place(self, sku, quantity, request_id=None, *, owner):
        _require_str("sku", sku)
        _require_int("quantity", quantity)
        if quantity <= 0:
            raise ValueError("quantity must be greater than zero")
        if quantity > MAX_QUANTITY:
            raise ValueError(f"quantity must be at most {MAX_QUANTITY}")

        def apply():
            product = self._get_product(sku)
            self._ensure_available(product, quantity)
            order_id = f"ORD-{self._next_id:05d}"
            now = self._clock()
            order = {
                "order_id": order_id,
                "owner": owner,
                "sku": sku,
                "name": product["name"],
                "quantity": quantity,
                "total_cents": quantity * product["price_cents"],
                "status": "placed",
                "created_s": now,
                "expires_s": None,
                "boxes": None,
                "history": [{"status": "placed", "at_s": now}],
            }
            self._next_id += 1
            self._orders[order_id] = order
            return self._order_view(order)

        return self._mutate(owner, "orders.place", request_id, {"sku": sku, "quantity": quantity}, apply)

    def reserve(self, order_id, expires_s, request_id=None, *, owner):
        _require_str("order_id", order_id)
        _require_int("expires_s", expires_s)

        def apply():
            order = self._get_order(order_id, owner)
            if order["status"] not in ("placed", "expired"):
                raise InvalidState(f"order {order_id} is {order['status']} and cannot be reserved")
            now = self._clock()
            if not is_reserved(now, expires_s):
                raise ValueError(f"expires_s must be after the current time ({now})")
            if expires_s > now + MAX_HOLD_SECONDS:
                raise ValueError(f"expires_s must be at most {MAX_HOLD_SECONDS} seconds after the current time")
            product = self._products[order["sku"]]
            self._ensure_available(product, order["quantity"])
            product["available"] -= order["quantity"]
            product["reserved"] += order["quantity"]
            order["expires_s"] = expires_s
            self._transition(order, "reserved", now)
            return self._order_view(order)

        return self._mutate(
            owner, "orders.reserve", request_id, {"order_id": order_id, "expires_s": expires_s}, apply
        )

    def ship(self, order_id, request_id=None, *, owner):
        _require_str("order_id", order_id)

        def apply():
            order = self._get_order(order_id, owner)
            if order["status"] != "reserved":
                raise InvalidState(
                    f"order {order_id} is {order['status']}; only reserved orders can ship"
                )
            product = self._products[order["sku"]]
            boxes = quote_bundle(order["quantity"], product["per_box"])
            product["reserved"] -= order["quantity"]
            product["shipped"] += order["quantity"]
            order["boxes"] = boxes
            self._transition(order, "shipped", self._clock())
            return self._order_view(order)

        return self._mutate(owner, "orders.ship", request_id, {"order_id": order_id}, apply)

    def cancel(self, order_id, request_id=None, *, owner):
        _require_str("order_id", order_id)

        def apply():
            order = self._get_order(order_id, owner)
            if order["status"] not in ("placed", "reserved", "expired"):
                raise InvalidState(f"order {order_id} is {order['status']} and cannot be cancelled")
            if order["status"] == "reserved":
                self._release(order)
            self._transition(order, "cancelled", self._clock())
            return self._order_view(order)

        return self._mutate(owner, "orders.cancel", request_id, {"order_id": order_id}, apply)

    # -- internals -------------------------------------------------------

    def _mutate(self, owner, event, request_id, params, apply):
        _validate_request_id(request_id)
        fingerprint = json.dumps({"event": event, "params": params}, sort_keys=True)
        replay_key = (owner, request_id)
        with self._lock:
            if request_id is not None and replay_key in self._replays:
                recorded_fingerprint, result = self._replays[replay_key]
                if recorded_fingerprint != fingerprint:
                    raise IdempotencyConflict(
                        f"request_id {request_id!r} was already used for a different request"
                    )
                return copy.deepcopy(result)
            self._release_expired()
            result = apply()
            self.check_invariants()
            if request_id is not None:
                self._replays[replay_key] = (fingerprint, copy.deepcopy(result))
                while len(self._replays) > REPLAY_CACHE_SIZE:
                    self._replays.popitem(last=False)
            return result

    def check_invariants(self):
        with self._lock:
            for sku, p in self._products.items():
                counters = (p["available"], p["reserved"], p["shipped"])
                if min(counters) < 0 or sum(counters) != p["received"]:
                    raise AssertionError(f"stock conservation violated for {sku}: {p}")

    def _release_expired(self):
        now = self._clock()
        for order in self._orders.values():
            if order["status"] == "reserved" and not is_reserved(now, order["expires_s"]):
                self._release(order)
                self._transition(order, "expired", now)

    def _release(self, order):
        product = self._products[order["sku"]]
        product["reserved"] -= order["quantity"]
        product["available"] += order["quantity"]

    @staticmethod
    def _transition(order, status, now):
        order["status"] = status
        order["history"].append({"status": status, "at_s": now})

    def _get_product(self, sku):
        try:
            return self._products[sku]
        except KeyError:
            raise NotFound(f"unknown sku {sku!r}") from None

    def _get_order(self, order_id, owner):
        _require_str("order_id", order_id)
        order = self._orders.get(order_id)
        if order is None or order["owner"] != owner:
            raise NotFound(f"unknown order {order_id!r}")
        return order

    @staticmethod
    def _order_view(order):
        return copy.deepcopy({key: value for key, value in order.items() if key != "owner"})

    @staticmethod
    def _ensure_available(product, quantity):
        if product["available"] < quantity:
            raise InsufficientStock(
                f"only {product['available']} {product['name']} available; requested {quantity}"
            )

    @staticmethod
    def _product_view(p):
        view = {k: v for k, v in p.items() if k not in ("available", "received")}
        view["stock"] = p["available"]
        return copy.deepcopy(view)


_ledger = OrderLedger()


def default_ledger():
    return _ledger


def reset_ledger(products=None, clock=None):
    """Replace the process-wide ledger (used by tests and demo seeding)."""
    global _ledger
    _ledger = OrderLedger(products=products, clock=clock)
    return _ledger


def list_catalog():
    return _ledger.list_catalog()


def place_order(sku, quantity, request_id=None, *, owner):
    return _ledger.place(sku, quantity, request_id, owner=owner)


def reserve_order(order_id, expires_s, request_id=None, *, owner):
    return _ledger.reserve(order_id, expires_s, request_id, owner=owner)


def ship_order(order_id, request_id=None, *, owner):
    return _ledger.ship(order_id, request_id, owner=owner)


def cancel_order(order_id, request_id=None, *, owner):
    return _ledger.cancel(order_id, request_id, owner=owner)


def order_status(order_id, *, owner):
    return _ledger.status(order_id, owner=owner)
