// node --test 'scripts/perf/test/*.test.mjs'
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { STOP_REASON_MAX, addressFromTrace, createLiveGuard, domainMatcher, insideWindow, isStopStatus, readGate, requestBudget } from '../lib/live-guard.mjs';

test('the domain matcher takes the domain and its subdomains only', () => {
  const live = domainMatcher(['mielenosoitukset.fi']);
  assert.equal(live('https://mielenosoitukset.fi/'), true);
  assert.equal(live('https://cdn2.mielenosoitukset.fi/vendor/x.css'), true);
  assert.equal(live('https://notmielenosoitukset.fi/'), false);
  assert.equal(live('https://mielenosoitukset.fi.example.com/'), false);
  assert.equal(live('not a url'), false);
});

test('403, 429 and 5xx stop a live run; other statuses do not', () => {
  for (const status of [403, 429, 500, 503, 504]) assert.equal(isStopStatus(status), true, String(status));
  for (const status of [200, 204, 301, 304, 404]) assert.equal(isStopStatus(status), false, String(status));
});

test('the source address is an IPv4 address from the trace, rebuilt from its numbers', () => {
  assert.equal(addressFromTrace('fl=1f1\nh=1.1.1.1\nip=192.0.2.44\r\nts=1.5\n'), '192.0.2.44');
  assert.throws(() => addressFromTrace('h=1.1.1.1\nts=1.5\n'), /no ip= line/);
  for (const bad of ['ip=2001:db8::1', 'ip=192.0.2.44<script>', 'ip=192.0.2', 'ip=256.0.2.1', 'ip=01.0.2.1']) {
    assert.throws(() => addressFromTrace(bad), /not an IPv4 address/, bad);
  }
});

test('the night window is read in Helsinki time and wraps midnight', () => {
  // December: Helsinki is UTC+2. The windows here are made up.
  assert.equal(insideWindow('23:15-03:45', new Date('2026-12-11T21:14:00Z')), false); // 23:14
  assert.equal(insideWindow('23:15-03:45', new Date('2026-12-11T21:15:00Z')), true); // 23:15
  assert.equal(insideWindow('23:15-03:45', new Date('2026-12-12T01:44:00Z')), true); // 03:44
  assert.equal(insideWindow('23:15-03:45', new Date('2026-12-12T01:45:00Z')), false); // 03:45
  assert.equal(insideWindow('12:00-13:00', new Date('2026-12-11T10:30:00Z')), true); // 12:30
  assert.throws(() => insideWindow('nights', new Date()));
});

test('the budget counts a rolling minute and takes back uncounted requests', () => {
  let now = 0;
  const budget = requestBudget(3, 60000, () => now);
  budget.record('a');
  now = 10000; budget.record('b');
  now = 20000; budget.record('c');
  assert.equal(budget.inWindow(), 3);
  assert.equal(budget.waitMs(1), 40001); // until 'a' (at 0) leaves the window at 60000
  budget.forget('b');
  assert.equal(budget.waitMs(1), 0);
  assert.equal(budget.total, 2);
  assert.equal(budget.max, 3);
  now = 61000;
  assert.equal(budget.inWindow(), 1);
  assert.equal(budget.waitMs(3), 19001); // reserve equal to the cap waits until 'c' (at 20000) leaves too
});

// Made-up gate values: the real ones belong to the private protocol.
const BUDGET = 7;
const NIGHT = '01:00-02:00';
const STOP_TTFB_MS = 4321;

function gateDir(gate) {
  const dir = mkdtempSync(join(tmpdir(), 'live-guard-'));
  writeFileSync(join(dir, 'gate.json'), JSON.stringify({ ledger: 'ledger.jsonl', budget_rpm: BUDGET, night_closed_helsinki: NIGHT, ...gate }));
  writeFileSync(join(dir, 'ledger.jsonl'), '');
  return dir;
}

