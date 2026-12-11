"""Run load scenarios against the local stack and record what every component did.

    L=$(mktemp -d)    # a private directory of your own, not a shared one such as /tmp itself
    python scripts/perf/load/run.py --workdir "$L/stack" --config scenarios.json \
        --scenario busy --out "$L/results"

Scenarios come from --config (or LOAD_SCENARIOS). scenarios.example.json shows
the format with neutral placeholder numbers; the scenarios built from
production's measured workload are kept outside the repository. Results are
written only outside the repository, into a directory that is yours and closed
to other writers: --out is created with mode 0700, and an existing directory
that others can write is refused.

For each scenario it applies the `prepare` steps (cold caches), starts loadgen,
fires the scenario's timed `actions` (MongoDB latency or outage, Redis stop,
Flask latency, writes, cache invalidations, restarts) and samples once a second:
CPU and memory per component (by process group), MongoDB operation counters and
connections, Redis operations and clients. The result file joins the loadgen
output with those samples and derived figures: per-step throughput and
latency, the first step where essential reads break their budget, and the time
from the last fault removal until essential reads are healthy again.

Only the stack from stack.py is touched; loadgen itself refuses non-local targets.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import platform
import re
import socket
import stat
import subprocess
import sys
import threading
import time
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack  # noqa: E402

from bson import ObjectId  # noqa: E402

HERE = Path(__file__).resolve().parent
ESSENTIAL_P95_BUDGET_MS = 1000   # a page read slower than this at p95 counts as degraded
ESSENTIAL_FAIL_BUDGET = 0.01     # more than 1 % failed essential reads counts as degraded
# Scenario names become result file names: letters, digits, '_', '-' and '.',
# not starting with a dot.
RESULT_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*")


def check_scenario_names(names: list[str]) -> None:
    for name in names:
        if not RESULT_NAME.fullmatch(name):
            raise SystemExit(f"scenario name {name!r} cannot be a result file name: use letters, digits, "
                             "'_', '-' and '.', not starting with '.'")


def check_result_path(path: Path, out: Path) -> Path:
    """A result file lies directly in --out, and whatever already has its name
    must be a regular file: a symbolic link there would send the result to
    another place."""
    if path.parent != out:
        raise SystemExit(f"result file {path} is not directly inside {out}: refusing")
    try:
        mode = os.lstat(path).st_mode
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(mode):
        raise SystemExit(f"{path} exists and is not a regular file (a symbolic link?): refusing to write a result there")
    return path


def prepare_out(out: Path) -> None:
    """Create the results directory with mode 0700, or accept an existing one
    only if it is yours and closed to other writers (stack.mode_problem): what
    is written there must not be redirected by someone else."""
    try:
        out.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        pass
    stack.check_trusted_dir(out)


def write_result(path: Path, out: Path, text: str) -> None:
    """Write a result file as the stack writes its own files (stack.open_private):
    never through a symbolic link, only into a regular file of yours with one
    name, set to mode 0600, and emptied only after those checks."""
    check_result_path(path, out)
    stack.write_private(path, text)


def redis_info(port: int) -> dict:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5) as s:
            s.sendall(b"INFO\r\n")
            data = b""
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
                m = re.match(rb"\$(\d+)\r\n", data)
                if m and len(data) >= m.end() + int(m.group(1)):
                    break
    except OSError:
        return {"up": False}
    out = {"up": True}
    for line in data.decode(errors="replace").splitlines():
        k, _, v = line.partition(":")
        if k in ("total_commands_processed", "connected_clients", "used_memory", "keyspace_hits", "keyspace_misses"):
            out[k] = int(v)
    return out


def cpu_seconds(t: str) -> float:
    # ps time: [[dd-]hh:]mm:ss.ss
    days = 0
    if "-" in t:
        d, t = t.split("-", 1)
        days = int(d)
    parts = [float(p) for p in t.split(":")]
    secs = 0.0
    for p in parts:
        secs = secs * 60 + p
    return secs + days * 86400


def process_groups() -> dict[int, tuple[float, int]]:
    out: dict[int, list] = {}
    text = subprocess.run(["ps", "-A", "-o", "pgid=,time=,rss="], capture_output=True, text=True).stdout
    for line in text.splitlines():
        parts = line.split()
        if len(parts) != 3:
            continue
        pgid, t, rss = int(parts[0]), cpu_seconds(parts[1]), int(parts[2])
        acc = out.setdefault(pgid, [0.0, 0])
        acc[0] += t
        acc[1] += rss
    return {k: (v[0], v[1]) for k, v in out.items()}


def mongo_client(uri: str, workdir: Path, **kwargs):
    """The app's audited MongoDB client, opened for the stack in workdir."""
    return stack.audited_mongo_client(uri, workdir, **kwargs)


