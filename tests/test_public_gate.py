import threading
import time

from mielenosoitukset_fi.utils import public_gate, site_lock
from mielenosoitukset_fi.utils.public_gate import PublicGate, gate_wait_budget, stale_window


def run_now(fn, *args):
    """Run the status read in the caller, so the policy tests are deterministic."""
    fn(*args)


class Env:
    def __init__(self):
        self.t = 1000.0
        self.locked = False
        self.fail = False
        self.override = False

    def read(self):
        if self.fail:
            raise TimeoutError("database unavailable")
        return self.locked

    def check(self, gate, step=2):
        self.t += step
        return gate.locked()

    def gate(self):
        return PublicGate(self.read, clock=lambda: self.t, override=lambda: self.override, spawn=run_now)


def test_read_fails_after_open_stays_open_within_window_then_closes():
    env = Env()
    gate = env.gate()
    assert env.check(gate) is False
    env.fail = True
    assert env.check(gate) is False
    env.t += stale_window() - 20
    assert env.check(gate) is False
    env.t += 30
    assert env.check(gate) is True
    env.fail = False
    assert env.check(gate) is False


def test_read_fails_after_locked_stays_locked():
    env = Env()
    gate = env.gate()
    assert env.check(gate) is False
    env.locked = True
    assert env.check(gate) is True, "real lockdown applies at once"
    env.fail = True
    for _ in range(3):
        env.t += stale_window()
        assert env.check(gate) is True
    env.fail, env.locked = False, False
    assert env.check(gate) is False


def test_restart_during_outage_stays_open_unless_override():
    env = Env()
    env.fail = True
    gate = env.gate()
    assert env.check(gate) is False
    env.t += 3600
    assert env.check(gate) is False
    env.override = True
    assert env.check(gate) is True
    env.fail = False
    assert env.check(gate) is False
    assert gate.failures == 3


def test_stale_window_configurable(monkeypatch):
    monkeypatch.delenv("PUBLIC_GATE_STALE_SECONDS", raising=False)
    assert stale_window() == 900
    monkeypatch.setenv("PUBLIC_GATE_STALE_SECONDS", "60")
    assert stale_window() == 60
    monkeypatch.setenv("PUBLIC_GATE_STALE_SECONDS", "junk")
    assert stale_window() == 900


def test_cache_reads_once_per_second():
    env = Env()
    calls = []
    gate = PublicGate(lambda: calls.append(1) or False, clock=lambda: env.t, override=lambda: False, spawn=run_now)
    for _ in range(5):
        assert gate.locked() is False
    assert len(calls) == 1
    env.t += 1
    gate.locked()
    assert len(calls) == 2


def test_override_closes_after_open_answer_when_read_fails():
    env = Env()
    gate = env.gate()
    assert env.check(gate) is False
    env.fail = True
    assert env.check(gate) is False
    env.override = True
    assert env.check(gate) is True
    env.fail, env.override = False, True
    assert env.check(gate) is False, "a successful open read wins over the override"


def test_lockdown_exempts_hallinto_sign_in_and_campaign_only():
    from mielenosoitukset_fi.basic_routes import lockdown_exempt

    for path in ("/hallinto-oidc/authorize", "/hallinto-oidc/token", "/internal/hallinto/v1/orders",
                 "/kampanja/", "/kampanja/api/volunteers", "/keräys", "/keräys/"):
        assert lockdown_exempt(path), path
    for path in ("/", "/kampanjat", "/hallinto-oidcx", "/keräysx", "/demonstrations", "/internal/other"):
        assert not lockdown_exempt(path), path


class SlowRead:
    """A status read that blocks while ``hold`` is clear, on a fake clock."""

    def __init__(self, locked=False):
        self.t = 1000.0
        self.locked = locked
        self.calls = 0
        self.hold = threading.Event()
        self.hold.set()

    def read(self):
        self.calls += 1
        answer = self.locked
        self.hold.wait(10)
        return answer

    def gate(self, override=False, **kw):
        return PublicGate(self.read, clock=lambda: self.t, override=lambda: override, **kw)


def wait_until(condition, timeout=5.0):
    """Wait for a background read to land; the deadline only guards a hang."""
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("timed out waiting for the background read")
        time.sleep(0.005)


def read_pending(gate):
    return gate._inflight is not None


def test_slow_read_does_not_hold_requests():
    slow = SlowRead()
    gate = slow.gate(wait_budget=0.01)
    try:
        assert gate.locked() is False
        slow.hold.clear()
        slow.t += 1.5
        for _ in range(10):
            assert gate.locked() is False
            # The read cannot finish while held, so returning at all means the
            # request did not wait for it.
            assert read_pending(gate)
        assert slow.calls == 2, "one read in flight, shared by every caller"
        slow.locked = True
    finally:
        slow.hold.set()
    wait_until(lambda: not read_pending(gate))
    assert gate.locked() is False, "the released read (started before the lockdown) applies"
    slow.t += 1.5
    gate.locked()
    wait_until(lambda: not read_pending(gate))
    assert gate.locked() is True, "the next read sees the lockdown"


