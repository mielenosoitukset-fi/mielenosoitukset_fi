// Result records and the public repository. A run's own results stay outside
// the repository by default and keep every field. Results written inside a
// git work tree (a copy meant to be committed) carry no host detail: no
// kernel release, processor count or load. Their labels stay.
import { existsSync } from 'node:fs';
import os from 'node:os';
import { dirname, join, resolve } from 'node:path';

/** The default --out-dir: outside any checkout, in the user's data directory. */
export function defaultResultsDir(env = process.env) {
  return join(env.XDG_DATA_HOME || join(os.homedir(), '.local', 'share'), 'moso-velocity', 'bench-results');
}

/** True when dir (which need not exist yet) is inside a git work tree. */
export function insideWorkTree(dir) {
  for (let current = resolve(dir); ; current = dirname(current)) {
    if (existsSync(join(current, '.git'))) return true;
    if (dirname(current) === current) return false;
  }
}

/** Run metadata without host detail: the OS keeps its type and architecture only. */
export function publicMeta(meta) {
  const { cpu_count: _cpuCount, ...rest } = meta;
  if (typeof rest.os === 'string') {
    const words = rest.os.split(' ');
    rest.os = words.length > 2 ? `${words[0]} ${words.at(-1)}` : rest.os;
  }
  return rest;
}

/** A sample without the host's load. */
export function publicSample(sample) {
  const { host_load1: _load, ...rest } = sample;
  return rest;
}
