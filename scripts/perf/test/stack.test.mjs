// node --test 'scripts/perf/test/*.test.mjs' (needs `npm run app:build` first; CI runs it after the build)
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { connect } from 'node:net';
import { join } from 'node:path';
import { test } from 'node:test';
import { repoRoot } from '../lib/definitions.mjs';
import { appCommit, readRefusedLog, startStack } from '../fixtures/stack.mjs';

const built = existsSync(join(repoRoot, 'frontend/dist/client/.vite/manifest.json'));
const skip = built ? false : 'needs a client build (npm run app:build)';
const alive = pid => { try { process.kill(pid, 0); return true; } catch (error) { return error.code === 'EPERM'; } };
const gone = async (pid, ms) => {
  const until = Date.now() + ms;
  while (alive(pid) && Date.now() < until) await new Promise(done => setTimeout(done, 50));
  return !alive(pid);
};

test('a target built from an unpacked commit names its commit from .lab-commit', t => {
  const dir = mkdtempSync(join(tmpdir(), 'app-commit-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  assert.equal(appCommit(dir), null);
  writeFileSync(join(dir, '.lab-commit'), 'a8655e25\n');
  assert.equal(appCommit(dir), null, 'only a full commit id counts');
  writeFileSync(join(dir, '.lab-commit'), 'a8655e256ebdd2dbe97f80015125a0026e7223ed\n');
  assert.equal(appCommit(dir), 'a8655e256ebdd2dbe97f80015125a0026e7223ed');
  assert.match(appCommit(repoRoot), /^[0-9a-f]{40}$/);
});

test('stop ends the host even while a request is still open', { skip, timeout: 60000 }, async () => {
  const stack = await startStack({ appRoot: repoRoot, repoRoot });
  const { port } = new URL(stack.baseUrl);
  // A request whose headers never finish keeps the host's graceful close waiting.
  const socket = connect(Number(port), '127.0.0.1');
  socket.on('error', () => {});
  await new Promise(resolve => socket.once('connect', resolve));
  socket.write('GET /health HTTP/1.1\r\nHost: 127.0.0.1\r\n');
  await new Promise(done => setTimeout(done, 200));
  const started = Date.now();
  try {
    await stack.stop();
    // Checked while the request is still open: stop() itself must have ended the host.
    assert.ok(await gone(stack.pid, 500), `host ${stack.pid} is still running after stop()`);
    assert.ok(Date.now() - started < 8000, `stop() took ${Date.now() - started} ms`);
  } finally {
    socket.destroy();
  }
});

test('the host does not outlive a signal sent to budgets.mjs alone', { skip, timeout: 120000 }, async () => {
  const children = pid => {
    try { return execFileSync('pgrep', ['-P', String(pid)], { encoding: 'utf8' }).split('\n').filter(Boolean).map(Number); }
    catch { return []; }
  };
  for (const [signal, code] of [['SIGTERM', 143], ['SIGINT', 130], ['SIGHUP', 129]]) {
    const harness = spawn(process.execPath, [join(repoRoot, 'scripts/perf/budgets.mjs'), '--out', '/dev/null'],
      { stdio: ['ignore', 'ignore', 'inherit'] });
    const exited = new Promise(resolve => harness.on('exit', resolve));
    // The fixture host is the harness's only child process.
    let host;
    for (let i = 0; i < 200 && !host; i++) {
      await new Promise(done => setTimeout(done, 100));
      host = children(harness.pid)[0];
    }
    assert.ok(host, `${signal}: no fixture host started`);
    harness.kill(signal);
    assert.equal(await exited, code, `${signal}: harness exit code`);
    assert.ok(await gone(host, 2000), `${signal}: host ${host} outlived its harness`);
  }
});

test('the host does not outlive a harness that exits without stop', { skip, timeout: 60000 }, async () => {
  const script = `
    const { startStack } = await import(${JSON.stringify(new URL('../fixtures/stack.mjs', import.meta.url).href)});
    const stack = await startStack({ appRoot: ${JSON.stringify(repoRoot)}, repoRoot: ${JSON.stringify(repoRoot)} });
    console.log(stack.pid);
    process.exit(0);`;
  const harness = spawn(process.execPath, ['--input-type=module', '-e', script], { stdio: ['ignore', 'pipe', 'inherit'] });
  let output = '';
  harness.stdout.on('data', chunk => { output += chunk; });
  await new Promise(resolve => harness.on('exit', resolve));
  const pid = Number(output.trim());
  assert.ok(pid > 0, `no host pid printed: ${output}`);
  assert.ok(await gone(pid, 2000), `host ${pid} outlived its harness`);
});

// A small host in place of the React build, and a stand-in for sudo that runs
// the command as the same user (or refuses), so only the plumbing is checked
// here; that the users differ is sudo's part.
function otherUser(t) {
  const dir = realpathSync(mkdtempSync(join(tmpdir(), 'stack-user-')));
  const appRoot = join(dir, 'app');
  mkdirSync(join(appRoot, 'frontend/dist/client/.vite'), { recursive: true });
  writeFileSync(join(appRoot, 'frontend/dist/client/.vite/manifest.json'), '{}');
  writeFileSync(join(appRoot, 'frontend/server.mjs'), `
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
const helper = spawn(process.execPath, ['-e', 'process.on("SIGTERM", () => {}); setInterval(() => {}, 1000)'], { stdio: 'ignore' });
createServer(async (request, response) => {
  if (request.url === '/out') await fetch('http://192.0.2.1/').catch(() => {});
  response.end(JSON.stringify({ pid: process.pid, helper: helper.pid, cwd: process.cwd(), env: Object.keys(process.env) }));
}).listen(Number(process.env.APP_PORT), process.env.APP_ADDR);
`);
  const bin = join(dir, 'bin');
  mkdirSync(bin);
  writeFileSync(join(bin, 'sudo'), `#!/bin/sh\necho "$*" >> ${dir}/sudo.log\n[ "$4" = labbuild ] || { echo "sudo: a password is required" >&2; exit 1; }\nshift 5\ncase "$*" in *geteuid*) echo "${process.version} \${FAKE_UID:-65534}"; exit 0 ;; esac\nexec "$@"\n`, { mode: 0o755 });
  const path = process.env.PATH;
  process.env.PATH = `${bin}:${path}`;
  t.after(() => { process.env.PATH = path; rmSync(dir, { recursive: true, force: true }); });
  return { dir, appRoot };
}

test('a host under another user starts through sudo, reports refused connections and stops with its helpers', { timeout: 60000 }, async t => {
  const { dir, appRoot } = otherUser(t);
  const stack = await startStack({ appRoot, repoRoot, targetUser: 'labbuild' });
  let host;
  try {
    host = await (await fetch(`${stack.baseUrl}/`)).json();
    assert.equal(host.cwd, '/', 'not a directory the other user may be unable to enter');
    assert.ok(!host.env.includes('HOME'), 'the caller\'s environment stays out');
    assert.deepEqual(stack.refusedConnections(), []);
    await fetch(`${stack.baseUrl}/out`);
    assert.deepEqual(stack.refusedConnections().map(({ host: to }) => to), ['192.0.2.1']);
  } finally {
    await stack.stop();
  }
  assert.ok(await gone(host.pid, 1000), 'the host is still running after stop()');
  assert.ok(await gone(host.helper, 1000), 'a process the host started is still running after stop()');
  for (const line of readFileSync(join(dir, 'sudo.log'), 'utf8').trim().split('\n')) assert.match(line, /^-n -H -u labbuild -- \/usr\/bin\/env -i /);
});

test('without the right to run as the other user, no host starts', async t => {
  const { appRoot } = otherUser(t);
  await assert.rejects(startStack({ appRoot, repoRoot, targetUser: 'nobody-else' }), /as nobody-else, so the host is not started: sudo: a password is required/);
  await assert.rejects(startStack({ appRoot, repoRoot, targetUser: '#0' }), /is not a plain user name/);
  await assert.rejects(startStack({ appRoot, repoRoot, targetUser: '' }), /is not a plain user name/);
});

test('root and the caller are not accepted as the other user', async t => {
  const { appRoot } = otherUser(t);
  t.after(() => { delete process.env.FAKE_UID; });
  process.env.FAKE_UID = '0';
  await assert.rejects(startStack({ appRoot, repoRoot, targetUser: 'labbuild' }), /labbuild is root/);
  process.env.FAKE_UID = String(process.geteuid());
  await assert.rejects(startStack({ appRoot, repoRoot, targetUser: 'labbuild' }), /labbuild is (root|the user running this)/);
});

test('a line that is not a record counts as a refused connection and hides no other', t => {
  const dir = mkdtempSync(join(tmpdir(), 'refused-log-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const log = join(dir, 'log');
  assert.deepEqual(readRefusedLog(log), []);
  writeFileSync(log, '');
  assert.deepEqual(readRefusedLog(log), []);
  writeFileSync(log, '{"at":"x","host":"192.0.2.1","port":80}\nnot json\nnull\n{"host":5}\n{"at":"y","host":"192.0.2.2","port":443}\n');
  assert.deepEqual(readRefusedLog(log).map(({ host }) => host), ['192.0.2.1', 'unreadable', 'unreadable', 'unreadable', '192.0.2.2']);
  writeFileSync(log, `{"host":"192.0.2.1","port":80}\n${'x'.repeat(2 * 1024 * 1024)}`);
  assert.deepEqual(readRefusedLog(log).map(({ host }) => host), ['192.0.2.1', 'unreadable']);
});

test('.lab-commit is read only as a small regular file', { timeout: 10000 }, t => {
  const dir = mkdtempSync(join(tmpdir(), 'app-commit-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const file = join(dir, '.lab-commit');
  const read = () => appCommit(dir, { unpacked: true });
  writeFileSync(join(dir, 'elsewhere'), `${'a'.repeat(40)}\n`);
  symlinkSync(join(dir, 'elsewhere'), file);
  assert.equal(read(), null);
  rmSync(file);
  execFileSync('mkfifo', [file]);
  assert.equal(read(), null);
  rmSync(file);
  writeFileSync(file, `${'a'.repeat(40)}${' '.repeat(100)}`);
  assert.equal(read(), null);
  writeFileSync(file, `${'a'.repeat(40)}\n`);
  assert.equal(read(), 'a'.repeat(40));
});

test('a host under another user does not outlive a killed harness', { timeout: 60000 }, async t => {
  const { appRoot } = otherUser(t);
  const harness = spawn(process.execPath, ['--input-type=module', '-e', `
    import { startStack } from ${JSON.stringify(new URL('../fixtures/stack.mjs', import.meta.url).href)};
    const stack = await startStack({ appRoot: ${JSON.stringify(appRoot)}, repoRoot: ${JSON.stringify(repoRoot)}, targetUser: 'labbuild' });
    console.log(await (await fetch(stack.baseUrl)).text());
  `], { stdio: ['ignore', 'pipe', 'inherit'] });
  const { pid, helper } = JSON.parse(await new Promise(resolve => harness.stdout.once('data', resolve)));
  harness.kill('SIGKILL');
  assert.ok(await gone(pid, 8000), 'the host outlived the harness');
  assert.ok(await gone(helper, 8000), 'a process the host started outlived the harness');
});

test('a commit unpacked by another user is read from .lab-commit, never through git', t => {
  const dir = mkdtempSync(join(tmpdir(), 'app-commit-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  execFileSync('git', ['init', '-q', dir]);
  execFileSync('git', ['-C', dir, '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', 'commit', '-q', '--allow-empty', '-m', 'x']);
  assert.match(appCommit(dir), /^[0-9a-f]{40}$/);
  assert.equal(appCommit(dir, { unpacked: true }), null);
});
