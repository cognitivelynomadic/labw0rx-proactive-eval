"""Fidget-toy catalog: bundle (box) estimator and the demo product list."""
import copy


def _require_int(name, value):
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} must be an integer")
    return value


def quote_bundle(units, per_box):
    """Return the least number of boxes sufficient to hold ``units`` toys."""
    _require_int("units", units)
    _require_int("per_box", per_box)
    if units < 0:
        raise ValueError("units must be zero or greater")
    if per_box <= 0:
        raise ValueError("per_box must be greater than zero")
    return (units + per_box - 1) // per_box


DEMO_CATALOG = (
    {"sku": "FT-ORBIT", "name": "Orbit Spinner", "tagline": "Triple-bearing, whisper-quiet spin.",
     "price_cents": 1299, "stock": 40, "per_box": 6, "emoji": "\U0001F300", "color": "#7c5cff"},
    {"sku": "FT-CUBE", "name": "Clicky Cube", "tagline": "Six faces of buttons, switches and dials.",
     "price_cents": 999, "stock": 25, "per_box": 4, "emoji": "\U0001F3B2", "color": "#ff5c8a"},
    {"sku": "FT-POP", "name": "Pop Bubble Pad", "tagline": "Endless silicone pops, zero regret.",
     "price_cents": 799, "stock": 60, "per_box": 10, "emoji": "\U0001FAE7", "color": "#22d3ee"},
    {"sku": "FT-MAG", "name": "Magnet Rings", "tagline": "Stack, snap and slide polished rings.",
     "price_cents": 1499, "stock": 18, "per_box": 3, "emoji": "\U0001F9F2", "color": "#f59e0b"},
    {"sku": "FT-SLUG", "name": "Wiggle Slug", "tagline": "Articulated, satisfyingly clicky.",
     "price_cents": 699, "stock": 30, "per_box": 5, "emoji": "\U0001F41B", "color": "#34d399"},
    {"sku": "FT-STAR", "name": "Infinity Star", "tagline": "Limited run. Folds forever.",
     "price_cents": 1199, "stock": 3, "per_box": 2, "emoji": "\U00002B50", "color": "#facc15"},
)


def demo_catalog():
    """Return a fresh, mutable copy of the demo catalog."""
    return copy.deepcopy(list(DEMO_CATALOG))
