// Loopback checks shared by the fixture stack and its host's connection guard
// (loopback-only.mjs). No side effects: importing this changes nothing.

const LOOPBACK = /^(localhost|127(\.\d{1,3}){3}|::1|\[::1\]|::ffff:127(\.\d{1,3}){3})$/i;

export const isLoopbackHost = host => LOOPBACK.test(String(host));

/** Where a call to Socket#connect goes: {host, port}, or {path} for a local socket. */
export function connectTarget(args) {
  let [first, second] = args;
  if (Array.isArray(first)) [first, second] = first; // Node's own normalized arguments
  if (first && typeof first === 'object') {
    return first.path ? { path: first.path } : { host: first.host || 'localhost', port: first.port ?? null };
  }
  if (typeof first === 'string' && !/^\d+$/.test(first)) return { path: first };
  return { host: typeof second === 'string' && second ? second : 'localhost', port: first ?? null };
}
