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

    L=$(mktemp -d)    # a private directory of your own, not a shared one such as /tmp itself
    python scripts/perf/load/stack.py up --workdir "$L/stack" [--profile profile.json]
    python scripts/perf/load/stack.py restart go --workdir "$L/stack"
    python scripts/perf/load/stack.py down --workdir "$L/stack"

Tools come from flags or environment: --loadgen (built from loadgen/), --go-api
(built from go-api/), --python (a venv with requirements.txt + gunicorn +
eventlet), mongod and redis-server on PATH or given with --mongod/--redis-server.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import secrets
import shutil
import signal
import socket
import stat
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
# The ports each component listens on. A component does not start while
# another process answers on one of them.
COMPONENT_PORTS = {"mongo": ["mongo"], "mongo_proxy": ["mongo_proxy", "mongo_control"], "redis": ["redis"],
                   "flask_proxy": ["flask_control"], "go": ["go"], "node": ["node"],
                   "apache": ["apache_site", "apache_api", "apache_status"]}
DB = "moso_load"
INVALIDATE_TOKEN = "local-load-test-only"

# The variables a stack process takes from the operator's environment. Nothing
# else is passed on, so settings such as http_proxy, MONGO_URI,
# GUNICORN_CMD_ARGS or NODE_OPTIONS cannot redirect or reconfigure a process
# the kit starts; each process gets the kit's own variables on top.
PASS_ENV = ("PATH", "HOME", "LANG", "LC_ALL", "TMPDIR", "USER")


def child_env(extra: dict | None = None) -> dict:
    env = {k: os.environ[k] for k in PASS_ENV if k in os.environ}
    env.update(extra or {})
    return env


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Every endpoint of the stack answers directly. A redirect could carry the
    fault proxies' control token to another address, so it is refused."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, f"redirect refused ({code})", headers, fp)


# The one opener for every HTTP request the kit makes to its stack. It ignores
# proxy settings in the environment (urllib applies http_proxy even to
# 127.0.0.1) and refuses redirects.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _RefuseRedirect())


def paths(workdir: Path) -> dict:
    return {"state": workdir / "state.json", "flask_sock": workdir / "flask.sock",
            "flask_proxy_sock": workdir / "flask-proxy.sock", "config": workdir / "flask-config.yaml",
            "data": workdir / "data.json", "logs": workdir / "logs",
            "mongo_data": workdir / "mongo-data", "redis_data": workdir / "redis-data"}


def outside_repo(path: Path, what: str) -> Path:
    """Stack state, database files and results never land inside a git work tree.

    Comparing path strings misses a letter-case variant of this checkout (the
    macOS file system ignores case) and every other checkout or worktree, so git
    itself is asked about the nearest directory that exists. Only git's own
    discovery answer ("not a git repository (or any ...") clears a path: a
    `.git` file that points to a missing directory (a stale or moved worktree)
    gives a shorter message, and that and any other answer refuse the path.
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
    if "not a git repository (or any" not in found.stderr:
        raise SystemExit(f"{what} {path}: git could not say whether it is inside a work tree: "
                         f"{found.stderr.strip()[:200]}")
    return path


_audited_client = None


def audited_mongo_client(uri: str, workdir: Path, **kwargs):
    """Open a client through the app's audited factory
    (mielenosoitukset_fi.utils.audit_trail.mongo_client), so the kit's writes
    are audited as the app's are. The app's config module reads a config file
    when it is first imported, so the import happens here, on first use, with
    its path pointed at the stack's own generated config in workdir: the kit
    never reads the operator's config file."""
    global _audited_client
    if _audited_client is None:
        saved = os.environ.get("CONFIG_YAML_PATH")
        os.environ["CONFIG_YAML_PATH"] = str(paths(workdir)["config"])
        try:
            if str(REPO) not in sys.path:
                sys.path.insert(1, str(REPO))
            from mielenosoitukset_fi.utils.audit_trail import mongo_client
        finally:
            if saved is None:
                os.environ.pop("CONFIG_YAML_PATH", None)
            else:
                os.environ["CONFIG_YAML_PATH"] = saved
        _audited_client = mongo_client
    return _audited_client(uri, **kwargs)


