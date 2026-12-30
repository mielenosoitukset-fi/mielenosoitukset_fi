// Checks the React host's lockdown gate when the status read fails.
import assert from 'node:assert/strict';
import { availabilityReader, AVAILABILITY_GRACE_MS } from '../frontend/public-availability.mjs';

function harness(override = () => false) {
  let t = 1_000_000;
  let reply = { available: true };
  const fetcher = async () => {
    if (reply === 'fail') throw new Error('timeout');
    return { ok: true, json: async () => reply };
  };
  const read = availabilityReader('http://api', fetcher, () => t, override, () => {});
  return { read, set: value => { reply = value; }, advance: ms => { t += ms; } };
}

{ // read fails after open: stays open inside the window, closes after it
  const g = harness();
  assert.equal(await g.read(), true);
  g.set('fail'); g.advance(2000);
  assert.equal(await g.read(), true);
  g.advance(AVAILABILITY_GRACE_MS - 5000);
  assert.equal(await g.read(), true);
  g.advance(10_000);
  assert.equal(await g.read(), false);
  g.set({ available: true }); g.advance(2000);
  assert.equal(await g.read(), true);
}
{ // read fails after locked: stays locked; explicit open reopens
  const g = harness();
  await g.read();
  g.set({ available: false }); g.advance(2000);
  assert.equal(await g.read(), false, 'a lockdown applies at once');
  g.set('fail');
  for (let i = 0; i < 3; i++) {
    g.advance(AVAILABILITY_GRACE_MS);
    assert.equal(await g.read(), false, 'a failed read never reopens');
  }
  g.set({ available: true }); g.advance(2000);
  assert.equal(await g.read(), true);
}
{ // restart during outage: open unless the override says closed
  let closed = false;
  const g = harness(() => closed);
  g.set('fail');
  assert.equal(await g.read(), true);
  g.advance(AVAILABILITY_GRACE_MS * 4);
  assert.equal(await g.read(), true);
  closed = true; g.advance(2000);
  assert.equal(await g.read(), false);
  g.set({ available: true }); g.advance(2000);
  assert.equal(await g.read(), true);
}
{ // override closes after an open answer when the read fails
  let closed = false;
  const g = harness(() => closed);
  assert.equal(await g.read(), true);
  g.set('fail'); closed = true; g.advance(2000);
  assert.equal(await g.read(), false);
}
{ // a slow status read does not hold requests once a read has finished
  let release;
  let calls = 0;
  let t = 1_000_000;
  let slow = false;
  const fetcher = async () => {
    calls += 1;
    if (slow) await new Promise((resolve) => { release = resolve; });
    return { ok: true, json: async () => ({ available: !slow }) };
  };
  const read = availabilityReader('http://api', fetcher, () => t, () => false, () => {}, 20);
  assert.equal(await read(), true);
  slow = true; t += 2000;
  const started = Date.now();
  const answers = await Promise.all(Array.from({ length: 20 }, () => read()));
  assert.ok(Date.now() - started < 500, 'requests waited for the slow read');
  assert.deepEqual(new Set(answers), new Set([true]), 'the last answer serves while the read is slow');
  assert.equal(calls, 2, 'one coalesced read in flight');
  release();
  await new Promise((resolve) => setTimeout(resolve, 10));
  assert.equal(await read(), false, 'the slow read applies when it arrives');
}
{ // the first read is awaited even when it is slow
  const fetcher = async () => {
    await new Promise((resolve) => setTimeout(resolve, 40));
    return { ok: true, json: async () => ({ available: false }) };
  };
  const read = availabilityReader('http://api', fetcher, () => 1, () => false, () => {}, 1);
  assert.equal(await read(), false, 'a process started during a lockdown never serves first');
}
// A gate whose reads the test controls: `hold()` makes the next read wait for
// the returned release(), ignoring its timeout as a broken fetch would.
function slowGate(override = () => false, { wait = 20, stuck = 2500 } = {}) {
  let t = 1_000_000;
  let reply = { available: true };
  let gate = null;
  let calls = 0;
  const fetcher = async () => {
    calls += 1;
    const g = gate;
    gate = null;
    if (g) await g.promise;
    if (reply === 'fail') throw new Error('timeout');
    return { ok: true, json: async () => reply };
  };
  const read = availabilityReader('http://api', fetcher, () => t, override, () => {}, wait, stuck);
  return {
    read,
    set: (value) => { reply = value; },
    advance: (ms) => { t += ms; },
    calls: () => calls,
    hold: () => {
      let release;
      gate = { promise: new Promise((resolve) => { release = resolve; }) };
      return release;
    },
  };
}
const settled = () => new Promise((resolve) => setTimeout(resolve, 5));

