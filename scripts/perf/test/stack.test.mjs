// node --test 'scripts/perf/test/*.test.mjs' (needs `npm run app:build` first; CI runs it after the build)
import assert from 'node:assert/strict';
import { execFileSync, spawn } from 'node:child_process';
import { existsSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { connect } from 'node:net';
import { join } from 'node:path';
import { test } from 'node:test';
import { repoRoot } from '../lib/definitions.mjs';
import { appCommit, startStack } from '../fixtures/stack.mjs';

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