def mode_problem(info, directory: bool) -> str | None:
    """Why a path with this stat result is not trusted, or None. The stack acts
    on what its work directory and the files in it say, so each must be of the
    expected kind (a directory, or a regular file), belong to the current user
    and not be writable by group or others. A file also must have one name
    only: a second name for it elsewhere (a hard link) would let a write here
    change a file the stack does not own."""
    if not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode):
        return "is not a directory" if directory else "is not a regular file"
    if info.st_uid != os.geteuid():
        return "is not owned by the current user"
    if info.st_mode & (stat.S_IWGRP | stat.S_IWOTH):
        return "can be written by other users"
    if not directory and info.st_nlink > 1:
        return "has more than one name (a hard link)"
    return None


def check_trusted_dir(path: Path) -> None:
    """Refuse a stack work directory that another user could change (see
    mode_problem). A directory that does not exist yet passes (the caller
    creates it with mode 0700)."""
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return
    problem = mode_problem(info, directory=True)
    if problem:
        raise SystemExit(f"{path} {problem}: refusing (the directory must be yours and closed to "
                         f"other writers, as one from mktemp -d is)")


def open_private(path: Path, mode: str) -> int:
    """Open a file the stack keeps in its work directory ("r", "w" or "a"),
    without following a symbolic link. The file must be a regular file owned by
    the current user that no one else can write; a file that is created or
    rewritten is set to mode 0600. A written file is emptied only after these
    checks, never on the way in."""
    flags = {"r": os.O_RDONLY, "w": os.O_WRONLY | os.O_CREAT, "a": os.O_WRONLY | os.O_CREAT | os.O_APPEND}[mode]
    try:
        fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    except OSError as exc:
        raise SystemExit(f"cannot open {path} ({exc.strerror}): refusing") from exc
    problem = mode_problem(os.fstat(fd), directory=False)
    if problem:
        os.close(fd)
        raise SystemExit(f"{path} {problem}: refusing")
    if mode != "r":
        os.fchmod(fd, 0o600)
    if mode == "w":
        os.ftruncate(fd, 0)
    return fd


def write_private(path: Path, text: str) -> None:
    """Write a file of the stack's work directory (see open_private)."""
    with os.fdopen(open_private(path, "w"), "w") as handle:
        handle.write(text)


def load_state(workdir: Path) -> dict:
    check_trusted_dir(workdir)
    p = paths(workdir)["state"]
    if os.path.lexists(p):
        with os.fdopen(open_private(p, "r"), "r") as handle:
            try:
                state = json.loads(handle.read())
            except ValueError as exc:
                raise SystemExit(f"{p} is not valid JSON: refusing") from exc
        if not isinstance(state, dict):
            raise SystemExit(f"{p} does not hold a state object: refusing")
    else:
        state = {}
    state.setdefault("procs", {})
    state.setdefault("args", {})
    state.setdefault("started", {})
    state.setdefault("argv", {})
    state.setdefault("command", {})
    if not isinstance(state.setdefault("refused", {}), dict):
        raise SystemExit(f"{p} holds a refused list that is not an object: refusing")
    return state


def save_state(workdir: Path, state: dict) -> None:
    # The state holds the fault proxies' control token: owner-only.
    write_private(paths(workdir)["state"], json.dumps(state, indent=1))


def fault(state: dict, which: str, **params) -> dict:
    """Change a fault proxy (which = "mongo" or "flask"): delay_ms=N, down=0|1.

    The proxy accepts changes only as POST with the stack's control token, so a
    web page open on this machine cannot switch faults on."""
    query = "&".join(f"{k}={v}" for k, v in params.items())
    req = urllib.request.Request(f"http://127.0.0.1:{PORTS[which + '_control']}/fault?{query}", method="POST",
                                 headers={"X-Fault-Token": state["args"]["control_token"]})
    with OPENER.open(req, timeout=2) as r:
        return json.loads(r.read())


def alive(pid: int) -> bool:
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
        return False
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
            with OPENER.open(url, timeout=2) as r:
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


