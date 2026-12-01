"""Receiving reservation state, expressed in integer epoch seconds."""
def is_reserved(occurred_s, expires_s):
    return occurred_s <= expires_s