{ // a known lockdown holds while a slow read is in flight
  const g = slowGate();
  g.set({ available: false });
  assert.equal(await g.read(), false);
  g.set({ available: true });
  const release = g.hold(); g.advance(2000);
  const answers = await Promise.all(Array.from({ length: 10 }, () => g.read()));
  assert.ok(answers.every((a) => a === false), 'a slow read never reopens a known lockdown early');
  release(); await settled();
}
{ // after a failed read with the override present, a slow read keeps the gate closed
  let overridePresent = false;
  const g = slowGate(() => overridePresent);
  assert.equal(await g.read(), true);
  overridePresent = true;
  g.set('fail'); g.advance(2000);
  assert.equal(await g.read(), false, 'a failed read with the override closes');
  const release = g.hold(); g.advance(2000);
  const answers = await Promise.all(Array.from({ length: 10 }, () => g.read()));
  assert.ok(answers.every((a) => a === false), 'a slow read keeps the override');
  release(); await settled();
}
{ // a read that ignores its timeout counts as failed; its late answer is dropped
  const failures = [];
  let t = 1_000_000;
  let reply = { available: true };
  let held = null;
  let calls = 0;
  const fetcher = async () => {
    calls += 1;
    const h = held;
    held = null;
    if (h) await h;
    const answer = reply;
    return { ok: true, json: async () => answer };
  };
  const read = availabilityReader('http://api', fetcher, () => t, () => false, (m) => failures.push(m), 20, 2500);
  assert.equal(await read(), true);
  let release;
  held = new Promise((resolve) => { release = resolve; });
  t += 2000;
  assert.equal(await read(), true, 'the last answer serves while the read is slow');
  assert.equal(calls, 2);
  t += 2500;
  assert.equal(await read(), true, 'a stuck read after an open answer stays open inside the grace window');
  assert.equal(failures.length, 1, 'a stuck read counts as a failed read');
  reply = { available: false };
  t += 1000;
  assert.equal(await read(), false, 'a new read starts after a stuck one and applies');
  assert.equal(calls, 3);
  reply = { available: true };
  release(); // the stuck read now answers "open"
  await settled();
  assert.equal(await read(), false, "a stuck read's late answer never overrides a newer one");
}
// resolvesWithin resolves to { done, value }: whether the promise settled within
// ms of real time, so a test can show that a request is still waiting.
const resolvesWithin = (promise, ms) => Promise.race([
  promise.then((value) => ({ done: true, value })),
  new Promise((resolve) => setTimeout(() => resolve({ done: false }), ms)),
]);

{ // B0: a stuck read after a known lockdown stays closed; its late "open" is dropped
  const g = slowGate(() => false);
  g.set({ available: false });
  assert.equal(await g.read(), false);
  g.set({ available: true }); // the stuck read will answer "open" when released
  const release = g.hold(); g.advance(2000);
  assert.equal(await g.read(), false, 'a known lockdown holds while the read is slow');
  g.advance(2500);
  assert.equal(await g.read(), false, 'a stuck read after a known lockdown never reopens');
  release(); await settled();
  assert.equal(await g.read(), false, "a stuck read's late 'open' never reopens a known lockdown");
}
{ // the stuck read after a known lockdown counts as a failed read
  const failures = [];
  let t = 1_000_000;
  let reply = { available: false };
  let held = null;
  const fetcher = async () => {
    const h = held;
    held = null;
    if (h) await h;
    return { ok: true, json: async () => reply };
  };
  const read = availabilityReader('http://api', fetcher, () => t, () => false, (m) => failures.push(m), 20, 2500);
  assert.equal(await read(), false);
  let release;
  held = new Promise((resolve) => { release = resolve; });
  t += 2000;
  await read();
  t += 2500;
  assert.equal(await read(), false);
  assert.equal(failures.length, 1, 'a stuck read counts as a failed read');
  release(); await settled();
}
{ // B1: a stuck read's late "locked" applies
  const g = slowGate(() => false);
  assert.equal(await g.read(), true);
  g.set({ available: false }); // the stuck read will answer "locked" when released
  const release = g.hold(); g.advance(2000);
  assert.equal(await g.read(), true, 'the last answer serves while the read is slow');
  g.advance(2500);
  assert.equal(await g.read(), true, 'a stuck read after an open answer stays open inside the grace window');
  release(); await settled();
  assert.equal(await g.read(), false, "a stuck read's late 'locked' applies");
}
{ // with the override present, a request that finds a read pending is closed
  const g = slowGate(() => true);
  assert.equal(await g.read(), true, 'a successful open read wins over the override');
  const release = g.hold(); g.advance(2000);
  const answers = await Promise.all(Array.from({ length: 10 }, () => g.read()));
  assert.ok(answers.every((a) => a === false), 'the override closes while a read is pending');
  release(); await settled();
  assert.equal(await g.read(), true, 'the pending read answered open');
}
{ // until the gate has an answer, a request waits for the read however long it takes
  const g = slowGate(() => false);
  g.set({ available: false });
  const release = g.hold();
  const first = g.read();
  g.advance(10_000);
  const second = g.read();
  assert.equal((await resolvesWithin(second, 50)).done, false, 'no request serves before the first read answers');
  release();
  assert.equal(await first, false, 'the first request during a lockdown is closed');
  assert.equal(await second, false);
}
{ // after a failed first read, the next read is awaited too
  const g = slowGate(() => false);
  g.set('fail');
  assert.equal(await g.read(), true, 'no answer yet: a failed read stays open');
  g.set({ available: false });
  const release = g.hold(); g.advance(2000);
  const next = g.read();
  assert.equal((await resolvesWithin(next, 50)).done, false, 'nothing serves open while the read after a failed first read is pending');
  release();
  assert.equal(await next, false, "that read's lockdown applies");
}
console.log('public availability gate: ok');
