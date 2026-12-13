// Preloaded into the fixture stack's React host (`node --import`): the host
// may open connections to loopback addresses only. Any other connection is
// refused before its name is looked up and recorded, one JSON line each, in
// the file named by PERF_REFUSED_CONNECTIONS_LOG. A host that would call the
// production API (frontend/server.mjs uses it when PUBLIC_API_BASE is unset)
// therefore fails closed, and the harness voids the run.
//
// Every TCP and TLS connection in Node, fetch included, goes through
// net.Socket.prototype.connect, so that is the one place this guards.
import { appendFileSync } from 'node:fs';
import net from 'node:net';
import { connectTarget, isLoopbackHost } from './loopback.mjs';

const log = process.env.PERF_REFUSED_CONNECTIONS_LOG;
let selfCheck = true;
let selfCheckRefusals = 0;

const connect = net.Socket.prototype.connect;
net.Socket.prototype.connect = function guardedConnect(...args) {
  const { host, port, path } = connectTarget(args);
  if (path || isLoopbackHost(host)) return connect.apply(this, args);
  const message = `the fixture host may connect to loopback addresses only, not ${host}:${port}`;
  if (selfCheck) {
    selfCheckRefusals++;
    process.nextTick(() => this.destroy(new Error(message)));
    return this;
  }
  if (log) {
    try { appendFileSync(log, `${JSON.stringify({ at: new Date().toISOString(), host: String(host), port })}\n`); } catch { /* still refused */ }
  }
  process.stderr.write(`moso-perf: refused: ${message}\n`);
  process.nextTick(() => this.destroy(new Error(message)));
  return this;
};

// Before the host starts, the guard checks itself: a connection out through
// net and one through fetch (Node's bundled HTTP client), both to a TEST-NET
// address that leads nowhere (fetch itself refuses port 9), must be refused here. If a Node version ever
// takes another path, the host does not start at all.
await Promise.all([
  new Promise(resolve => {
    const socket = net.connect(9, '192.0.2.1');
    socket.setTimeout(3000, () => { socket.destroy(); resolve(); });
    socket.once('error', resolve);
    socket.once('connect', () => { socket.destroy(); resolve(); });
  }),
  fetch('http://192.0.2.1/', { signal: AbortSignal.timeout(3000) }).catch(() => {}),
]);
selfCheck = false;
if (selfCheckRefusals < 2) {
  process.stderr.write(`moso-perf: the loopback guard caught ${selfCheckRefusals} of 2 test connections; the fixture host does not start\n`);
  process.exit(70);
}
