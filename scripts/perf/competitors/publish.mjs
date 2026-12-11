#!/usr/bin/env node
// Writes the public copies of a competitor lab run's result files.
//
//   node scripts/perf/competitors/publish.mjs <private base> <public base>
//
// The runner records machine and production-traffic figures with every sample
// and chunk (host load, CPU figures, production request counts and
// rates, the request budget and the provisional threshold). Those stay in the
// mission's private records. The public copies keep every page timing, label
// and file hash, and mark a provisional chunk with `provisional: true` only.
// The script refuses to write a copy that still holds such a figure.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const [privateBase, publicBase] = process.argv.slice(2);
if (!privateBase || !publicBase || privateBase === publicBase) {
  console.error('usage: publish.mjs <private base> <public base> (two different paths)');
  process.exit(2);
}

const DROP = new Set([
  'host_cpus', 'host_cpus_end', 'host_load_1m', 'host_load_1m_end', 'host_load_5m', 'host_load_5m_end',
  'cpu_index_ms', 'cpu_index_ms_start', 'cpu_index_ms_end', 'load_gate_1m',
  'production_requests', 'production_max_rpm', 'budget_rpm', 'rate_cap_rpm', 'load_1m_p50', 'threshold',
]);
const PRIVATE_KEY = /^(host_|cpu_)|load_gate|load_1m|rpm|budget|threshold|production_requests/;
const PRIVATE_TEXT = /\ba minute\b|\brpm\b|budget|\bload (p50 )?\d|maintainer|workstation/i;
const LABELS = { machine_location: 'Helsinki, Finland (local lab)' };

const strip = (value, key) => {
  if (key === 'provisional' && value && typeof value === 'object') return true;
  if (key in LABELS) return LABELS[key];
  if (Array.isArray(value)) return value.map(item => strip(item));
  if (value && typeof value === 'object') {
    return Object.fromEntries(Object.entries(value).filter(([k]) => !DROP.has(k)).map(([k, v]) => [k, strip(v, k)]));
  }
  return value;
};

const check = (value, where) => {
  if (Array.isArray(value)) return value.forEach(item => check(item, where));
  if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) {
      if (PRIVATE_KEY.test(k)) throw new Error(`${where}: private field ${k} left in the public copy`);
      check(v, where);
    }
  } else if (typeof value === 'string' && PRIVATE_TEXT.test(value)) {
    throw new Error(`${where}: private figure in text "${value.slice(0, 80)}"`);
  }
};

const written = [];
for (const suffix of ['.ndjson', '.chunks.ndjson', '.provisional.ndjson', '.provisional.samples.ndjson', '.aborted.ndjson']) {
  const from = `${privateBase}${suffix}`;
  if (!existsSync(from)) continue;
  const lines = readFileSync(from, 'utf8').split('\n').filter(Boolean).map(line => strip(JSON.parse(line)));
  lines.forEach((line, i) => check(line, `${suffix} line ${i + 1}`));
  writeFileSync(`${publicBase}${suffix}`, lines.map(line => `${JSON.stringify(line)}\n`).join(''));
  written.push(`${publicBase}${suffix} (${lines.length} lines)`);
}
if (existsSync(`${privateBase}.json`)) {
  const result = strip(JSON.parse(readFileSync(`${privateBase}.json`, 'utf8')));
  check(result, '.json');
  writeFileSync(`${publicBase}.json`, `${JSON.stringify(result, null, 1)}\n`);
  written.push(`${publicBase}.json`);
}
if (!written.length) { console.error(`No result files at ${privateBase}.*`); process.exit(1); }
console.error(`Wrote ${written.join(', ')}`);
