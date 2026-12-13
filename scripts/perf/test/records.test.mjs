// node --test 'scripts/perf/test/*.test.mjs'
// Result records written inside a git work tree carry no host detail.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { repoRoot } from '../lib/definitions.mjs';
import { defaultResultsDir, insideWorkTree, publicMeta, publicSample } from '../lib/records.mjs';

const bench = new URL('../bench.mjs', import.meta.url).pathname;
// Made-up host values.
const PROCESSORS = 7;
const LOAD = 7.77;

test('results go outside the repository unless --out-dir says otherwise', () => {
  const dir = defaultResultsDir({});
  assert.ok(!dir.startsWith(`${repoRoot}/`), dir);
  assert.equal(defaultResultsDir({ XDG_DATA_HOME: '/data' }), '/data/moso-velocity/bench-results');
  assert.match(readFileSync(bench, 'utf8'), /'out-dir': \{ type: 'string', default: defaultResultsDir\(\) \}/);
});

test('a directory inside a git work tree is found, existing or not', t => {
  const root = mkdtempSync(join(tmpdir(), 'records-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  mkdirSync(join(root, 'tree', '.git'), { recursive: true });
  mkdirSync(join(root, 'linked'));
  writeFileSync(join(root, 'linked', '.git'), 'gitdir: elsewhere\n');
  assert.equal(insideWorkTree(join(root, 'tree', 'docs', 'not-yet')), true);
  assert.equal(insideWorkTree(join(root, 'linked', 'out')), true, 'a worktree has a .git file');
  assert.equal(insideWorkTree(join(root, 'plain', 'out')), false);
  assert.equal(insideWorkTree(join(repoRoot, 'docs/performance/velocity/benchmark-results')), true);
});

test('public records drop the kernel release, the processor count and the load, and keep the labels', () => {
  const meta = { label: 'fx', location: 'Finland', os: 'Linux 9.9.9-madeup x64', cpu_count: PROCESSORS, cpu_index_ms: 120 };
  assert.deepEqual(publicMeta(meta), { label: 'fx', location: 'Finland', os: 'Linux x64', cpu_index_ms: 120 });
  assert.deepEqual(publicSample({ label: 'Kaupungit', path: '/cities', host_load1: LOAD, lcp: 900 }), { label: 'Kaupungit', path: '/cities', lcp: 900 });
});

test('--summarize writes a copy inside a work tree without host detail, and keeps it elsewhere', t => {
  const root = mkdtempSync(join(tmpdir(), 'records-'));
  t.after(() => rmSync(root, { recursive: true, force: true }));
  const meta = {
    label: 'fx', started_at: '2026-12-11T10:00:00.000Z', finished_at: '2026-12-11T10:01:00.000Z', interrupted: false,
    browser: 'Chromium 145', playwright: '1.58.0', web_vitals: '6.2.2', os: 'Linux 9.9.9-madeup x64', cpu_count: PROCESSORS,
    cpu_index_ms: 120, location: 'Finland', harness_commit: 'a'.repeat(40), harness_dirty: false, config_sha: 'b'.repeat(12),
    targets: [{ name: 'base', kind: 'local-fixture-stack', commit: 'c'.repeat(40) }], runs: 1, warmup_runs: 0,
    profiles: ['desktop'], cache_states: ['cold'], min_n_for_ci: 15, refused_urls: {}, aborted_targets: {},
  };
  const sample = { target: 'base', profile: 'desktop', cache: 'cold', path: '/cities', route: '/cities', label: 'Kaupungit',
    host_load1: LOAD, ttfb: 20, lcp: 900, cls: 0, tbt: 0 };
  const run = dir => {
    mkdirSync(dir, { recursive: true });
    writeFileSync(join(dir, 'r.json'), `${JSON.stringify({ schema: 'moso-perf-bench/2', meta, samples: [] })}\n`);
    writeFileSync(join(dir, 'r.ndjson'), `${JSON.stringify(sample)}\n`);
    const result = spawnSync(process.execPath, [bench, '--summarize', join(dir, 'r.json')], { encoding: 'utf8' });
    assert.equal(result.status, 0, result.stderr);
    return ['r.json', 'r.ndjson', 'r.md'].map(name => readFileSync(join(dir, name), 'utf8')).join('\n');
  };
  mkdirSync(join(root, 'repo', '.git'), { recursive: true });
  const copy = run(join(root, 'repo', 'docs', 'results'));
  for (const detail of ['9.9.9', 'madeup', 'cpu_count', `${PROCESSORS} CPUs`, 'host_load1', String(LOAD)]) assert.ok(!copy.includes(detail), detail);
  assert.match(copy, /Linux x64/);
  assert.match(copy, /Location: Finland/);
  assert.match(copy, /Kaupungit/);
  assert.match(copy, /Host load \(1-minute average\) at each sample: not in this copy/);
  const own = run(join(root, 'plain'));
  for (const detail of ['9.9.9-madeup', `"cpu_count": ${PROCESSORS}`, `${PROCESSORS} CPUs`, `"host_load1":${LOAD}`]) assert.ok(own.includes(detail), detail);
});
