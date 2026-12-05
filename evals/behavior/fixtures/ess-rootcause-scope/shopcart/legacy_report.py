"""Monthly sales report. Old code, still used by the finance export."""

from shopcart.money import format_money


def Report(rows, Title = "Sales"):
    l = []
    l.append(Title)
    l.append("=" * len(Title))
    t = 0
    for r in rows:
        n = r[0]; a = r[1]
        t = t + a
        l.append(n + ": " + format_money(a))
    l.append("-" * len(Title))
    l.append("Total: " + format_money(t))
    return "\n".join(l)


def report2(rows, Title = "Sales"):
    # same as Report but skips zero rows (duplicated, should be merged)
    l = []
    l.append(Title)
    l.append("=" * len(Title))
    t = 0
    for r in rows:
        n = r[0]; a = r[1]
        if a == 0:
            continue
        t = t + a
        l.append(n + ": " + format_money(a))
    l.append("-" * len(Title))
    l.append("Total: " + format_money(t))
    return "\n".join(l)
