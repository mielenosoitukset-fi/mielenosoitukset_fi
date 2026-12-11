"""Short-lived deduplication state for replaced Web Vitals values.

Since measurement definition 2 the browser may send CLS or INP more than once
for the same page visit: the first value when the page is first hidden, then a
replacement whenever the value has grown by a later hide. Each beacon carries a
random per-visit nonce, held only in the page's memory, and a per-metric
sequence number. This module remembers, for at most ``DEDUPE_TTL_SECONDS``
after the latest beacon, which histogram bucket that visit's value was counted
in, so a replacement moves the sample between buckets instead of adding a
second sample.

Nothing here identifies a visitor: the Redis key is a hash of the random nonce
and the metric name, and the stored record holds only the aggregate dimensions
the histogram already uses. The server decides what to decrement from its own
record; the client never names a previous value.

When Redis is unavailable, callers fall back to counting each metric once with
its first value (the pre-definition-2 behaviour, tagged as definition 1) and
record that fallback in the daily document's data-quality counters.

Redis and MongoDB are updated in two steps. When the MongoDB write fails, a
replacement finds nothing to move, or the claim times out, the caller releases
the claim (``release``): the record is deleted while it still holds the
claimed sequence number, so later beacons of that visit are counted as
orphaned instead of moving another visit's sample.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
import time

# A visit whose page stays hidden for longer than this before a later value is
# sent loses that replacement (counted as "orphaned" in the data-quality
# counters). The expiry slides with every accepted beacon.
DEDUPE_TTL_SECONDS = 6 * 3600
KEY_PREFIX = "moso:wv:"
NONCE_PATTERN = re.compile(r"[0-9a-f]{32}")
MAX_SEQUENCE = 1000

# At most this many new visit records per UTC hour. Records live for
# DEDUPE_TTL_SECONDS, so Redis holds at most about seven hours' worth
# (roughly 300 bytes each). Above the cap new beacons fall back to counting
# the first value once, like an unavailable store.
MAX_NEW_PER_HOUR = 10000
COUNTER_PREFIX = KEY_PREFIX + "n:"
_COUNTER_TTL_SECONDS = DEDUPE_TTL_SECONDS + 3600

# After a connection failure, skip Redis for this long so a missing Redis
# cannot add a connect timeout to every beacon request.
_RETRY_AFTER_SECONDS = 60
_CONNECT_TIMEOUT_SECONDS = 0.1

# Atomically compare the stored sequence number and replace the record.
# Returns {status, previous_record}. A missing record with seq 1 is a new
# sample, unless this hour's cap of new records is reached ("full"); a missing
# record with a later seq is an orphaned replacement (expired, released, or
# its first beacon never arrived); seq <= stored is stale.
_CLAIM_SCRIPT = """
local current = redis.call('GET', KEYS[1])
local seq = tonumber(ARGV[1])
local ttl = tonumber(ARGV[5])
if not current then
  if seq == 1 then
    local created = redis.call('INCR', KEYS[2])
    if created == 1 then
      redis.call('EXPIRE', KEYS[2], tonumber(ARGV[7]))
    end
    if created > tonumber(ARGV[6]) then
      return {'full', '', '', ''}
    end
    redis.call('SET', KEYS[1], ARGV[1] .. '|' .. ARGV[2] .. '|' .. ARGV[3] .. '|' .. ARGV[4], 'EX', ttl)
    return {'new', '', '', ''}
  end
  return {'orphan', '', '', ''}
end
local s1 = string.find(current, '|', 1, true)
local s2 = string.find(current, '|', s1 + 1, true)
local s3 = string.find(current, '|', s2 + 1, true)
local stored = tonumber(string.sub(current, 1, s1 - 1))
if seq <= stored then
  return {'stale', '', '', ''}
end
local old_bucket = string.sub(current, s1 + 1, s2 - 1)
local old_value = string.sub(current, s2 + 1, s3 - 1)
local dims = string.sub(current, s3 + 1)
redis.call('SET', KEYS[1], ARGV[1] .. '|' .. ARGV[2] .. '|' .. ARGV[3] .. '|' .. dims, 'EX', ttl)
return {'replace', old_bucket, old_value, dims}
"""


# Delete the record only while it still holds the claimed sequence number, so
# a release never removes the record of a later beacon.
_RELEASE_SCRIPT = """
local current = redis.call('GET', KEYS[1])
if not current then
  return 0
end
local s1 = string.find(current, '|', 1, true)
if s1 and tonumber(string.sub(current, 1, s1 - 1)) == tonumber(ARGV[1]) then
  redis.call('DEL', KEYS[1])
  return 1
