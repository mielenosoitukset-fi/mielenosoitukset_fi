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
{ // a first read that never finishes is decided by the failed-read rules
  for (const overridePresent of [false, true]) {
    let t = 1_000_000;
    const started = Date.now();
    const hang = new Promise(() => {});
    const clock = () => t + (Date.now() - started);
    const read = availabilityReader('http://api', async () => { await hang; }, clock, () => overridePresent, () => {}, 20, 30);
    assert.equal(await read(), !overridePresent, `stuck first read with override=${overridePresent}`);
    assert.ok(Date.now() - started < 1000, 'a stuck first read does not hold requests');
  }
}
console.log('public availability gate: ok');
