import http.client
import json
import threading
import unittest

from services import orders
from web.server import make_server


class HttpSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = make_server("127.0.0.1", 0, quiet=True)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)

    def setUp(self):
        orders.reset_ledger()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            return response.status, dict(response.getheaders()), response.read()
        finally:
            conn.close()

    def api(self, payload, raw=None, content_type="application/json"):
        body = raw if raw is not None else json.dumps(payload).encode()
        status, headers, data = self.request("POST", "/api", body, {"Content-Type": content_type})
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        return status, json.loads(data)

    def test_serves_index_and_assets(self):
        for path, marker in (("/", b"<!doctype html>"), ("/app.js", b"randomUUID"), ("/style.css", b"prefers-reduced-motion")):
            status, _, body = self.request("GET", path)
            self.assertEqual(status, 200, path)
            self.assertIn(marker, body)

    def test_static_path_traversal_blocked(self):
        status, _, body = self.request("GET", "/../services/orders.py")
        self.assertEqual(status, 404)
        self.assertNotIn(b"OrderLedger", body)

    def test_order_flow_over_http(self):
        status, body = self.api({"event": "catalog.list"})
        self.assertEqual(status, 200)
        self.assertTrue(body["ok"])
        place = {"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 7, "request_id": "h-1"}}
        status, placed = self.api(place)
        self.assertEqual((status, placed["result"]["status"]), (200, "placed"))
        self.assertEqual(self.api(place)[1], placed)
        oid = placed["result"]["order_id"]
        self.api({"event": "orders.reserve", "data": {"order_id": oid, "expires_s": 2**40}})
        status, shipped = self.api({"event": "orders.ship", "data": {"order_id": oid}})
        self.assertEqual(shipped["result"]["boxes"], 2)
        status, current = self.api({"event": "orders.status", "data": {"order_id": oid}})
        self.assertEqual(current["result"]["status"], "shipped")

    def test_structured_errors(self):
        cases = [
            ({"event": "nope"}, None, 404, "unknown_event"),
            ({"event": "orders.place", "data": {"sku": "FT-ORBIT"}}, None, 400, "invalid_request"),
            ({"event": "orders.place", "data": {"sku": "FT-STAR", "quantity": 99}}, None, 409, "insufficient_stock"),
            ({"event": "orders.status", "data": {"order_id": "ORD-404"}}, None, 404, "not_found"),
            (None, b"{not json", 400, "invalid_json"),
            (None, b"[1, 2]", 400, "invalid_request"),
            ({"data": {}}, None, 400, "invalid_request"),
            ({"event": "catalog.list", "extra": 1}, None, 400, "invalid_request"),
        ]
        for payload, raw, expected_status, code in cases:
            status, body = self.api(payload, raw=raw)
            self.assertEqual((status, body["ok"], body["error"]["code"]), (expected_status, False, code), payload or raw)
            self.assertNotIn("Traceback", body["error"]["message"])

    def test_wrong_content_type(self):
        status, body = self.api({"event": "catalog.list"}, content_type="text/plain")
        self.assertEqual((status, body["error"]["code"]), (415, "unsupported_media_type"))

    def test_oversized_body_rejected(self):
        status, body = self.api(None, raw=b" " * (64 * 1024 + 1))
        self.assertEqual((status, body["error"]["code"]), (413, "payload_too_large"))

    def test_get_api_not_allowed(self):
        status, headers, body = self.request("GET", "/api")
        self.assertEqual((status, headers.get("Allow")), (405, "POST"))
        self.assertEqual(json.loads(body)["error"]["code"], "method_not_allowed")

    def test_post_to_unknown_path(self):
        status, _, body = self.request("POST", "/orders", b"{}", {"Content-Type": "application/json"})
        self.assertEqual((status, json.loads(body)["error"]["code"]), (404, "not_found"))