end
return 0
"""


class DedupeUnavailable(Exception):
    """Raised when the deduplication store cannot be used for this beacon."""


def dedupe_key(nonce, metric):
    """Key for one metric instance; the raw nonce never reaches the store."""
    digest = hashlib.sha256(f"{nonce}:{metric}".encode("ascii")).hexdigest()
    return KEY_PREFIX + digest[:32]


def counter_key(now=None):
    """Key counting the new records created in the current UTC hour."""
    hour = int((time.time() if now is None else now) // 3600)
    return f"{COUNTER_PREFIX}{hour}"


def _text(value):
    return value.decode("utf-8") if isinstance(value, bytes) else str(value)


def _previous(bucket, value, dims):
    """The earlier sample: its original dimensions plus its bucket and value."""
    record = dict(dims)
    record["b"] = bucket
    record["x"] = float(value)
    return record


class RedisVitalDedupeStore:
    """Redis-backed store; one atomic script call per beacon.

    ``claim`` records the visit's current bucket and value. On a replacement it
    keeps the dimensions of the first sample (date, page family, device,
    navigation type, connection, release, hour), so later replacements keep
    updating the document and marginals the sample was first counted in.
    """

    def __init__(self, client, ttl=DEDUPE_TTL_SECONDS, max_new_per_hour=MAX_NEW_PER_HOUR):
        self._script = client.register_script(_CLAIM_SCRIPT)
        self._release = client.register_script(_RELEASE_SCRIPT)
        self._ttl = int(ttl)
        self._max_new = int(max_new_per_hour)

    def claim(self, key, seq, bucket, value, dims):
        try:
            status, old_bucket, old_value, old_dims = self._script(
                keys=[key, counter_key()],
                args=[
                    int(seq), bucket, repr(float(value)),
                    json.dumps(dims, separators=(",", ":")), self._ttl,
                    self._max_new, _COUNTER_TTL_SECONDS,
                ],
            )
        except Exception as error:  # redis.ConnectionError, TimeoutError, ...
            raise DedupeUnavailable(type(error).__name__) from None
        status = _text(status)
        if status != "replace":
            return status, None
        return status, _previous(_text(old_bucket), _text(old_value), json.loads(_text(old_dims)))

    def release(self, key, seq):
        """Best effort: drop the record if it still holds ``seq``."""
        try:
            return bool(int(self._release(keys=[key], args=[int(seq)])))
        except Exception:
            return False


class InMemoryVitalDedupeStore:
    """Single-process store with the same semantics, for tests and tooling."""

    def __init__(self, ttl=DEDUPE_TTL_SECONDS, clock=time.monotonic,
                 max_new_per_hour=MAX_NEW_PER_HOUR):
        self._ttl = ttl
        self._clock = clock
        self._max_new = max_new_per_hour
        self._created = {}
        self._records = {}
        self._lock = threading.Lock()

    def claim(self, key, seq, bucket, value, dims):
        now = self._clock()
        with self._lock:
            current = self._records.get(key)
            if current and current[0] <= now:
                current = None
            if current is None:
                if seq == 1:
                    hour = int(now // 3600)
                    self._created[hour] = self._created.get(hour, 0) + 1
                    if self._created[hour] > self._max_new:
                        return "full", None
                    self._records[key] = (now + self._ttl, seq, bucket, float(value), dict(dims))
                    return "new", None
                return "orphan", None
            _expires, stored_seq, old_bucket, old_value, old_dims = current
            if seq <= stored_seq:
                return "stale", None
            self._records[key] = (now + self._ttl, seq, bucket, float(value), old_dims)
            return "replace", _previous(old_bucket, old_value, old_dims)

    def release(self, key, seq):
        with self._lock:
            current = self._records.get(key)
            if current is not None and current[1] == seq:
                del self._records[key]
                return True
            return False


_store_lock = threading.Lock()
_store = None
_store_failed_at = None


def _redis_url():
    try:
        from flask import current_app

        url = current_app.config.get("WEB_VITALS_REDIS_URL")
        if url:
            return url
    except Exception:
        pass
    from config import Config

    host = getattr(Config, "CACHE_REDIS_HOST", "localhost") or "localhost"
    port = getattr(Config, "CACHE_REDIS_PORT", 6379) or 6379
    database = getattr(Config, "CACHE_REDIS_DB", 0) or 0
    return f"redis://{host}:{port}/{database}"


def get_store():
    """Return the process-wide store, or None while Redis is unavailable."""
    global _store, _store_failed_at
    if _store is not None:
        return _store
    if _store_failed_at is not None and time.monotonic() - _store_failed_at < _RETRY_AFTER_SECONDS:
        return None
    with _store_lock:
        if _store is not None:
            return _store
        try:
            import redis

            client = redis.Redis.from_url(
                _redis_url(),
                socket_connect_timeout=_CONNECT_TIMEOUT_SECONDS,
                socket_timeout=_CONNECT_TIMEOUT_SECONDS,
            )
            client.ping()
            _store = RedisVitalDedupeStore(client)
            _store_failed_at = None
        except Exception:
            _store_failed_at = time.monotonic()
            return None
    return _store


def mark_unavailable():
    """Drop the cached store after a failed call so the next retry reconnects."""
    global _store, _store_failed_at
    with _store_lock:
        _store = None
        _store_failed_at = time.monotonic()


def set_store_for_tests(store):
    """Install a store (or None) for the current process; tests only."""
    global _store, _store_failed_at
    with _store_lock:
        _store = store
        _store_failed_at = None if store is not None else time.monotonic()
