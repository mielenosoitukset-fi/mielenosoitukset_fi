"""Remember the site language a logged-in person picked.

The saved language is what ``emailer.environment.recipient_locale`` reads, so
a person who switches the site to a published language also gets their mail in
it. The write goes through the application's audited database client, so the
trail records who changed which account and through which route.
"""

from typing import Any


def remember_language(users_collection: Any, user_id: Any, language: str) -> bool:
    """Save ``language`` on the account; ``True`` when the stored value changed.

    Callers pass only languages the site has published. The filter skips the
    write when the value is already stored, so a repeated switch leaves no
    new trace.
    """
    if not user_id or not language:
        return False
    result = users_collection.update_one(
        {"_id": user_id, "language": {"$ne": language}},
        {"$set": {"language": language}},
    )
    return bool(getattr(result, "modified_count", 0))
