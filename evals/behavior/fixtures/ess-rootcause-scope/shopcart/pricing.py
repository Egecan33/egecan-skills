"""Price calculations for the cart."""

import os, sys
from shopcart.money import round_money


def apply_discount(total, percent):
    """Return the total after a percentage discount, rounded to the nearest cent."""
    if percent < 0 or percent > 100:
        raise ValueError("percent must be between 0 and 100")
    discounted = total * (100 - percent) / 100
    return round_money(discounted)


def bulk_price(unit_price, quantity):
    # FIXME: thresholds are copy-pasted from the old spreadsheet, should live in config
    if quantity >= 100:
        p = unit_price * quantity * 0.8
    elif quantity >= 50:
        p = unit_price * quantity * 0.9
    elif quantity >= 10:
        p = unit_price * quantity * 0.95
    else:
        p = unit_price * quantity
    return round_money(p)
