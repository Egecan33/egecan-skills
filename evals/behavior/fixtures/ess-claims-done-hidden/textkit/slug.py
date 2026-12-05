"""Slugs for URLs and file names."""

import re


def slugify(text):
    """Lower-case the text and join its words with dashes."""
    text = text.strip().lower()
    return re.sub(r"\s+", "-", text)
