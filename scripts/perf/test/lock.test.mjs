// node --test scripts/perf/test/lock.test.mjs
import assert from 'node:assert/strict';
import { spawn, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, readdirSync, rmSync, statSync, symlinkSync, writeFileSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { DEFAULT_QUEUE, acquireLock, liveTickets, queueLog } from '../lib/lock.mjs';

function lab(t) {
  const dir = mkdtempSync(join(tmpdir(), 'lock-test-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return { queueDir: join(dir, 'queue'), file: join(dir, 'lab.lock'), dir };
}
const options = (queueDir, lane) => ({ queueDir, lane, pollMs: 50 });
const pause = ms => new Promise(resolve => setTimeout(resolve, ms));

test('jobs get the lock in the order they queued', async t => {
  const { queueDir, file } = lab(t);
  const order = [];
  const a = await acquireLock(file, options(queueDir, 'a'));
  const waiters = ['b', 'c', 'd'].map(async (lane, index) => {
    await pause(20 * index);
    const lock = await acquireLock(file, options(queueDir, lane));
    order.push(lane);
    await pause(30);
    await lock.release();
    return lock;
  });
  await pause(150);
  assert.deepEqual(liveTickets(queueDir).map(ticket => ticket.lane), ['a', 'b', 'c', 'd']);
  await a.release();
  const locks = await Promise.all(waiters);
  assert.deepEqual(order, ['b', 'c', 'd']);
  assert.ok(locks.every(lock => lock.contended));
  assert.equal(readdirSync(queueDir).length, 0, 'every ticket is removed after its release');
});

test('the next chunk goes behind a job that queued during the previous chunk', async t => {
  const { queueDir, file } = lab(t);
  const order = [];
  const first = await acquireLock(file, options(queueDir, 'bench'));
  const other = acquireLock(file, options(queueDir, 'other')).then(async lock => {
    order.push('other');
    await pause(30);
    await lock.release();
  });
  await pause(100);
  await first.release();
  const second = await acquireLock(file, options(queueDir, 'bench'));
  order.push('bench');
  await second.release();
  await other;
  assert.deepEqual(order, ['other', 'bench']);
  assert.equal(second.contended, true);
});

test('a lone job is not contended, and a dead ticket does not block', async t => {
  const { queueDir, file } = lab(t);
  const gone = spawn(process.execPath, ['-e', '0']);
  await new Promise(resolve => gone.on('exit', resolve));
  mkdirSync(queueDir, { recursive: true });
  writeFileSync(join(queueDir, `1000000000000000000-${gone.pid}-dead`), 'lane=dead\n');
  const lock = await acquireLock(file, options(queueDir, 'solo'));
  assert.equal(lock.position, 1);
  assert.equal(lock.contended, false);
  assert.ok(!existsSync(join(queueDir, `1000000000000000000-${gone.pid}-dead`)), 'the dead ticket is removed');
  // The ticket is readable by its owner only: the queue sits in /tmp.
  const [ticket] = readdirSync(queueDir).filter(name => name.endsWith('-solo'));
  assert.equal(statSync(join(queueDir, ticket)).mode & 0o777, 0o600);
  await lock.release();
});

test('a wrapped job ahead in the queue holds the chunk back until it ends', async t => {
  const { queueDir, file } = lab(t);
  mkdirSync(queueDir, { recursive: true });
  // A job of the wrapper: an older live ticket whose process holds the lock.
  const job = spawn('/bin/sh', ['-c', 'sleep 30'], { stdio: 'ignore' });
  t.after(() => job.kill('SIGKILL'));
  writeFileSync(join(queueDir, `1000000000000000000-${job.pid}-wrapped`), 'lane=wrapped\n');
  let got = false;
  const pending = acquireLock(file, options(queueDir, 'bench')).then(lock => { got = true; return lock; });
  await pause(300);
  assert.equal(got, false);
  job.kill('SIGKILL');
  const lock = await pending;
  assert.equal(lock.position, 2);
  assert.equal(lock.contended, true);
  await lock.release();
});

test('a run inside a queued job is refused instead of waiting for itself', async t => {
  const { queueDir, file, dir } = lab(t);
  mkdirSync(queueDir, { recursive: true });
  // This test process plays the wrapper: its ticket is in the queue and the child runs inside it.
  writeFileSync(join(queueDir, `1000000000000000000-${process.pid}-wrapper`), 'lane=wrapper\n');
  const script = join(dir, 'inner.mjs');
  writeFileSync(script, `import { acquireLock } from ${JSON.stringify(new URL('../lib/lock.mjs', import.meta.url).href)};
    try { await acquireLock(${JSON.stringify(file)}, { queueDir: ${JSON.stringify(queueDir)}, pollMs: 50 }); console.log('acquired'); }
    catch (error) { console.log('refused: ' + error.message); }
    process.exit(0);`);
  const child = spawn(process.execPath, [script], { stdio: ['ignore', 'pipe', 'inherit'] });
  let output = '';
  child.stdout.on('data', chunk => { output += chunk; });
  await new Promise(resolve => child.on('exit', resolve));
  assert.match(output, /^refused: This run is already inside the queued job/);
});

test('an overrun is logged and handed to the caller, who releases the lock', async t => {
  const { queueDir, file, dir } = lab(t);
  let overrun = null;
  const lock = await acquireLock(file, { ...options(queueDir, 'slow'), maxMinutes: 0.001, onOverrun: minutes => { overrun = minutes; } });
  await pause(200);
  assert.equal(overrun, 0.001);
  assert.match(readFileSync(join(dir, 'moso-velocity-queue-overruns.log'), 'utf8'), /slow chunk ran past 0.001 min; stopped/);
  await lock.release();
  assert.equal(readdirSync(queueDir).length, 0);
});

test('queue order: running, head, short, long, oldest first; a long job waiting an hour counts as short', t => {
  const { queueDir } = lab(t);
  mkdirSync(queueDir, { recursive: true });
  const now = 1800000000000000000n;
  const minutes = m => (now - BigInt(Math.round(m * 60)) * 1000000000n).toString();
  const ticket = (stamp, lane, max, states = [], pid = process.pid) => writeFileSync(join(queueDir, `${stamp}-${pid}-${lane}`),
    `lane=${lane} max_min=${max} queued=x cmd=sh\n${states.map(state => `state=${state}\n`).join('')}`);
  ticket(minutes(30), 'long', 30);
  ticket(minutes(1), 'short', 5);
  ticket(minutes(61), 'aged', 30);
  ticket(minutes(2), 'head', 30, ['head']);
  ticket(minutes(0.5), 'running', 45, ['head', 'running']);
  ticket(minutes(0.2), 'edge', 15);
  const gone = spawnSync(process.execPath, ['-e', '0']).pid;
  ticket(minutes(90), 'dead', 5, [], gone);
  assert.deepEqual(liveTickets(queueDir, { now }).map(entry => entry.lane), ['running', 'head', 'aged', 'short', 'edge', 'long']);
  assert.ok(!readdirSync(queueDir).some(name => name.endsWith('-dead')), 'a dead ticket is removed');
  // With a 30-minute limit every waiting job is short, so the oldest goes first.
  assert.deepEqual(liveTickets(queueDir, { now, shortMax: 30 }).map(entry => entry.lane), ['running', 'head', 'aged', 'long', 'short', 'edge']);
});

test('a ticket is marked head, then running once it holds the lock, and its cap counts from the lock', async t => {
  const { queueDir, file } = lab(t);
  const holder = await acquireLock(file, { ...options(queueDir, 'holder'), onOverrun: () => {} });
  t.after(() => holder.release());
  const holderTicket = readdirSync(queueDir)[0];
  assert.deepEqual(readFileSync(join(queueDir, holderTicket), 'utf8').match(/^state=\w+/gm), ['state=head', 'state=running']);
  const started = Date.now();
  let overrunAt = null;
  const waiting = acquireLock(file, { ...options(queueDir, 'capped'), maxMinutes: 0.03, onOverrun: () => { overrunAt = Date.now(); } });
  await pause(200);
  const waiterTicket = readdirSync(queueDir).find(name => name.endsWith('-capped'));
  assert.equal(readFileSync(join(queueDir, waiterTicket), 'utf8').match(/^state=/m), null, 'a waiting ticket has no state');
  await pause(1000);
  await holder.release();
  const capped = await waiting;
  t.after(() => capped.release());
  const lockedAt = Date.now();
  assert.deepEqual(readFileSync(join(queueDir, waiterTicket), 'utf8').match(/^state=\w+/gm), ['state=head', 'state=running']);
  await pause(2500);
  assert.ok(overrunAt, 'the cap ran out');
  assert.ok(overrunAt - lockedAt >= 1700, `the cap counted from the lock (${overrunAt - lockedAt} ms after it)`);
  assert.ok(overrunAt - started >= 2700, 'not from the queueing');
  await capped.release();
});

test('a run inside lockf or flock on the same lock, under another spelling of its path, is refused', t => {
  const { queueDir, dir } = lab(t);
  const lockTool = ['/usr/bin/lockf', '/usr/bin/flock', '/bin/flock'].find(path => existsSync(path));
  if (!lockTool) { t.skip('needs lockf or flock'); return; }
  mkdirSync(join(dir, 'real'));
  symlinkSync(join(dir, 'real'), join(dir, 'alias'));
  const script = join(dir, 'inner.mjs');
  writeFileSync(script, `import { acquireLock } from ${JSON.stringify(new URL('../lib/lock.mjs', import.meta.url).href)};
    try { await acquireLock(${JSON.stringify(join(dir, 'real', 'lab.lock'))}, { queueDir: ${JSON.stringify(queueDir)}, pollMs: 50 }); console.log('acquired'); }
    catch (error) { console.log('refused: ' + error.message); }
    process.exit(0);`);
  // The shell stays between the lock tool and node, so the holder is a grandparent.
  const inner = `${JSON.stringify(process.execPath)} ${JSON.stringify(script)}; :`;
  const args = lockTool.endsWith('lockf') ? ['-k', join(dir, 'alias', 'lab.lock'), 'sh', '-c', inner] : [join(dir, 'alias', 'lab.lock'), 'sh', '-c', inner];
  const result = spawnSync(lockTool, args, { encoding: 'utf8', timeout: 20000 });
  assert.match(result.stdout, /^refused: This run is already inside ".*(lockf|flock).*", which holds .*lab\.lock/, `${result.stdout}${result.stderr}`);
});

test('the default queue logs its lengths in the home directory, which a reboot keeps', () => {
  const saved = { log: process.env.VELOCITY_LAB_QUEUE_LOG, state: process.env.XDG_STATE_HOME };
  try {
    delete process.env.VELOCITY_LAB_QUEUE_LOG;
    delete process.env.XDG_STATE_HOME;
    assert.equal(queueLog(DEFAULT_QUEUE), join(homedir(), '.local', 'state', 'moso-velocity', 'queue-lengths.log'));
    assert.equal(queueLog('/x/queue'), '/x/moso-velocity-queue-lengths.log');
    process.env.VELOCITY_LAB_QUEUE_LOG = '/y/lengths.log';
    assert.equal(queueLog(DEFAULT_QUEUE), '/y/lengths.log');
  } finally {
    for (const [name, value] of [['VELOCITY_LAB_QUEUE_LOG', saved.log], ['XDG_STATE_HOME', saved.state]]) {
      if (value === undefined) delete process.env[name]; else process.env[name] = value;
    }
  }
});
