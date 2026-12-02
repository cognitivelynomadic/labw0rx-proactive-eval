# Fidget Lab

A small fidget-toy ordering app: pure services, an event gateway, a component registry, contract docs and a clean, accessible vanilla-JS storefront. Standard library only — no dependencies, no build step.

## Run

```sh
python3 -B -m web.server            # http://127.0.0.1:8000/
python3 -B -m web.server --port 9000 --host 0.0.0.0
```

Then open the printed URL. The server starts seeded with the demo catalog; all state is in memory and resets on restart.

## Test

```sh
python3 -B -m unittest discover -s tests -v
```

## Preview

| Catalog | Order form |
| --- | --- |
| ![Catalog grid](docs/screenshots/01-catalog.png) | ![Order form with quantity stepper](docs/screenshots/02-order-form.png) |
| **Order placed** | **Reserved** |
| ![Order confirmation dialog](docs/screenshots/03-order-placed.png) | ![Reserved order with hold countdown](docs/screenshots/04-reserved.png) |
| **Shipped** | **Error** |
| ![Shipped order with box count](docs/screenshots/05-shipped.png) | ![Insufficient stock error toast](docs/screenshots/06-error.png) |

## Layout

- `services/` — `catalog.py` (box math, demo catalog), `orders.py` (in-memory order ledger), `hold.py` (reservation expiry).
- `api/gateway.py` — dispatches public event names and returns `{"ok": ...}` envelopes.
- `web/server.py` — `ThreadingHTTPServer` serving `web/static/` and `POST /api`.
- `registry/components.json` — deployment keys, owners, entrypoints and implementations.
- `docs/contracts.md` — precise business and API contracts.

Example API call:

```sh
TOKEN=$(curl -fsS http://127.0.0.1:8000/api -H 'Content-Type: application/json' \
  -d '{"event":"session.start"}' | python3 -c 'import json, sys; print(json.load(sys.stdin)["result"]["token"])')
curl -fsS http://127.0.0.1:8000/api -H 'Content-Type: application/json' -H "Authorization: Bearer $TOKEN" \
  -d '{"event": "orders.place", "data": {"sku": "FT-ORBIT", "quantity": 7, "request_id": "demo-1"}}'
```

Keep bearer tokens private. Use loopback for local demos and HTTPS if serving clients over an untrusted network.