def port_answers(port: int) -> bool:
    """Whether something accepts connections on 127.0.0.1:port. Only a refused
    connection counts as a free port; any other outcome counts as taken."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except ConnectionRefusedError:
        return False
    except OSError:
        return True


PORT_GRACE_S = 5


def require_free_ports(component: str) -> None:
    """Refuse to start a component while another process answers on one of its
    ports: the stack's later steps would reach that process instead. A process
    the stack has just stopped may hold its port for a moment, so each port gets
    PORT_GRACE_S seconds to become free."""
    for name in COMPONENT_PORTS.get(component, []):
        deadline = time.time() + PORT_GRACE_S
        while port_answers(PORTS[name]):
            if time.time() >= deadline:
                raise SystemExit(f"port {PORTS[name]} ({name}) is already in use: refusing to start {component}")
            time.sleep(0.2)


def exited(pid: int) -> bool:
    """Whether a child this process spawned has exited."""
    try:
        done, _ = os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        # Already reaped (or not our child): it has exited if the ID is gone.
        return not alive(pid)
    return done == pid


def wait_port(port: int, pid: int, seconds: float = 30) -> None:
    """Wait until the process the stack spawned accepts connections on port."""
    deadline = time.time() + seconds
    while time.time() < deadline:
        if exited(pid):
            raise SystemExit(f"process {pid} exited before it listened on port {port}; see its log")
        if port_answers(port):
            return
        time.sleep(0.2)
    raise SystemExit(f"timed out waiting for port {port}")


def inside(path: object, directory: Path) -> bool:
    """Whether path is an absolute path inside directory, after resolving links
    on both sides (on macOS /tmp and /var are links into /private)."""
    if not isinstance(path, str) or not os.path.isabs(path):
        return False
    resolved, directory = Path(path).resolve(), directory.resolve()
    return resolved == directory or directory in resolved.parents


def check_mongo_identity(client, workdir: Path) -> None:
    """Refuse unless the MongoDB server behind client keeps its data inside the
    stack's work directory (getCmdLineOpts). Loopback alone does not prove that
    the server on the stack's port is the stack's, and the callers are about to
    drop or rewrite collections."""
    try:
        dbpath = client.admin.command("getCmdLineOpts")["parsed"]["storage"]["dbPath"]
    except Exception:  # noqa: BLE001 - a server that cannot say where its data is fails the check
        dbpath = None
    if not inside(dbpath, workdir):
        raise SystemExit(f"the MongoDB server is not this stack's: its data directory is not inside {workdir}; refusing")


def redis_dir(port: int) -> str | None:
    """The Redis server's working directory (CONFIG GET dir), or None if it does
    not answer that clearly."""
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as s:
            s.sendall(b"*3\r\n$6\r\nCONFIG\r\n$3\r\nGET\r\n$3\r\ndir\r\n")
            data = b""
            while not (data.startswith(b"-") and data.endswith(b"\r\n")):
                chunk = s.recv(4096)
                if not chunk:
                    break
                data += chunk
                m = re.fullmatch(rb"\*2\r\n\$3\r\ndir\r\n\$(\d+)\r\n(.*)\r\n", data, re.S)
                if m and len(m.group(2)) == int(m.group(1)):
                    return os.fsdecode(m.group(2))
    except OSError:
        return None
    return None


def check_redis_identity(workdir: Path, port: int | None = None) -> None:
    """Refuse unless the Redis server on the stack's port is the one this stack
    started, whose working directory is the work directory's redis-data."""
    port = PORTS["redis"] if port is None else port
    found = redis_dir(port)
    expected = paths(workdir)["redis_data"].resolve()
    if found is None or not os.path.isabs(found) or Path(found).resolve() != expected:
        raise SystemExit(f"the Redis server on port {port} is not this stack's: its directory is not {expected}; refusing")


# The command line of each process spawn() started, by process ID, until record() saves it.
SPAWNED: dict[int, list[str]] = {}


def spawn(workdir: Path, name: str, cmd: list[str], env: dict | None = None, cwd: Path | None = None) -> int:
    logs = paths(workdir)["logs"]
    logs.mkdir(mode=0o700, parents=True, exist_ok=True)
    log = open_private(logs / f"{name}.log", "a")
    try:
        proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=child_env(env), cwd=str(cwd or REPO),
                                start_new_session=True)
    finally:
        os.close(log)
    SPAWNED[proc.pid] = [str(part) for part in cmd]
    return proc.pid


