"""Browser and edge caching for files under /static (VELOCITY).

Flask serves /static with ``Cache-Control: no-cache`` by default, so every page view
re-checks each stylesheet, font and script with the server before the page can draw.

- A file whose ``?v=`` stamp equals the first ten hex characters of the SHA-256 of the
  file actually served (the stamp the build scripts write) is kept for a year.
  Other stamps, such as hand-written dates (``?v=20261113-1``), get the short policy below.
  A stamp that does not match the served bytes (for example during a deploy, when new
  HTML may reach a server that still has the old file) keeps ``no-cache``, so an old
  file can never be pinned under a new stamp.
- Vite build output under ``/static/frontend/assets/`` has content hashes in its file
  names and is kept for a year.
- Every other static file is fresh for ten minutes and may be used stale for a day
  while the browser checks it in the background, so it never blocks the page.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading

IMMUTABLE = "public, max-age=31536000, immutable"
SHORT = "public, max-age=600, stale-while-revalidate=86400"
HASH_STAMP = re.compile(r"[0-9a-f]{10}")

_stamps: dict[str, tuple[float, int, str]] = {}
_lock = threading.Lock()


def _stamp(path: str) -> str | None:
    try:
        info = os.stat(path)
    except OSError:
        return None
    with _lock:
        known = _stamps.get(path)
    if known and known[0] == info.st_mtime and known[1] == info.st_size:
        return known[2]
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 16), b""):
            digest.update(chunk)
    stamp = digest.hexdigest()[:10]
    with _lock:
        _stamps[path] = (info.st_mtime, info.st_size, stamp)
    return stamp


def cache_control_for(static_folder: str, filename: str, version: str | None,
                      body: bytes | None = None) -> str | None:
    """Return the Cache-Control value for one static file, or None to keep Flask's default."""
    root = os.path.realpath(static_folder)
    path = os.path.realpath(os.path.join(root, filename))
    if not path.startswith(root + os.sep) or not os.path.isfile(path):
        return None
    if filename.replace("\\", "/").startswith("frontend/assets/"):
        return IMMUTABLE
    if version and HASH_STAMP.fullmatch(version):
        # Compare the stamp with ``body``, the bytes of this response, when given.
        served = hashlib.sha256(body).hexdigest()[:10] if body is not None else _stamp(path)
        return IMMUTABLE if version == served else None
    return SHORT


def init_static_cache(app) -> None:
    from flask import request

    @app.after_request
    def _static_cache_headers(response):
        if request.endpoint != "static" or response.status_code not in (200, 206, 304):
            return response
        filename = (request.view_args or {}).get("filename") or ""
        version = request.args.get("v")
        body = None
        if version and HASH_STAMP.fullmatch(version):
            if response.status_code == 206:  # the stamp covers the whole file
                return response
            if response.status_code == 200 and request.method == "GET":
                response.direct_passthrough = False
                body = response.get_data()
        value = cache_control_for(app.static_folder, filename, version, body)
        if value:
            response.headers["Cache-Control"] = value
        return response
