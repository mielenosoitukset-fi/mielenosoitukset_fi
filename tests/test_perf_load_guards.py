"""Safety guards of the load-test kit in scripts/perf/load.

The kit drops collections, starts and stops process groups and writes result
files, so each guard that keeps it on this machine and out of the repository
is tested here: the MongoDB URI and database checks in seed.py, the
outside-the-repository check shared by stack.py and run.py, the start-time
check before stack.py stops a process group, the owner-only state file, the
profile allowlists, the children's minimal environment, the proxy-free and
redirect-free HTTP opener, the port and server identity checks before
destructive steps, the early state save and the result file names.
"""

import errno
import http.server
import importlib.util
import json
import os
import re
import socket
import stat
import subprocess
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

_LOAD = Path(__file__).resolve().parent.parent / "scripts" / "perf" / "load"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _LOAD / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def kit():
    """Load seed, stack and run without leaving the kit's directory on sys.path,
    where its run.py would shadow the application's run module."""
    saved_path, saved_stack = list(sys.path), sys.modules.get("stack")
    try:
        stack = _load("stack", "stack.py")
        sys.modules["stack"] = stack  # run.py imports it by this name
        seed = _load("perf_load_seed", "seed.py")
        run = _load("perf_load_run", "run.py")
        yield seed, stack, run
    finally:
        sys.path[:] = saved_path
        if saved_stack is None:
            sys.modules.pop("stack", None)
        else:
            sys.modules["stack"] = saved_stack


@pytest.mark.parametrize("uri", [
    "mongodb://127.0.0.1:37117",
    "mongodb://127.0.0.1:37117/?directConnection=true",
    "mongodb://localhost:27017",
    "mongodb://[::1]:27017",
    "mongodb://127.0.0.1:1,localhost:2",
    "mongodb://%2Ftmp%2Fmongodb-27017.sock",
])
def test_seed_accepts_a_mongodb_on_this_machine(kit, uri):
    seed, _, _ = kit
    seed.check_local_uri(uri)


@pytest.mark.parametrize("uri", [
    # A local first host must not hide a remote one later in the seed list.
    "mongodb://127.0.0.1:27017,db.example.org:27017/?replicaSet=rs0",
    "mongodb://127.0.0.1:27017,db.example.org:27017",
    "mongodb://localhost,10.0.0.5",
    # A local member of a replica set can lead the driver to a remote primary.
    "mongodb://127.0.0.1:27017/?replicaSet=rs0",
    "mongodb://127.0.0.1:27017/?replicaset=rs0",
    "mongodb+srv://cluster.example.org/",
    "mongodb://db.example.org:27017",
    "mongodb://10.0.0.1",
    "mongodb://mielenosoitukset.fi",
    "http://127.0.0.1:27017",
    "",
])
def test_seed_refuses_any_mongodb_off_this_machine(kit, uri):
    seed, _, _ = kit
    with pytest.raises(SystemExit):
        seed.check_local_uri(uri)


@pytest.mark.parametrize("name,ok", [
    ("moso_load", True), ("moso_load_ab", True), ("moso_load_run_2", True),
    ("mielenosoitukset", False), ("mielenosoitukset_fi", False), ("admin", False),
    ("moso_loadx", False), ("moso_load_", False), ("", False),
])
def test_seed_writes_only_to_a_load_test_database(kit, name, ok):
    seed, _, _ = kit
    if ok:
        seed.check_load_db(name)
    else:
        with pytest.raises(SystemExit):
            seed.check_load_db(name)


def test_stack_and_results_stay_outside_the_repository(kit, tmp_path):
    _, stack, _ = kit
    for inside in (stack.REPO, stack.REPO / "results", stack.REPO / "scripts" / "perf" / "load" / "out"):
        with pytest.raises(SystemExit):
            stack.outside_repo(inside, "--out")
    assert stack.outside_repo(tmp_path / "out", "--out") == (tmp_path / "out").resolve()


def test_a_letter_case_variant_of_the_repository_is_refused(kit):
    _, stack, _ = kit
    variant = Path(str(stack.REPO).swapcase())
    if not variant.exists():
        pytest.skip("case-sensitive file system: a case variant is another path")
    with pytest.raises(SystemExit):
        stack.outside_repo(variant / "load-results" / "deep", "--out")


def test_another_work_tree_is_refused(kit, tmp_path):
    _, stack, _ = kit
    other = tmp_path / "other-checkout"
    other.mkdir()
    subprocess.run(["git", "init", "-q", str(other)], check=True)
    for inside in (other, other / "results", other / "not" / "created" / "yet", other / ".git" / "x"):
        with pytest.raises(SystemExit) as raised:
            stack.outside_repo(inside, "--out")
        assert "inside a git repository or work tree" in str(raised.value)
    assert not (other / "not").exists()


def test_a_git_error_other_than_not_a_repository_refuses(kit, tmp_path, monkeypatch):
    _, stack, _ = kit

    def dubious(cmd, **kwargs):
        return subprocess.CompletedProcess(cmd, 128, "", "fatal: detected dubious ownership in repository")

    monkeypatch.setattr(stack.subprocess, "run", dubious)
    with pytest.raises(SystemExit):
        stack.outside_repo(tmp_path / "out", "--out")


def test_results_are_ignored_by_git(kit):
    _, stack, _ = kit
    for name in ("busy.run.json", "busy.loadgen.json"):
        check = subprocess.run(["git", "-C", str(stack.REPO), "check-ignore", "-q", name])
        assert check.returncode == 0, name


def test_run_refuses_an_output_directory_inside_the_repository(kit, tmp_path, monkeypatch):
    _, stack, run = kit
    monkeypatch.setattr(sys, "argv", ["run.py", "--workdir", str(tmp_path), "--scenario", "quiet",
                                      "--out", str(stack.REPO / "load-results")])
    with pytest.raises(SystemExit) as raised:
        run.main()
    assert "inside the repository" in str(raised.value)
    assert not (stack.REPO / "load-results").exists()


def test_stack_refuses_a_workdir_inside_the_repository(kit, monkeypatch):
    _, stack, _ = kit
    target = stack.REPO / "load-stack"
    monkeypatch.setattr(sys, "argv", ["stack.py", "up", "--workdir", str(target)])
    with pytest.raises(SystemExit) as raised:
        stack.main()
    assert "inside the repository" in str(raised.value)
    assert not target.exists()
    # status and down act only on an existing state file and create nothing.
    for command in ("status", "down"):
        monkeypatch.setattr(sys, "argv", ["stack.py", command, "--workdir", str(target)])
        stack.main()
        assert not target.exists()


def test_stop_leaves_a_process_it_cannot_vouch_for(kit, capsys):
    _, stack, _ = kit
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        started, commands = stack.process_start(proc.pid), [stack.live_args(proc.pid)]
        assert started and commands[0]
        # Each part of the record must match: a start time from another
        # process (a reused ID), no recorded start, no command line, or one
        # the process does not report.
        for bad_started, bad_commands in (("Thu Jan  1 00:00:00 1970", commands), (None, commands),
                                          (started, None), (started, []), (started, ["sleep 31"])):
            stack.stop_pid(proc.pid, bad_started, bad_commands, grace=1)
            assert proc.poll() is None
        assert "not stopping pid" in capsys.readouterr().err
        stack.stop_pid(proc.pid, started, commands, grace=5)
        deadline = time.time() + 5
        while proc.poll() is None and time.time() < deadline:
            time.sleep(0.05)
        assert proc.poll() is not None
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()


