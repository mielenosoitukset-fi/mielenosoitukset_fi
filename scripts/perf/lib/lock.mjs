// The lab lock, taken per chunk through the lab's first-come-first-served queue.
//
// The queue is a folder of tickets, one per waiting or running job, named
// <time_ns>-<pid>-<lane>, whose processes must be alive (a dead ticket is
// removed by whoever sees it). Only the first ticket in queue order may take the
// lock: running jobs, then the head, then short jobs (at most 15 minutes, or
// waiting an hour or more), then long jobs, oldest first within each. A ticket
// is marked `state=head` when it takes the head and `state=running` once it
// holds the lock; its time cap counts from then. This is the same queue and the
// same order as the lab's `velocity-lab-run` wrapper, so a harness run and
// wrapped jobs share one fair order. Each chunk takes a new ticket (declared at
// 15 minutes, a short job), so a job that queued while a chunk ran goes before
// the next chunk.
//
// The lock itself is held by a small helper process (lockf on macOS, flock on
// Linux) that waits on its stdin; closing stdin, or this process exiting,
// releases it. A run that is already inside a queued job (velocity-lab-run, or
// lockf on the same file) is refused: it would wait for itself.
import { execFileSync, spawn } from 'node:child_process';
import { appendFileSync, mkdirSync, readFileSync, readdirSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { homedir } from 'node:os';
import { basename, dirname, join, resolve } from 'node:path';

export const DEFAULT_QUEUE = '/tmp/moso-velocity-queue';
const TICKET = /^(\d+)-(\d+)-([A-Za-z0-9_.]+)$/;

/** Wall-clock nanoseconds, as python's time.time_ns() in the wrapper. */
function timeNs() {
  return (BigInt(Math.round((performance.timeOrigin + performance.now()) * 1000)) * 1000n).toString();
}

function alive(pid) {
  try { process.kill(pid, 0); return true; } catch (error) { return error.code === 'EPERM'; }
}

/**
 * The live tickets in queue order; dead ones are removed. The order is the
 * lab wrapper's (velocity-lab-run): 1 running (holds the lock), 2 head (took
 * the head, waiting for the lock), 3 short jobs (max_min at most shortMax, or
 * waiting at least promoteMinutes), 4 long jobs; oldest first within each.
 */
export function liveTickets(queueDir, { now = BigInt(timeNs()), shortMax = Number(process.env.VELOCITY_LAB_SHORT_MAX || 15),
  promoteMinutes = Number(process.env.VELOCITY_LAB_AGE_PROMOTE_MIN || 60) } = {}) {
  let names;
  try { names = readdirSync(queueDir); } catch { return []; }
  const live = [];
  for (const name of names) {
    const match = TICKET.exec(name);
    if (!match) continue;
    if (!alive(Number(match[2]))) { rmSync(join(queueDir, name), { force: true }); continue; }
    let content = '';
    try { content = readFileSync(join(queueDir, name), 'utf8'); } catch { /* removed meanwhile */ }
    const maxMin = Number(/max_min=(\d+)/.exec(content.split('\n')[0])?.[1] ?? 99);
    const waitedMinutes = Number((now - BigInt(match[1])) / 60000000000n);
    const rank = /^state=running/m.test(content) ? 1 : /^state=head/m.test(content) ? 2
      : maxMin <= shortMax || waitedMinutes >= promoteMinutes ? 3 : 4;
    live.push({ name, pid: Number(match[2]), lane: match[3], rank, max_min: maxMin });
  }
  return live.sort((a, b) => a.rank - b.rank || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
}

/**
 * The queue-length log: one JSON line per queued, running and done job. The
 * default queue's log lives in the home directory, because /tmp is emptied at
 * a reboot (a tmpfs on the runner) and the log has to cover whole days; a
 * private queue's log sits next to it. VELOCITY_LAB_QUEUE_LOG overrides both.
 */
export function queueLog(queueDir) {
  if (process.env.VELOCITY_LAB_QUEUE_LOG) return process.env.VELOCITY_LAB_QUEUE_LOG;
  if (resolve(queueDir) !== DEFAULT_QUEUE) return join(dirname(resolve(queueDir)), 'moso-velocity-queue-lengths.log');
  return join(process.env.XDG_STATE_HOME || join(homedir(), '.local', 'state'), 'moso-velocity', 'queue-lengths.log');
}

function logQueue(queueDir, record) {
  try {
    mkdirSync(dirname(queueLog(queueDir)), { recursive: true, mode: 0o700 });
    appendFileSync(queueLog(queueDir), `${JSON.stringify({ at: new Date().toISOString(), ...record })}\n`, { mode: 0o600 });
  } catch { /* the queue matters more than its statistics */ }
}

/** This process's ancestors: pid -> command line. */
function ancestors() {
  const found = new Map();
  let pid = process.ppid;
  for (let depth = 0; pid > 1 && depth < 64 && !found.has(pid); depth++) {
    let line;
    try { line = execFileSync('ps', ['-o', 'ppid=', '-o', 'command=', '-p', String(pid)], { encoding: 'utf8' }).trim(); } catch { break; }
    const match = /^(\d+)\s*(.*)$/s.exec(line);
    found.set(pid, match?.[2] ?? '');
    pid = Number(match?.[1] ?? 0);
  }
  return found;
}

/** The command of an ancestor lockf or flock that holds this very file (by real path), or null. */
export function lockingAncestor(file, commands = ancestors()) {
  const real = path => { try { return realpathSync(path); } catch { return resolve(path); } };
  const target = real(file);
  for (const command of commands.values()) {
    const words = command.split(/\s+/);
    if (!words.some(word => /(^|\/)(lockf|flock)$/.test(word))) continue;
    if (words.some(word => word && real(word) === target)) return command;
  }
  return null;
}

/**
 * Queue for and take the lock. Returns {waited_ms, queued_ms, position,
 * contended, pid, release()}. contended is true when another job was ahead in
 * the queue or held the lock.
 * - lane names the ticket (characters other than letters, digits, _ and . become _);
 *   command is what the ticket says runs (default bench.mjs).
 * - maxMinutes bounds one hold: past it, the overrun is recorded next to the
 *   queue and onOverrun(maxMinutes) runs; the caller should stop and release.
 *   Without onOverrun, this process ends, which releases the lock.
 */
export async function acquireLock(file, { lane = 'bench', queueDir = process.env.VELOCITY_LAB_QUEUE || DEFAULT_QUEUE,
  maxMinutes = 15, pollMs = 1000, onOverrun = null, command = 'bench.mjs' } = {}) {
  mkdirSync(queueDir, { recursive: true });
  const family = ancestors();
  const holder = lockingAncestor(file, family);
  if (holder) {
    throw new Error(`This run is already inside "${holder.slice(0, 80)}", which holds ${file}; the harness takes it per chunk itself, so it would wait for its own parent`);
  }
  const mine = new Set(family.keys());
  const outer = liveTickets(queueDir).find(ticket => mine.has(ticket.pid));
  if (outer) {
    throw new Error(`This run is already inside the queued job ${outer.name}; with --lock the harness queues each chunk itself, so drop the wrapper or drop --lock`);
  }
  const safeLane = lane.replace(/[^A-Za-z0-9_.]/g, '_') || 'bench';
  const ticket = join(queueDir, `${timeNs()}-${process.pid}-${safeLane}`);
  writeFileSync(ticket, `lane=${safeLane} max_min=${maxMinutes} queued=${new Date().toISOString().replace(/\.\d+Z$/, 'Z')} cmd=${String(command).replace(/\s+/g, '_')}\n`,
    // A new file only, readable by this user only: the queue sits in /tmp.
    { flag: 'wx', mode: 0o600 });
  logQueue(queueDir, { event: 'queued', lane: safeLane, max_min: maxMinutes, queue: liveTickets(queueDir).length });
  const dropTicket = () => rmSync(ticket, { force: true });
  process.once('exit', dropTicket);
  const started = Date.now();
  let position = null;
  let child = null;
  try {
    for (;;) {
      const live = liveTickets(queueDir);
      const index = live.findIndex(entry => entry.name === basename(ticket));
      if (index === -1) throw new Error(`queue ticket ${ticket} disappeared`);
      position ??= index + 1;
      if (index === 0) break;
      await new Promise(resolve => setTimeout(resolve, pollMs));
    }
    // As the wrapper does: the head is marked, and holds its place until it runs.
    appendFileSync(ticket, 'state=head\n');
    const queuedMs = Date.now() - started;
    const hold = ['/bin/sh', '-c', 'echo acquired; exec cat >/dev/null'];
    const [command, args] = process.platform === 'darwin'
      ? ['/usr/bin/lockf', ['-k', file, ...hold]]
      : ['flock', [file, ...hold]];
    child = spawn(command, args, { stdio: ['pipe', 'pipe', 'inherit'] });
    await new Promise((resolve, reject) => {
      let output = '';
      child.stdout.on('data', chunk => {
        output += chunk;
        if (output.includes('acquired')) resolve();
      });
      child.once('error', reject);
      child.once('exit', code => reject(new Error(`lock helper for ${file} exited (${code}) before taking the lock`)));
    });
    // Marked running once the lock is held; the hold's time cap counts from here.
    appendFileSync(ticket, 'state=running\n');
    const waited = Date.now() - started;
    const lockedAt = Date.now();
    logQueue(queueDir, { event: 'running', lane: safeLane, position, waited_ms: waited, queue: liveTickets(queueDir).length });
    const overrun = setTimeout(() => {
      try {
        appendFileSync(join(dirname(queueDir), 'moso-velocity-queue-overruns.log'),
          `${new Date().toISOString().replace(/\.\d+Z$/, 'Z')} ${safeLane} chunk ran past ${maxMinutes} min; stopped\n`);
      } catch { /* the stop matters more than its log line */ }
      if (onOverrun) { onOverrun(maxMinutes); return; }
      process.stderr.write(`A chunk held the lab lock past ${maxMinutes} min; stopping this run.\n`);
      process.exit(4);
    }, maxMinutes * 60000);
    overrun.unref();
    const held = child;
    return {
      waited_ms: waited,
      queued_ms: queuedMs,
      position,
      contended: position > 1 || waited - queuedMs > 1000,
      pid: held.pid,
      async release() {
        clearTimeout(overrun);
        if (held.exitCode === null && held.signalCode === null) {
          const exited = new Promise(resolve => held.once('exit', resolve));
          held.stdin.end();
          await exited;
        }
        dropTicket();
        process.off('exit', dropTicket);
        logQueue(queueDir, { event: 'done', lane: safeLane, held_ms: Date.now() - lockedAt });
      },
    };
  } catch (error) {
    if (child && child.exitCode === null) child.kill('SIGKILL');
    dropTicket();
    process.off('exit', dropTicket);
    throw error;
  }
}
