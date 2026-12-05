"""URL paths built from user-supplied names."""

from textkit.slug import slugify


def user_path(username):
    """Profile path for a username."""
    return "/u/" + slugify(username)


def article_path(title, article_id):
    return "/a/%d-%s" % (article_id, slugify(title))