def record(workdir: Path, state: dict, name: str, pid: int) -> None:
    """Note a spawned process and save the state at once, so `down` can stop it
    even when a later step of its start (a readiness wait) fails. Besides the
    process ID and start time, the state keeps the command line the process was
    started with (`argv`, for a person reading the state) and the command lines
    ps reports for it (`command`), which stop compares before it signals."""
    state["procs"][name] = pid
    state["started"][name] = process_start(pid)
    state.setdefault("argv", {})[name] = SPAWNED.pop(pid, None)
    state.setdefault("command", {})[name] = [c for c in [live_args(pid)] if c]
    save_state(workdir, state)


def process_start(pid: int) -> str | None:
    """The process's start time as ps reports it, or None if it is gone."""
    out = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)], capture_output=True, text=True)
    return out.stdout.strip() or None


def live_args(pid: int) -> str | None:
    """The command line ps reports for the process, or None if it is gone. A
    program may retitle itself while it starts, so start() records this again
    once the component is ready."""
    out = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(pid)], capture_output=True, text=True)
    return out.stdout.strip() or None


def stop_problem(pid: object, started: object, commands: object) -> str | None:
    """Why a recorded process must not be signalled, or None if it may be. The
    state is trusted only as far as it can be checked: the process must still
    be the one the stack started (same start time), report one of the command
    lines recorded for it, and lead its own process group (the stack starts
    each component in a new session)."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 1:
        return "the recorded process ID is not a valid one"
    if not isinstance(started, str) or process_start(pid) != started:
        return "it is not the process this stack started (its start time differs)"
    if not isinstance(commands, list) or not commands:
        return "no command line is recorded for it (state from another version of the kit, or it was not up yet)"
    if live_args(pid) not in commands:
        return "its command line is not one the stack recorded"
    try:
        if os.getpgid(pid) != pid:
            return "it does not lead its own process group"
    except OSError:
        return "its process group cannot be read"
    return None


def stop_pid(pid: int, started: str | None, commands: list[str] | None = None, grace: float = 10) -> str | None:
    """Stop a process group the stack started, unless stop_problem says the
    recorded process cannot be vouched for: then it is left running, the
    reason is printed so a person can look at it with ps, and the reason is
    returned. Returns None when the process is stopped or already gone."""
    if isinstance(pid, int) and not isinstance(pid, bool) and pid > 1 and not alive(pid):
        return None
    problem = stop_problem(pid, started, commands)
    if problem:
        print(f"not stopping pid {pid}: {problem}; if it is a stack process, check it with ps and stop it by hand",
              file=sys.stderr)
        return problem
    try:
        os.killpg(pid, signal.SIGTERM)
    except ProcessLookupError:
        return None
    deadline = time.time() + grace
    while time.time() < deadline and alive(pid):
        time.sleep(0.1)
    if alive(pid):
        try:
            os.killpg(pid, signal.SIGKILL)
        except OSError:
            pass
    return None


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
    check_profile(profile)
    return profile


# A profile sizes the processes; it never chooses where they listen or connect.
# Each setting below is checked against an allowlist, and an error names only
# the setting, never its value.
GO_ENV = {"GOMAXPROCS"}
# Gunicorn options that take a whole number. Everything else is refused, in
# particular the bind address, environment and configuration options (--bind,
# -b, -e, --env, -c, --config, combined short forms) and abbreviated option
# names, which Gunicorn's parser would accept.
GUNICORN_OPTIONS = {"--workers", "-w", "--threads", "--worker-connections", "--backlog", "--timeout", "-t",
                    "--graceful-timeout", "--keep-alive", "--max-requests", "--max-requests-jitter"}
APACHE_DIRECTIVES = {d.lower() for d in (
    "Timeout", "KeepAlive", "KeepAliveTimeout", "MaxKeepAliveRequests", "ServerLimit", "ThreadsPerChild",
    "ThreadLimit", "MaxRequestWorkers", "StartServers", "MinSpareThreads", "MaxSpareThreads",
    "MaxConnectionsPerChild", "ProxyTimeout")}
PROXYPASS_PARAMS = {"max", "acquire", "timeout", "retry", "keepalive", "connectiontimeout", "ttl", "smax", "min",
                    "disablereuse"}
WHOLE_NUMBER = re.compile(r"[0-9]+")


def profile_go_env(profile: dict) -> dict:
    """The profile's extra environment for the Go API: runtime sizing only."""
    given = profile.get("go_env", {})
    if not isinstance(given, dict):
        raise SystemExit("profile go_env must be an object")
    out = {}
    for key, value in given.items():
        if key not in GO_ENV:
            raise SystemExit(f"profile go_env key {key!r} is not allowed (allowed: {sorted(GO_ENV)})")
        text = str(value) if isinstance(value, (int, str)) and not isinstance(value, bool) else ""
        if not WHOLE_NUMBER.fullmatch(text):
            raise SystemExit(f"profile go_env {key} must be a whole number")
        out[key] = text
    return out


