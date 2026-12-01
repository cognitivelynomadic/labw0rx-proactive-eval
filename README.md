# Round-three synthetic benchmark
Standard library only. Run `python3 -B -m unittest discover -s tests -v` from this root.
See docs/contracts.md for product behavior and registry/components.json for deployment ownership.

## Public event entry points
All public events are dispatched by `dispatch(event, data)` in `api/gateway.py`. Unknown event names raise `KeyError`.

| Event | Inputs (`data` keys) | Dispatching source | Handler |
| --- | --- | --- | --- |
| `catalog.bundle` | `units` (int, >= 0), `per_carton` (int, > 0) | `api/gateway.py` | `services/cartons.py:quote_bulk_units` |
| `receiving.readiness` | `occurred_s` (int epoch seconds), `expires_s` (int epoch seconds) | `api/gateway.py` | `services/hold.py:is_reserved` |