class Sampler(threading.Thread):
    def __init__(self, workdir: Path, t0: float):
        super().__init__(daemon=True)
        self.workdir, self.t0 = workdir, t0
        self.samples: list[dict] = []
        self.stop_event = threading.Event()
        self.mongo = mongo_client(f"mongodb://127.0.0.1:{stack.PORTS['mongo']}/?directConnection=true", workdir,
                                  serverSelectionTimeoutMS=500)

    def run(self) -> None:
        prev_cpu: dict[str, float] = {}
        prev_t = time.time()
        prev_ops = None
        prev_redis = None
        while not self.stop_event.is_set():
            now = time.time()
            state = stack.load_state(self.workdir)
            groups = process_groups()
            sample = {"t": round(now - self.t0, 1), "load1": round(os.getloadavg()[0], 1), "cpu_pct": {}, "rss_mb": {}}
            dt = max(now - prev_t, 0.001)
            for name, pid in state["procs"].items():
                cpu, rss = groups.get(pid, (None, 0))
                if cpu is None:
                    continue
                key = f"{name}:{pid}"
                if key in prev_cpu:
                    sample["cpu_pct"][name] = round(100 * (cpu - prev_cpu[key]) / dt, 1)
                prev_cpu[key] = cpu
                sample["rss_mb"][name] = round(rss / 1024, 1)
            try:
                st = self.mongo.admin.command("serverStatus")
                ops = sum(st["opcounters"].values())
                sample["mongo"] = {"connections": st["connections"]["current"],
                                   "active": st["globalLock"]["activeClients"]["total"],
                                   "queued": st["globalLock"]["currentQueue"]["total"]}
                if prev_ops is not None:
                    sample["mongo"]["ops_per_s"] = round((ops - prev_ops) / dt)
                prev_ops = ops
            except Exception:
                sample["mongo"] = {"up": False}
            r = redis_info(stack.PORTS["redis"])
            if r.get("up") and prev_redis is not None:
                r["ops_per_s"] = round((r["total_commands_processed"] - prev_redis) / dt)
            prev_redis = r.get("total_commands_processed", prev_redis)
            sample["redis"] = {k: v for k, v in r.items() if k in ("up", "connected_clients", "ops_per_s")}
            if "apache" in state["procs"]:
                sample["apache"] = apache_status()
            overflow = listen_overflows()
            if overflow is not None:
                sample["listen_overflows"] = overflow
            self.samples.append(sample)
            prev_t = now
            self.stop_event.wait(1.0)


def listen_overflows() -> int | None:
    """Connections the kernel dropped because a listen queue was full (macOS and
    BSD `netstat -s`). macOS caps backlogs at kern.ipc.somaxconn (128 by default),
    so drops here are a property of the test machine, not of the server."""
    try:
        text = subprocess.run(["netstat", "-s", "-p", "tcp"], capture_output=True, text=True, timeout=2).stdout
    except Exception:
        return None
    m = re.search(r"(\d+) listen queue overflow", text)
    return int(m.group(1)) if m else None


def stack_summary(workdir: Path, via_apache: bool) -> dict:
    a = stack.load_state(workdir)["args"]
    return {"go_api": Path(a.get("go_api", "api")).name, "node_gate_wait_ms": a.get("node_gate_wait_ms"),
            "apache_variant": (a.get("apache_variant") or "default") if via_apache else None}


def apache_status() -> dict:
    """Busy and idle workers from mod_status; unreachable when every worker is taken."""
    try:
        with stack.OPENER.open(f"http://127.0.0.1:{stack.PORTS['apache_status']}/server-status?auto", timeout=0.5) as r:
            text = r.read().decode()
    except Exception:
        return {"up": False}
    out = {"up": True}
    for line in text.splitlines():
        key, _, value = line.partition(": ")
        if key in ("BusyWorkers", "IdleWorkers"):
            out[key.lower()] = int(value)
    return out