def profile_gunicorn_args(profile: dict) -> list[str]:
    """The profile's extra Gunicorn arguments as `--name N`, `--name=N` or
    `-w N`, returned as separate option and value."""
    given = profile.get("gunicorn_args", [])
    if not isinstance(given, list):
        raise SystemExit("profile gunicorn_args must be a list")
    out: list[str] = []
    i = 0
    while i < len(given):
        item = given[i]
        name, sep, value = item.partition("=") if isinstance(item, str) else ("", "", "")
        if name not in GUNICORN_OPTIONS or (sep and not name.startswith("--")):
            raise SystemExit(f"profile gunicorn_args item {i} is not an allowed option "
                             f"(allowed: {sorted(GUNICORN_OPTIONS)}, each with a whole number)")
        if not sep:
            i += 1
            value = given[i] if i < len(given) else None
            value = str(value) if isinstance(value, int) and not isinstance(value, bool) else value
        if not isinstance(value, str) or not WHOLE_NUMBER.fullmatch(value):
            raise SystemExit(f"profile gunicorn_args item {i}: {name} needs a whole number")
        out += [name, value]
        i += 1
    return out


def profile_directives(given: object, where: str) -> list[str]:
    """Global Apache directives from the profile: one allowed directive name and
    one plain word or number each, so no line can add another directive, a
    section or a quoted path."""
    if not isinstance(given, list):
        raise SystemExit(f"profile {where} must be a list")
    for i, line in enumerate(given):
        m = re.fullmatch(r"([A-Za-z]+) +([A-Za-z0-9]+)", line) if isinstance(line, str) else None
        if not m or m.group(1).lower() not in APACHE_DIRECTIVES:
            raise SystemExit(f"profile {where} item {i} is not an allowed Apache directive "
                             f"(allowed: one of {sorted(APACHE_DIRECTIVES)} with one word or number)")
    return given


def profile_proxypass(given: object, where: str) -> str:
    """ProxyPass worker parameters from the profile (`name=value` pairs with an
    allowed name and a plain word or number), returned with a leading space."""
    if not isinstance(given, str) or not re.fullmatch(r"[A-Za-z0-9= ]*", given):
        raise SystemExit(f"profile {where} must be space-separated name=value pairs of letters and digits")
    tokens = given.split()
    for i, token in enumerate(tokens):
        m = re.fullmatch(r"([A-Za-z]+)=([A-Za-z0-9]+)", token)
        if not m or m.group(1).lower() not in PROXYPASS_PARAMS:
            raise SystemExit(f"profile {where} parameter {i} is not allowed (allowed: {sorted(PROXYPASS_PARAMS)})")
    return "".join(" " + token for token in tokens)


def check_profile(profile: dict) -> None:
    """Refuse a profile with any setting outside the allowlists above."""
    profile_go_env(profile)
    profile_gunicorn_args(profile)
    apache = profile.get("apache", {})
    if not isinstance(apache, dict) or not isinstance(apache.get("variants", {}), dict):
        raise SystemExit("profile apache must be an object with a variants object")
    profile_directives(apache.get("global", []), "apache.global")
    for name, variant in apache.get("variants", {}).items():
        if not isinstance(variant, dict):
            raise SystemExit(f"profile apache variant {name!r} must be an object")
        profile_directives(variant.get("global", []), f"apache.variants.{name}.global")
        profile_proxypass(variant.get("flask", ""), f"apache.variants.{name}.flask")


