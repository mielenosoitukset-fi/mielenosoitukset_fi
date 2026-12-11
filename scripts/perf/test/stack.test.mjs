// node --test 'scripts/perf/test/*.test.mjs' (needs `npm run app:build` first; CI runs it after the build)
import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { connect } from 'node:net';
import { join } from 'node:path';
import { test } from 'node:test';
import { repoRoot } from '../lib/definitions.mjs';
import { startStack } from '../fixtures/stack.mjs';

const built = existsSync(join(repoRoot, 'frontend/dist/client/.vite/manifest.json'));
const skip = built ? false : 'needs a client build (npm run app:build)';
const alive = pid => { try { process.kill(pid, 0); return true; } catch (error) { return error.code === 'EPERM'; } };
const gone = async (pid, ms) => {
  const until = Date.now() + ms;
  while (alive(pid) && Date.now() < until) await new Promise(done => setTimeout(done, 50));
  return !alive(pid);
};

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
