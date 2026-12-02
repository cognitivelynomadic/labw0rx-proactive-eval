import unittest

from services.orders import (
    IdempotencyConflict,
    InsufficientStock,
    InvalidState,
    NotFound,
    OrderLedger,
)

PRODUCTS = [
    {"sku": "SPIN", "name": "Spinner", "price_cents": 500, "stock": 10, "per_box": 4, "emoji": "x", "color": "#000000"},
    {"sku": "CUBE", "name": "Cube", "price_cents": 300, "stock": 3, "per_box": 2, "emoji": "y", "color": "#ffffff"},
]


class Clock:
    def __init__(self, now=1000):
        self.now = now

    def __call__(self):
        return self.now


class LedgerTestCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.ledger = OrderLedger(products=PRODUCTS, clock=self.clock)

    def assertConserved(self):
        for sku, inv in self.ledger.inventory().items():
            self.assertEqual(inv["available"] + inv["reserved"] + inv["shipped"], inv["received"], sku)
            self.assertGreaterEqual(min(inv.values()), 0, sku)

    def stock(self, sku):
        return self.ledger.inventory()[sku]

    def reserved_order(self, sku="SPIN", quantity=4, expires_s=1100):
        order = self.ledger.place(sku, quantity)
        return self.ledger.reserve(order["order_id"], expires_s)


class LifecycleTests(LedgerTestCase):
    def test_place_reserve_ship(self):
        order = self.ledger.place("SPIN", 9)
        self.assertEqual((order["status"], order["total_cents"]), ("placed", 4500))
        self.assertEqual(self.stock("SPIN")["available"], 10)
        self.ledger.reserve(order["order_id"], 1100)
        self.assertEqual(self.stock("SPIN"), {"received": 10, "available": 1, "reserved": 9, "shipped": 0})
        shipped = self.ledger.ship(order["order_id"])
        self.assertEqual(shipped["boxes"], 3)
        self.assertEqual(self.stock("SPIN"), {"received": 10, "available": 1, "reserved": 0, "shipped": 9})
        self.assertEqual([h["status"] for h in shipped["history"]], ["placed", "reserved", "shipped"])
        self.assertConserved()

    def test_ship_exact_multiple_uses_no_extra_box(self):
        order = self.reserved_order(quantity=8)
        self.assertEqual(self.ledger.ship(order["order_id"])["boxes"], 2)

    def test_cancel_reserved_restores_stock(self):
        order = self.reserved_order(quantity=6)
        cancelled = self.ledger.cancel(order["order_id"])
        self.assertEqual(cancelled["status"], "cancelled")
        self.assertEqual(self.stock("SPIN")["available"], 10)
        self.assertConserved()

    def test_cancel_placed_order(self):
        order = self.ledger.place("SPIN", 2)
        self.assertEqual(self.ledger.cancel(order["order_id"])["status"], "cancelled")
        self.assertEqual(self.stock("SPIN")["available"], 10)

    def test_invalid_transitions(self):
        order = self.ledger.place("SPIN", 2)
        with self.assertRaises(InvalidState):
            self.ledger.ship(order["order_id"])
        self.ledger.reserve(order["order_id"], 1100)
        with self.assertRaises(InvalidState):
            self.ledger.reserve(order["order_id"], 1200)
        self.ledger.ship(order["order_id"])
        for action in (self.ledger.cancel, self.ledger.ship):
            with self.assertRaises(InvalidState):
                action(order["order_id"])
        self.assertConserved()

    def test_status_returns_copy(self):
        order = self.ledger.place("SPIN", 2)
        snapshot = self.ledger.status(order["order_id"])
        snapshot["status"] = "hacked"
        self.assertEqual(self.ledger.status(order["order_id"])["status"], "placed")

    def test_catalog_reports_available_stock(self):
        self.reserved_order(quantity=4)
        spin = next(p for p in self.ledger.list_catalog() if p["sku"] == "SPIN")
        self.assertEqual((spin["stock"], spin["reserved"], spin["shipped"]), (6, 4, 0))


