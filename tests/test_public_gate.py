import threading
import time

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


def timed(gate):
    started = time.monotonic()
    answer = gate.locked()
    return answer, time.monotonic() - started


def settle(gate, want, tries=200):
    for _ in range(tries):
        if gate.locked() is want:
            return True
        time.sleep(0.01)
    return False


def test_slow_read_does_not_hold_requests():
    slow = SlowRead()
    gate = slow.gate(wait_budget=0.05)
    try:
        assert gate.locked() is False
        slow.hold.clear()
        slow.t += 1.5
        for _ in range(10):
            answer, took = timed(gate)
            assert answer is False
            assert took < 0.5, "a request waits at most the budget, not for the read"
        assert slow.calls == 2, "one read in flight, shared by every caller"
        slow.locked = True
    finally:
        slow.hold.set()
    assert settle(gate, False), "the released read (started before the lockdown) applies"
    slow.t += 1.5
    assert settle(gate, True), "the next read sees the lockdown"


def test_first_read_is_awaited():
    slow = SlowRead(locked=True)
    slow.hold.clear()
    gate = slow.gate(wait_budget=0.05)
    threading.Timer(0.2, slow.hold.set).start()
    answer, took = timed(gate)
    assert answer is True, "a process started during a lockdown never serves before it has asked"
    assert took >= 0.15


def test_slow_read_keeps_known_lockdown():
    slow = SlowRead(locked=True)
    gate = slow.gate(wait_budget=0.05)
    try:
        assert gate.locked() is True
        slow.hold.clear()
        slow.locked = False
        slow.t += 1.5
        answer, took = timed(gate)
        assert answer is True and took < 0.5
    finally:
        slow.hold.set()


def test_stuck_read_counts_as_failed_and_late_answer_is_dropped():
    slow = SlowRead()
    gate = slow.gate(override=True, wait_budget=0.05, stuck_after=2.0)
    try:
        assert gate.locked() is False
        slow.hold.clear()
        slow.locked = True  # the stuck read would answer "locked" if it ever finished
        slow.t += 1.5
        assert gate.locked() is False, "still within the budget: last answer"
        slow.t += 2.5
        assert gate.locked() is True, "stuck read counts as failed; the override closes on failure"
        assert gate.failures == 1
        slow.locked = False
    finally:
        slow.hold.set()
    time.sleep(0.05)
    slow.t += 1.5
    assert settle(gate, False), "a new read applies; the stuck read's late 'locked' was dropped"
    assert slow.calls == 3


def test_stuck_first_read_follows_failure_rules():
    for override, want in ((False, False), (True, True)):
        slow = SlowRead(locked=True)
        slow.hold.clear()
        gate = PublicGate(slow.read, override=lambda o=override: o, wait_budget=0.05, stuck_after=0.2)
        try:
            answer, took = timed(gate)
            assert answer is want
            assert took < 1.0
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
