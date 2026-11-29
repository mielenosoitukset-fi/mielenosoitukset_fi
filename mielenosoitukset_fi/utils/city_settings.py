from mielenosoitukset_fi.utils.scope_grants import live_grant_filter
from mielenosoitukset_fi.utils.cities import CITY_KEY_TO_NAME, normalize_city_key
from mielenosoitukset_fi.utils.time_utils import utcnow


DEFAULT_ACTIVE_CITY_NAMES = [
    "Tampere",
    "Kuopio",
    "Turku",
    "Kokkola",
    "Porvoo",
    "Pieksämäki",
    "Jyväskylä",
    "Pietarsaari",
    "Vaasa",
    "Seinäjoki",
    "Lappeenranta",
    "Sastamala",
    "Savonlinna",
    "Oulu",
    "Rovaniemi",
]
DEFAULT_ACTIVE_CITY_KEYS = {
    normalize_city_key(city)
    for city in DEFAULT_ACTIVE_CITY_NAMES
    if normalize_city_key(city) in CITY_KEY_TO_NAME
}


def enabled_city_settings(db):
    return list(
        db.city_settings.find(
            {"enabled": True},
            {"city_key": 1, "name": 1, "summary": 1, "contact_instructions": 1},
        ).sort("name", 1)
    )


def _city_keys_in_use(db):
    """Cities that already have live city admins or approved demonstrations.

    A city someone moderates or has content in is in use, so it is always on:
    there is no switch to turn it off. Only a city with neither admins nor
    demonstrations can be switched off.
    """
    keys = set()
    try:
        raw = list(db.demonstrations.distinct("city_key", {"approved": True}))
        raw += list(db.demonstrations.distinct("city", {"approved": True, "city_key": {"$in": [None, ""]}}))
        for grant in db.admin_scope_grants.find(
            {"scope_type": "city", **live_grant_filter()},
            {"scope_keys": 1, "scope_key": 1},
        ):
            found = grant.get("scope_keys") or []
            raw += [found] if isinstance(found, str) else list(found)
            if grant.get("scope_key"):
                raw.append(grant["scope_key"])
    except Exception:  # never let the lookup break page rendering
        return set()
    for value in raw:
        key = normalize_city_key(value) if isinstance(value, str) else None
        if key in CITY_KEY_TO_NAME:
            keys.add(key)
    return keys


def enabled_city_keys(db):
    """Every city is on. There is no switch: a city never has to be opened."""
    return set(CITY_KEY_TO_NAME)


def listed_city_keys(db):
    """Cities worth listing in the sitemap: defaults, cities in use, and
    cities an administrator opened before every city was switched on."""
    configured = {
        doc["city_key"]: bool(doc.get("enabled"))
        for doc in db.city_settings.find({}, {"city_key": 1, "enabled": 1})
        if doc.get("city_key")
    }
    configured_enabled = {city_key for city_key, enabled in configured.items() if enabled}
    default_without_override = DEFAULT_ACTIVE_CITY_KEYS - set(configured)
    in_use = _city_keys_in_use(db)
    return configured_enabled | default_without_override | in_use


def enabled_city_names(db):
    return sorted(CITY_KEY_TO_NAME[city_key] for city_key in enabled_city_keys(db))


def listed_city_names(db):
    return sorted(CITY_KEY_TO_NAME[city_key] for city_key in listed_city_keys(db))


def upsert_city_setting(db, city_key, enabled, actor_id=None):
    city_key = normalize_city_key(city_key)
    if city_key not in CITY_KEY_TO_NAME:
        return None

    now = utcnow()
    payload = {
        "city_key": city_key,
        "name": CITY_KEY_TO_NAME[city_key],
        "enabled": bool(enabled),
        "updated_at": now,
    }
    if actor_id:
        payload["updated_by"] = str(actor_id)

    db.city_settings.update_one(
        {"city_key": city_key},
        {
            "$set": payload,
            "$setOnInsert": {"created_at": now},
        },
        upsert=True,
    )
    return payload
