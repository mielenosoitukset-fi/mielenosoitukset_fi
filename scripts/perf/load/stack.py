"""Start and control a local copy of the public stack for load tests.

The processes follow the deployment's shape (deploy/): one Node host, one Go
API with its Redis response cache, Flask under Gunicorn (eventlet) on a Unix
socket, MongoDB and Redis, and optionally an Apache front. Go and Flask
reach MongoDB, and Node reaches Flask, through `loadgen proxy` so a run can add
latency or cut a dependency. Everything listens on loopback or in the work
directory; nothing here talks to production.

Process settings (extra Gunicorn arguments, extra Go API environment, MongoDB
cache, seed size, Apache settings and variants) come from a JSON profile given
with --profile or LOAD_PROFILE.
Without one, small neutral defaults apply. A profile that matches production is
kept outside the repository.

    python scripts/perf/load/stack.py up --workdir /tmp/moso-load [--profile profile.json]
    python scripts/perf/load/stack.py restart go --workdir /tmp/moso-load
    python scripts/perf/load/stack.py down --workdir /tmp/moso-load

Tools come from flags or environment: --loadgen (built from loadgen/), --go-api
(built from go-api/), --python (a venv with requirements.txt + gunicorn +
eventlet), mongod and redis-server on PATH or given with --mongod/--redis-server.
"""

from __future__ import annotations

import argparse
import json
import os
import secrets
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PORTS = {"mongo": 37117, "mongo_proxy": 37118, "mongo_control": 37199, "flask_control": 37198,
         "redis": 36379, "go": 38091, "node": 38090,
         "apache_site": 38080, "apache_api": 38081, "apache_status": 38082}
DB = "moso_load"
INVALIDATE_TOKEN = "local-load-test-only"


def paths(workdir: Path) -> dict:
    return {"state": workdir / "state.json", "flask_sock": workdir / "flask.sock",
            "flask_proxy_sock": workdir / "flask-proxy.sock", "config": workdir / "flask-config.yaml",
            "data": workdir / "data.json", "logs": workdir / "logs"}


