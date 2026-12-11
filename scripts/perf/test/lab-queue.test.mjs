// node --test 'scripts/perf/test/*.test.mjs'
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdtempSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

const cli = new URL('../lab-queue.mjs', import.meta.url).pathname;
const lockModule = new URL('../lib/lock.mjs', import.meta.url).href;

function lab(t) {
  const dir = mkdtempSync(join(tmpdir(), 'lab-queue-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  const env = { ...process.env, VELOCITY_LAB_QUEUE: join(dir, 'queue'), VELOCITY_LAB_LOCK: join(dir, 'lab.lock') };
  delete env.VELOCITY_LAB_QUEUE_LOG;
  return { dir, env };
}
const start = (env, lane, command) => {
  const child = spawn(process.execPath, [cli, lane, '1', '--', ...command], { env, stdio: ['ignore', 'pipe', 'pipe'] });
  child.output = '';
  child.stdout.on('data', chunk => { child.output += chunk; });
  child.stderr.on('data', chunk => { child.output += chunk; });
  child.done = new Promise(resolve => child.on('exit', code => resolve(code)));
  return child;
};

test('a job runs under the lock, keeps its exit code and leaves no ticket', async t => {
  const { dir, env } = lab(t);
  const job = start(env, 'one', ['/bin/sh', '-c', 'echo ran; exit 7']);
  assert.equal(await job.done, 7);
  assert.match(job.output, /ran/);
  assert.deepEqual(readdirSync(join(dir, 'queue')), []);
});

test('jobs run one at a time, in the order they queued', async t => {
  const { dir, env } = lab(t);
  const log = join(dir, 'log');
  const step = name => ['/bin/sh', '-c', `echo ${name}-start >> ${log}; sleep 0.4; echo ${name}-end >> ${log}`];
  const first = start(env, 'first', step('a'));
  await new Promise(resolve => setTimeout(resolve, 300));
  const second = start(env, 'second', step('b'));
  await new Promise(resolve => setTimeout(resolve, 100));
  const third = start(env, 'third', step('c'));
  assert.deepEqual(await Promise.all([first.done, second.done, third.done]), [0, 0, 0]);
  assert.deepEqual(readFileSync(log, 'utf8').trim().split('\n'), ['a-start', 'a-end', 'b-start', 'b-end', 'c-start', 'c-end']);
});

test('a short job goes before a long one that queued earlier, never before the running job', async t => {
  const { dir, env } = lab(t);
  const log = join(dir, 'log');
  const step = (name, seconds) => ['/bin/sh', '-c', `echo ${name} >> ${log}; sleep ${seconds}`];
  const startWith = (lane, max, command) => {
    const child = spawn(process.execPath, [cli, lane, String(max), '--', ...command], { env, stdio: 'ignore' });
    return new Promise(resolve => child.on('exit', code => resolve(code)));
  };
  const long1 = startWith('long1', 30, step('long1', 2.5));
  await new Promise(resolve => setTimeout(resolve, 500));
  const long2 = startWith('long2', 30, step('long2', 0.2));
  await new Promise(resolve => setTimeout(resolve, 500));
  const short = startWith('short', 5, step('short', 0.2));
  assert.deepEqual(await Promise.all([long1, long2, short]), [0, 0, 0]);
  assert.deepEqual(readFileSync(log, 'utf8').trim().split('\n'), ['long1', 'short', 'long2']);
  assert.deepEqual(readdirSync(join(dir, 'queue')), []);
});

test('every job is logged as queued, running and done, and --stats sums up the queue', async t => {
  const { dir, env } = lab(t);
  const first = start(env, 'first', ['/bin/sh', '-c', 'sleep 0.6']);
  await new Promise(resolve => setTimeout(resolve, 200));
  const second = start(env, 'second', ['/bin/sh', '-c', 'true']);
  assert.deepEqual(await Promise.all([first.done, second.done]), [0, 0]);
  const events = readFileSync(join(dir, 'moso-velocity-queue-lengths.log'), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(events.map(({ event, lane }) => `${lane} ${event}`),
    ['first queued', 'first running', 'second queued', 'first done', 'second running', 'second done']);
  const waited = events.find(({ lane, event }) => lane === 'second' && event === 'running');
  assert.equal(waited.position, 2);
  assert.ok(waited.waited_ms >= 200, `second waited ${waited.waited_ms} ms`);
  assert.equal(events.find(({ lane, event }) => lane === 'second' && event === 'queued').queue, 2);
  const stats = spawnSync(process.execPath, [cli, '--stats'], { env, encoding: 'utf8' });
  assert.equal(stats.status, 0, stats.stderr);
  assert.match(stats.stdout, /last 24 h: 2 jobs ran; wait p50 \d+ s, p95 \d+ s, max \d+ s; longest queue 2/);
  assert.match(stats.stdout, /^\d{4}-\d{2}-\d{2}T\d{2}:00Z {2}jobs 2, longest queue 2, max wait \d+ s$/m);
});

test('a locked harness run inside a queued job is refused', async t => {
  const { dir, env } = lab(t);
  const inner = join(dir, 'inner.mjs');
  writeFileSync(inner, `import { acquireLock } from ${JSON.stringify(lockModule)};
    try { await acquireLock(${JSON.stringify(join(dir, 'lab.lock'))}, { pollMs: 50 }); console.log('acquired'); }
    catch (error) { console.log('refused: ' + error.message); }
    process.exit(0);`);
  const job = start(env, 'outer', [process.execPath, inner]);
  assert.equal(await job.done, 0);
  assert.match(job.output, /refused: This run is already inside the queued job/);
});

test('bad arguments are refused and --list shows the queue', t => {
  const { env } = lab(t);
  for (const args of [['bad-lane', '1', '--', 'true'], ['ok', '0', '--', 'true'], ['ok', '46', '--', 'true'], ['ok', '1', 'true']]) {
    const result = spawnSync(process.execPath, [cli, ...args], { env, encoding: 'utf8' });
    assert.equal(result.status, 2, args.join(' '));
  }
  const list = spawnSync(process.execPath, [cli, '--list'], { env, encoding: 'utf8' });
  assert.equal(list.status, 0);
  assert.match(list.stdout, /queue empty/);
  assert.ok(!existsSync(join(env.VELOCITY_LAB_QUEUE, 'x')));
});
