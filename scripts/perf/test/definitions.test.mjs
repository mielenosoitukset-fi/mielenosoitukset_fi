// node --test 'scripts/perf/test/*.test.mjs' (no build needed for this file)
import assert from 'node:assert/strict';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { loadDefinitions, velocityDir } from '../lib/definitions.mjs';

const ACCEPTANCE = 'acceptance-criteria.yaml';
const ROUTES = 'route-budgets.yaml';
const real = name => readFileSync(join(velocityDir, name), 'utf8');

/** Load the real definitions with one edit (file, old text, new text) applied. */
function loadEdited(file, old, replacement) {
  const dir = mkdtempSync(join(tmpdir(), 'definitions-test-'));
  try {
    for (const name of [ACCEPTANCE, ROUTES]) {
      let text = real(name);
      if (name === file) {
        assert.ok(text.includes(old), `${old} not in ${name}`);
        text = text.replace(old, replacement);
      }
      writeFileSync(join(dir, name), text);
    }
    return loadDefinitions(dir);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

test('the real definitions load', () => {
  const definitions = loadDefinitions();
  assert.equal(definitions.resourceBudgets.initial_js_compressed_kib, 100);
  assert.ok(definitions.routes.length > 0);
});

const budget = 'initial_js_compressed_kib: 100';
const home = '{route: "/", page_type: index, TTFB: 300,';
// Every form definitions_guard.py (PyYAML, YAML 1.1) could read differently is refused here too.
const refused = {
  'leading zero': [ACCEPTANCE, budget, 'initial_js_compressed_kib: 0144', /"0144" reads differently/],
  underscore: [ACCEPTANCE, budget, 'initial_js_compressed_kib: 1_00', /"1_00" reads differently/],
  sexagesimal: [ACCEPTANCE, 'initial_total_transfer_kib: 300', 'initial_total_transfer_kib: 5:00', /"5:00" reads differently/],
  nan: [ROUTES, home, '{route: "/", page_type: index, TTFB: .nan,', /".nan" reads differently/],
  inf: [ACCEPTANCE, budget, 'initial_js_compressed_kib: .inf', /".inf" reads differently/],
  exponent: [ACCEPTANCE, budget, 'initial_js_compressed_kib: 1e2', /"1e2" reads differently/],
  'merge key': [ACCEPTANCE, budget, '<<: {initial_js_compressed_kib: 100}', /a merge key \(<<\)/],
  'anchor and alias': [ROUTES, home, '{route: "/", page_type: index, TTFB: &home 300, LCP: *home,', /an anchor \(&home\).*an alias \(\*home\)/],
  tag: [ACCEPTANCE, budget, 'initial_js_compressed_kib: !!int 100', /a tag \(tag:yaml.org,2002:int\)/],
  yes: [ROUTES, 'CLS: 0.10, ssr: true}', 'CLS: 0.10, ssr: yes}', /"yes" reads differently/],
  'duplicate key': [ACCEPTANCE, budget, `initial_js_compressed_kib: 900\n  ${budget}`, /unique/i],
  directive: [ACCEPTANCE, 'measurement:', '%YAML 1.1\n---\nmeasurement:', /a %YAML directive/],
};
for (const [name, [file, old, replacement, message]] of Object.entries(refused)) {
  test(`refuses ${name}`, () => {
    assert.throws(() => loadEdited(file, old, replacement), error => /refused/.test(error.message) && message.test(error.message));
  });
}

test('a target that is not a finite number is refused', () => {
  assert.throws(() => loadEdited(ACCEPTANCE, budget, 'initial_js_compressed_kib: "100"'), /initial_js_compressed_kib is "100"/);
  assert.throws(() => loadEdited(ROUTES, home, '{route: "/", page_type: index, TTFB: fast,'), /\/ TTFB is "fast"/);
});
