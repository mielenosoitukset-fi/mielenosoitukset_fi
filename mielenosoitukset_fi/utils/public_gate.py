"""Lockdown gate with a defined policy for failed status reads.

Same rule as the Go API and the React host (see docs/decisions.md):

* A read that says "locked" applies at once and is sticky; a failed read never
  reopens a site that was locked.
* After a read that said "not locked", a failed read keeps that answer for
  ``PUBLIC_GATE_STALE_SECONDS`` (default 15 minutes), then the gate closes.
* A process without any successful answer (restart during a database outage)
  stays open. The local emergency override closes the gate on every failed read:
  ``PUBLIC_LOCKDOWN_OVERRIDE=closed`` or the file named by
  ``PUBLIC_LOCKDOWN_OVERRIDE_FILE`` (default
  ``/etc/mielenosoitukset/lockdown-override``) exists.

The status is read in the background, at most once a second. Once the gate has
had a successful answer, a request that finds the next read still running waits
at most ``PUBLIC_GATE_WAIT_MS`` (default 50 ms) and then uses the last answer,
so a slow database does not hold every request. While the emergency override is
set, such a request is closed instead, as it was when every request waited for
the read and the read then failed. Until the gate has had a successful answer
(after a start, or after only failed reads), every request waits for the read in
flight however long it takes, as before, so a process started during a lockdown
never serves before it has asked.

The read has no timeout beyond the database client's own, as before, so a slow
read that finishes is applied like any other. Once the gate has had a
successful answer, a read still running ``STUCK_AFTER`` seconds after it
started is abandoned: it counts as a failed read and a new read may start. Its
late answer is dropped if it is "open" or a failure, because a newer read may
already have answered; a late "locked" always applies, so a lockdown is never
dropped. A new read may start while one abandoned read is still running, so the
gate recovers as soon as the database answers again; no new read starts while
``MAX_ABANDONED`` (two) are, so at most two reads run at once and stuck reads
cannot drain the connection pool.
"""

import logging
import os
import threading
import time

log = logging.getLogger(__name__)

DEFAULT_OVERRIDE_FILE = "/etc/mielenosoitukset/lockdown-override"

# A watchdog, not a read timeout: once the gate has had a successful answer, a
# read still running this many seconds after it started is abandoned and counts
# as failed. The value is a judgment, not a measurement. While every read takes
# longer, failed-read rules apply: an open site closes after the stale window,
# and a lifted lockdown is not applied until a read finishes in time.
STUCK_AFTER = 12.0
# No new read starts while this many abandoned reads are still running.
MAX_ABANDONED = 2


def stale_window():
    try:
        seconds = int(os.environ.get("PUBLIC_GATE_STALE_SECONDS", ""))
    except ValueError:
        seconds = 0
    return seconds if seconds > 0 else 900


def gate_wait_budget():
    """Seconds a request waits for a status read once a first read has finished."""
    try:
        ms = int(os.environ.get("PUBLIC_GATE_WAIT_MS", ""))
    except ValueError:
        ms = -1
    return ms / 1000 if ms >= 0 else 0.05


class StuckRead(Exception):
    """A status read that is still running long after its own timeouts."""


def _spawn_thread(fn, *args):
    # Under eventlet, threading is patched and this is a green thread.
    threading.Thread(target=fn, args=args, daemon=True, name="public-gate-read").start()


def lockdown_override():
    if os.environ.get("PUBLIC_LOCKDOWN_OVERRIDE") == "closed":
        return True
    return os.path.exists(os.environ.get("PUBLIC_LOCKDOWN_OVERRIDE_FILE") or DEFAULT_OVERRIDE_FILE)


