#!/usr/bin/env node
// Writes the public copies of a competitor lab run's result files.
//
//   node scripts/perf/competitors/publish.mjs <private base> <public base>
//
// The runner records more than a reader needs: machine details, production
// request records and protocol details. Those stay in the mission's private
// records. The public copy is built from an allowlist: only the fields named
// below are copied, so a field the runner adds later stays private until it is
// added here on purpose. The copies keep every page timing, label and file
// hash, and mark a provisional or paused chunk with a plain flag or label. The
// script refuses to write a copy that still holds a private term, and says
// which fields it left out.
import { existsSync, readFileSync, writeFileSync } from 'node:fs';

const [privateBase, publicBase] = process.argv.slice(2);
if (!privateBase || !publicBase || privateBase === publicBase) {
  console.error('usage: publish.mjs <private base> <public base> (two different paths)');
  process.exit(2);
}

// One page load. `chunk_started_at` is only in the provisional samples.
const SAMPLE = [
  'run', 'site', 'step', 'profile', 'cache', 'url', 'at', 'navigation_at', 'status', 'final_url', 'title', 'blocked',
  'essential_ms', 'essential_dom_ms', 'essential_found', 'ttfb', 'ttfb_waiting', 'redirect_count', 'redirect_ms', 'fcp', 'lcp',
  'lcp_element', 'lcp_resource_load_delay', 'lcp_element_render_delay', 'cls', 'cls_largest_target', 'tbt', 'long_task_count',
  'transfer_kib', 'transfer_document_kib', 'transfer_script_kib', 'transfer_stylesheet_kib', 'transfer_font_kib', 'transfer_image_kib',
  'transfer_fetch_kib', 'transfer_other_kib', 'request_count', 'cached_requests', 'blocked_requests', 'third_party_requests_before_lcp',
  'render_blocking_count', 'consent_declined', 'chunk_started_at',
];
// Fields whose text comes from the visited pages, not from the harness.
const PAGE_TEXT = new Set(['url', 'final_url', 'title', 'blocked', 'lcp_element', 'cls_largest_target']);
// One chunk record. `provisional` and `paused` are replaced by a flag and a label.
const CHUNK = [
  'started_at', 'finished_at', 'browser', 'playwright', 'web_vitals', 'machine_location', 'conditions_file', 'conditions_sha256',
  'collector_file', 'collector_sha256', 'stats_file', 'sites_sha256', 'runner_sha256', 'guard_sha256', 'run_offset', 'runs', 'profiles',
  'cache_states', 'steps', 'sites', 'order', 'user_agent_marker', 'min_navigation_interval_ms_per_host', 'mielenosoitukset_build_sha_start',
  'mielenosoitukset_build_sha_end', 'browser_relaunches', 'samples', 'provisional', 'paused',
];
// The merged result's metadata.
const META = [
  'schema', 'started_at', 'finished_at', 'browser', 'playwright', 'web_vitals', 'machine_location', 'conditions_file', 'conditions_sha256',
  'collector_file', 'collector_sha256', 'stats_file', 'sites_sha256', 'runner_sha256', 'guard_sha256', 'runs', 'profiles', 'cache_states',
  'steps', 'sites', 'order', 'min_navigation_interval_ms_per_host', 'user_agent_marker', 'aborted_chunks', 'provisional_chunks',
  'mielenosoitukset_build_sha', 'stopped_sites', 'chunks', 'chunk_errors', 'started_helsinki', 'finished_helsinki',
];
const SUMMARY = ['rows', 'comparisons', 'outcomes', 'errors', 'blocked'];
const LABELS = {
  machine_location: 'Helsinki, Finland (local lab)',
  paused: "stopped by the production-testing protocol's limits",
};
const PRIVATE_KEY = /^(host_|cpu_|os$|lock$|load_)|_load_(1m|5m)|rpm|budget|threshold|production_|_home_|mielenosoitukset_home$/;
const PRIVATE_TEXT = /\ba minute\b|\brpm\b|budget|\bload (p50 )?\d|maintainer|workstation|\/tmp\/|lockf|lab-run|cf-mitigated|challenge|Darwin|\bgate\b|ledger|\bnight\b|\blane\b/i;

const left = new Set();
const pick = (object, allowed, where) => {
  const out = {};
  for (const [key, value] of Object.entries(object)) {
    if (!allowed.includes(key)) { left.add(key); continue; }
    out[key] = key === 'provisional' ? true : key in LABELS ? LABELS[key] : value;
  }
  return out;
};
const small = (list, allowed) => (list ?? []).map(entry => pick(entry, allowed));

const check = (value, where, key = '') => {
  if (Array.isArray(value)) return value.forEach(item => check(item, where, key));
  if (value && typeof value === 'object') {
    for (const [k, v] of Object.entries(value)) {
      if (PRIVATE_KEY.test(k)) throw new Error(`${where}: private field ${k} left in the public copy`);
      check(v, where, k);
    }
  } else if (typeof value === 'string' && !PAGE_TEXT.has(key) && PRIVATE_TEXT.test(value)) {
    throw new Error(`${where}: private term in text "${value.slice(0, 80)}"`);
  }
};

const written = [];
const lineFiles = [
  ['.ndjson', SAMPLE], ['.provisional.samples.ndjson', SAMPLE],
  ['.chunks.ndjson', CHUNK], ['.provisional.ndjson', CHUNK], ['.aborted.ndjson', CHUNK],
];
for (const [suffix, allowed] of lineFiles) {
  const from = `${privateBase}${suffix}`;
  if (!existsSync(from)) continue;
  const lines = readFileSync(from, 'utf8').split('\n').filter(Boolean).map(line => pick(JSON.parse(line), allowed));
  lines.forEach((line, i) => check(line, `${suffix} line ${i + 1}`));
  writeFileSync(`${publicBase}${suffix}`, lines.map(line => `${JSON.stringify(line)}\n`).join(''));
  written.push(`${publicBase}${suffix} (${lines.length} lines)`);
}
if (existsSync(`${privateBase}.json`)) {
  const source = JSON.parse(readFileSync(`${privateBase}.json`, 'utf8'));
  const meta = pick(source.meta, META);
  meta.aborted_chunks = small(source.meta.aborted_chunks, ['started_at', 'run_offset', 'profiles', 'steps', 'paused']);
  meta.provisional_chunks = small(source.meta.provisional_chunks, ['started_at', 'run_offset', 'profiles', 'steps']).map(entry => ({ ...entry, provisional: true }));
  for (const key of ['aborted_chunks', 'provisional_chunks']) for (const entry of source.meta[key] ?? []) for (const field of Object.keys(entry)) if (!['started_at', 'run_offset', 'profiles', 'steps', 'paused', 'provisional'].includes(field)) left.add(field);
  const result = { meta, summary: pick(source.summary, SUMMARY) };
  check(result, '.json');
  writeFileSync(`${publicBase}.json`, `${JSON.stringify(result, null, 1)}\n`);
  written.push(`${publicBase}.json`);
}
if (!written.length) { console.error(`No result files at ${privateBase}.*`); process.exit(1); }
console.error(`Wrote ${written.join(', ')}`);
console.error(`Left out (not on the allowlist): ${[...left].sort().join(', ') || 'nothing'}`);