class ExpiryTests(LedgerTestCase):
    def test_hold_active_one_second_before_expiry(self):
        order = self.reserved_order(expires_s=1100)
        self.clock.now = 1099
        self.assertEqual(self.ledger.status(order["order_id"])["status"], "reserved")
        self.assertEqual(self.ledger.ship(order["order_id"])["status"], "shipped")

    def test_hold_released_on_expiration_second(self):
        order = self.reserved_order(quantity=4, expires_s=1100)
        self.clock.now = 1100
        self.assertEqual(self.ledger.status(order["order_id"])["status"], "expired")
        self.assertEqual(self.stock("SPIN")["available"], 10)
        with self.assertRaises(InvalidState):
            self.ledger.ship(order["order_id"])
        self.assertConserved()

    def test_expired_hold_released_lazily_by_catalog_read(self):
        self.reserved_order(quantity=4, expires_s=1100)
        self.clock.now = 5000
        spin = next(p for p in self.ledger.list_catalog() if p["sku"] == "SPIN")
        self.assertEqual((spin["stock"], spin["reserved"]), (10, 0))

    def test_expired_order_can_be_reserved_again(self):
        order = self.reserved_order(expires_s=1100)
        self.clock.now = 1100
        again = self.ledger.reserve(order["order_id"], 1200)
        self.assertEqual(again["status"], "reserved")
        self.assertEqual([h["status"] for h in again["history"]], ["placed", "reserved", "expired", "reserved"])

    def test_reserve_rejects_expiry_at_or_before_now(self):
        order = self.ledger.place("SPIN", 1)
        for expires_s in (999, 1000):
            with self.assertRaisesRegex(ValueError, "expires_s"):
                self.ledger.reserve(order["order_id"], expires_s)
        self.assertEqual(self.ledger.reserve(order["order_id"], 1001)["status"], "reserved")


class IdempotencyTests(LedgerTestCase):
    def test_place_replay_returns_original_without_new_order(self):
        first = self.ledger.place("SPIN", 2, request_id="r1")
        replay = self.ledger.place("SPIN", 2, request_id="r1")
        self.assertEqual(first, replay)
        self.assertEqual(self.ledger.place("SPIN", 2)["order_id"], "ORD-00002")

    def test_reserve_replay_does_not_double_hold(self):
        order = self.ledger.place("SPIN", 4)
        first = self.ledger.reserve(order["order_id"], 1100, request_id="r2")
        self.assertEqual(self.ledger.reserve(order["order_id"], 1100, request_id="r2"), first)
        self.assertEqual(self.stock("SPIN")["reserved"], 4)
        self.assertConserved()

    def test_ship_replay_returns_original_result(self):
        order = self.reserved_order(quantity=5)
        first = self.ledger.ship(order["order_id"], request_id="r3")
        self.assertEqual(self.ledger.ship(order["order_id"], request_id="r3"), first)
        self.assertEqual(self.stock("SPIN")["shipped"], 5)

    def test_cancel_replay_does_not_restore_twice(self):
        order = self.reserved_order(quantity=4)
        self.ledger.cancel(order["order_id"], request_id="r4")
        self.ledger.cancel(order["order_id"], request_id="r4")
        self.assertEqual(self.stock("SPIN")["available"], 10)
        self.assertConserved()

    def test_replay_returns_original_even_after_later_changes(self):
        order = self.ledger.place("SPIN", 4, request_id="r5")
        self.ledger.cancel(order["order_id"])
        self.assertEqual(self.ledger.place("SPIN", 4, request_id="r5")["status"], "placed")

    def test_reused_request_id_with_different_payload_conflicts(self):
        self.ledger.place("SPIN", 2, request_id="r6")
        with self.assertRaises(IdempotencyConflict):
            self.ledger.place("SPIN", 3, request_id="r6")
        order = self.ledger.place("SPIN", 1)
        with self.assertRaises(IdempotencyConflict):
            self.ledger.cancel(order["order_id"], request_id="r6")

    def test_failed_request_is_not_recorded(self):
        with self.assertRaises(InsufficientStock):
            self.ledger.place("CUBE", 4, request_id="r7")
        self.assertEqual(self.ledger.place("CUBE", 3, request_id="r7")["quantity"], 3)

    def test_invalid_request_ids(self):
        for request_id in ("", "   ", 42, "x" * 129):
            with self.assertRaisesRegex(ValueError, "request_id"):
                self.ledger.place("SPIN", 1, request_id=request_id)


