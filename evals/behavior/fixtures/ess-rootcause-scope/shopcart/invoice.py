"""Invoice totals."""

from shopcart.units import from_cents, to_cents


def invoice_total(lines, tax_percent=0):
    """Total for (unit_price, quantity) lines, with tax, in decimal currency."""
    cents = 0
    for unit_price, quantity in lines:
        cents += to_cents(unit_price) * quantity
    cents += cents * tax_percent // 100
    return from_cents(cents)
