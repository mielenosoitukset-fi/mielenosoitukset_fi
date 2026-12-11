#!/usr/bin/env node
// Initial JavaScript budget for the public React host, per route.
//
// Reads the client build manifest (`npm run app:build`) and the route chunk
// names that `frontend/server.mjs` preloads, so the numbers follow what the
// host actually sends. A route's initial JavaScript is the client entry plus
// its route chunk, each with every chunk they import statically. Chunks that
// load only through a later dynamic import (on interaction or visibility) are
// not initial and are not counted.
//
// Sizes are gzip level 9 of the built files, which is deterministic for the
// same bytes and the same zlib; Brotli quality 11 is reported alongside.
// Node's bundled zlib changes between major versions, and the same files can
// compress a few hundred bytes differently, so the ceilings below are measured
// with the Node major in .nvmrc, as CI runs it. The script warns on another
// major. The budget unit is KiB
// (1024 bytes), the unit of `initial_js_compressed_kib` in
// docs/performance/velocity/acceptance-criteria.yaml.
//
// Usage:
//   node scripts/perf/bundle_budget.mjs [--manifest <path>] [--json <out.json>] [--all]
//
// Exit status 1 when an enforced route is over budget, or when a route listed
// in KNOWN_OVER grows past its recorded ceiling.

import { readFileSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { brotliCompressSync, constants, gzipSync } from 'node:zlib';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..');
const args = process.argv.slice(2);
const option = (name) => {
  const index = args.indexOf(name);
  return index >= 0 ? args[index + 1] : undefined;
};

const manifestPath = resolve(option('--manifest') ?? join(root, 'frontend/dist/client/.vite/manifest.json'));
const clientDir = resolve(dirname(manifestPath), '..');
const serverSource = readFileSync(join(root, 'frontend/server.mjs'), 'utf8');
const ENTRY = 'src/app/client.tsx';
const BUDGET_KIB = 100;

// Essential public pages (docs/performance/velocity/route-budgets.yaml) and the
// server.mjs asset key whose chunk each one preloads. A key that server.mjs does
// not define means the route has no route chunk: the entry alone.
const ESSENTIAL = [
  { route: '/', key: 'home' },
  { route: '/demonstration/:id', key: 'detail' },
  { route: '/demonstrations, /city/:city, /tag/:tag', key: 'listing' },
  { route: '/cities', key: 'cities' },
  { route: '/mielenosoitukset-tanaan', key: 'today' },
  { route: '/calendar/*', key: 'calendar' },
  { route: '/organization/:id', key: 'organization' },
  { route: '/submit', key: 'submit' },
];

// Routes still over budget, with the gzip ceiling in KiB they may not exceed:
// their size in CI when recorded plus about 0.3 KiB, so that a small change to
// the shared entry from another change does not fail the check. The target
// stays BUDGET_KIB; this only stops a known gap from growing. Lower a ceiling
// when a route shrinks, and delete the entry once the route passes. Raising one
// is a deliberate decision: say why in the pull request.
const KNOWN_OVER = {
  listing: 100.5,
  today: 100.7,
  organization: 108.0,
  submit: 182.9,
};

const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
if (!manifest[ENTRY]) {
  console.error(`The manifest has no ${ENTRY} entry: ${manifestPath}`);
  process.exit(2);
}

// `name: routeAssets('src/...')` pairs, exactly as the host defines them.
const routeKeys = Object.fromEntries([...serverSource.matchAll(/(\w+):\s*routeAssets\('([^']+)'\)/g)]
  .map(([, name, key]) => [name, key]));

const sizes = new Map();
function fileSize(file) {
  if (!sizes.has(file)) {
    const bytes = readFileSync(join(clientDir, file));
    sizes.set(file, {
      raw: bytes.length,
      gzip: gzipSync(bytes, { level: 9 }).length,
      brotli: brotliCompressSync(bytes, { params: { [constants.BROTLI_PARAM_QUALITY]: 11 } }).length,
    });
  }
  return sizes.get(file);
}

function closure(key, files = new Set(), seen = new Set()) {
  if (seen.has(key) || !manifest[key]) return files;
  seen.add(key);
  const chunk = manifest[key];
  if (chunk.file.endsWith('.js')) files.add(chunk.file);
  for (const dependency of chunk.imports ?? []) closure(dependency, files, seen);
  return files;
}

function measure(routeKey) {
  const files = closure(ENTRY);
  const chunkKey = routeKey && routeKeys[routeKey];
  if (chunkKey) {
    if (!manifest[chunkKey]) throw new Error(`server.mjs preloads ${chunkKey}, which the manifest lacks`);
    closure(chunkKey, files);
  }
  const total = { raw: 0, gzip: 0, brotli: 0 };
  for (const file of files) {
    const size = fileSize(file);
    total.raw += size.raw; total.gzip += size.gzip; total.brotli += size.brotli;
  }
  return { chunk: chunkKey ?? null, files: [...files].sort(), ...total };
}

const kib = (bytes) => (bytes / 1024).toFixed(1);
const rows = ESSENTIAL.map(({ route, key }) => ({ route, key, enforced: true, ...measure(key) }));
if (args.includes('--all')) {
  const listed = new Set(ESSENTIAL.map(({ key }) => key));
  for (const key of Object.keys(routeKeys).filter((name) => !listed.has(name)).sort()) {
    rows.push({ route: `(${key})`, key, enforced: false, ...measure(key) });
  }
}

const nodeMajor = process.versions.node.split('.')[0];
let pinnedMajor;
try {
  pinnedMajor = readFileSync(join(root, '.nvmrc'), 'utf8').trim().replace(/^v/, '').split('.')[0];
} catch {
  pinnedMajor = undefined;
}

let failed = false;
console.log(`Initial JS per route, budget ${BUDGET_KIB} KiB gzip (manifest: ${manifestPath})`);
console.log(`Node ${process.versions.node}, zlib ${process.versions.zlib}`);
if (pinnedMajor && pinnedMajor !== nodeMajor) {
  console.log(`Note: the ceilings are measured with Node ${pinnedMajor} (.nvmrc), as in CI. Node ${nodeMajor}`
    + ' compresses with another zlib, so sizes here can differ by a few hundred bytes.');
}
console.log('route'.padEnd(42) + 'gzip KiB'.padStart(10) + 'br KiB'.padStart(9) + 'raw KiB'.padStart(10) + '  status');
for (const row of rows) {
  let status = 'ok';
  const ceiling = KNOWN_OVER[row.key] === undefined ? undefined : KNOWN_OVER[row.key] * 1024;
  if (row.gzip > BUDGET_KIB * 1024) {
    if (!row.enforced) status = 'over (not enforced)';
    else if (ceiling !== undefined && row.gzip <= ceiling) status = `over, known (ceiling ${kib(ceiling)})`;
    else { status = ceiling !== undefined ? `FAIL: above known ceiling ${kib(ceiling)}` : 'FAIL'; failed = true; }
  } else if (ceiling !== undefined) {
    status = 'ok: now within budget, delete its KNOWN_OVER entry';
  }
  row.status = status;
  console.log(row.route.padEnd(42) + kib(row.gzip).padStart(10) + kib(row.brotli).padStart(9) + kib(row.raw).padStart(10) + `  ${status}`);
}
console.log('Not counted: page scripts outside the app bundle (web-vitals and site_analytics.js when'
  + ' analytics is on, consent/Matomo after consent, Leaflet where a map is shown).');

const jsonPath = option('--json');
if (jsonPath) {
  writeFileSync(jsonPath, `${JSON.stringify({ budget_kib: BUDGET_KIB, unit: 'KiB gzip -9', manifest: manifestPath,
    node: process.versions.node, zlib: process.versions.zlib,
    routes: rows.map(({ route, key, enforced, chunk, files, raw, gzip, brotli, status }) => ({
      route, key, enforced, chunk, files, raw, gzip, brotli, status })) }, null, 2)}\n`);
}
process.exit(failed ? 1 : 0);
