"""The known-good Apache fingerprint: honest hashing, trusted record, written only after probes pass.

The script runs unprivileged here: APACHE_CONF_DIR, APACHE_KNOWN_GOOD_FILE and
APACHE_KNOWN_GOOD_OWNER_UID (the uid that must own the record directory; production
default is 0) are test overrides.
"""

import hashlib
import os
import shutil
import stat
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "deploy/apache_known_good.sh"
RELEASE = ROOT / "deploy/release_routing.sh"
SHA = "a" * 40


def _env(tmp_path, **extra):
    env = dict(os.environ, APACHE_CONF_DIR=str(tmp_path / "conf"),
               APACHE_KNOWN_GOOD_FILE=str(tmp_path / "state/record"),
               APACHE_KNOWN_GOOD_OWNER_UID=str(os.getuid()))
    env.update(extra)
    return env


def _conf(tmp_path):
    conf = tmp_path / "conf"
    (conf / "sites").mkdir(parents=True)
    (conf / "apache2.conf").write_text("main\n")
    (conf / "sites/a.conf").write_text("a\n")
    return conf


def _run(tmp_path, *args, **extra):
    return subprocess.run(["bash", str(SCRIPT), *args], env=_env(tmp_path, **extra),
                          capture_output=True, text=True, timeout=30)


def _reference(conf):
    out = subprocess.run("find -L . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum",
                         shell=True, cwd=conf, capture_output=True, check=True).stdout
    return hashlib.sha256(out).hexdigest()


def test_hash_matches_the_documented_definition(tmp_path):
    conf = _conf(tmp_path)
    result = _run(tmp_path, "hash")
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == _reference(conf)


def test_write_then_check_round_trip(tmp_path):
    _conf(tmp_path)
    assert _run(tmp_path, "write", SHA).returncode == 0
    line = (tmp_path / "state/record").read_text().split()
    assert len(line) == 3 and line[2] == SHA and len(line[0]) == 64
    assert _run(tmp_path, "check").returncode == 0


def test_check_fails_when_a_file_is_added_changed_or_removed(tmp_path):
    conf = _conf(tmp_path)
    assert _run(tmp_path, "write", SHA).returncode == 0
    (conf / "new.conf").write_text("x")
    assert _run(tmp_path, "check").returncode == 1
    (conf / "new.conf").unlink()
    assert _run(tmp_path, "check").returncode == 0
    (conf / "sites/a.conf").write_text("changed\n")
    assert _run(tmp_path, "check").returncode == 1
    (conf / "sites/a.conf").write_text("a\n")
    (conf / "sites/a.conf").unlink()
    assert _run(tmp_path, "check").returncode == 1


def test_bad_sha_and_bad_fingerprint_are_refused(tmp_path):
    _conf(tmp_path)
    for bad in ("abc", "A" * 40, "a" * 39, "a" * 41):
        assert _run(tmp_path, "write", bad).returncode == 2
    assert _run(tmp_path, "write", SHA, "nothex").returncode == 2
    assert not (tmp_path / "state").exists()


def test_missing_conf_dir_is_refused_everywhere(tmp_path):
    for args in (("hash",), ("write", SHA)):
        result = _run(tmp_path, *args)
        assert result.returncode == 1 and result.stdout == ""
    assert not (tmp_path / "state/record").exists()
    _conf(tmp_path)
    assert _run(tmp_path, "write", SHA).returncode == 0
    shutil.rmtree(tmp_path / "conf")
    assert _run(tmp_path, "check").returncode == 1


def test_empty_conf_dir_is_refused(tmp_path):
    (tmp_path / "conf").mkdir()
    assert _run(tmp_path, "hash").returncode == 1
    assert _run(tmp_path, "write", SHA).returncode == 1


def test_unreadable_file_or_directory_is_refused(tmp_path):
    if os.getuid() == 0:
        return
    conf = _conf(tmp_path)
    (conf / "sites/a.conf").chmod(0)
    try:
        result = _run(tmp_path, "hash")
        assert result.returncode == 1 and result.stdout == ""
    finally:
        (conf / "sites/a.conf").chmod(0o644)
    (conf / "sites").chmod(0)
    try:
        result = _run(tmp_path, "write", SHA)
        assert result.returncode == 1
        assert not (tmp_path / "state/record").exists()
    finally:
        (conf / "sites").chmod(0o755)


def test_symlink_loop_is_refused(tmp_path):
    conf = _conf(tmp_path)
    (conf / "loop").symlink_to("loop")
    (conf / "d1").symlink_to(conf / "d2")
    (conf / "d2").symlink_to(conf / "d1")
    # a looping link is not a regular file, so it is skipped or errors; either way a
    # partial hash is never printed alongside success
    result = _run(tmp_path, "hash")
    if result.returncode == 0:
        assert result.stdout.strip() == _reference(conf)
    else:
        assert result.stdout == ""


def test_write_uses_a_fingerprint_taken_earlier(tmp_path):
    conf = _conf(tmp_path)
    earlier = _run(tmp_path, "hash").stdout.strip()
    (conf / "late.conf").write_text("changed after the fingerprint")
    assert _run(tmp_path, "write", SHA, earlier).returncode == 0
    assert (tmp_path / "state/record").read_text().split()[0] == earlier
    assert _run(tmp_path, "check").returncode == 1