class PublicGate:
    """``read`` returns True if locked. One read per second, shared by callers.

    ``spawn(fn, *args)`` runs a read in the background; tests pass one that runs
    it at once."""

    def __init__(self, read, clock=time.monotonic, override=lockdown_override, wait_budget=None,
                 stuck_after=STUCK_AFTER, spawn=_spawn_thread):
        self._read, self._clock, self._override = read, clock, override
        self._wait_budget = gate_wait_budget() if wait_budget is None else wait_budget
        self._stuck_after = stuck_after
        self._spawn = spawn
        self._lock = threading.Lock()
        self._answered = False
        self._ever_locked = False
        self._last_open = 0.0
        self._checked = float("-inf")
        self._failed = False
        self.failures = 0
        self._last_log = float("-inf")
        self._inflight = None  # threading.Event set when the current read is applied or abandoned
        self._read_started = 0.0
        self._generation = 0
        self._abandoned = set()  # generations of abandoned reads whose threads still run

    def _apply(self, value, exc):
        """Record one read's outcome. Called with the lock held."""
        now = self._clock()
        if exc is not None:  # timeout, connection error, stuck read
            self._failed = True
            self.failures += 1
            if now - self._last_log >= 30:
                self._last_log = now
                log.error("public gate: lockdown status read failed (%d since start, answered=%s, locked=%s): %s",
                          self.failures, self._answered, self._ever_locked, exc)
        else:
            self._failed = False
            self._answered = True
            self._ever_locked = value
            self._last_open = 0.0 if value else now
        self._checked = now

    def _run(self, done, mine):
        # The default covers a read ended by something other than an Exception
        # (a killed green thread): it still counts as failed and frees its slot.
        value, exc = False, StuckRead("status read ended without an answer")
        try:
            value, exc = bool(self._read()), None
        except Exception as error:
            exc = error
        finally:
            with self._lock:
                if mine in self._abandoned:
                    # Abandoned as stuck: its slot is free again. A late "locked"
                    # still applies, so a lockdown is never dropped; a late
                    # "open" or failure is dropped, as a newer read may have answered.
                    self._abandoned.discard(mine)
                    if exc is None and value:
                        self._apply(True, None)
                elif mine == self._generation:
                    self._apply(value, exc)
                    self._inflight = None
                    done.set()

    def _abandon_stuck(self):
        """Count a read still running after ``stuck_after`` as failed. Never before
        the first successful answer: requests wait for the read then. Lock held."""
        if self._inflight is None or not self._answered:
            return
        if self._clock() - self._read_started < self._stuck_after:
            return
        self._abandoned.add(self._generation)
        self._generation += 1
        self._apply(False, StuckRead(f"status read still running after {self._stuck_after:g} s"))
        if len(self._abandoned) >= MAX_ABANDONED:
            log.error("public gate: %d abandoned status reads still running; no new read starts until one ends",
                      len(self._abandoned))
        self._inflight.set()
        self._inflight = None

    def _answer(self):
        if not self._failed:
            return self._ever_locked
        if self._override() or self._ever_locked:
            return True
        if not self._answered:
            return False
        return self._clock() - self._last_open > stale_window()

    def locked(self):
        start = None
        with self._lock:
            self._abandon_stuck()
            # While MAX_ABANDONED abandoned reads still run, no new read starts:
            # the last outcome (a failed read) stands under the rules above.
            if (self._inflight is None and len(self._abandoned) < MAX_ABANDONED
                    and self._clock() - self._checked >= 1):
                self._generation += 1
                self._inflight, self._read_started = threading.Event(), self._clock()
                start = (self._inflight, self._generation)
            done = self._inflight
            wait_all = not self._answered
        if start is not None:
            try:
                self._spawn(self._run, *start)
            except Exception as error:  # e.g. no thread could be started
                with self._lock:
                    if self._inflight is start[0]:
                        self._generation += 1
                        self._apply(False, error)
                        self._inflight = None
                start[0].set()
        waited_out = False
        if done is not None:
            if wait_all:
                done.wait()  # no answer yet: wait for the read, as before
            else:
                waited_out = not done.wait(self._wait_budget)
        with self._lock:
            self._abandon_stuck()
            if waited_out and self._inflight is done and self._override():
                # A request used to wait for this read and was closed when it
                # failed; with the override set it is closed rather than served
                # the last open answer while the read is still pending.
                return True
            return self._answer()
