def order_total(items):
    """Sum of price times quantity for (price, quantity) items."""
    total = 0
    for price, quantity in items:
        total += price
    return total