def get(url: str, timeout: float = 2) -> str:
    with stack.OPENER.open(url, timeout=timeout) as r:
        return r.read().decode()


def do_action(action: dict, workdir: Path, args, t0: float, log: list) -> None:
    kind = action["do"]
    stamp = {"t": round(time.time() - t0, 1), "do": kind, **{k: v for k, v in action.items() if k not in ("do", "at_s")}}
    if kind == "mongo_delay":
        stack.fault(stack.load_state(workdir), "mongo", delay_ms=int(action["ms"]))
    elif kind == "mongo_down":
        stack.fault(stack.load_state(workdir), "mongo", down=1 if action["on"] else 0)
    elif kind == "flask_delay":
        stack.fault(stack.load_state(workdir), "flask", delay_ms=int(action["ms"]))
    elif kind.split(":")[0] in ("start", "stop", "restart"):
        verb, component = kind.split(":")
        started = time.time()
        stack_cmd(args, verb, component)
        stamp["took_s"] = round(time.time() - started, 2)
    elif kind == "writes":
        # The identity check runs here, in the main thread: a refusal inside the
        # writer's thread would end only that thread and the run would go on.
        client = mongo_client(f"mongodb://127.0.0.1:{stack.PORTS['mongo']}/?directConnection=true", workdir,
                              serverSelectionTimeoutMS=3000)
        stack.check_mongo_identity(client, workdir)
        threading.Thread(target=writer, args=(action, client[stack.DB], t0, log), daemon=True).start()
    elif kind == "invalidate":
        threading.Thread(target=invalidator, args=(action, workdir, t0, log), daemon=True).start()
    else:
        raise SystemExit(f"unknown action {kind}")
    log.append(stamp)


def stack_cmd(args, verb: str, component: str) -> None:
    subprocess.run([sys.executable, str(HERE / "stack.py"), verb, component, "--workdir", str(args.workdir)], check=True,
                   stdout=subprocess.DEVNULL)


def writer(action: dict, db, t0: float, log: list) -> None:
    """Edit one event a second and publish a new one every N seconds; time until it is listed.
    db is the stack's database, on a server whose identity the caller checked."""
    ids =[d["_id"] for d in db.demonstrations.find({}, {"_id": 1}).limit(200)]
    end = t0 + action["until_s"]
    n = 0
    next_publish = time.time()
    visibility = []
    while time.time() < end:
        n += 1
        db.demonstrations.update_one({"_id": ids[n % len(ids)]},
                                     {"$set": {"description": f"Muokattu kuormituksen aikana {n}.", "updated_at": datetime.now(timezone.utc)}})
        if time.time() >= next_publish:
            next_publish += action["publish_every_s"]
            title = f"Uusi kuormitustapahtuma {n}"
            tomorrow = (datetime.now(timezone(timedelta(hours=2))) + timedelta(days=1)).date().isoformat()
            new_id = ObjectId()
            published = time.time()
            db.demonstrations.insert_one({"_id": new_id, "approved": True, "rejected": False, "hide": False, "cancelled": False,
                                          "title": title, "date": tomorrow, "start_time": "12:00", "city": "Helsinki",
                                          "slug": f"uusi-kuormitus-{n}", "running_number": 900000 + n, "tags": ["ilmasto"],
                                          "updated_at": datetime.now(timezone.utc), "created_at": datetime.now(timezone.utc)})
            threading.Thread(target=watch_visible, args=(str(new_id), title, published, t0, visibility), daemon=True).start()
        time.sleep(1.0 / action["edit_per_s"])
    time.sleep(40)
    log.append({"t": round(time.time() - t0, 1), "do": "writes_done", "edits": n, "publish_visibility_s": sorted(visibility)})


def watch_visible(new_id: str, title: str, published: float, t0: float, out: list) -> None:
    """Poll the Go listing until the new event appears (or 60 s pass)."""
    url = f"http://127.0.0.1:{stack.PORTS['go']}/api/demonstrations?per_page=20&page=1&search={urllib.request.quote(title)}"
    while time.time() - published < 60:
        try:
            if new_id in get(url):
                out.append(round(time.time() - published, 1))
                return
        except Exception:
            pass
        time.sleep(0.5)
    out.append(None)


