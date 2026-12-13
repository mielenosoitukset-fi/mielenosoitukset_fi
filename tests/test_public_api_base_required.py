"""The React host refuses to start without PUBLIC_API_BASE.

A default to the production API once sent every local and test host's reads to
the live site, so the address is required. The refusal happens before the host
loads its build or opens a port, so the negative cases need no build. The
production environment file must set the address, or the host would not start.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import socket
import subprocess
import time
from urllib.parse import urlsplit
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER = ROOT / "frontend" / "server.mjs"
SERVER_BUILD = ROOT / "frontend" / "dist" / "server" / "render.js"
PRODUCTION_ENVIRONMENT = ROOT / "deploy" / "public-app" / "environment"

requires_node = pytest.mark.skipif(not shutil.which("node"), reason="Node is needed to start the React host.")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _environment(port: int, **settings: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items()
           if key not in {"PUBLIC_API_BASE", "PUBLIC_API_LOCAL"}}
    env.update({"APP_PORT": str(port), "APP_ADDR": "127.0.0.1"}, **settings)
    return env


def test_production_environment_sets_api_base():
    # Read only: the deploy step installs this file as the host's environment.
    settings = [line.split("=", 1)[1].strip()
                for line in PRODUCTION_ENVIRONMENT.read_text(encoding="utf-8").splitlines()
                if line.strip().startswith("PUBLIC_API_BASE=")]
    assert len(settings) == 1, "deploy/public-app/environment must set PUBLIC_API_BASE exactly once"
    address = urlsplit(settings[0])
    assert address.scheme == "https" and address.hostname, "PUBLIC_API_BASE must be an https address"


@requires_node
@pytest.mark.parametrize("setting", [None, "", "   "])
def test_host_refuses_to_start_without_api_base(setting):
    port = _free_port()
    env = _environment(port) if setting is None else _environment(port, PUBLIC_API_BASE=setting)
    result = subprocess.run(["node", str(SERVER)], cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 1
    assert "PUBLIC_API_BASE is not set" in result.stderr
    with socket.socket() as client:
        assert client.connect_ex(("127.0.0.1", port)) != 0, "the host must not open its port"


@requires_node
@pytest.mark.skipif(not SERVER_BUILD.exists(), reason="Run `npm run app:build` to start the React host.")
def test_host_starts_with_api_base():
    port = _free_port()
    # A closed local port: /health makes no API read, so nothing is contacted.
    env = _environment(port, PUBLIC_API_BASE="http://127.0.0.1:9/api")
    process = subprocess.Popen(["node", str(SERVER)], cwd=ROOT, env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
    try:
        deadline = time.monotonic() + 20
        while True:
            assert process.poll() is None, process.stderr.read()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2) as response:
                    assert response.status == 200
                    break
            except OSError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.1)
    finally:
        process.terminate()
        process.wait(timeout=10)
