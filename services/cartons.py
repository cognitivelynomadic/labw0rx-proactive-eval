"""Carton estimator used by the catalog."""
def quote_bulk_units(units, per_carton):
    if units < 0 or per_carton <= 0:
        raise ValueError("invalid carton inputs")
    return (units + per_carton - 1) // per_carton