def test_slow_read_that_succeeds_keeps_the_site_open():
    """A read slower than the wait budget but within READ_TIMEOUT is a success,
    however long the database stays slow: the site must not close after the
    stale window while every read still succeeds."""
    slow = SlowRead()
    gate = slow.gate(wait_budget=0.01)
    assert gate.locked() is False
    elapsed = 0.0
    while elapsed <= stale_window() + 120:
        slow.hold.clear()
        slow.t += 1.5
        assert gate.locked() is False
        slow.t += public_gate.READ_TIMEOUT - 1  # in flight this long by the gate's clock
        assert gate.locked() is False
        assert read_pending(gate), "a slow read is not abandoned before READ_TIMEOUT"
        slow.hold.set()
        wait_until(lambda: not read_pending(gate))
        slow.t += 120
        elapsed += 1.5 + public_gate.READ_TIMEOUT - 1 + 120
        assert gate.locked() is False
    assert gate.failures == 0


def test_read_bound_sits_below_the_stuck_threshold():
    assert public_gate.READ_TIMEOUT >= 5, "at least the client's server-selection timeout"
    assert public_gate.STUCK_AFTER > public_gate.READ_TIMEOUT
    assert PublicGate(lambda: False)._stuck_after == public_gate.STUCK_AFTER


def test_site_locked_bounds_the_read_when_asked(monkeypatch):
    seen = []

    class Recorder:
        def __init__(self, seconds):
            seen.append(("enter", seconds))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            seen.append(("exit", None))
            return False

    class Panic:
        def find_one(self, query, projection):
            seen.append(("read", query["panic"]))
            return {"_id": 1}

    class Db:
        panic = Panic()

    monkeypatch.setattr(site_lock.pymongo, "timeout", Recorder)
    assert site_lock.site_locked(Db(), timeout=public_gate.READ_TIMEOUT) is True
    assert seen == [("enter", public_gate.READ_TIMEOUT), ("read", True), ("exit", None)]
    seen.clear()
    assert site_lock.site_locked(Db()) is True
    assert seen == [("read", True)], "other callers keep their behaviour"


def test_first_read_is_awaited():
    slow = SlowRead(locked=True)
    slow.hold.clear()
    gate = slow.gate(wait_budget=0.01)
    answers = []
    caller = threading.Thread(target=lambda: answers.append(gate.locked()))
    caller.start()
    caller.join(0.2)
    assert caller.is_alive(), "the first request waits for the first read"
    slow.hold.set()
    caller.join(5)
    assert answers == [True], "a process started during a lockdown never serves before it has asked"


def test_slow_read_keeps_known_lockdown():
    slow = SlowRead(locked=True)
    gate = slow.gate(wait_budget=0.01)
    try:
        assert gate.locked() is True
        slow.hold.clear()
        slow.locked = False
        slow.t += 1.5
        assert gate.locked() is True
        assert read_pending(gate)
    finally:
        slow.hold.set()


def test_override_closes_while_a_read_is_pending():
    """With the override set, a request that finds a read still running after
    the wait budget is closed, as when every request waited for the read."""
    slow = SlowRead()
    gate = slow.gate(override=True, wait_budget=0.01)
    try:
        assert gate.locked() is False, "a successful open read wins over the override"
        slow.hold.clear()
        slow.t += 1.5
        assert gate.locked() is True
        assert read_pending(gate)
    finally:
        slow.hold.set()
    wait_until(lambda: not read_pending(gate))
    assert gate.locked() is False, "the read succeeded and said open"


def test_stuck_read_counts_as_failed_and_late_answer_is_dropped():
    slow = SlowRead()
    gate = slow.gate(wait_budget=0.01, stuck_after=2.0)
    try:
        assert gate.locked() is False
        slow.hold.clear()
        slow.locked = True  # the stuck read would answer "locked" if it ever finished
        slow.t += 1.5
        assert gate.locked() is False, "pending: last answer"
        slow.t += 2.5
        assert gate.locked() is False, "stuck read counts as failed; open within the stale window"
        assert gate.failures == 1
        slow.locked = False
    finally:
        slow.hold.set()
    wait_until(lambda: not gate._abandoned and not read_pending(gate))
    assert gate.locked() is False, "the stuck read's late 'locked' was dropped"
    slow.t += 1.5
    gate.locked()
    wait_until(lambda: not read_pending(gate))
    assert gate.locked() is False
    assert slow.calls >= 3


class Scripted:
    """Each read takes the next step: a value, or an Event to block on first."""

    def __init__(self, steps):
        self.t = 1000.0
        self.steps = list(steps)
        self.calls = 0

    def read(self):
        self.calls += 1
        step = self.steps.pop(0)
        if isinstance(step, tuple):
            hold, after = step
            hold.wait(10)
            if isinstance(after, BaseException):
                raise after
            return after
        return step

    def gate(self, spawn=None):
        kw = {} if spawn is None else {"spawn": spawn}
        return PublicGate(self.read, clock=lambda: self.t, override=lambda: False,
                          wait_budget=0.01, stuck_after=2.0, **kw)