def outside_repo(path: Path, what: str) -> Path:
    """Stack state, database files and results never land inside a git work tree.

    Comparing path strings misses a letter-case variant of this checkout (the
    macOS file system ignores case) and every other checkout or worktree, so git
    itself is asked about the nearest directory that exists. Without an answer
    from git the path is refused.
    """
    path = path.resolve()
    if path == REPO or REPO in path.parents:
        raise SystemExit(f"{what} {path} is inside the repository: use a directory outside it")
    probe = path
    while not probe.is_dir():
        probe = probe.parent
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["LC_ALL"] = "C"
    try:
        found = subprocess.run(["git", "-C", str(probe), "rev-parse", "--git-dir"], env=env,
                               capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(f"{what} {path}: cannot ask git whether it is inside a work tree ({exc})") from exc
    if found.returncode == 0:
        raise SystemExit(f"{what} {path} is inside a git repository or work tree: use a directory outside it")
    if "not a git repository" not in found.stderr:
        raise SystemExit(f"{what} {path}: git could not say whether it is inside a work tree: "
                         f"{found.stderr.strip()[:200]}")
    return path


def load_state(workdir: Path) -> dict:
    p = paths(workdir)["state"]
    state = json.loads(p.read_text()) if p.exists() else {}
    state.setdefault("procs", {})
    state.setdefault("args", {})
    state.setdefault("started", {})
    return state


def save_state(workdir: Path, state: dict) -> None:
    # The state holds the fault proxies' control token: owner-only.
    fd = os.open(paths(workdir)["state"], os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(json.dumps(state, indent=1))


def fault(state: dict, which: str, **params) -> dict:
    """Change a fault proxy (which = "mongo" or "flask"): delay_ms=N, down=0|1.

    The proxy accepts changes only as POST with the stack's control token, so a
    web page open on this machine cannot switch faults on."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(f"http://127.0.0.1:{PORTS[which + '_control']}/fault?{query}", method="POST",
                                 headers={"X-Fault-Token": state["args"]["control_token"]})
    with urllib.request.urlopen(req, timeout=2) as r:
        return json.loads(r.read())


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def wait_http(url: str, seconds: float = 30, any_status: bool = False) -> None:
    """Wait until url answers below 500, or with any HTTP status if any_status.

    A restart during a fault scenario uses any_status: /health also checks
    MongoDB, which the scenario may have made slower than the check's timeout,
    and the question is only whether the process serves again."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as r:
                if r.status < 500:
                    return
        except urllib.error.HTTPError:
            if any_status:
                return
            time.sleep(0.2)
        except Exception:
            time.sleep(0.2)
    raise SystemExit(f"timed out waiting for {url}")


def wait_file(path: Path, seconds: float = 60) -> None:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if path.exists():
            return
        time.sleep(0.2)
    raise SystemExit(f"timed out waiting for {path}")


def spawn(workdir: Path, name: str, cmd: list[str], env: dict | None = None, cwd: Path | None = None) -> int:
    logs = paths(workdir)["logs"]
    logs.mkdir(parents=True, exist_ok=True)
    log = open(logs / f"{name}.log", "ab")
    full_env = {**os.environ, **(env or {})}
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=full_env, cwd=str(cwd or REPO),
                            start_new_session=True)
    return proc.pid


def record(state: dict, name: str, pid: int) -> None:
    state["procs"][name] = pid
    state["started"][name] = process_start(pid)


def process_start(pid: int) -> str | None:
    """The process's start time as ps reports it, or None if it is gone."""
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return out.stdout.strip() or None


def stop_pid(pid: int, started: str | None, grace: float = 10) -> None:
    """Stop a process group the stack started. A recorded start time that no
    longer matches means the ID now belongs to another process: leave it."""
    if not alive(pid):
        return
    if started is None or process_start(pid) != started:
        print(f"not stopping pid {pid}: it is not the process this stack started (stale state)", file=sys.stderr)
        return
    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        os.kill(pid, signal.SIGTERM)
    deadline = time.time() + grace
    while time.time() < deadline and alive(pid):
        time.sleep(0.1)
    if alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass


def flask_config(workdir: Path) -> str:
    return "\n".join([
        'SECRET_KEY: "local-load-test-only"',
        f'MONGO_URI: "mongodb://127.0.0.1:{PORTS["mongo_proxy"]}/?directConnection=true"',
        f'MONGO_DBNAME: "{DB}"',
        "DEBUG: false",
        "ENFORCE_RATELIMIT: true",
        "ENABLE_CHAT: false",
        "ENABLE_EMAIL_WORKER: false",
        "ENABLE_PANIC_THREAD: false",
        "ENABLE_BACKGROUND_JOBS: false",
        'SERVER_NAME: "127.0.0.1"',
        'PREFERRED_URL_SCHEME: "http"',
        'CDN_BASE_URL: "http://127.0.0.1"',
        "MAIL:",
        '  SERVER: "127.0.0.1"',
        "  PORT: 1",
        "  USE_TLS: false",
        '  DEFAULT_SENDER: "load@example.test"',
        "S3:",
        '  ACCESS_KEY: "none"',
        '  SECRET_KEY: "none"',
        '  ENDPOINT_URI: "http://127.0.0.1:1"',
        "BABEL:",
        '  DEFAULT_LOCALE: "fi"',
        "  SUPPORTED_LOCALES: [fi, en]",
        "  PUBLIC_LOCALES: [fi]",
        "  LANGUAGES: {fi: Suomi, en: English}",
        "",
    ])


APACHE_MODULES = ["mpm_event", "unixd", "authz_core", "log_config", "proxy", "proxy_http", "rewrite", "headers",
                  "status"]

# Defaults when no profile is given. A profile may set "gunicorn_args" (a list
# added to the Gunicorn command), "go_env" (extra environment for the Go API),
# "mongo_cache_gb", "seed" ({"demonstrations", "organizations"})
# and "apache" ({"global": [directives], "variants": {name: {"global": [...],
# "flask": " ProxyPass parameters"}}}). The built-in "default" variant proxies
# the catch-all to Flask without pool or timeout parameters.
DEFAULT_PROFILE = {
    "mongo_cache_gb": 1,
    "apache": {"global": [], "variants": {"default": {"global": [], "flask": ""}}},
}


def load_profile(path: str | None) -> dict:
    profile = json.loads(json.dumps(DEFAULT_PROFILE))
    if path:
        given = json.loads(Path(path).read_text())
        apache = {**profile["apache"], **given.get("apache", {})}
        profile.update(given)
        profile["apache"] = apache
    return profile


def apache_config(workdir: Path, variant: str, httpd_root: str, apache: dict) -> str:
    """An Apache front: the event MPM, the profile's global directives, the
    repository's React routing include and the catch-all to the Flask socket."""
    p = paths(workdir)
    routing = (REPO / "deploy/apache/react-ssr-routing.conf").read_text()
    routing = routing.replace("127.0.0.1:8090", f"127.0.0.1:{PORTS['node']}").replace(
        "127.0.0.1:8091", f"127.0.0.1:{PORTS['go']}")
    (workdir / "apache-routing.conf").write_text(routing)
    variants = apache.get("variants", {})
    if variant not in variants:
        raise SystemExit(f"unknown Apache variant {variant!r}; the profile has {sorted(variants)}")
    v = variants[variant]
    logs = p["logs"]
    mods = "\n".join(f"LoadModule {m}_module {httpd_root}/mod_{m}.so" for m in APACHE_MODULES)
    return "\n".join([
        f'ServerRoot "{workdir}"', f'PidFile "{workdir}/httpd.pid"', f'DefaultRuntimeDir "{workdir}"',
        f'Mutex file:{workdir} default', mods,
        "ServerName 127.0.0.1",
        f"Listen 127.0.0.1:{PORTS['apache_site']}", f"Listen 127.0.0.1:{PORTS['apache_api']}",
        f"Listen 127.0.0.1:{PORTS['apache_status']}",
        f'ErrorLog "{logs}/apache_error.log"', "LogLevel warn",
        'LogFormat "%a %t \\"%r\\" %>s %B %D" short', f'CustomLog "{logs}/apache_access.log" short',
        *apache.get("global", []), "ExtendedStatus On", *v.get("global", []),
        f"<VirtualHost 127.0.0.1:{PORTS['apache_site']}>",
        f'  Include "{workdir}/apache-routing.conf"',
        f'  ProxyPass "/" "unix:{p["flask_proxy_sock"]}|http://localhost/"{v.get("flask", "")}',
        '  ProxyPassReverse "/" "http://localhost/"',
        "</VirtualHost>",
        f"<VirtualHost 127.0.0.1:{PORTS['apache_api']}>",
        "  ProxyPreserveHost On",
        f'  ProxyPass "/" "http://127.0.0.1:{PORTS["go"]}/"',
        "</VirtualHost>",
        f"<VirtualHost 127.0.0.1:{PORTS['apache_status']}>",
        "  <Location /server-status>", "    SetHandler server-status", "  </Location>",
        "</VirtualHost>", ""])


def start(component: str, workdir: Path, state: dict) -> None:
    a = state["args"]
    p = paths(workdir)
    if component == "mongo":
        dbpath = workdir / "mongo-data"
        dbpath.mkdir(parents=True, exist_ok=True)
        # The dataset is far smaller than any realistic cache, so it stays in memory either way.
        record(state, "mongo", spawn(workdir, "mongo", [a["mongod"], "--dbpath", str(dbpath), "--port", str(PORTS["mongo"]),
                                                  "--bind_ip", "127.0.0.1", "--wiredTigerCacheSizeGB", str(a["profile"]["mongo_cache_gb"]),
                                                  "--setParameter", "enableTestCommands=1"]))
        time.sleep(1.5)
    elif component == "mongo_proxy":
        record(state, "mongo_proxy", spawn(workdir, "mongo_proxy", [a["loadgen"], "proxy", "-listen", f"tcp:127.0.0.1:{PORTS['mongo_proxy']}",
                                                              "-upstream", f"tcp:127.0.0.1:{PORTS['mongo']}",
                                                              "-control", f"127.0.0.1:{PORTS['mongo_control']}"],
                                          env={"LOADGEN_CONTROL_TOKEN": a["control_token"]}))
        wait_http(f"http://127.0.0.1:{PORTS['mongo_control']}/fault", 10)
    elif component == "redis":
        record(state, "redis", spawn(workdir, "redis", [a["redis_server"], "--port", str(PORTS["redis"]), "--bind", "127.0.0.1",
                                                  "--save", "", "--appendonly", "no"]))
        time.sleep(0.5)
    elif component == "flask":
        p["config"].write_text(flask_config(workdir))
        if p["flask_sock"].exists():
            p["flask_sock"].unlink()
        # Migrations run once before the workers start; several workers racing on
        # a fresh database collide on the migration records.
        subprocess.run([a["python"], "-c", "from mielenosoitukset_fi.app import create_app; create_app()"],
                       env={**os.environ, "CONFIG_YAML_PATH": str(p["config"])}, cwd=str(REPO), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        record(state, "flask", spawn(workdir, "flask", [a["python"], "-m", "gunicorn", "-k", "eventlet", *a["profile"].get("gunicorn_args", []),
                                                  "--bind", f"unix:{p['flask_sock']}", "run:app"],
                               env={"CONFIG_YAML_PATH": str(p["config"])}))
        wait_file(p["flask_sock"], 120)
    elif component == "flask_proxy":
        record(state, "flask_proxy", spawn(workdir, "flask_proxy", [a["loadgen"], "proxy", "-listen", f"unix:{p['flask_proxy_sock']}",
                                                              "-upstream", f"unix:{p['flask_sock']}",
                                                              "-control", f"127.0.0.1:{PORTS['flask_control']}"],
                                          env={"LOADGEN_CONTROL_TOKEN": a["control_token"]}))
        wait_http(f"http://127.0.0.1:{PORTS['flask_control']}/fault", 10)
    elif component == "go":
        env = {"MONGODB_URI": f"mongodb://127.0.0.1:{PORTS['mongo_proxy']}/?directConnection=true", "MONGODB_DATABASE": DB,
               "API_ADDR": f"127.0.0.1:{PORTS['go']}", "PUBLIC_REDIS_URL": f"redis://127.0.0.1:{PORTS['redis']}/0",
               "PUBLIC_CACHE_INVALIDATE_TOKEN": INVALIDATE_TOKEN, "SITE_ANALYTICS_ENABLED": "true"}
        env.update({k: str(v) for k, v in a["profile"].get("go_env", {}).items()})
        record(state, "go", spawn(workdir, "go", [a["go_api"]], env=env, cwd=workdir))
        wait_http(f"http://127.0.0.1:{PORTS['go']}/health", 30, any_status=True)
    elif component == "node":
        env = {"NODE_ENV": "production", "APP_ORIGIN": f"http://127.0.0.1:{PORTS['node']}",
               "PUBLIC_API_BASE": f"http://127.0.0.1:{PORTS['go']}/api", "PUBLIC_API_LOCAL": f"http://127.0.0.1:{PORTS['go']}/api",
               "APP_ADDR": "127.0.0.1", "APP_PORT": str(PORTS["node"]), "SESSION_URL": "http://127.0.0.1/api/session",
               "FLASK_SOCKET_PATH": str(p["flask_proxy_sock"]), "APP_BUILD_SHA": "load-test",
               "PUBLIC_LOCKDOWN_OVERRIDE_FILE": str(workdir / "lockdown-override")}
        if a.get("node_gate_wait_ms") is not None:
            # A very large budget reproduces the old gate, where every request
            # awaited the pending status read.
            env["PUBLIC_GATE_WAIT_MS"] = str(a["node_gate_wait_ms"])
        record(state, "node", spawn(workdir, "node", [a["node"], "frontend/server.mjs"], env=env))
        wait_http(f"http://127.0.0.1:{PORTS['node']}/health", 30, any_status=True)
    elif component == "apache":
        conf = workdir / "httpd.conf"
        conf.write_text(apache_config(workdir, a.get("apache_variant") or "default", a.get("httpd_modules", "/usr/libexec/apache2"),
                                      a["profile"]["apache"]))
        record(state, "apache", spawn(workdir, "apache", [a.get("httpd", "/usr/sbin/httpd"), "-f", str(conf), "-DFOREGROUND"]))
        wait_http(f"http://127.0.0.1:{PORTS['apache_status']}/server-status?auto", 15)
    else:
        raise SystemExit(f"unknown component {component}")
    save_state(workdir, state)


ORDER = ["mongo", "mongo_proxy", "redis", "flask", "flask_proxy", "go", "node"]


def stop(component: str, workdir: Path, state: dict) -> None:
    pid = state["procs"].pop(component, None)
    started = state["started"].pop(component, None)
    if pid:
        stop_pid(pid, started)
    save_state(workdir, state)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["up", "down", "start", "stop", "restart", "status", "seed"])
    parser.add_argument("component", nargs="?")
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--loadgen", default=os.environ.get("LOADGEN", "loadgen"))
    parser.add_argument("--go-api", default=os.environ.get("GO_API_BIN"),
                        help="Go API binary; on start/restart it replaces the one recorded at 'up'")
    parser.add_argument("--apache-variant", default=None,
                        help="Apache variant from the profile; on start/restart it replaces the recorded one")
    parser.add_argument("--profile", default=os.environ.get("LOAD_PROFILE"),
                        help="JSON sizing profile (read at 'up'); see DEFAULT_PROFILE")
    parser.add_argument("--node-gate-wait-ms", type=int, default=None,
                        help="PUBLIC_GATE_WAIT_MS for the Node host; on start/restart it replaces the recorded value")
    parser.add_argument("--python", default=os.environ.get("LOAD_PYTHON", sys.executable))
    parser.add_argument("--node", default=shutil.which("node") or "node")
    parser.add_argument("--mongod", default=shutil.which("mongod") or "mongod")
    parser.add_argument("--redis-server", default=shutil.which("redis-server") or "redis-server")
    args = parser.parse_args()
    workdir = outside_repo(args.workdir, "--workdir")
    workdir.mkdir(parents=True, exist_ok=True)
    state = load_state(workdir)
    if args.command == "up":
        state["args"] = {"profile": load_profile(args.profile), "loadgen": args.loadgen, "go_api": args.go_api or "api", "python": args.python, "node": args.node,
                         "mongod": args.mongod, "redis_server": args.redis_server,
                         "node_gate_wait_ms": args.node_gate_wait_ms, "control_token": secrets.token_urlsafe(24)}
        save_state(workdir, state)
        for c in ORDER[:3]:
            start(c, workdir, state)
        seed(workdir, state)
        for c in ORDER[3:]:
            start(c, workdir, state)
        print(json.dumps({"up": state["procs"], "ports": PORTS, "data": str(paths(workdir)["data"])}))
    elif args.command == "seed":
        seed(workdir, state)
    elif args.command == "down":
        for c in ["apache", *reversed(ORDER)]:
            stop(c, workdir, state)
    elif args.command in ("start", "restart") and (args.go_api or args.node_gate_wait_ms is not None or args.apache_variant):
        if args.apache_variant:
            state["args"]["apache_variant"] = args.apache_variant
        if args.go_api:
            state["args"]["go_api"] = args.go_api
        if args.node_gate_wait_ms is not None:
            state["args"]["node_gate_wait_ms"] = args.node_gate_wait_ms
        if args.command == "restart":
            stop(args.component, workdir, state)
        start(args.component, workdir, state)
    elif args.command == "start":
        start(args.component, workdir, state)
    elif args.command == "stop":
        stop(args.component, workdir, state)
    elif args.command == "restart":
        stop(args.component, workdir, state)
        start(args.component, workdir, state)
    elif args.command == "status":
        print(json.dumps({k: {"pid": v, "alive": alive(v)} for k, v in state["procs"].items()}))


def seed(workdir: Path, state: dict) -> None:
    size = state["args"]["profile"].get("seed", {})
    counts = [f"--{k}={int(size[k])}" for k in ("demonstrations", "organizations") if k in size]
    subprocess.run([state["args"]["python"], str(REPO / "scripts/perf/load/seed.py"),
                    "--uri", f"mongodb://127.0.0.1:{PORTS['mongo']}/?directConnection=true", "--db", DB,
                    "--data-out", str(paths(workdir)["data"]), *counts], check=True)


if __name__ == "__main__":
    main()
