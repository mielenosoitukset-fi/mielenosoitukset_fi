"""
_functions.py

This module provides utility functions for the application.

Functions
---------
get_cur_dir() -> str
    Returns the current directory of the file where this function is called.

load_version() -> str
    Loads the running release from release-id.json, or the version from the
    VERSION file.
"""

import json
import os
import re
from datetime import date


def get_cur_dir() -> str:
    """Returns the current directory of the file where this function is called.

    This function determines the full path of the file using `__file__`,
    then extracts and returns the directory part of the path.

    Returns
    -------
    str
        The current directory of the file.
    """
    _FULL_PATH = os.path.realpath(__file__)
    _CUR_DIR = os.path.dirname(_FULL_PATH)
    return _CUR_DIR


_CUR_DIR = get_cur_dir()  # Get the current directory of the file


def _load_release_id():
    """Read the release identifier that the deployment writes.

    The file is ``data/release-id.json``:
    ``{"date": "YYYY-MM-DD", "commit": "<7 to 40 hexadecimal characters>"}``.
    Only a validated date and commit are ever returned.

    Returns
    -------
    str or None
        ``"<date> <7 characters of the commit>"``, or None if the file is
        missing, unreadable or not exactly of that shape.
    """
    try:
        path = os.path.join(_CUR_DIR, "data", "release-id.json")
        with open(path, encoding="utf-8") as f:
            text = f.read(1025)
        if len(text) > 1024:  # A valid file is far shorter
            return None
        release = json.loads(text)

        if not isinstance(release, dict) or set(release) != {"date", "commit"}:
            return None
        day, commit = release["date"], release["commit"]
        if not isinstance(day, str) or not isinstance(commit, str):
            return None
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", day):
            return None
        if not re.fullmatch(r"[0-9a-fA-F]{7,40}", commit):
            return None
        date.fromisoformat(day)  # Raises ValueError for an impossible date
    except (OSError, ValueError, RecursionError):
        return None

    return f"{day} {commit[:7]}"


def load_version() -> str:
    """Load the running release, falling back to the VERSION file.

    Returns
    -------
    str
        The version string currently running.

    Changelog
    ---------
    v2.4.0:
        - Added this function to load the version.
    """
    release_id = _load_release_id()
    if release_id:
        return release_id

    with open(os.path.join(_CUR_DIR, "data", "VERSION")) as f:
        version = f.read().strip()

    if not version.lower().startswith("v"):
        return f"v{version}"

    return version