def invalidator(action: dict, workdir: Path, t0: float, log: list) -> None:
    data = json.loads(stack.paths(workdir)["data"].read_text())
    end = t0 + action["until_s"]
    ok = bad = 0
    while time.time() < end:
        body = json.dumps({"id": data["detail_id"][0]}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{stack.PORTS['go']}/internal/cache/demonstration", data=body, method="POST",
                                     headers={"X-Cache-Token": stack.INVALIDATE_TOKEN, "Content-Type": "application/json"})
        try:
            with stack.OPENER.open(req, timeout=2) as r:
                ok += r.status < 300
                bad += r.status >= 300
        except Exception:
            bad += 1
        time.sleep(action["every_s"])
    log.append({"t": round(time.time() - t0, 1), "do": "invalidate_done", "ok": ok, "failed": bad})


def flush_redis(workdir: Path) -> None:
    """Empty the stack's Redis, after checking that the server on its port is
    the one the stack started."""
    stack.check_redis_identity(workdir)
    with socket.create_connection(("127.0.0.1", stack.PORTS["redis"]), timeout=2) as s:
        s.sendall(b"FLUSHALL\r\n")
        s.recv(64)


def analyse(result: dict, samples: list, actions: list, scenario: dict) -> dict:
    """Per-stage figures, the first degraded stage and the recovery time."""
    timeline = [r for r in result.get("timeline", [])]
    by_t: dict[int, dict] = {}
    for row in timeline:
        acc = by_t.setdefault(row["t"], {"ess_ok": 0, "ess_bad": 0, "ess_p95": 0.0, "sent": 0, "ok": 0, "bad": 0})
        for k in ("ess_ok", "ess_bad", "sent", "ok", "bad"):
            acc[k] += row[k]
        acc["ess_p95"] = max(acc["ess_p95"], row["ess_p95"])
    seconds = sorted(by_t)

    def healthy(t: int) -> bool:
        r = by_t[t]
        n = r["ess_ok"] + r["ess_bad"]
        return n == 0 or (r["ess_bad"] / n <= ESSENTIAL_FAIL_BUDGET and r["ess_p95"] <= ESSENTIAL_P95_BUDGET_MS)

    out: dict = {"unhealthy_seconds": [t for t in seconds if not healthy(t)]}
    # Stages of the first stream (ramps).
    stages = scenario["streams"][0]["stages"]
    start = 0.0
    out["stages"] = []
    for st in stages:
        ts = [t for t in seconds if start + 3 <= t < start + st["duration_s"]]  # skip 3 s of transition
        start += st["duration_s"]
        if not ts:
            continue
        ess_ok = sum(by_t[t]["ess_ok"] for t in ts)
        ess_bad = sum(by_t[t]["ess_bad"] for t in ts)
        cpu: dict[str, list] = {}
        for s in samples:
            if ts[0] <= s["t"] <= ts[-1] + 1:
                for k, v in s["cpu_pct"].items():
                    cpu.setdefault(k, []).append(v)
        out["stages"].append({
            "rate": st["to"], "seconds": len(ts),
            "ok_per_s": round(sum(by_t[t]["ok"] for t in ts) / len(ts), 1),
            "essential_ok_per_s": round(ess_ok / len(ts), 1),
            "essential_fail_rate": round(ess_bad / max(1, ess_ok + ess_bad), 4),
            "essential_p95_ms_worst_second": max(by_t[t]["ess_p95"] for t in ts),
            "essential_p95_ms_median_second": sorted(by_t[t]["ess_p95"] for t in ts)[len(ts) // 2],
            "cpu_pct_mean": {k: round(sum(v) / len(v)) for k, v in cpu.items()},
            "healthy": all(healthy(t) for t in ts)})
    first_bad = next((s for s in out["stages"] if not s["healthy"]), None)
    out["first_degraded_stage_rate"] = first_bad["rate"] if first_bad else None
    rec = [a for a in actions if a.get("recovery")]
    if rec:
        t_clear = rec[-1]["t"]
        after = [t for t in seconds if t >= t_clear]
        recovered = None
        for i, t in enumerate(after):
            window = after[i:i + 10]
            if len(window) == 10 and all(healthy(x) for x in window):
                recovered = t
                break
        out["fault_cleared_at_s"] = t_clear
        out["recovery_s"] = None if recovered is None else round(recovered - t_clear, 1)
    fault_from = next((a["t"] for a in actions if a["do"] not in ("writes", "invalidate", "writes_done", "invalidate_done")), None)
    if fault_from is not None:
        during = [t for t in seconds if fault_from <= t < (rec[-1]["t"] if rec else 1e9)]
        n_ok = sum(by_t[t]["ess_ok"] for t in during)
        n_bad = sum(by_t[t]["ess_bad"] for t in during)
        out["essential_success_during_fault"] = round(n_ok / max(1, n_ok + n_bad), 4)
    peaks: dict = {}
    for s in samples:
        for k, v in s["cpu_pct"].items():
            peaks.setdefault("cpu_pct_max", {})[k] = max(peaks.get("cpu_pct_max", {}).get(k, 0), v)
        for k, v in s["rss_mb"].items():
            peaks.setdefault("rss_mb_max", {})[k] = max(peaks.get("rss_mb_max", {}).get(k, 0), v)
        m = s.get("mongo", {})
        if "ops_per_s" in m:
            peaks["mongo_ops_per_s_max"] = max(peaks.get("mongo_ops_per_s_max", 0), m["ops_per_s"])
            peaks["mongo_connections_max"] = max(peaks.get("mongo_connections_max", 0), m["connections"])
            peaks["mongo_queued_max"] = max(peaks.get("mongo_queued_max", 0), m["queued"])
        ap = s.get("apache")
        if ap is not None:
            if ap.get("up"):
                peaks["apache_busy_workers_max"] = max(peaks.get("apache_busy_workers_max", 0), ap.get("busyworkers", 0))
            else:
                peaks["apache_status_unreachable_s"] = peaks.get("apache_status_unreachable_s", 0) + 1
        r = s.get("redis", {})
        if "ops_per_s" in r:
            peaks["redis_ops_per_s_max"] = max(peaks.get("redis_ops_per_s_max", 0), r["ops_per_s"])
    overflows = [s["listen_overflows"] for s in samples if "listen_overflows" in s]
    if overflows:
        peaks["listen_queue_overflows"] = overflows[-1] - overflows[0]
    loads = [s["load1"] for s in samples if "load1" in s]
    if loads:
        peaks["host_load1_mean"] = round(sum(loads) / len(loads), 1)
        peaks["host_load1_max"] = max(loads)
    out["resources"] = peaks
    return out


def hardware() -> dict:
    def sysctl(name: str) -> str:
        return subprocess.run(["sysctl", "-n", name], capture_output=True, text=True).stdout.strip()
    return {"machine": platform.machine(), "os": f"{platform.system()} {platform.release()}",
            "cpu": sysctl("machdep.cpu.brand_string"), "cores": sysctl("hw.ncpu"),
            "memory_gb": round(int(sysctl("hw.memsize") or 0) / 2**30)}


def bench_lock(path: str):
    """Hold the shared timing lock (flock, as lockf(1) takes it) so timing runs on one machine queue."""
    if not path:
        return None
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    fcntl.flock(fd, fcntl.LOCK_EX)
    return fd


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--scenario", required=True, action="append")
    parser.add_argument("--config", default=os.environ.get("LOAD_SCENARIOS") or str(HERE / "scenarios.example.json"))
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--cookie-share", type=float, default=-1)
    parser.add_argument("--label", default="")
    parser.add_argument("--settle", type=float, default=5, help="seconds of quiet before each scenario")
    parser.add_argument("--lock", default=os.environ.get("PERF_BENCH_LOCK", ""),
                        help="lock file shared by timing runs on this machine (flock, as lockf(1) takes it); empty disables")
    parser.add_argument("--lock-yield", type=float, default=10,
                        help="seconds to wait outside the lock before each scenario, so other timing runs get a turn")
    parser.add_argument("--via-apache", action="store_true",
                        help="send traffic through the local Apache front (stack.py start apache) instead of to each process")
    args = parser.parse_args()
    args.workdir = stack.outside_repo(args.workdir, "--workdir")
    args.out = stack.outside_repo(args.out, "--out")
    check_scenario_names(args.scenario)
    prepare_out(args.out)
    cfg = json.loads(Path(args.config).read_text())
    state = stack.load_state(args.workdir)
    loadgen = state["args"]["loadgen"]
    data_path = stack.paths(args.workdir)["data"]
    data = json.loads(data_path.read_text())
    home = get(f"http://127.0.0.1:{stack.PORTS['node']}/")
    data["app_asset"] = sorted(set(re.findall(r"/app-assets/([^\"']+\.(?:js|css))", home))) or ["missing.js"]
    run_data = args.workdir / "run-data.json"
    stack.write_private(run_data, json.dumps(data))
    for name in args.scenario:
        sc = cfg["scenarios"][name]
        # Give waiting timing runs their turn: flock is not fair, so taking the
        # lock again at once after releasing it would starve them.
        if args.lock:
            time.sleep(args.lock_yield)
        load_before = round(os.getloadavg()[0], 1)
        lock_wait = time.time()
        lock_fd = bench_lock(args.lock)
        lock_wait = round(time.time() - lock_wait, 1)
        for step in sc.get("prepare", []):
            verb, component = step.split(":")
            if verb == "flush":
                flush_redis(args.workdir)
            else:
                stack_cmd(args, verb, component)
        for which in ("mongo", "flask"):
            stack.fault(state, which, delay_ms=0, down=0)
        time.sleep(args.settle)
        suffix = f"-cookie{int(args.cookie_share * 100)}" if args.cookie_share >= 0 else ""
        # loadgen writes this file itself, so its name is checked here first.
        raw_out = check_result_path(args.out / f"{name}{suffix}.loadgen.json", args.out)
        cmd = [loadgen, "run", "-config", args.config, "-scenario", name, "-data", str(run_data), "-out", str(raw_out),
               "-label", args.label, "-cookie-share", str(args.cookie_share)]
        if args.via_apache:
            site, api = f"http://127.0.0.1:{stack.PORTS['apache_site']}", f"http://127.0.0.1:{stack.PORTS['apache_api']}"
            cmd += ["-upstream", f"node={site}", "-upstream", f"flask={site}", "-upstream", f"go={api}"]
        else:
            cmd += ["-upstream", f"flask=unix:{stack.paths(args.workdir)['flask_sock']}"]
        t0 = time.time() + 0.2  # loadgen schedules from its start + 200 ms
        sampler = Sampler(args.workdir, t0)
        sampler.start()
        proc = subprocess.Popen(cmd)
        actions_log: list = []
        for action in sorted(sc.get("actions", []), key=lambda a: a["at_s"]):
            delay = t0 + action["at_s"] - time.time()
            if delay > 0:
                time.sleep(delay)
            do_action(action, args.workdir, args, t0, actions_log)
        proc.wait()
        time.sleep(1)
        sampler.stop_event.set()
        sampler.join()
        if lock_fd is not None:
            os.close(lock_fd)
        result = json.loads(raw_out.read_text())
        summary = analyse(result, sampler.samples, actions_log, sc)
        record = {"scenario": name, "description": sc["description"], "label": args.label,
                  "via_apache": args.via_apache, "stack": stack_summary(args.workdir, args.via_apache),
                  "cookie_share": args.cookie_share if args.cookie_share >= 0 else None,
                  "hardware": hardware(), "host": {"load1_before": load_before, "lock_wait_s": lock_wait},
                  "actions": actions_log, "analysis": summary,
                  "classes": result["classes"], "families": result["families"],
                  "loadgen": {k: result[k] for k in ("config_sha256", "seed", "started_at", "elapsed_s", "planned_requests",
                                                      "client_overflow", "max_inflight_seen")},
                  "samples": sampler.samples}
        write_result(args.out / f"{name}{suffix}.run.json", args.out, json.dumps(record, indent=1))
        print(json.dumps({"scenario": name, "first_degraded_stage_rate": summary.get("first_degraded_stage_rate"),
                          "recovery_s": summary.get("recovery_s"),
                          "essential_success_during_fault": summary.get("essential_success_during_fault"),
                          "resources": summary["resources"]}))


if __name__ == "__main__":
    main()