def apache_config(workdir: Path, variant: str, httpd_root: str, apache: dict) -> str:
    """An Apache front: the event MPM, the profile's global directives, the
    repository's React routing include and the catch-all to the Flask socket."""
    p = paths(workdir)
    routing = (REPO / "deploy/apache/react-ssr-routing.conf").read_text()
    routing = routing.replace("127.0.0.1:8090", f"127.0.0.1:{PORTS['node']}").replace(
        "127.0.0.1:8091", f"127.0.0.1:{PORTS['go']}")
    write_private(workdir / "apache-routing.conf", routing)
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
        *profile_directives(apache.get("global", []), "apache.global"), "ExtendedStatus On",
        *profile_directives(v.get("global", []), f"apache.variants.{variant}.global"),
        f"<VirtualHost 127.0.0.1:{PORTS['apache_site']}>",
        f'  Include "{workdir}/apache-routing.conf"',
        f'  ProxyPass "/" "unix:{p["flask_proxy_sock"]}|http://localhost/"'
        f'{profile_proxypass(v.get("flask", ""), f"apache.variants.{variant}.flask")}',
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
    # The profile in the state may come from an older kit, so it is checked on
    # every start, not only when 'up' reads it.
    check_profile(a["profile"])
    require_free_ports(component)
    if component == "mongo":
        dbpath = p["mongo_data"]
        dbpath.mkdir(mode=0o700, parents=True, exist_ok=True)
        # The dataset is far smaller than any realistic cache, so it stays in memory either way.
        pid = spawn(workdir, "mongo", [a["mongod"], "--dbpath", str(dbpath), "--port", str(PORTS["mongo"]),
                                       "--bind_ip", "127.0.0.1", "--wiredTigerCacheSizeGB", str(a["profile"]["mongo_cache_gb"]),
                                       "--setParameter", "enableTestCommands=1"])
        record(workdir, state, "mongo", pid)
        wait_port(PORTS["mongo"], pid, 60)
    elif component == "mongo_proxy":
        record(workdir, state, "mongo_proxy", spawn(workdir, "mongo_proxy", [a["loadgen"], "proxy", "-listen", f"tcp:127.0.0.1:{PORTS['mongo_proxy']}",
                                                                             "-upstream", f"tcp:127.0.0.1:{PORTS['mongo']}",
                                                                             "-control", f"127.0.0.1:{PORTS['mongo_control']}"],
                                                         env={"LOADGEN_CONTROL_TOKEN": a["control_token"]}))
        wait_http(f"http://127.0.0.1:{PORTS['mongo_control']}/fault", 10)
    elif component == "redis":
        # Its working directory identifies it before run.py flushes it.
        p["redis_data"].mkdir(mode=0o700, parents=True, exist_ok=True)
        pid = spawn(workdir, "redis", [a["redis_server"], "--port", str(PORTS["redis"]), "--bind", "127.0.0.1",
                                       "--save", "", "--appendonly", "no", "--dir", str(p["redis_data"])])
        record(workdir, state, "redis", pid)
        wait_port(PORTS["redis"], pid, 15)
        check_redis_identity(workdir)
    elif component == "flask":
        write_private(p["config"], flask_config(workdir))
        if p["flask_sock"].exists():
            p["flask_sock"].unlink()
        # Migrations run once before the workers start; several workers racing on
        # a fresh database collide on the migration records.
        subprocess.run([a["python"], "-c", "from mielenosoitukset_fi.app import create_app; create_app()"],
                       env=child_env({"CONFIG_YAML_PATH": str(p["config"])}), cwd=str(REPO), check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=300)
        record(workdir, state, "flask", spawn(workdir, "flask", [a["python"], "-m", "gunicorn", "-k", "eventlet",
                                                                 *profile_gunicorn_args(a["profile"]),
                                                                 "--bind", f"unix:{p['flask_sock']}", "run:app"],
                                              env={"CONFIG_YAML_PATH": str(p["config"])}))
        wait_file(p["flask_sock"], 120)
    elif component == "flask_proxy":
        record(workdir, state, "flask_proxy", spawn(workdir, "flask_proxy", [a["loadgen"], "proxy", "-listen", f"unix:{p['flask_proxy_sock']}",
                                                                             "-upstream", f"unix:{p['flask_sock']}",
                                                                             "-control", f"127.0.0.1:{PORTS['flask_control']}"],
                                                         env={"LOADGEN_CONTROL_TOKEN": a["control_token"]}))
        wait_http(f"http://127.0.0.1:{PORTS['flask_control']}/fault", 10)
    elif component == "go":
        # The kit's own settings come last, so the profile cannot replace them.
        env = {**profile_go_env(a["profile"]),
               "MONGODB_URI": f"mongodb://127.0.0.1:{PORTS['mongo_proxy']}/?directConnection=true", "MONGODB_DATABASE": DB,
               "API_ADDR": f"127.0.0.1:{PORTS['go']}", "PUBLIC_REDIS_URL": f"redis://127.0.0.1:{PORTS['redis']}/0",
               "PUBLIC_CACHE_INVALIDATE_TOKEN": INVALIDATE_TOKEN, "SITE_ANALYTICS_ENABLED": "true"}
        record(workdir, state, "go", spawn(workdir, "go", [a["go_api"]], env=env, cwd=workdir))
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
        record(workdir, state, "node", spawn(workdir, "node", [a["node"], "frontend/server.mjs"], env=env))
        wait_http(f"http://127.0.0.1:{PORTS['node']}/health", 30, any_status=True)
    elif component == "apache":
        conf = workdir / "httpd.conf"
        write_private(conf, apache_config(workdir, a.get("apache_variant") or "default", a.get("httpd_modules", "/usr/libexec/apache2"),
                                      a["profile"]["apache"]))
        record(workdir, state, "apache", spawn(workdir, "apache", [a.get("httpd", "/usr/sbin/httpd"), "-f", str(conf), "-DFOREGROUND"]))
        wait_http(f"http://127.0.0.1:{PORTS['apache_status']}/server-status?auto", 15)
    else:
        raise SystemExit(f"unknown component {component}")
    # The component is ready: it may have retitled itself while it started.
    pid = state["procs"].get(component)
    live = live_args(pid) if pid else None
    known = state.setdefault("command", {}).setdefault(component, [])
    if live and live not in known:
        known.append(live)
    save_state(workdir, state)