def test_untrusted_record_directory_is_refused(tmp_path):
    _conf(tmp_path)
    state = tmp_path / "state"
    state.mkdir()
    state.chmod(0o777)
    for args in (("write", SHA), ("check",)):
        result = _run(tmp_path, *args)
        assert result.returncode == 1
    assert not (state / "record").exists()
    state.chmod(0o755)
    # a directory owned by someone else than the expected owner is refused too
    result = _run(tmp_path, "write", SHA, APACHE_KNOWN_GOOD_OWNER_UID=str(os.getuid() + 1))
    assert result.returncode == 1
    assert _run(tmp_path, "write", SHA).returncode == 0


def test_malformed_record_fails_check(tmp_path):
    _conf(tmp_path)
    assert _run(tmp_path, "write", SHA).returncode == 0
    (tmp_path / "state/record").write_text("\n")
    assert _run(tmp_path, "check").returncode == 1


# --- release_routing.sh: the record is written only after every probe passes -------------------

def _release_env(tmp_path, stale=True):
    repo = tmp_path / "repo"
    (repo / "deploy/apache").mkdir(parents=True)
    shutil.copy(SCRIPT, repo / "deploy/apache_known_good.sh")
    (repo / "deploy/apache/react-ssr-routing.conf").write_text("# reviewed\n")
    include = tmp_path / "include.conf"
    include.write_text("# old\n" if stale else "# reviewed\n")
    vhost = tmp_path / "vhost.conf"
    vhost.write_text("Include /x/mielenosoitukset-react-ssr.conf\nProxyPass \"/\" http://127.0.0.1:1/\n")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    events = tmp_path / "events"
    events.touch()

    def stub(name, body):
        path = bin_dir / name
        path.write_text("#!/usr/bin/env bash\n" + body)
        path.chmod(0o755)

    stub("id", "echo 0\n")
    stub("sleep", "exit 0\n")
    stub("systemctl", 'echo "systemctl $*" >> "$EVENTS"\n')
    stub("apache2ctl", 'echo "apache2ctl $*" >> "$EVENTS"\n')
    # curl: writes the app marker to --output; fails (22) for any host path in FAIL_PATH.
    stub("curl", r'''out=; hdr=; url=
while (($#)); do
  case $1 in
    --output) out=$2; shift ;;
    --dump-header) hdr=$2; shift ;;
    http*) url=$1 ;;
  esac
  shift
done
echo "curl $url" >> "$EVENTS"
if [[ -n ${FAIL_PATH:-} && $url == *"$FAIL_PATH" && $url == http://127.0.0.1:8090* ]]; then exit 22; fi
[[ -n $out ]] && echo "/app-assets/" > "$out"
[[ -n $hdr ]] && : > "$hdr"
printf 200
''')
    (tmp_path / "conf").mkdir(exist_ok=True)
    (tmp_path / "conf/apache2.conf").write_text("conf\n")
    env = _env(tmp_path, PRODUCTION_REPO_DIR=str(repo), APACHE_ROUTING_INCLUDE=str(include),
               APACHE_ROUTING_VHOST=str(vhost), ROUTING_BACKUP_ROOT=str(tmp_path / "backups"),
               ROUTING_PROBE_TMPDIR=str(tmp_path), EVENTS=str(events),
               PATH=f"{bin_dir}:{os.environ['PATH']}")
    return env, include


def _release(env):
    return subprocess.run(["bash", str(RELEASE), SHA], env=env, capture_output=True, text=True, timeout=60)


def test_release_writes_the_record_after_all_probes_pass(tmp_path):
    env, include = _release_env(tmp_path)
    result = _release(env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert include.read_text() == "# reviewed\n"
    record = (tmp_path / "state/record").read_text().split()
    assert record[2] == SHA
    assert record[0] == _reference(tmp_path / "conf")
    assert subprocess.run(["bash", str(SCRIPT), "check"], env=env).returncode == 0


def test_release_records_the_fingerprint_taken_before_the_probes(tmp_path):
    env, _ = _release_env(tmp_path)
    # the probe changes the config directory: the record must still describe the checked config
    conf = tmp_path / "conf"
    before = _reference(conf)
    curl = tmp_path / "bin/curl"
    curl.write_text(curl.read_text() + f"echo late > {conf}/late.conf\n")
    assert _release(env).returncode == 0
    assert (tmp_path / "state/record").read_text().split()[0] == before


def test_failed_probe_rolls_back_and_writes_no_record(tmp_path):
    env, include = _release_env(tmp_path)
    env["FAIL_PATH"] = "/calendar/"
    result = _release(env)
    assert result.returncode != 0
    assert include.read_text() == "# old\n"
    assert not (tmp_path / "state/record").exists()


def test_unfingerprintable_config_does_not_fail_the_release_or_write(tmp_path):
    env, _ = _release_env(tmp_path)
    env["APACHE_CONF_DIR"] = str(tmp_path / "missing")
    result = _release(env)
    assert result.returncode == 0
    assert not (tmp_path / "state/record").exists()
    assert "warning" in result.stdout


def test_no_change_release_refreshes_the_record_after_a_probe_passes(tmp_path):
    env, _ = _release_env(tmp_path, stale=False)
    result = _release(env)
    assert result.returncode == 0, result.stderr + result.stdout
    assert (tmp_path / "state/record").read_text().split()[2] == SHA
    assert "systemctl reload" not in (tmp_path / "events").read_text()


def test_no_change_release_writes_nothing_when_probes_fail(tmp_path):
    env, _ = _release_env(tmp_path, stale=False)
    env["FAIL_PATH"] = "/cities"
    result = _release(env)
    assert result.returncode == 0
    assert not (tmp_path / "state/record").exists()
    assert "not updated" in result.stdout
