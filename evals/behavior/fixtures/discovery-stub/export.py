import csv


def export_rows(rows, path):
    """Write dictionaries to a CSV file with a header row."""
    with open(path, "w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