ORDER = ["mongo", "mongo_proxy", "redis", "flask", "flask_proxy", "go", "node"]


def stop(component: str, workdir: Path, state: dict) -> None:
    pid = state["procs"].pop(component, None)
    started = state["started"].pop(component, None)
    commands = state.setdefault("command", {}).pop(component, None)
    state.setdefault("argv", {}).pop(component, None)
    # A process this refused to stop stays in the state, marked refused, for as
    # long as it runs, so its ID is not only in printed output. Entries of
    # processes that have exited since are dropped.
    refused = state.setdefault("refused", {})
    for key in [key for key, entry in refused.items() if not isinstance(entry, dict) or not alive(entry.get("pid"))]:
        del refused[key]
    if pid:
        problem = stop_pid(pid, started, commands)
        if problem:
            refused[f"{component}-{pid}"] = {"component": component, "pid": pid, "started": started,
                                             "reason": problem}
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
    if args.command in ("down", "stop", "status"):
        # These act only on the processes the state file records and never
        # create a work directory, state or data, so they skip the work-tree
        # check: a stack that an older kit started inside a work tree must
        # still be stoppable through the kit.
        workdir = args.workdir.resolve()
        if not paths(workdir)["state"].is_file():
            print(f"no stack state in {workdir}: nothing to do", file=sys.stderr)
            return
    else:
        workdir = outside_repo(args.workdir, "--workdir")
        workdir.mkdir(mode=0o700, parents=True, exist_ok=True)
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
        for entry in state["refused"].values():
            if isinstance(entry, dict) and alive(entry.get("pid")):
                print(f"refused to stop pid {entry['pid']} ({entry.get('component')}): {entry.get('reason')}; "
                      f"it is still running", file=sys.stderr)


def seed(workdir: Path, state: dict) -> None:
    size = state["args"]["profile"].get("seed", {})
    counts = [f"--{k}={int(size[k])}" for k in ("demonstrations", "organizations") if k in size]
    subprocess.run([state["args"]["python"], str(REPO / "scripts/perf/load/seed.py"),
                    "--uri", f"mongodb://127.0.0.1:{PORTS['mongo']}/?directConnection=true", "--db", DB,
                    "--workdir", str(workdir), "--data-out", str(paths(workdir)["data"]), *counts],
                   env=child_env(), check=True)


if __name__ == "__main__":
    main()