def test_state_file_is_owner_only(kit, tmp_path):
    _, stack, _ = kit
    stack.save_state(tmp_path, {"procs": {}, "args": {"control_token": "x" * 32}, "started": {}})
    mode = stat.S_IMODE(os.stat(stack.paths(tmp_path)["state"]).st_mode)
    assert mode == 0o600
    assert stack.load_state(tmp_path)["args"]["control_token"] == "x" * 32


# A value that must never appear in an error message: profile values are not
# printed, only the name of the setting.
MARKER = "MARKER-VALUE-9f2c"


def _go_state(stack, profile=None):
    return {"procs": {}, "started": {}, "args": {"profile": profile or stack.load_profile(None), "go_api": "api"}}


@pytest.mark.parametrize("args", [
    ["--bind", MARKER], ["-b", MARKER], [f"--bind={MARKER}"], [f"-b{MARKER}"],
    ["-e", f"MONGO_URI={MARKER}"], ["--env", f"A={MARKER}"], [f"--env=A={MARKER}"], [f"-eA={MARKER}"],
    ["-c", MARKER], ["--config", MARKER], [f"--config={MARKER}"], [f"-c{MARKER}"],
    # Combined short forms and abbreviations, which Gunicorn's parser expands.
    [f"-Db{MARKER}"], [f"-Rc{MARKER}"], ["--bi", MARKER], ["--conf", MARKER],
    # Options that load other code or change the worker type, and a second application.
    ["--chdir", MARKER], ["--pythonpath", MARKER], ["-k", "sync"], [MARKER],
    # An allowed option with another option or nothing as its value.
    ["--workers", f"--bind={MARKER}"], ["--workers"], ["-w=1"], ["--workers", "1", "--bind", MARKER],
])
def test_profile_gunicorn_args_cannot_bind_set_env_or_load_config(kit, args):
    _, stack, _ = kit
    with pytest.raises(SystemExit) as raised:
        stack.check_profile({"gunicorn_args": args})
    assert MARKER not in str(raised.value)


@pytest.mark.parametrize("args,expected", [
    ([], []),
    (["--workers", "1"], ["--workers", "1"]),
    (["--timeout=1"], ["--timeout", "1"]),
    (["-w", "1", "--timeout", "1", "--worker-connections", "1"], ["-w", "1", "--timeout", "1", "--worker-connections", "1"]),
])
def test_profile_gunicorn_sizing_options_pass(kit, args, expected):
    _, stack, _ = kit
    assert stack.profile_gunicorn_args({"gunicorn_args": args}) == expected


def test_profile_go_env_is_runtime_sizing_only(kit, tmp_path):
    _, stack, _ = kit
    allowed = sorted(stack.GO_ENV)[0]
    assert stack.profile_go_env({"go_env": {allowed: 1}}) == {allowed: "1"}
    profile = tmp_path / "profile.json"
    # Keys outside the allowlist are refused even with a value that would pass.
    for env in ({"API_ADDR": "1"}, {"MONGODB_URI": "1"}, {"PUBLIC_REDIS_URL": "1"}, {"GODEBUG": "1"},
                {"API_ADDR": MARKER}, {allowed: f"1\n{MARKER}"}, {allowed: MARKER}):
        profile.write_text(json.dumps({"go_env": env}))
        with pytest.raises(SystemExit) as raised:
            stack.load_profile(str(profile))
        assert MARKER not in str(raised.value)


