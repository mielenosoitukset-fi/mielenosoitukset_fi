// Runs the fixture stack's React host as the user this script runs as, for
// startStack({ targetUser }):
//
//   node host-supervisor.mjs <loopback-only.mjs URL> <frontend/server.mjs>
//
// The harness may not signal another user's processes, so it holds this
// script's stdin open instead. When that closes (the harness stops the host, or
// has died), the host gets SIGTERM and, 5 s later, its whole process group gets
// SIGKILL. The group is also killed when the host ends by itself.
import { spawn } from 'node:child_process';

const [guard, server] = process.argv.slice(2);
const host = spawn(process.execPath, ['--import', guard, server], { stdio: ['ignore', 'inherit', 'inherit'], detached: true });
const signalGroup = signal => { try { process.kill(-host.pid, signal); } catch { /* already gone */ } };
let stopping = false;
const stop = () => {
  if (stopping) return;
  stopping = true;
  signalGroup('SIGTERM');
  setTimeout(signalGroup, 5000, 'SIGKILL');
};
host.once('error', error => { console.error(`host-supervisor: ${error.message}`); process.exit(127); });
host.once('exit', code => {
  signalGroup('SIGKILL');
  process.exit(stopping ? 0 : code ?? 1);
});
for (const signal of ['SIGTERM', 'SIGINT', 'SIGHUP']) process.on(signal, stop);
process.stdin.on('end', stop).on('error', stop).resume();
