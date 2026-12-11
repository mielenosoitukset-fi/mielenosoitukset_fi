#!/usr/bin/env node
// Runs one command under the lab queue and lab lock, on macOS or Linux: the
// same tickets and queue order as the lab's velocity-lab-run wrapper and as
// bench.mjs --lock (lib/lock.mjs): running, head, short jobs (at most 15
// minutes, or waiting an hour), long jobs. Builds and other jobs that share a
// timing runner's cores go through it, so they never run during a timing chunk.
//
//   node scripts/perf/lab-queue.mjs <lane> <max-minutes> -- <command> [args...]
//   node scripts/perf/lab-queue.mjs --list
//   node scripts/perf/lab-queue.mjs --stats [hours, default 24]
//
// --stats summarises the queue-length log (lib/lock.mjs queueLog, written by
// lib/lock.mjs for every job that goes through it): jobs, waits and the
// longest queue, overall and per hour (UTC).
//
// The command runs in its own process group. Past max-minutes (1-45, counted
// from the moment the job holds the lock) the group
// gets SIGTERM, then SIGKILL 5 s later, and the overrun is logged next to the
// queue. VELOCITY_LAB_QUEUE (default /tmp/moso-velocity-queue) and
// VELOCITY_LAB_LOCK (default /tmp/moso-velocity-bench.lock) choose the queue
// and the lock.
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { basename, join } from 'node:path';
import { DEFAULT_QUEUE, acquireLock, liveTickets, queueLog } from './lib/lock.mjs';

const queueDir = process.env.VELOCITY_LAB_QUEUE || DEFAULT_QUEUE;
const lockFile = process.env.VELOCITY_LAB_LOCK || '/tmp/moso-velocity-bench.lock';
const argv = process.argv.slice(2);

if (argv[0] === '--list') {
  const live = liveTickets(queueDir);
  live.forEach((ticket, index) => {
    let line = '';
    try { line = readFileSync(join(queueDir, ticket.name), 'utf8').split('\n')[0]; } catch { /* just removed */ }
    console.log(`${String(index + 1).padStart(2)}  ${ticket.name}  ${line}`);
  });
  if (!live.length) console.log('queue empty');
  process.exit(0);
}

if (argv[0] === '--stats') {
  const hours = Number(argv[1] ?? 24);
  if (!(hours > 0)) { console.error('lab-queue: --stats takes a number of hours'); process.exit(2); }
  const since = Date.now() - hours * 3600000;
  let lines = [];
  try { lines = readFileSync(queueLog(queueDir), 'utf8').trim().split('\n'); } catch { /* no log yet */ }
  const events = lines.flatMap(line => { try { return [JSON.parse(line)]; } catch { return []; } })
    .filter(event => Date.parse(event.at) >= since);
  const runs = events.filter(event => event.event === 'running');
  const waits = runs.map(event => event.waited_ms / 1000).sort((a, b) => a - b);
  const pick = q => (waits.length ? waits[Math.min(waits.length - 1, Math.ceil(q * waits.length) - 1)].toFixed(0) : '-');
  const longest = events.reduce((most, event) => Math.max(most, event.queue ?? 0), 0);
  console.log(`${queueLog(queueDir)}, last ${hours} h: ${runs.length} jobs ran; wait p50 ${pick(0.5)} s, p95 ${pick(0.95)} s, max ${pick(1)} s; longest queue ${longest}`);
  const byHour = new Map();
  for (const event of events) {
    const hour = event.at.slice(0, 13);
    const entry = byHour.get(hour) ?? { jobs: 0, longest: 0, maxWait: 0 };
    if (event.event === 'running') { entry.jobs++; entry.maxWait = Math.max(entry.maxWait, event.waited_ms / 1000); }
    entry.longest = Math.max(entry.longest, event.queue ?? 0);
    byHour.set(hour, entry);
  }
  for (const [hour, entry] of byHour) console.log(`${hour}:00Z  jobs ${entry.jobs}, longest queue ${entry.longest}, max wait ${entry.maxWait.toFixed(0)} s`);
  process.exit(0);
}

const [lane, max, separator, ...command] = argv;
if (!lane || separator !== '--' || !command.length) {
  console.error('usage: lab-queue.mjs <lane> <max-minutes> -- <command> [args...]');
  process.exit(2);
}
if (!/^[A-Za-z0-9_.]+$/.test(lane)) { console.error('lab-queue: lane must be letters, digits, _ or .'); process.exit(2); }
const maxMinutes = Number(max);
if (!Number.isInteger(maxMinutes) || maxMinutes < 1 || maxMinutes > 45) { console.error('lab-queue: max-minutes must be 1-45'); process.exit(2); }

let child = null;
let lock = null;
const stopGroup = () => {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  try { process.kill(-child.pid, 'SIGTERM'); } catch { /* already gone */ }
  setTimeout(() => { try { process.kill(-child.pid, 'SIGKILL'); } catch { /* already gone */ } }, 5000).unref();
};
let signals = 0;
for (const signal of ['SIGINT', 'SIGTERM', 'SIGHUP']) {
  process.on(signal, () => {
    signals++;
    if (!child) process.exit(130);   // still queued: the ticket goes with this process
    stopGroup();
    if (signals > 1) process.exit(130);
  });
}

try {
  lock = await acquireLock(lockFile, { lane, queueDir, maxMinutes, command: basename(command[0]), onOverrun: () => {
    process.stderr.write(`lab-queue: ${lane} ran past ${maxMinutes} min; stopping it\n`);
    stopGroup();
  } });
} catch (error) {
  console.error(`lab-queue: ${error.message}`);
  process.exit(2);
}
if (lock.position > 1) process.stderr.write(`lab-queue: ${lane} waited ${Math.round(lock.waited_ms / 1000)} s in the queue\n`);
child = spawn(command[0], command.slice(1), { stdio: 'inherit', detached: true });
const code = await new Promise(resolve => {
  child.once('error', error => { console.error(`lab-queue: ${error.message}`); resolve(127); });
  child.once('exit', (exitCode, signal) => resolve(exitCode ?? (signal ? 128 + 15 : 1)));
});
await lock.release();
process.exit(code);
