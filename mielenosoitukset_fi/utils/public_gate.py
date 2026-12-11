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

The status is read in the background, at most once a second. Once a first read
has finished, a request that finds the next read still running waits at most
``PUBLIC_GATE_WAIT_MS`` (default 50 ms) and then uses the last answer, so a slow
database does not hold every request. The first read after a start is awaited,
so a process started during a lockdown never serves before it has asked. A read
still running after two seconds has ignored its own timeouts: it counts as a
failed read, its late answer is dropped and the next request starts a new read.
"""

import logging
import os
import threading
import time

log = logging.getLogger(__name__)

DEFAULT_OVERRIDE_FILE = "/etc/mielenosoitukset/lockdown-override"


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
    # Under Gunicorn's eventlet worker, threading is patched and this is a green thread.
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
                 stuck_after=2.0, spawn=_spawn_thread):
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
        self._read_once = False
        self._inflight = None  # threading.Event set when the current read is applied or abandoned
        self._read_started = 0.0
        self._generation = 0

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
        self._read_once = True

    def _run(self, done, mine):
        try:
            value, exc = bool(self._read()), None
        except Exception as error:
            value, exc = False, error
        with self._lock:
            if mine != self._generation:
                return  # abandoned as stuck; its answer is dropped
            self._apply(value, exc)
            self._inflight = None
            done.set()

    def _abandon_stuck(self, force=False):
        """Count a read that is still running after ``stuck_after`` as failed. Lock held."""
        if self._inflight is None:
            return
        if not force and self._clock() - self._read_started < self._stuck_after:
            return
        self._generation += 1
        self._apply(False, StuckRead(f"status read still running after {self._stuck_after:g} s"))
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
            if self._inflight is None and self._clock() - self._checked >= 1:
                self._generation += 1
                self._inflight, self._read_started = threading.Event(), self._clock()
                start = (self._inflight, self._generation)
            done = self._inflight
            first = not self._read_once
            budget = self._stuck_after if first else self._wait_budget
        if start is not None:
            self._spawn(self._run, *start)
        waited_out = done is not None and not done.wait(budget)
        with self._lock:
            # The first read is awaited for its whole budget; if it has not
            # finished by then, it is stuck whatever the clock says.
            self._abandon_stuck(force=waited_out and first and self._inflight is done)
            return self._answer()
