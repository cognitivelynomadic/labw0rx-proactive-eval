# Synthetic business contracts
The number of cartons is the least integer sufficient for the units, including zero cartons when there are no units. Exact multiples must not consume an extra carton. Negative units and nonpositive carton capacities are rejected.

A receiving reservation is active **strictly before** its expiration second. On the expiration second and after, it is inactive. All times are integer UTC epoch seconds.

Public event names are distinct from deployment keys. The deployment inventory is in registry/components.json and handlers are dispatched in api/gateway.py.
