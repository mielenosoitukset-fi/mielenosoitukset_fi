"""Start and control a local copy of the public stack for load tests.

Processes mirror production's shape (see docs/performance/velocity/resilience.md):
one Node host, one Go API (MongoDB pool 20, Redis response cache), Flask under
Gunicorn with five eventlet workers on a Unix socket, MongoDB and Redis. Go and
Flask reach MongoDB, and Node reaches Flask, through `loadgen proxy` so a run can
add latency or cut a dependency. Everything listens on loopback or in the work
directory; nothing here talks to production.

    python scripts/perf/load/stack.py up --workdir /tmp/moso-load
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


def load_state(workdir: Path) -> dict:
    p = paths(workdir)["state"]
    return json.loads(p.read_text()) if p.exists() else {"procs": {}, "args": {}}


def save_state(workdir: Path, state: dict) -> None:
    paths(workdir)["state"].write_text(json.dumps(state, indent=1))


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


def stop_pid(pid: int, grace: float = 10) -> None:
    if not alive(pid):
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

# "default" proxies the catch-all to Flask without pool or timeout parameters,
# so the global Timeout applies. "bulkhead" allows at most `max` Flask
# connections per Apache child, waits briefly for one (`acquire`), sets a
# backend timeout and retries one second after a connection error.
APACHE_VARIANTS = {
    "default": {"global": [], "flask": ""},
    "bulkhead": {"global": ["ProxyTimeout 60"], "flask": " max=8 acquire=500 timeout=60 retry=1"},
}


def apache_config(workdir: Path, variant: str, httpd_root: str) -> str:
    """An Apache front: the event MPM with its compiled-in worker defaults,
    Debian's packaged timeouts, the repository's React routing include and the
    catch-all to the Flask socket."""
    p = paths(workdir)
    routing = (REPO / "deploy/apache/react-ssr-routing.conf").read_text()
    routing = routing.replace("127.0.0.1:8090", f"127.0.0.1:{PORTS['node']}").replace(
        "127.0.0.1:8091", f"127.0.0.1:{PORTS['go']}")
    (workdir / "apache-routing.conf").write_text(routing)
    v = APACHE_VARIANTS[variant]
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
        "Timeout 300", "KeepAlive On", "KeepAliveTimeout 5", "MaxKeepAliveRequests 100",
        "ServerLimit 16", "ThreadsPerChild 25", "ThreadLimit 64", "MaxRequestWorkers 400",
        "StartServers 3", "MinSpareThreads 75", "MaxSpareThreads 250", "MaxConnectionsPerChild 0",
        "ExtendedStatus On", *v["global"],
        f"<VirtualHost 127.0.0.1:{PORTS['apache_site']}>",
        f'  Include "{workdir}/apache-routing.conf"',
        f'  ProxyPass "/" "unix:{p["flask_proxy_sock"]}|http://localhost/"{v["flask"]}',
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
    procs = state["procs"]
    if component == "mongo":
        dbpath = workdir / "mongo-data"
        dbpath.mkdir(parents=True, exist_ok=True)
        # The dataset is far smaller than any realistic cache, so it stays in memory either way.
        procs["mongo"] = spawn(workdir, "mongo", [a["mongod"], "--dbpath", str(dbpath), "--port", str(PORTS["mongo"]),
                                                  "--bind_ip", "127.0.0.1", "--wiredTigerCacheSizeGB", str(a.get("mongo_cache_gb", 1)),
                                                  "--setParameter", "enableTestCommands=1"])
        time.sleep(1.5)
    elif component == "mongo_proxy":
        procs["mongo_proxy"] = spawn(workdir, "mongo_proxy", [a["loadgen"], "proxy", "-listen", f"tcp:127.0.0.1:{PORTS['mongo_proxy']}",
                                                              "-upstream", f"tcp:127.0.0.1:{PORTS['mongo']}",
                                                              "-control", f"127.0.0.1:{PORTS['mongo_control']}"])
        wait_http(f"http://127.0.0.1:{PORTS['mongo_control']}/fault", 10)
    elif component == "redis":
        procs["redis"] = spawn(workdir, "redis", [a["redis_server"], "--port", str(PORTS["redis"]), "--bind", "127.0.0.1",
                                                  "--save", "", "--appendonly", "no"])
        time.sleep(0.5)
    elif component == "flask":
        p["config"].write_text(flask_config(workdir))
        if p["flask_sock"].exists():
            p["flask_sock"].unlink()
        # Production applies migrations before workers start; five workers racing
        # on a fresh database collide on the migration records.
        subprocess.run([a["python"], "-c", "from mielenosoitukset_fi.app import create_app; create_app()"],
                       env={**os.environ, "CONFIG_YAML_PATH": str(p["config"])}, cwd=str(REPO), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        procs["flask"] = spawn(workdir, "flask", [a["python"], "-m", "gunicorn", "-k", "eventlet", "--workers", "5",
                                                  "--bind", f"unix:{p['flask_sock']}", "run:app"],
                               env={"CONFIG_YAML_PATH": str(p["config"])})
        wait_file(p["flask_sock"], 120)
    elif component == "flask_proxy":
        procs["flask_proxy"] = spawn(workdir, "flask_proxy", [a["loadgen"], "proxy", "-listen", f"unix:{p['flask_proxy_sock']}",
                                                              "-upstream", f"unix:{p['flask_sock']}",
                                                              "-control", f"127.0.0.1:{PORTS['flask_control']}"])
        wait_http(f"http://127.0.0.1:{PORTS['flask_control']}/fault", 10)
    elif component == "go":
        env = {"MONGODB_URI": f"mongodb://127.0.0.1:{PORTS['mongo_proxy']}/?directConnection=true", "MONGODB_DATABASE": DB,
               "API_ADDR": f"127.0.0.1:{PORTS['go']}", "PUBLIC_REDIS_URL": f"redis://127.0.0.1:{PORTS['redis']}/0",
               "PUBLIC_CACHE_INVALIDATE_TOKEN": INVALIDATE_TOKEN, "SITE_ANALYTICS_ENABLED": "true",
               "GOMAXPROCS": str(a.get("gomaxprocs", 8))}
        procs["go"] = spawn(workdir, "go", [a["go_api"]], env=env, cwd=workdir)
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
        procs["node"] = spawn(workdir, "node", [a["node"], "frontend/server.mjs"], env=env)
        wait_http(f"http://127.0.0.1:{PORTS['node']}/health", 30, any_status=True)
    elif component == "apache":
        conf = workdir / "httpd.conf"
        conf.write_text(apache_config(workdir, a.get("apache_variant") or "default", a.get("httpd_modules", "/usr/libexec/apache2")))
        procs["apache"] = spawn(workdir, "apache", [a.get("httpd", "/usr/sbin/httpd"), "-f", str(conf), "-DFOREGROUND"])
        wait_http(f"http://127.0.0.1:{PORTS['apache_status']}/server-status?auto", 15)
    else:
        raise SystemExit(f"unknown component {component}")
    save_state(workdir, state)


ORDER = ["mongo", "mongo_proxy", "redis", "flask", "flask_proxy", "go", "node"]


def stop(component: str, workdir: Path, state: dict) -> None:
    pid = state["procs"].pop(component, None)
    if pid:
        stop_pid(pid)
    save_state(workdir, state)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("command", choices=["up", "down", "start", "stop", "restart", "status", "seed"])
    parser.add_argument("component", nargs="?")
    parser.add_argument("--workdir", required=True, type=Path)
    parser.add_argument("--loadgen", default=os.environ.get("LOADGEN", "loadgen"))
    parser.add_argument("--go-api", default=os.environ.get("GO_API_BIN"),
                        help="Go API binary; on start/restart it replaces the one recorded at 'up'")
    parser.add_argument("--apache-variant", choices=sorted(APACHE_VARIANTS), default=None,
                        help="Apache front configuration; on start/restart it replaces the recorded one")
    parser.add_argument("--node-gate-wait-ms", type=int, default=None,
                        help="PUBLIC_GATE_WAIT_MS for the Node host; on start/restart it replaces the recorded value")
    parser.add_argument("--python", default=os.environ.get("LOAD_PYTHON", sys.executable))
    parser.add_argument("--node", default=shutil.which("node") or "node")
    parser.add_argument("--mongod", default=shutil.which("mongod") or "mongod")
    parser.add_argument("--redis-server", default=shutil.which("redis-server") or "redis-server")
    parser.add_argument("--gomaxprocs", type=int, default=8)
    parser.add_argument("--mongo-cache-gb", type=float, default=1, help="WiredTiger cache size for the local MongoDB")
    args = parser.parse_args()
    workdir = args.workdir.resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    state = load_state(workdir)
    if args.command == "up":
        state["args"] = {"mongo_cache_gb": args.mongo_cache_gb, "loadgen": args.loadgen, "go_api": args.go_api or "api", "python": args.python, "node": args.node,
                         "mongod": args.mongod, "redis_server": args.redis_server, "gomaxprocs": args.gomaxprocs,
                         "node_gate_wait_ms": args.node_gate_wait_ms}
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
    subprocess.run([state["args"]["python"], str(REPO / "scripts/perf/load/seed.py"),
                    "--uri", f"mongodb://127.0.0.1:{PORTS['mongo']}/?directConnection=true", "--db", DB,
                    "--data-out", str(paths(workdir)["data"])], check=True)


if __name__ == "__main__":
    main()