const day = Date.parse('2026-12-11T12:00:00Z'); // 14:00 in Helsinki
const options = dir => ({ gateFile: join(dir, 'gate.json'), lane: 'velocity-bench', ownerSession: 'local_test', plannedMinutes: 30,
  targetHost: 'mielenosoitukset.fi', paths: ['/cities'], domains: ['mielenosoitukset.fi'], stopTtfbMs: STOP_TTFB_MS,
  clock: () => day, trace: async () => '192.0.2.1' });

test('readGate makes the ledger path absolute and open strictly boolean', () => {
  const dir = gateDir({ open: 'yes' });
  const gate = readGate(join(dir, 'gate.json'));
  assert.equal(gate.open, false);
  assert.equal(gate.ledger, join(dir, 'ledger.jsonl'));
});

test('a guarded run writes start and end records and keeps the address out of its summary', async () => {
  const dir = gateDir({ open: true });
  const guard = createLiveGuard(options(dir));
  await guard.start();
  guard.onRequest('1#0', 'https://mielenosoitukset.fi/cities');
  guard.onRequest('2#0', 'https://fonts.googleapis.com/css2');
  guard.onRequest('3#0', 'https://cdn2.mielenosoitukset.fi/a.css');
  guard.onUncounted('3#0');
  await guard.end('ok');
  const [start, end] = readFileSync(join(dir, 'ledger.jsonl'), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.equal(start.kind, 'start');
  assert.equal(start.source_ip, '192.0.2.1');
  assert.equal(start.owner_session, 'local_test');
  assert.equal(start.rate_cap_rpm, BUDGET);
  assert.equal(start.ua_marker, 'moso-velocity-lab/velocity-bench');
  assert.equal(start.planned_end, '2026-12-11T12:30:00.000Z');
  const mostInOneMinute = 2;
  assert.deepEqual({ kind: end.kind, run_id: end.run_id, requests: end.requests, max_rpm: end.max_rpm, result: end.result },
    { kind: 'end', run_id: start.run_id, requests: 1, max_rpm: mostInOneMinute, result: 'ok' });
  assert.ok(!JSON.stringify(guard.summary()).includes('192.0.2.1'));
});

test('a closed gate or the night window refuses to start', async () => {
  await assert.rejects(createLiveGuard(options(gateDir({ open: false, reason: 'closed for test' }))).start(), /gate closed \(closed for test\)/);
  const night = { ...options(gateDir({ open: true })), clock: () => Date.parse('2026-12-10T23:30:00Z') }; // 01:30 in Helsinki
  await assert.rejects(createLiveGuard(night).start(), /night window/);
});

test('a stop response, slow TTFB, gate change or address change stops the run once', async () => {
  const dir = gateDir({ open: true });
  let address = '192.0.2.1';
  const guard = createLiveGuard({ ...options(dir), trace: async () => address });
  const stops = [];
  guard.onStop = reason => stops.push(reason);
  await guard.start();
  guard.onResponse('https://fonts.gstatic.com/x.woff2', 503, {});
  assert.equal(guard.stopReason, null);
  guard.onResponse('https://mielenosoitukset.fi/', 403, { 'CF-Mitigated': 'challenge' });
  assert.match(guard.stopReason, /cf-mitigated: challenge/);
  assert.equal(guard.stopKind, 'response');
  guard.onResponse('https://api.mielenosoitukset.fi/x', 503, {});
  assert.equal(stops.length, 1);

  const second = createLiveGuard({ ...options(gateDir({ open: true })), trace: async () => address });
  await second.start();
  second.afterLoad({ ttfb: STOP_TTFB_MS + 100 });
  assert.equal(second.stopKind, 'ttfb');

  const third = createLiveGuard({ ...options(dir), trace: async () => address });
  await third.start();
  address = '198.51.100.7';
  assert.match(await third.checkAddress(), /source address changed/);

  const fourthDir = gateDir({ open: true });
  const fourth = createLiveGuard(options(fourthDir));
  await fourth.start();
  writeFileSync(join(fourthDir, 'gate.json'), JSON.stringify({ open: false, reason: 'incident', ledger: 'ledger.jsonl', budget_rpm: BUDGET }));
  assert.match(fourth.check(), /gate closed \(incident\)/);
});

test('a gate copy from a controlling machine expires', async () => {
  let now = day;
  let gate = { open: true, budget_rpm: BUDGET, night_closed_helsinki: NIGHT, received_at: day };
  const records = [];
  const guard = createLiveGuard({ ...options(gateDir({ open: true })), gateFile: undefined, clock: () => now,
    gateSource: () => gate, appendLedger: async record => { records.push(record); } });
  await guard.start();
  assert.equal(records[0].kind, 'start');
  now = day + 20000;
  assert.equal(guard.check(), null);
  now = day + 31000;
  assert.match(guard.check(), /gate copy older than 30 s/);
  await guard.end(`paused:${guard.stopReason}`);
  assert.equal(records[1].result, 'paused:gate copy older than 30 s');
});

test('the gate budget must be a whole number above 0, at the start and during the run', async () => {
  const infinite = '1e999';
  for (const raw of [infinite, '"7"', '0', '-5', '1.5', 'null']) {
    const dir = gateDir({ open: true });
    writeFileSync(join(dir, 'gate.json'), `{"open": true, "ledger": "ledger.jsonl", "budget_rpm": ${raw}}`);
    assert.throws(() => createLiveGuard(options(dir)), /no budget_rpm \(a whole number above 0\)/, raw);
  }
  const dir = gateDir({ open: true });
  const guard = createLiveGuard(options(dir));
  await guard.start();
  assert.equal(guard.check(), null);
  writeFileSync(join(dir, 'gate.json'), `{"open": true, "ledger": "ledger.jsonl", "budget_rpm": ${infinite}}`);
  assert.match(guard.check(), /gate budget_rpm is not a whole number above 0/);
  assert.equal(guard.stopKind, 'gate');

  // A gate that cannot be read during the run stops it as well.
  const unreadableDir = gateDir({ open: true });
  const unreadable = createLiveGuard(options(unreadableDir));
  await unreadable.start();
  writeFileSync(join(unreadableDir, 'gate.json'), '{"open": tr');
  assert.match(unreadable.check(), /^gate unreadable: /);
});

test('a stop reason built from response text is cut to a bounded length', async () => {
  const guard = createLiveGuard(options(gateDir({ open: true })));
  await guard.start();
  guard.onResponse('https://mielenosoitukset.fi/', 403, { 'cf-mitigated': `challenge${'x'.repeat(5000)}` });
  assert.equal(guard.stopKind, 'response');
  assert.equal(guard.stopReason.length, STOP_REASON_MAX);
  assert.match(guard.stopReason, /cf-mitigated: challengex+…$/);
});

test('an exit path that cannot wait still writes the end record once', async () => {
  const dir = gateDir({ open: true });
  const guard = createLiveGuard(options(dir));
  guard.endNow('paused:before start');
  assert.equal(readFileSync(join(dir, 'ledger.jsonl'), 'utf8'), '', 'nothing to end before the start record');
  await guard.start();
  guard.endNow('paused:operator quit');
  await guard.end('ok');
  const records = readFileSync(join(dir, 'ledger.jsonl'), 'utf8').trim().split('\n').map(line => JSON.parse(line));
  assert.deepEqual(records.map(record => record.kind), ['start', 'end']);
  assert.equal(records[1].result, 'paused:operator quit');
  // bench.mjs ends the ledger this way on a second signal, on SIGHUP's stop and on any exit.
  const bench = readFileSync(new URL('../bench.mjs', import.meta.url), 'utf8');
  assert.match(bench, /guard\?\.endNow\('paused:operator quit'\);\s*process\.exit\(130\)/);
  assert.match(bench, /process\.on\('SIGHUP', onSignal\)/);
  assert.match(bench, /process\.on\('exit', onExit\)/);
});