def test_gate_recovers_while_an_abandoned_read_still_hangs():
    """A read that ignores its timeout and never ends must not keep the site
    closed after the database is back: a new read still starts."""
    hung, next_read = threading.Event(), threading.Event()
    script = Scripted([False, (hung, False), (next_read, False)])
    gate = script.gate()
    try:
        assert gate.locked() is False
        script.t += 1.5
        gate.locked()
        script.t += 2.5
        gate.locked()  # abandoned as stuck; it keeps hanging
        assert gate.failures == 1 and len(gate._abandoned) == 1
        script.t += stale_window() + 10
        assert gate.locked() is True, "failed past the stale window: closed"
        assert script.calls == 3, "a new read started beside the hung one"
        next_read.set()
        wait_until(lambda: not read_pending(gate))
        assert gate.locked() is False, "the new read answered open: the site reopens"
        assert len(gate._abandoned) == 1, "the hung read is still running"
    finally:
        hung.set()
        next_read.set()


def test_two_abandoned_reads_stop_further_reads_until_one_ends():
    first, second = threading.Event(), threading.Event()
    script = Scripted([False, (first, False), (second, False), False])
    gate = script.gate()
    try:
        assert gate.locked() is False
        for _ in range(2):
            script.t += 1.5
            gate.locked()
            script.t += 2.5
            gate.locked()
        assert len(gate._abandoned) == public_gate.MAX_ABANDONED == 2
        for _ in range(5):
            script.t += 3
            gate.locked()
        assert script.calls == 3, "stuck reads do not pile up"
        first.set()
        wait_until(lambda: len(gate._abandoned) == 1)
        script.t += 1.5
        gate.locked()
        assert script.calls == 4, "reads resume once an abandoned one has ended"
    finally:
        first.set()
        second.set()


class Killed(BaseException):
    """Stands in for a green thread being killed (GreenletExit is a BaseException)."""


def swallow_spawn(fn, *args):
    def run():
        try:
            fn(*args)
        except Killed:
            pass

    threading.Thread(target=run, daemon=True).start()


def test_abandoned_read_ended_by_base_exception_frees_its_slot():
    hung = threading.Event()
    script = Scripted([False, (hung, Killed()), False])
    gate = script.gate(spawn=swallow_spawn)
    assert gate.locked() is False
    script.t += 1.5
    gate.locked()
    script.t += 2.5
    gate.locked()
    assert len(gate._abandoned) == 1
    hung.set()
    wait_until(lambda: not gate._abandoned)


def test_read_ended_by_base_exception_counts_as_failed():
    hung = threading.Event()
    script = Scripted([False, (hung, Killed()), False])
    gate = script.gate(spawn=swallow_spawn)
    assert gate.locked() is False
    script.t += 1.5
    gate.locked()
    hung.set()
    wait_until(lambda: not read_pending(gate))
    assert gate.failures == 1, "the killed read counts as failed, not as an answer"
    assert gate.locked() is False, "open within the stale window"
    script.t += 1.5
    gate.locked()
    wait_until(lambda: not read_pending(gate))
    assert script.calls == 3 and gate.failures == 1


def test_failed_thread_start_counts_as_failed_read():
    calls = {"spawn": 0}

    def flaky_spawn(fn, *args):
        calls["spawn"] += 1
        if calls["spawn"] == 1:
            raise RuntimeError("can't start new thread")
        fn(*args)

    def no_threads(fn, *args):
        raise RuntimeError("can't start new thread")

    env = Env()
    gate = PublicGate(env.read, clock=lambda: env.t, override=lambda: env.override, spawn=flaky_spawn)
    assert env.check(gate) is False, "no answer yet: open, and no exception reaches the request"
    assert gate.failures == 1
    assert env.check(gate) is False
    assert gate.failures == 1 and calls["spawn"] == 2, "the next read starts normally"
    env.override = True
    closed = PublicGate(env.read, clock=lambda: env.t, override=lambda: env.override, spawn=no_threads)
    assert env.check(closed) is True, "the override closes on a failed read"


def test_stuck_first_read_follows_failure_rules():
    for override, want in ((False, False), (True, True)):
        slow = SlowRead(locked=True)
        slow.hold.clear()
        gate = PublicGate(slow.read, override=lambda o=override: o, wait_budget=0.01, stuck_after=0.2)
        try:
            assert gate.locked() is want
            assert gate.failures == 1
        finally:
            slow.hold.set()


def test_wait_budget_configurable(monkeypatch):
    monkeypatch.delenv("PUBLIC_GATE_WAIT_MS", raising=False)
    assert gate_wait_budget() == 0.05
    monkeypatch.setenv("PUBLIC_GATE_WAIT_MS", "200")
    assert gate_wait_budget() == 0.2
    monkeypatch.setenv("PUBLIC_GATE_WAIT_MS", "junk")
    assert gate_wait_budget() == 0.05