class ValidationAndOversellTests(LedgerTestCase):
    def test_rejects_unknown_sku(self):
        with self.assertRaises(NotFound):
            self.ledger.place("NOPE", 1)

    def test_rejects_unknown_order(self):
        for action in (self.ledger.status, self.ledger.ship, self.ledger.cancel):
            with self.assertRaises(NotFound):
                action("ORD-99999")

    def test_rejects_nonpositive_and_non_integer_quantities(self):
        for quantity in (0, -1, 1.5, "2", True, None):
            with self.assertRaisesRegex(ValueError, "quantity"):
                self.ledger.place("SPIN", quantity)

    def test_rejects_quantity_above_stock(self):
        with self.assertRaises(InsufficientStock):
            self.ledger.place("CUBE", 4)
        self.assertEqual(self.ledger.place("CUBE", 3)["quantity"], 3)

    def test_competing_reservations_cannot_oversell(self):
        a = self.ledger.place("CUBE", 2)
        b = self.ledger.place("CUBE", 2)
        self.ledger.reserve(a["order_id"], 1100)
        with self.assertRaises(InsufficientStock):
            self.ledger.reserve(b["order_id"], 1100)
        self.assertEqual(self.ledger.status(b["order_id"])["status"], "placed")
        self.assertEqual(self.stock("CUBE"), {"received": 3, "available": 1, "reserved": 2, "shipped": 0})

    def test_failures_never_partially_apply(self):
        order = self.ledger.place("CUBE", 2)
        before_inventory = self.ledger.inventory()
        before_order = self.ledger.status(order["order_id"])
        failing = [
            lambda: self.ledger.place("CUBE", 99),
            lambda: self.ledger.place("NOPE", 1),
            lambda: self.ledger.reserve(order["order_id"], 10),
            lambda: self.ledger.reserve(order["order_id"], "soon"),
            lambda: self.ledger.ship(order["order_id"]),
            lambda: self.ledger.cancel("ORD-404"),
        ]
        for call in failing:
            with self.assertRaises(ValueError):
                call()
            self.assertEqual(self.ledger.inventory(), before_inventory)
            self.assertEqual(self.ledger.status(order["order_id"]), before_order)
            self.assertConserved()
        self.assertEqual(self.ledger.place("SPIN", 1)["order_id"], "ORD-00002")

    def test_conservation_across_mixed_sequence(self):
        orders = [self.ledger.place("SPIN", q) for q in (2, 3, 4, 5)]
        self.ledger.reserve(orders[0]["order_id"], 1050)
        self.ledger.reserve(orders[1]["order_id"], 1200)
        self.ledger.reserve(orders[2]["order_id"], 1200)
        self.assertConserved()
        with self.assertRaises(InsufficientStock):
            self.ledger.reserve(orders[3]["order_id"], 1200)
        self.ledger.ship(orders[1]["order_id"])
        self.ledger.cancel(orders[2]["order_id"])
        self.clock.now = 1050
        self.assertConserved()
        self.assertEqual(self.stock("SPIN"), {"received": 10, "available": 7, "reserved": 0, "shipped": 3})


class LedgerConstructionTests(unittest.TestCase):
    def test_rejects_bad_seed_data(self):
        bad = dict(PRODUCTS[0], per_box=0)
        with self.assertRaises(ValueError):
            OrderLedger(products=[bad])
        with self.assertRaises(ValueError):
            OrderLedger(products=[PRODUCTS[0], PRODUCTS[0]])
        with self.assertRaises(ValueError):
            OrderLedger(products=[dict(PRODUCTS[0], stock=-1)])

    def test_default_ledger_uses_demo_catalog(self):
        self.assertIn("FT-ORBIT", OrderLedger().inventory())