def test_start_checks_the_profile_recorded_in_the_state(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    monkeypatch.setattr(stack, "spawn", lambda *a, **k: pytest.fail("started with a refused profile"))
    # Independent of whatever listens on this machine's ports.
    monkeypatch.setattr(stack, "require_free_ports", lambda component: None)
    profile = stack.load_profile(None)
    profile["go_env"] = {"API_ADDR": MARKER}  # as an older kit recorded it
    # Every component refuses, including one that does not use the setting.
    for component in ("go", "mongo"):
        with pytest.raises(SystemExit) as raised:
            stack.start(component, tmp_path, _go_state(stack, profile))
        assert MARKER not in str(raised.value)


def test_the_kits_go_settings_win_over_the_profile(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    # Even if the allowlist were widened, the kit's own address must win.
    monkeypatch.setattr(stack, "GO_ENV", {*stack.GO_ENV, "API_ADDR"})
    monkeypatch.setattr(stack, "require_free_ports", lambda component: None)
    seen = {}

    def fake_spawn(workdir, name, cmd, env=None, cwd=None):
        seen.update(env)
        raise SystemExit("stop before waiting")

    monkeypatch.setattr(stack, "spawn", fake_spawn)
    profile = stack.load_profile(None)
    profile["go_env"] = {"API_ADDR": "1"}
    with pytest.raises(SystemExit):
        stack.start("go", tmp_path, _go_state(stack, profile))
    assert seen["API_ADDR"] == f"127.0.0.1:{stack.PORTS['go']}"


@pytest.mark.parametrize("line", [
    f"Timeout 1\nInclude {MARKER}", f"Include {MARKER}", f'Timeout "{MARKER}"', f"<Location {MARKER}>",
    f"LoadModule {MARKER} x", f"KeepAlive On {MARKER}", f"Listen {MARKER}", f"ProxyPass / {MARKER}",
    "Timeout", "",
])
def test_profile_apache_directives_are_allowlisted(kit, line):
    _, stack, _ = kit
    for apache in ({"global": [line], "variants": {}},
                   {"global": [], "variants": {"v": {"global": [line], "flask": ""}}}):
        with pytest.raises(SystemExit) as raised:
            stack.check_profile({"apache": apache})
        assert MARKER not in str(raised.value)


@pytest.mark.parametrize("params", [
    f" max=1\nProxyPass /x {MARKER}", f' max="{MARKER}"', f" hostname={MARKER}", " max=1;",
    f" max=1 {MARKER}", "max 1", " max=1\tretry=0",
])
def test_profile_proxypass_parameters_are_allowlisted(kit, params):
    _, stack, _ = kit
    with pytest.raises(SystemExit) as raised:
        stack.check_profile({"apache": {"global": [], "variants": {"v": {"global": [], "flask": params}}}})
    assert MARKER not in str(raised.value)


def test_apache_config_uses_only_checked_profile_lines(kit, tmp_path):
    _, stack, _ = kit
    apache = {"global": ["KeepAlive On"], "variants": {"v": {"global": [f"Include {MARKER}"], "flask": " max=1"}}}
    with pytest.raises(SystemExit):
        stack.apache_config(tmp_path, "v", "/modules", apache)
    apache["variants"]["v"]["global"] = ["Timeout 1"]
    lines = stack.apache_config(tmp_path, "v", "/modules", apache).splitlines()
    assert "KeepAlive On" in lines and "Timeout 1" in lines
    assert next(line for line in lines if line.startswith('  ProxyPass "/" "unix:')).endswith('" max=1')


def test_stack_processes_get_a_minimal_environment(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    leaks = {"http_proxy": "http://192.0.2.1:3128", "HTTPS_PROXY": "http://192.0.2.1:3128",
             "MONGO_URI": "mongodb://db.example.org", "GUNICORN_CMD_ARGS": "--bind=192.0.2.1:80",
             "NODE_OPTIONS": "--require=/tmp/x.js", "LOADGEN_CONTROL_TOKEN": "from-the-operator"}
    for key, value in leaks.items():
        monkeypatch.setenv(key, value)
    calls = []

    class FakeProc:
        pid = 1

    def fake_popen(cmd, **kwargs):
        calls.append((cmd, kwargs.get("env")))
        return FakeProc()

    def fake_run(cmd, **kwargs):
        calls.append((cmd, kwargs.get("env")))
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(stack.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(stack.subprocess, "run", fake_run)
    monkeypatch.setattr(stack, "wait_file", lambda *a, **k: None)
    state = {"procs": {}, "started": {}, "args": {"profile": stack.load_profile(None), "python": "python"}}
    stack.start("flask", tmp_path, state)
    stack.seed(tmp_path, state)
    children = [(cmd, env) for cmd, env in calls if cmd[0] != "ps"]
    assert len(children) == 3  # migrations, Gunicorn, seed
    for cmd, env in children:
        assert env is not None, cmd
        assert env.get("PATH") == os.environ["PATH"]
        assert not set(leaks) & set(env), cmd
    assert children[1][1]["CONFIG_YAML_PATH"] == str(stack.paths(tmp_path)["config"])


def _serve(answer):
    """An HTTP server on 127.0.0.1 that answers every request with answer(handler)
    and records what it was asked."""
    seen = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def _any(self):
            seen.append((self.command, self.path, dict(self.headers)))
            status, headers, body = answer(self)
            self.send_response(status)
            for key, value in headers.items():
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        do_GET = do_POST = _any

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, seen


def _listener(handle):
    """A raw TCP listener on 127.0.0.1 that passes each connection to handle."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()

    def loop():
        while True:
            try:
                conn, _ = sock.accept()
            except OSError:
                return
            with conn:
                handle(conn)

    threading.Thread(target=loop, daemon=True).start()
    return sock


@pytest.fixture
def no_proxy_env(monkeypatch):
    for name in ("http_proxy", "HTTP_PROXY", "no_proxy", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
    # urlopen caches its default opener; drop it so the proxy settings of this
    # test are what a default opener would use.
    monkeypatch.setattr(urllib.request, "_opener", None)
    return monkeypatch


def test_stack_requests_ignore_proxy_settings(kit, no_proxy_env):
    _, _, run = kit
    monkeypatch = no_proxy_env
    server, seen = _serve(lambda h: (200, {"Content-Type": "application/json"}, b'{"delay_ms": 0}'))
    hits = []
    proxy = _listener(lambda conn: hits.append(1))
    try:
        for name in ("http_proxy", "HTTP_PROXY"):
            monkeypatch.setenv(name, f"http://127.0.0.1:{proxy.getsockname()[1]}")
        # The opener is built at import, so a fresh copy of stack.py is loaded
        # under the proxy settings, as an operator's shell would have them.
        stack = _load("perf_load_stack_proxied", "stack.py")
        monkeypatch.setattr(run, "stack", stack)
        port = server.server_address[1]
        monkeypatch.setitem(stack.PORTS, "mongo_control", port)
        assert stack.fault({"args": {"control_token": "t" * 24}}, "mongo", delay_ms=0) == {"delay_ms": 0}
        assert run.get(f"http://127.0.0.1:{port}/") == '{"delay_ms": 0}'
        assert hits == []
        assert [s[0] for s in seen] == ["POST", "GET"]
    finally:
        server.shutdown()
        server.server_close()
        proxy.close()


def test_stack_requests_refuse_redirects(kit, no_proxy_env):
    _, stack, run = kit
    elsewhere, hits = _serve(lambda h: (200, {}, b"{}"))
    target = f"http://127.0.0.1:{elsewhere.server_address[1]}/stolen"
    redirect, _ = _serve(lambda h: (302, {"Location": target}, b""))
    try:
        port = redirect.server_address[1]
        no_proxy_env.setitem(stack.PORTS, "mongo_control", port)
        with pytest.raises(urllib.error.HTTPError):
            stack.fault({"args": {"control_token": "t" * 24}}, "mongo", delay_ms=0)
        with pytest.raises(urllib.error.HTTPError):
            run.get(f"http://127.0.0.1:{port}/")
        assert hits == []
    finally:
        for server in (elsewhere, redirect):
            server.shutdown()
            server.server_close()


def test_no_request_bypasses_the_shared_opener(kit):
    for name in ("stack.py", "run.py"):
        assert "urlopen(" not in (_LOAD / name).read_text(), name


@pytest.mark.parametrize("uri", [
    "mongodb://u%40EXAMPLE.ORG@127.0.0.1:27017/?authMechanism=GSSAPI"
    "&authMechanismProperties=SERVICE_REALM:EXAMPLE.ORG,CANONICALIZE_HOST_NAME:true",
    "mongodb://127.0.0.1:27017/?tls=true",
    "mongodb://127.0.0.1:27017/?compressors=zlib",
    "mongodb://127.0.0.1:27017/?directConnection=false",
    "mongodb://127.0.0.1:27017/?authSource=admin",
    "mongodb://127.0.0.1:27017/?appName=x",
])
def test_seed_refuses_uri_options_it_does_not_need(kit, uri):
    seed, _, _ = kit
    seed.parse_uri(uri)  # the URI itself is valid: the refusal comes from the option allowlist
    with pytest.raises(SystemExit):
        seed.check_local_uri(uri)


def test_seed_accepts_its_own_uri_options(kit):
    seed, _, _ = kit
    seed.check_local_uri("mongodb://127.0.0.1:37117/?directConnection=true&serverSelectionTimeoutMS=500"
                         "&connectTimeoutMS=500")


def test_start_refuses_a_port_that_is_already_taken(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    other = socket.socket()
    other.bind(("127.0.0.1", 0))
    other.listen()
    try:
        monkeypatch.setitem(stack.PORTS, "go", other.getsockname()[1])
        monkeypatch.setattr(stack, "PORT_GRACE_S", 0.3)
        monkeypatch.setattr(stack, "spawn", lambda *a, **k: pytest.fail("started on a port another process holds"))
        with pytest.raises(SystemExit) as raised:
            stack.start("go", tmp_path, _go_state(stack))
        assert "already in use" in str(raised.value)
    finally:
        other.close()
    free = socket.socket()
    free.bind(("127.0.0.1", 0))
    port = free.getsockname()[1]
    free.close()
    assert not stack.port_answers(port)


class _FakeMongo:
    """A MongoDB client stand-in: getCmdLineOpts answers with opts (or raises
    it), and collection drops are recorded."""

    def __init__(self, opts):
        self.opts, self.dropped = opts, []
        self.admin = self

    def command(self, name):
        assert name == "getCmdLineOpts"
        if isinstance(self.opts, Exception):
            raise self.opts
        return self.opts

    def __getitem__(self, name):
        return _FakeDatabase(self.dropped)


class _FakeDatabase:
    def __init__(self, dropped):
        self.dropped = dropped

    def __getitem__(self, name):
        return _FakeCollection(name, self.dropped)


class _FakeCollection:
    def __init__(self, name, dropped):
        self.name, self.dropped = name, dropped

    def drop(self):
        self.dropped.append(self.name)


def _opts(dbpath):
    return {"parsed": {"storage": {"dbPath": dbpath}}, "ok": 1}


def test_mongodb_identity_needs_a_data_directory_inside_the_workdir(kit, tmp_path):
    _, stack, _ = kit
    workdir = tmp_path / "stack"
    workdir.mkdir()
    stack.check_mongo_identity(_FakeMongo(_opts(str(workdir / "mongo-data"))), workdir)
    link = tmp_path / "link"
    link.symlink_to(workdir)
    stack.check_mongo_identity(_FakeMongo(_opts(str(workdir.resolve() / "mongo-data"))), link)
    for opts in (_opts("/var/lib/mongodb"), _opts(str(tmp_path / "other")), _opts(str(workdir) + "-x/db"),
                 _opts("mongo-data"), _opts(None), {"parsed": {}}, {}, RuntimeError("not authorized")):
        with pytest.raises(SystemExit):
            stack.check_mongo_identity(_FakeMongo(opts), workdir)


def test_seed_drops_nothing_on_another_mongodb(kit, tmp_path, monkeypatch):
    seed, _, _ = kit
    client = _FakeMongo(_opts("/var/lib/mongodb"))
    monkeypatch.setattr(seed, "mongo_client", lambda *a, **k: client)
    argv = ["seed.py", "--uri", "mongodb://127.0.0.1:37117/?directConnection=true", "--db", "moso_load",
            "--data-out", str(tmp_path / "data.json")]
    monkeypatch.setattr(sys, "argv", argv + ["--workdir", str(tmp_path)])
    with pytest.raises(SystemExit) as raised:
        seed.main()
    assert "not this stack's" in str(raised.value)
    assert client.dropped == []
    # Without the work directory the check cannot decide, so the seed refuses.
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit):
        seed.main()
    assert client.dropped == []


def test_seed_checks_the_uri_before_it_opens_a_client(kit, tmp_path, monkeypatch):
    # The audited client factory also opens a client of its own for the audit
    # records, on the same URI, so the URI check must come before any client.
    seed, _, _ = kit
    opened = []
    monkeypatch.setattr(seed, "mongo_client", lambda *a, **k: opened.append(a) or _FakeMongo({}))
    monkeypatch.setattr(sys, "argv", ["seed.py", "--uri", "mongodb://db.example.org:27017/?directConnection=true",
                                      "--db", "moso_load", "--data-out", str(tmp_path / "data.json"),
                                      "--workdir", str(tmp_path)])
    with pytest.raises(SystemExit):
        seed.main()
    assert opened == []


def test_the_kit_opens_mongodb_clients_only_through_the_audited_factory(kit, tmp_path, monkeypatch):
    seed, stack, run = kit
    from mielenosoitukset_fi.utils import audit_trail

    opened = []
    monkeypatch.setattr(audit_trail, "mongo_client", lambda *a, **k: opened.append((a, k)) or "client")
    monkeypatch.setattr(stack, "_audited_client", None)
    for module in (seed, run):
        assert module.mongo_client("mongodb://127.0.0.1:1/", tmp_path, serverSelectionTimeoutMS=5) == "client"
    assert opened == [(("mongodb://127.0.0.1:1/",), {"serverSelectionTimeoutMS": 5})] * 2


def test_the_kit_does_not_read_the_operators_config_file(kit, tmp_path, monkeypatch):
    # Importing the audited factory loads the app's config module, which reads a
    # config file. The kit points it at the stack's own generated config, and
    # importing the kit's scripts loads nothing of the app.
    _, stack, _ = kit
    seen = []

    class Probe(type(sys)):
        # Reading the name is the import: record the config path it sees.
        def __getattr__(self, name):
            if name != "mongo_client":
                raise AttributeError(name)
            seen.append(os.environ.get("CONFIG_YAML_PATH"))
            return lambda *args, **kwargs: "client"

    monkeypatch.setitem(sys.modules, "mielenosoitukset_fi.utils.audit_trail",
                        Probe("mielenosoitukset_fi.utils.audit_trail"))
    monkeypatch.setattr(stack, "_audited_client", None)
    monkeypatch.setenv("CONFIG_YAML_PATH", "/operator/config.yaml")
    assert stack.audited_mongo_client("mongodb://127.0.0.1:1/", tmp_path) == "client"
    assert seen == [str(stack.paths(tmp_path)["config"])]
    assert os.environ["CONFIG_YAML_PATH"] == "/operator/config.yaml"
    probe = ("import sys; sys.path.insert(0, sys.argv[1]); import run, seed; "
             "print(any(m == 'config' or m.startswith('mielenosoitukset_fi') for m in sys.modules))")
    done = subprocess.run([sys.executable, "-I", "-c", probe, str(Path(stack.__file__).parent)],
                          capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "False", done.stderr


def _fake_redis(directory):
    """A loopback server that answers CONFIG GET dir like Redis (an error reply
    when directory is None) and records every command it receives."""
    commands = []

    def handle(conn):
        data = conn.recv(4096)
        commands.append(data)
        if b"CONFIG" in data and directory is None:
            conn.sendall(b"-ERR unknown command 'CONFIG'\r\n")
        elif b"CONFIG" in data:
            encoded = os.fsencode(directory)
            conn.sendall(b"*2\r\n$3\r\ndir\r\n$%d\r\n%s\r\n" % (len(encoded), encoded))
        else:
            conn.sendall(b"+OK\r\n")

    return _listener(handle), commands


def test_redis_is_flushed_only_when_it_is_the_stacks(kit, tmp_path, monkeypatch):
    _, stack, run = kit
    workdir = tmp_path / "stack"
    own = stack.paths(workdir)["redis_data"]
    own.mkdir(parents=True)
    for directory, ours in ((str(own), True), (str(tmp_path / "elsewhere"), False), ("redis-data", False),
                            (str(stack.REPO), False), (None, False)):
        sock, commands = _fake_redis(directory)
        try:
            monkeypatch.setitem(stack.PORTS, "redis", sock.getsockname()[1])
            if ours:
                run.flush_redis(workdir)
            else:
                with pytest.raises(SystemExit):
                    run.flush_redis(workdir)
            deadline = time.time() + 2
            while ours and len(commands) < 2 and time.time() < deadline:
                time.sleep(0.01)
            assert any(b"FLUSHALL" in c for c in commands) == ours, directory
        finally:
            sock.close()


def test_event_writer_checks_mongodb_before_writing(kit, tmp_path, monkeypatch):
    _, _, run = kit
    monkeypatch.setattr(run, "mongo_client", lambda *a, **k: _FakeMongo(_opts("/var/lib/mongodb")))
    started = []
    monkeypatch.setattr(run, "writer", lambda *a: started.append(a))
    action = {"do": "writes", "at_s": 0, "until_s": 1, "edit_per_s": 1, "publish_every_s": 1}
    with pytest.raises(SystemExit):
        run.do_action(action, tmp_path, None, time.time(), [])
    assert started == []


def test_start_saves_each_pid_before_waiting(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        monkeypatch.setattr(stack, "spawn", lambda *a, **k: proc.pid)
        monkeypatch.setattr(stack, "require_free_ports", lambda component: None)

        def time_out(*args, **kwargs):
            raise SystemExit("timed out waiting")

        monkeypatch.setattr(stack, "wait_http", time_out)
        with pytest.raises(SystemExit):
            stack.start("go", tmp_path, _go_state(stack))
        saved = stack.load_state(tmp_path)
        assert saved["procs"]["go"] == proc.pid
        assert saved["started"]["go"] == stack.process_start(proc.pid)
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("name", ["../escape", "a/b", ".hidden", "..", "", "x\ny", "x y"])
def test_scenario_names_must_be_plain_file_names(kit, tmp_path, monkeypatch, name):
    _, _, run = kit
    out = tmp_path / "out"
    monkeypatch.setattr(sys, "argv", ["run.py", "--workdir", str(tmp_path / "stack"), "--scenario", name,
                                      "--out", str(out)])
    with pytest.raises(SystemExit) as raised:
        run.main()
    assert "scenario name" in str(raised.value)
    assert not out.exists()


def test_plain_scenario_names_pass(kit):
    _, _, run = kit
    run.check_scenario_names(["busy", "burst-2", "spike_1.v2"])


def test_result_files_never_follow_a_symbolic_link(kit, tmp_path):
    _, _, run = kit
    out = tmp_path / "out"
    out.mkdir()
    target = tmp_path / "elsewhere.txt"
    target.write_text("original")
    for name in ("busy.run.json", "busy.loadgen.json"):
        (out / name).symlink_to(target)
    with pytest.raises(SystemExit):
        run.write_result(out / "busy.run.json", out, "{}")
    with pytest.raises(SystemExit):
        run.check_result_path(out / "busy.loadgen.json", out)
    assert target.read_text() == "original"
    with pytest.raises(SystemExit):
        run.write_result(tmp_path / "busy.run.json", out, "{}")
    _private_file(out / "old.run.json", "old")  # whatever the umask is
    run.write_result(out / "old.run.json", out, "new")
    run.write_result(out / "fresh.run.json", out, "{}")
    assert (out / "old.run.json").read_text() == "new" and (out / "fresh.run.json").read_text() == "{}"


def test_a_stale_worktree_git_file_is_refused(kit, tmp_path):
    _, stack, _ = kit
    moved = tmp_path / "moved-worktree"
    moved.mkdir()
    (moved / ".git").write_text("gitdir: /nonexistent/x\n")
    for inside in (moved, moved / "out"):
        with pytest.raises(SystemExit):
            stack.outside_repo(inside, "--out")
    plain = tmp_path / "plain"
    plain.mkdir()
    assert stack.outside_repo(plain / "out", "--out") == (plain / "out").resolve()


def test_down_and_status_work_on_a_stack_inside_a_work_tree(kit, tmp_path, monkeypatch, capsys):
    _, stack, _ = kit
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    subprocess.run(["git", "init", "-q", str(checkout)], check=True)
    workdir = checkout / "old-stack"
    workdir.mkdir(mode=0o700)
    os.chmod(workdir, 0o700)  # whatever the umask is
    stack.save_state(workdir, {"procs": {}, "args": {}, "started": {}})
    for argv in (["status"], ["stop", "go"], ["down"]):
        monkeypatch.setattr(sys, "argv", ["stack.py", *argv, "--workdir", str(workdir)])
        stack.main()
    assert json.loads(capsys.readouterr().out.splitlines()[0]) == {}
    for argv in (["up"], ["seed"], ["start", "go"], ["restart", "go"]):
        monkeypatch.setattr(sys, "argv", ["stack.py", *argv, "--workdir", str(workdir)])
        with pytest.raises(SystemExit) as raised:
            stack.main()
        assert "inside a git repository or work tree" in str(raised.value)


# --- The work directory and the state file are trusted only as far as they are checked ---


def _work_dir(tmp_path, name="work"):
    directory = tmp_path / name
    directory.mkdir(mode=0o700)
    os.chmod(directory, 0o700)  # whatever the umask is
    return directory


def _private_file(path, text="{}"):
    path.write_text(text)
    os.chmod(path, 0o600)
    return path


def _add_mode(path, bits):
    """Add permission bits to a real path. The tests only ever add group bits:
    no test file or directory is made readable or writable by the world. The
    world bits are covered with injected stat results (see _widened)."""
    os.chmod(path, stat.S_IMODE(os.stat(path).st_mode) | bits)


def _widened(info, extra):
    """The stat result with more permission bits, a full os.stat_result so that
    every caller can read it."""
    return os.stat_result((info.st_mode | extra,) + tuple(info)[1:])


def _info(mode, uid, nlink=1):
    """A minimal stat result for mode_problem."""
    return types.SimpleNamespace(st_mode=mode, st_uid=uid, st_nlink=nlink)


# Permission bits that let group or others write, as stat results can carry them.
OTHERS_CAN_WRITE = [stat.S_IWGRP, stat.S_IWOTH, stat.S_IWGRP | stat.S_IWOTH, stat.S_IRWXG, stat.S_IRWXO]


@pytest.mark.parametrize("directory", [True, False])
@pytest.mark.parametrize("extra", OTHERS_CAN_WRITE)
def test_a_stat_result_others_can_write_is_not_trusted(kit, extra, directory):
    _, stack, _ = kit
    kind = stat.S_IFDIR if directory else stat.S_IFREG
    info = _info(kind | stat.S_IRWXU | extra, os.geteuid())
    assert stack.mode_problem(info, directory) == "can be written by other users"


@pytest.mark.parametrize("directory", [True, False])
@pytest.mark.parametrize("extra", [0, stat.S_IRGRP, stat.S_IROTH, stat.S_IRGRP | stat.S_IXGRP | stat.S_IROTH | stat.S_IXOTH])
def test_a_stat_result_others_can_only_read_is_trusted(kit, extra, directory):
    _, stack, _ = kit
    kind = stat.S_IFDIR if directory else stat.S_IFREG
    info = _info(kind | stat.S_IRWXU | extra, os.geteuid())
    assert stack.mode_problem(info, directory) is None


def test_a_stat_result_of_another_owner_or_kind_is_not_trusted(kit):
    _, stack, _ = kit
    mine = os.geteuid()
    owned_elsewhere = _info(stat.S_IFREG | stat.S_IRWXU, mine + 1)
    assert "not owned by the current user" in stack.mode_problem(owned_elsewhere, False)
    as_dir = _info(stat.S_IFDIR | stat.S_IRWXU, mine)
    as_file = _info(stat.S_IFREG | stat.S_IRWXU, mine)
    link = _info(stat.S_IFLNK | stat.S_IRWXU, mine)
    assert "not a regular file" in stack.mode_problem(as_dir, False)
    assert "not a directory" in stack.mode_problem(as_file, True)
    assert stack.mode_problem(link, True) and stack.mode_problem(link, False)


def test_a_file_with_a_second_name_is_not_trusted_but_a_directory_may_have_many(kit):
    _, stack, _ = kit
    mine = os.geteuid()
    assert stack.mode_problem(_info(stat.S_IFREG | stat.S_IRWXU, mine, nlink=1), False) is None
    assert "more than one name" in stack.mode_problem(_info(stat.S_IFREG | stat.S_IRWXU, mine, nlink=2), False)
    # Subdirectories raise a directory's link count; that is not a second name.
    assert stack.mode_problem(_info(stat.S_IFDIR | stat.S_IRWXU, mine, nlink=7), True) is None


def test_a_state_file_with_a_second_name_is_refused_and_left_alone(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _private_file(directory / "state.json", '{"procs": {"go": 5}}')
    os.link(state, tmp_path / "another-name")
    with pytest.raises(SystemExit) as raised:
        stack.load_state(directory)
    assert "more than one name" in str(raised.value)
    with pytest.raises(SystemExit):
        stack.save_state(directory, {"procs": {}, "args": {}, "started": {}})
    assert (tmp_path / "another-name").read_text() == '{"procs": {"go": 5}}'


@pytest.mark.parametrize("extra", OTHERS_CAN_WRITE)
def test_a_work_directory_other_users_can_write_is_refused(kit, tmp_path, monkeypatch, extra):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    stack.check_trusted_dir(directory)
    real_lstat = os.lstat

    def lstat(path, *args, **kwargs):
        info = real_lstat(path, *args, **kwargs)
        return _widened(info, extra) if Path(path) == directory else info

    monkeypatch.setattr(stack.os, "lstat", lstat)
    with pytest.raises(SystemExit) as raised:
        stack.check_trusted_dir(directory)
    assert "written by other users" in str(raised.value)


def test_a_real_work_directory_that_group_can_write_is_refused(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    stack.check_trusted_dir(directory)
    _add_mode(directory, stat.S_IWGRP)
    with pytest.raises(SystemExit) as raised:
        stack.check_trusted_dir(directory)
    assert "written by other users" in str(raised.value)


def test_a_missing_work_directory_passes_and_a_file_does_not(kit, tmp_path):
    _, stack, _ = kit
    stack.check_trusted_dir(tmp_path / "not-yet")
    with pytest.raises(SystemExit) as raised:
        stack.check_trusted_dir(_private_file(tmp_path / "file"))
    assert "not a directory" in str(raised.value)


def test_a_work_directory_of_another_user_is_refused(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    monkeypatch.setattr(stack.os, "geteuid", lambda: os.stat(directory).st_uid + 1)
    with pytest.raises(SystemExit) as raised:
        stack.check_trusted_dir(directory)
    assert "not owned by the current user" in str(raised.value)


def test_a_work_directory_that_others_can_write_stops_every_command(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    stack.save_state(directory, {"procs": {}, "args": {}, "started": {}})
    _add_mode(directory, stat.S_IWGRP)
    for command in ("status", "down", "stop"):
        monkeypatch.setattr(sys, "argv", ["stack.py", command, "go", "--workdir", str(directory)])
        with pytest.raises(SystemExit) as raised:
            stack.main()
        assert "written by other users" in str(raised.value)


def test_a_symbolic_link_as_the_state_file_is_never_followed(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    target = _private_file(tmp_path / "target.json", '{"procs": {"go": 5}}')
    (directory / "state.json").symlink_to(target)
    with pytest.raises(SystemExit):
        stack.load_state(directory)
    with pytest.raises(SystemExit):
        stack.save_state(directory, {"procs": {}, "args": {}, "started": {}})
    assert target.read_text() == '{"procs": {"go": 5}}'


@pytest.mark.parametrize("extra", OTHERS_CAN_WRITE)
def test_a_state_file_other_users_can_write_is_refused_and_left_alone(kit, tmp_path, monkeypatch, extra):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _private_file(directory / "state.json", '{"procs": {"go": 5}}')
    real_fstat = os.fstat
    monkeypatch.setattr(stack.os, "fstat", lambda fd: _widened(real_fstat(fd), extra))
    with pytest.raises(SystemExit) as raised:
        stack.load_state(directory)
    assert "written by other users" in str(raised.value)
    with pytest.raises(SystemExit):
        stack.save_state(directory, {"procs": {}, "args": {}, "started": {}})
    assert state.read_text() == '{"procs": {"go": 5}}'  # not emptied on the way in


def test_a_real_state_file_that_group_can_write_is_refused_and_left_alone(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _private_file(directory / "state.json", '{"procs": {"go": 5}}')
    _add_mode(state, stat.S_IWGRP)
    with pytest.raises(SystemExit):
        stack.load_state(directory)
    with pytest.raises(SystemExit):
        stack.save_state(directory, {"procs": {}, "args": {}, "started": {}})
    assert state.read_text() == '{"procs": {"go": 5}}'


def test_a_state_file_of_another_user_is_refused(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    _private_file(directory / "state.json", '{"procs": {}}')
    stack.load_state(directory)
    owner = os.stat(directory).st_uid
    # The directory check passes (checked against the real owner), the file check does not.
    monkeypatch.setattr(stack, "check_trusted_dir", lambda path: None)
    monkeypatch.setattr(stack.os, "geteuid", lambda: owner + 1)
    with pytest.raises(SystemExit) as raised:
        stack.load_state(directory)
    assert "owned by the current user" in str(raised.value)


@pytest.mark.parametrize("text", ["not json", "[1, 2]", '"procs"', ""])
def test_a_state_file_that_is_not_a_json_object_is_refused(kit, tmp_path, text):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    _private_file(directory / "state.json", text)
    with pytest.raises(SystemExit):
        stack.load_state(directory)


def test_saving_state_closes_a_file_that_others_can_read(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _private_file(directory / "state.json", '{"old": true}')
    _add_mode(state, stat.S_IRGRP)
    assert stat.S_IMODE(os.stat(state).st_mode) != 0o600
    stack.save_state(directory, {"procs": {}, "args": {"control_token": "t"}, "started": {}})
    assert stat.S_IMODE(os.stat(state).st_mode) == 0o600
    assert json.loads(state.read_text())["args"]["control_token"] == "t"


def test_work_files_are_never_written_through_a_link(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    target = _private_file(tmp_path / "target", "keep")
    link = directory / "flask-config.yaml"
    link.symlink_to(target)
    with pytest.raises(SystemExit):
        stack.write_private(link, "new")
    assert target.read_text() == "keep"
    fresh = directory / "fresh.conf"
    stack.write_private(fresh, "one")
    stack.write_private(fresh, "two")
    assert fresh.read_text() == "two" and stat.S_IMODE(os.stat(fresh).st_mode) == 0o600


@pytest.mark.parametrize("name", ["flask-config.yaml", "httpd.conf", "apache-routing.conf"])
def test_generated_config_files_are_not_written_through_a_link(kit, tmp_path, monkeypatch, name):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    target = _private_file(tmp_path / "target", "keep")
    (directory / name).symlink_to(target)
    monkeypatch.setattr(stack, "require_free_ports", lambda component: None)
    state = _go_state(stack)
    state["args"].update({"python": sys.executable, "httpd": "/nonexistent"})
    with pytest.raises(SystemExit):
        stack.start("flask" if name == "flask-config.yaml" else "apache", directory, state)
    assert target.read_text() == "keep"


def test_a_log_file_that_is_a_link_is_refused_before_anything_starts(kit, tmp_path, monkeypatch):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    (directory / "logs").mkdir(mode=0o700)
    target = _private_file(tmp_path / "target", "keep")
    (directory / "logs" / "go.log").symlink_to(target)
    monkeypatch.setattr(stack.subprocess, "Popen",
                        lambda *a, **k: pytest.fail("a process was started although its log is a link"))
    with pytest.raises(SystemExit):
        stack.spawn(directory, "go", ["sleep", "30"])
    assert target.read_text() == "keep"


def test_the_state_records_the_command_line_of_each_process(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _go_state(stack)
    pid = stack.spawn(directory, "go", ["sleep", "30"])
    # The test process is the parent here: reap the child so it does not linger
    # as a zombie (when the kit runs on its own, init reaps its processes).
    threading.Thread(target=os.waitpid, args=(pid, 0), daemon=True).start()
    try:
        stack.record(directory, state, "go", pid)
        saved = stack.load_state(directory)
        assert saved["argv"]["go"] == ["sleep", "30"]
        assert saved["command"]["go"] == [stack.live_args(pid)]
        assert saved["started"]["go"] == stack.process_start(pid)
        # stop signals it, because every part of the record matches
        stack.stop("go", directory, state)
        deadline = time.time() + 5
        while stack.alive(pid) and time.time() < deadline:
            time.sleep(0.05)
        assert not stack.alive(pid)
    finally:
        try:
            os.killpg(pid, 9)
        except OSError:
            pass


def test_start_records_the_command_line_again_once_the_component_is_ready(kit, tmp_path, monkeypatch):
    # A program may retitle itself while it starts (Redis does), so both the
    # command line right after the spawn and the one after readiness are kept.
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        lines = iter(["sleep 30", "retitled 30"])
        monkeypatch.setattr(stack, "spawn", lambda *a, **k: proc.pid)
        monkeypatch.setattr(stack, "require_free_ports", lambda component: None)
        monkeypatch.setattr(stack, "wait_http", lambda *a, **k: None)
        monkeypatch.setattr(stack, "live_args", lambda pid: next(lines))
        stack.start("go", directory, _go_state(stack))
        assert stack.load_state(directory)["command"]["go"] == ["sleep 30", "retitled 30"]
    finally:
        proc.kill()
        proc.wait()


@pytest.mark.parametrize("pid", [True, False, 0, 1, -7, "12", None, 1.5])
def test_stop_refuses_a_recorded_process_id_that_is_not_a_real_one(kit, pid):
    _, stack, _ = kit
    assert "valid" in stack.stop_problem(pid, "Thu Jan  1 00:00:00 1970", ["sleep"])
    assert stack.alive(pid) is False


def test_stop_names_the_part_of_the_record_that_does_not_match(kit):
    _, stack, _ = kit
    leader = subprocess.Popen(["sleep", "30"], start_new_session=True)
    member = subprocess.Popen(["sleep", "30"])  # in this process's group, not a leader
    try:
        started, commands = stack.process_start(leader.pid), [stack.live_args(leader.pid)]
        assert stack.stop_problem(leader.pid, started, commands) is None
        assert "start time" in stack.stop_problem(leader.pid, "Thu Jan  1 00:00:00 1970", commands)
        assert "start time" in stack.stop_problem(leader.pid, None, commands)
        assert "no command line" in stack.stop_problem(leader.pid, started, None)
        assert "no command line" in stack.stop_problem(leader.pid, started, [])
        assert "not one the stack recorded" in stack.stop_problem(leader.pid, started, ["sleep 31"])
        assert "own process group" in stack.stop_problem(member.pid, stack.process_start(member.pid),
                                                         [stack.live_args(member.pid)])
    finally:
        for proc in (leader, member):
            proc.kill()
            proc.wait()


def test_down_leaves_a_process_that_the_state_cannot_vouch_for(kit, tmp_path, monkeypatch, capsys):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        # A state with the process ID and start time but no command line, as an
        # older or hand-written state would have.
        stack.save_state(directory, {"procs": {"go": proc.pid}, "args": {}, "started": {"go": stack.process_start(proc.pid)}})
        monkeypatch.setattr(sys, "argv", ["stack.py", "down", "--workdir", str(directory)])
        stack.main()
        assert proc.poll() is None
        assert f"not stopping pid {proc.pid}" in capsys.readouterr().err
    finally:
        proc.kill()
        proc.wait()


# --- Numeric values do not get a refused name past the allowlists ---


@pytest.mark.parametrize("args", [["--bind", "1"], ["-b", "1"], ["--bind=1"], ["-e", "1"], ["--env", "1"],
                                  ["-c", "1"], ["--config", "1"], ["--config=1"]])
def test_gunicorn_refused_names_stay_refused_with_a_numeric_value(kit, args):
    _, stack, _ = kit
    with pytest.raises(SystemExit):
        stack.check_profile({"gunicorn_args": args})


@pytest.mark.parametrize("params", [" hostname=1", " flushpackets=1", " flushwait=1", " route=1"])
def test_proxypass_parameter_names_outside_the_allowlist_stay_refused_with_a_numeric_value(kit, params):
    _, stack, _ = kit
    with pytest.raises(SystemExit):
        stack.check_profile({"apache": {"global": [], "variants": {"v": {"global": [], "flask": params}}}})


@pytest.mark.parametrize("line", ["Listen 1", "Include 1", "LoadModule 1", "ProxyPass 1", "ServerRoot 1"])
def test_apache_directive_names_outside_the_allowlist_stay_refused_with_a_numeric_value(kit, line):
    _, stack, _ = kit
    with pytest.raises(SystemExit):
        stack.check_profile({"apache": {"global": [line], "variants": {}}})


# --- Failing closed and failing fast while waiting for a port ---


@pytest.mark.parametrize("error", [OSError(errno.EACCES, "denied"), OSError(errno.ENETUNREACH, "unreachable"),
                                   TimeoutError("timed out"), OSError(errno.EHOSTUNREACH, "no route")])
def test_a_probe_error_other_than_refused_counts_as_a_taken_port(kit, monkeypatch, error):
    _, stack, _ = kit

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(stack.socket, "create_connection", fail)
    assert stack.port_answers(39999) is True
    monkeypatch.setattr(stack, "PORT_GRACE_S", 0.3)
    with pytest.raises(SystemExit) as raised:
        stack.require_free_ports("go")
    assert "already in use" in str(raised.value)


def test_a_refused_connection_counts_as_a_free_port(kit, monkeypatch):
    _, stack, _ = kit

    def refuse(*args, **kwargs):
        raise ConnectionRefusedError(errno.ECONNREFUSED, "refused")

    monkeypatch.setattr(stack.socket, "create_connection", refuse)
    assert stack.port_answers(39999) is False


def test_wait_port_fails_fast_for_a_child_that_has_exited(kit):
    _, stack, _ = kit
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait()
    started = time.time()
    with pytest.raises(SystemExit) as raised:
        stack.wait_port(port, child.pid, seconds=3)
    assert "exited" in str(raised.value)
    assert time.time() - started < 2


def test_result_files_are_owner_only(kit, tmp_path):
    _, _, run = kit
    out = tmp_path / "out"
    out.mkdir()
    run.write_result(out / "busy.run.json", out, "{}")
    assert stat.S_IMODE(os.stat(out / "busy.run.json").st_mode) == 0o600


# --- The results directory and the result files ---


def test_the_results_directory_is_created_closed_to_others(kit, tmp_path):
    _, _, run = kit
    out = tmp_path / "parent" / "results"
    run.prepare_out(out)
    assert stat.S_IMODE(os.stat(out).st_mode) == 0o700
    run.prepare_out(out)  # one of yours that already exists is fine


def test_an_existing_results_directory_that_group_can_write_is_refused(kit, tmp_path):
    _, _, run = kit
    out = _work_dir(tmp_path, "results")
    run.prepare_out(out)
    _add_mode(out, stat.S_IWGRP)
    with pytest.raises(SystemExit) as raised:
        run.prepare_out(out)
    assert "written by other users" in str(raised.value)


@pytest.mark.parametrize("extra", OTHERS_CAN_WRITE)
def test_a_results_directory_other_users_can_write_is_refused(kit, tmp_path, monkeypatch, extra):
    _, stack, run = kit
    out = _work_dir(tmp_path, "results")
    real_lstat = os.lstat

    def lstat(path, *args, **kwargs):
        info = real_lstat(path, *args, **kwargs)
        return _widened(info, extra) if Path(path) == out else info

    monkeypatch.setattr(stack.os, "lstat", lstat)
    with pytest.raises(SystemExit) as raised:
        run.prepare_out(out)
    assert "written by other users" in str(raised.value)


def test_a_results_path_that_is_a_file_or_a_link_is_refused(kit, tmp_path):
    _, _, run = kit
    plain_file = _private_file(tmp_path / "file")
    with pytest.raises(SystemExit) as raised:
        run.prepare_out(plain_file)
    assert "not a directory" in str(raised.value)
    real = _work_dir(tmp_path, "real")
    (tmp_path / "link").symlink_to(real)
    with pytest.raises(SystemExit):
        run.prepare_out(tmp_path / "link")


def test_a_result_is_never_written_through_a_second_name(kit, tmp_path):
    _, _, run = kit
    out = _work_dir(tmp_path, "results")
    victim = _private_file(tmp_path / "victim", "keep")
    os.link(victim, out / "busy.run.json")
    with pytest.raises(SystemExit) as raised:
        run.write_result(out / "busy.run.json", out, "result")
    assert "more than one name" in str(raised.value)
    assert victim.read_text() == "keep"


def test_a_result_name_that_is_a_link_is_refused_by_the_write_itself(kit, tmp_path, monkeypatch):
    # The name check runs first; the write must refuse a link on its own too.
    _, _, run = kit
    out = _work_dir(tmp_path, "results")
    victim = _private_file(tmp_path / "victim", "keep")
    (out / "busy.run.json").symlink_to(victim)
    monkeypatch.setattr(run, "check_result_path", lambda path, directory: path)
    with pytest.raises(SystemExit):
        run.write_result(out / "busy.run.json", out, "result")
    assert victim.read_text() == "keep"


def test_an_existing_result_file_is_set_to_owner_only(kit, tmp_path):
    _, _, run = kit
    out = _work_dir(tmp_path, "results")
    result = _private_file(out / "busy.run.json", "old")
    _add_mode(result, stat.S_IRGRP)
    assert stat.S_IMODE(os.stat(result).st_mode) != 0o600
    run.write_result(result, out, "new")
    assert result.read_text() == "new"
    assert stat.S_IMODE(os.stat(result).st_mode) == 0o600


# --- A process the stack refuses to stop stays in the state ---


def test_a_refused_stop_stays_in_the_state_while_the_process_runs(kit, tmp_path, monkeypatch, capsys):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    proc = subprocess.Popen(["sleep", "30"], start_new_session=True)
    try:
        state = _go_state(stack)
        state["procs"]["go"] = proc.pid
        state["started"]["go"] = stack.process_start(proc.pid)
        state["command"] = {"go": ["sleep 31"]}  # a command line this process does not report
        stack.stop("go", directory, state)
        assert proc.poll() is None
        saved = stack.load_state(directory)
        assert saved["procs"] == {}
        entry = saved["refused"][f"go-{proc.pid}"]
        assert entry["pid"] == proc.pid and entry["component"] == "go"
        assert "not one the stack recorded" in entry["reason"]
        # Another stop, with nothing recorded for it, keeps the entry while it runs.
        stack.stop("go", directory, saved)
        assert f"go-{proc.pid}" in stack.load_state(directory)["refused"]
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["stack.py", "status", "--workdir", str(directory)])
        stack.main()
        assert f"refused to stop pid {proc.pid}" in capsys.readouterr().err
    finally:
        proc.kill()
        proc.wait()
    # Once the process has exited, the next stop drops the entry.
    stack.stop("go", directory, stack.load_state(directory))
    assert stack.load_state(directory)["refused"] == {}


def test_a_stop_that_succeeds_leaves_nothing_refused(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    state = _go_state(stack)
    pid = stack.spawn(directory, "go", ["sleep", "30"])
    threading.Thread(target=os.waitpid, args=(pid, 0), daemon=True).start()
    try:
        stack.record(directory, state, "go", pid)
        stack.stop("go", directory, state)
        deadline = time.time() + 5
        while stack.alive(pid) and time.time() < deadline:
            time.sleep(0.05)
        assert not stack.alive(pid)
        assert stack.load_state(directory)["refused"] == {}
    finally:
        try:
            os.killpg(pid, 9)
        except OSError:
            pass


def test_a_refused_list_that_is_not_an_object_is_refused(kit, tmp_path):
    _, stack, _ = kit
    directory = _work_dir(tmp_path)
    _private_file(directory / "state.json", '{"refused": [1]}')
    with pytest.raises(SystemExit):
        stack.load_state(directory)


# --- The Apache config checks each profile line itself ---


@pytest.mark.parametrize("where", ["top", "variant", "flask"])
def test_the_apache_config_checks_every_kind_of_profile_line_itself(kit, tmp_path, where):
    # check_profile checks the profile when it is loaded; building the config
    # must not rely on that alone.
    _, stack, _ = kit
    apache = {"global": ["KeepAlive On"], "variants": {"v": {"global": ["Timeout 1"], "flask": " max=1"}}}
    if where == "top":
        apache["global"] = [f"Include {MARKER}"]
    elif where == "variant":
        apache["variants"]["v"]["global"] = [f"Include {MARKER}"]
    else:
        apache["variants"]["v"]["flask"] = f" hostname={MARKER}"
    with pytest.raises(SystemExit) as raised:
        stack.apache_config(tmp_path, "v", "/modules", apache)
    assert MARKER not in str(raised.value)


# --- Usage examples ---


@pytest.mark.parametrize("name", ["README.md", "run.py", "seed.py", "stack.py"])
def test_the_usage_examples_do_not_put_work_or_result_directories_in_a_shared_one(kit, name):
    text = (_LOAD / name).read_text()
    assert not re.search(r"--(workdir|out|data-out)[ =]/tmp", text), name
