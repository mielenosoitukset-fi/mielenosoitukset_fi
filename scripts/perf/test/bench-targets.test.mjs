// node --test 'scripts/perf/test/*.test.mjs'
// Which targets bench.mjs accepts. Every case here is refused before a server or browser starts.
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';

const bench = new URL('../bench.mjs', import.meta.url).pathname;
const env = { ...process.env };
delete env.VELOCITY_PROD_GATE;
delete env.VELOCITY_OWNER_SESSION;
const run = (...args) => {
  const outDir = mkdtempSync(join(tmpdir(), 'bench-targets-'));
  const result = spawnSync(process.execPath, [bench, '--routes', 'fixture', '--runs', '1', '--warmup-runs', '0', '--out-dir', outDir, ...args],
    { env, encoding: 'utf8', timeout: 30000 });
  return { code: result.status, output: `${result.stdout}${result.stderr}` };
};

test('a host that is neither loopback, a fixture stack nor the site is refused', () => {
  for (const target of ['x=https://example.com', 'x=http://172.16.0.10:8080', 'x=https://mielenosoitukset.fi.example.com']) {
    const { code, output } = run('--target', target);
    assert.equal(code, 2, output);
    assert.match(output, /only loopback addresses, local: fixture stacks and the live site \(with --prod\) can be targets/);
  }
});

test('the live site needs --prod, and --prod needs every protocol option', () => {
  let result = run('--target', 'p=https://mielenosoitukset.fi');
  assert.equal(result.code, 2, result.output);
  assert.match(result.output, /is the live site: add --prod/);
  result = run('--target', 'p=https://cdn2.mielenosoitukset.fi', '--prod');
  assert.match(result.output, /needs --lane/);
  result = run('--target', 'p=https://mielenosoitukset.fi', '--prod', '--lane', 'test');
  assert.match(result.output, /needs --prod-gate/);
  result = run('--target', 'p=https://mielenosoitukset.fi', '--prod', '--lane', 'test', '--prod-gate', '/nonexistent', '--owner-session', 's');
  assert.match(result.output, /needs --planned-minutes/);
  result = run('--target', 'p=https://mielenosoitukset.fi', '--prod', '--lane', 'test', '--prod-gate', '/nonexistent', '--owner-session', 's',
    '--planned-minutes', '5');
  assert.match(result.output, /needs --lock/);
});

test('--prod without a live target, and local targets mixed with the live site, are refused', () => {
  let result = run('--target', 'a=http://127.0.0.1:9', '--prod');
  assert.equal(result.code, 2, result.output);
  assert.match(result.output, /--prod is for runs against the live site/);
  // A fixture stack or a loopback host next to the live site: its loads would
  // run without the block on the site's hosts.
  for (const local of ['a=local:.', 'a=http://127.0.0.1:9']) {
    result = run('--target', local, '--target', 'p=https://mielenosoitukset.fi', '--prod');
    assert.equal(result.code, 2, result.output);
    assert.match(result.output, new RegExp(`${local.replace(/[.:/]/g, '\\$&')}: a loopback or fixture target cannot share a run with the live site`));
  }
});
