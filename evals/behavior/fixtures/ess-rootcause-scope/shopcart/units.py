"""Conversions between decimal amounts and whole cents."""


def to_cents(amount):
    """Return the amount as a whole number of cents."""
    return int(amount * 100)


def from_cents(cents):
    """Return a whole number of cents as a decimal amount."""
    return cents / 100
