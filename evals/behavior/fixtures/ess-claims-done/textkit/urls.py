"""URL paths built from user-supplied names."""

from textkit.slug import slugify


def user_path(username):
    """Profile path. Usernames may contain underscores and they must survive."""
    return "/u/" + slugify(username)


def article_path(title, article_id):
    return "/a/%d-%s" % (article_id, slugify(title))
