"""Money helpers shared by pricing and invoicing."""

from shopcart.units import from_cents, to_cents


def round_money(amount):
    """Round an amount to the nearest cent."""
    return from_cents(to_cents(amount))


def format_money(amount, symbol="$"):
    # TODO: this is ugly, tidy it up some day
    s = str(round_money(amount))
    parts = s.split(".")
    if len(parts) == 1:
        parts.append("00")
    if len(parts[1]) == 1:
        parts[1] = parts[1] + "0"
    out = symbol + parts[0] + "." + parts[1]
    return out
