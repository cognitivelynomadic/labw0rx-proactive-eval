# Business contracts

All times are integer UTC epoch seconds. All integer fields reject booleans, floats and strings.

## Bundles (`catalog.bundle`)
The number of boxes is the least integer sufficient for the units, including zero boxes when there are no units. Exact multiples must not consume an extra box (12 units at 6 per box is 2 boxes; 13 units is 3). Negative units and nonpositive box capacities (`per_box <= 0`) are rejected.

## Reservations (`receiving.readiness`, `orders.reserve`)
A reservation is active **strictly before** its expiration second. On the expiration second and after, it is inactive: `is_reserved(occurred_s, expires_s)` is `occurred_s < expires_s`.

- `orders.reserve` requires `expires_s` to be strictly after the server's current second and no more than 15 minutes ahead (inclusive); otherwise the request is rejected.
- Expired holds are released lazily: the first read or write at or after `expires_s` returns the held units to available stock and marks the order `expired`. An order cannot ship on or after its expiration second.

## Catalog and orders
- `session.start` takes no fields and returns `{"token": "<opaque bearer token>"}`. Sessions are anonymous, expire two hours after creation, and are kept in memory. Issuing a session removes expired entries and evicts the oldest remaining session if there are already 10,000. The browser keeps its token in session storage and requests a new session if an order call returns `401`. A new session does not inherit orders from the old one. A server process restart invalidates tokens and clears all orders.
- All `orders.*` events require a valid session. Each order belongs to its creating session; a different session receives the same `not_found` response as for an unknown order ID. The owner is not present in the order response. Catalog and receiving events stay public.
- `catalog.list` returns every product with `sku`, `name`, `tagline`, `price_cents`, `per_box`, `emoji`, `color`, `stock` (available units), `reserved` and `shipped`.
- `orders.place {sku, quantity}` creates an order in status `placed`. Unknown SKUs, nonpositive or non-integer quantities, and quantities above the currently available stock are rejected. Placing does not hold stock.
- `orders.reserve {order_id, expires_s}` moves the order's units from available to reserved. Allowed from `placed` or `expired`; rejected when available stock is insufficient.
- `orders.ship {order_id}` moves reserved units to shipped and sets `boxes = quote_bundle(quantity, per_box)`. Allowed only from an active `reserved` state.
- `orders.cancel {order_id}` sets the order to `cancelled`, returning reserved units to available stock. Allowed from `placed`, `reserved` or `expired`; shipped and cancelled orders cannot be cancelled.
- `orders.status {order_id}` returns the order, including `status`, `expires_s`, `boxes`, `total_cents` and an ordered `history` of `{status, at_s}` transitions.

Order lifecycle: `placed → reserved → shipped`, with `reserved → expired → reserved` and `placed | reserved | expired → cancelled`.

## Invariants
- **Stock conservation**: for every SKU, `available + reserved + shipped = received` after every operation, and no counter is ever negative.
- **No partial application**: each mutation validates fully before changing state; a rejected request leaves stock, orders and the idempotency record unchanged (apart from the lazy release of holds that had already expired).
- **No oversell**: units only leave available stock through `orders.reserve`, which rejects quantities above what is available.

## Idempotency
Mutating events (`orders.place`, `orders.reserve`, `orders.ship`, `orders.cancel`) accept an optional `request_id` (non-empty string, at most 128 characters).

- Within a session, the first **successful** request with a given `request_id` is recorded. Replaying the same event and payload with that `request_id` returns the original result verbatim and applies no further effects, even if the order has changed since. Other sessions may use the same IDs independently.
- Reusing a `request_id` with a different event or payload is rejected with `idempotency_conflict`.
- Rejected requests are not recorded, so a corrected retry may reuse the same `request_id`.
- The most recent 10,000 successful requests with IDs are retained across sessions per process; state is in memory and resets on restart.

## Gateway response contract (`api.gateway.dispatch`)
`dispatch(event, data, caller=...)` never raises. The optional caller is a trusted identity resolved by the HTTP layer. The gateway returns exactly one of:

```json
{"ok": true, "result": <value>}
{"ok": false, "error": {"code": "<code>", "message": "<human-readable message>"}}
```

`data` must be an object (or omitted); missing required fields and unrecognised fields are rejected. Unexpected exceptions are logged server-side and returned as `internal_error` without tracebacks.

| `code` | Meaning | HTTP status |
| --- | --- | --- |
| `invalid_request` | Malformed payload or invalid field value | 400 |
| `invalid_json` | Body is not valid UTF-8 JSON (HTTP only) | 400 |
| `unauthorized` | Missing or invalid session bearer token for an order event | 401 |
| `unknown_event` | Event name is not registered | 404 |
| `not_found` | Unknown SKU or order ID, or unknown HTTP path | 404 |
| `method_not_allowed` | Non-POST request to `/api` (HTTP only) | 405 |
| `payload_too_large` | Body larger than 64 KiB (HTTP only) | 413 |
| `unsupported_media_type` | `Content-Type` is not `application/json` (HTTP only) | 415 |
| `insufficient_stock` | Not enough available units | 409 |
| `invalid_state` | Transition not allowed from the order's current status | 409 |
| `idempotency_conflict` | `request_id` reused for a different request | 409 |
| `internal_error` | Unexpected server error | 500 |

## HTTP endpoint (`web.server`)
- `POST /api` with `Content-Type: application/json` and body `{"event": "<name>", "data": {...}}` (`data` optional; no other top-level fields). The response body is the gateway response contract above, as `application/json`, with `200` on success and the status from the table on failure.
- Send the token as `Authorization: Bearer <token>` on order calls. A `401` response includes `WWW-Authenticate: Bearer`. Never put the token in the URL.
- `GET /` and other `GET` paths serve static files from `web/static/`. Directory listings are disabled and paths cannot escape that directory.

Public event names are distinct from deployment keys. The deployment inventory is in registry/components.json and handlers are dispatched in api/gateway.py.
