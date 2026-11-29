"""Linkable pseudonyms for old security records (#596).

After the retention period raw IP addresses and email addresses are replaced by a
keyed hash (HMAC-SHA256). The same input always gives the same token, so rows of
the same IP or address can still be linked across collections during an
investigation, but nobody can turn a token back into the value without trying
candidate values with the key.

The key (the "pepper") is never stored in the database or the repository. It is
read from ``PSEUDONYM_PEPPER`` or, if that is unset, from the file named by
``PSEUDONYM_PEPPER_FILE`` (default ``/etc/mielenosoitukset/pseudonym-pepper``).
Without a key of at least 32 characters :func:`token` returns ``None`` and the
retention job leaves the raw values alone (fail safe: nothing is lost or weakened).
"""
import hashlib
import hmac
import ipaddress
import os

DEFAULT_PEPPER_FILE = "/etc/mielenosoitukset/pseudonym-pepper"
MIN_PEPPER_CHARS = 32
PREFIX = "ps1:"


def _pepper():
    value = (os.environ.get("PSEUDONYM_PEPPER") or "").strip()
    if not value:
        path = os.environ.get("PSEUDONYM_PEPPER_FILE") or DEFAULT_PEPPER_FILE
        try:
            with open(path, encoding="utf-8") as handle:
                value = handle.read().strip()
        except OSError:
            value = ""
    return value.encode("utf-8") if len(value) >= MIN_PEPPER_CHARS else None


def available():
    return _pepper() is not None


def normalise(kind, value):
    """Canonical form of an IP or email so spelling differences give one token."""
    text = str(value or "").strip()
    if not text:
        return None
    if kind == "ip":
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            return None
    if kind == "email":
        return text.lower()
    raise ValueError(f"unknown pseudonym kind: {kind}")


def token(kind, value):
    """Stable pseudonym for an IP (kind="ip") or email (kind="email"), or None."""
    pepper = _pepper()
    canonical = normalise(kind, value)
    if pepper is None or canonical is None:
        return None
    digest = hmac.new(pepper, f"{kind}:{canonical}".encode("utf-8"), hashlib.sha256).hexdigest()
    return PREFIX + digest[:40]
