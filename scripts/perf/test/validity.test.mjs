// node --test 'scripts/perf/test/*.test.mjs'
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { invalidReason } from '../lib/validity.mjs';

const ok = { status: 200, title: 'Mielenosoitukset', finalUrl: 'https://mielenosoitukset.fi/demonstrations', expectedHost: 'mielenosoitukset.fi' };

test('an ordinary 200 page is valid', () => {
  assert.equal(invalidReason(ok), null);
});

test('a redirect that ends on the same host with 200 is valid', () => {
  assert.equal(invalidReason({ ...ok, finalUrl: 'https://mielenosoitukset.fi/demonstration/6b1a86161ccdfcdd7f4e7db7' }), null);
});

test('a Cloudflare challenge is invalid', () => {
  assert.match(invalidReason({ ...ok, status: 403, mitigated: 'challenge', title: 'Just a moment...' }), /cf-mitigated/);
});

test('error statuses are invalid', () => {
  assert.equal(invalidReason({ ...ok, status: 503 }), 'HTTP 503');
  assert.equal(invalidReason({ ...ok, status: 404 }), 'HTTP 404');
  // A load whose final response is a redirect or 304 did not render the page.
  assert.equal(invalidReason({ ...ok, status: 302 }), 'HTTP 302');
  assert.equal(invalidReason({ ...ok, status: 300 }), 'HTTP 300');
  assert.equal(invalidReason({ ...ok, status: 299 }), null);
  assert.equal(invalidReason({ ...ok, status: 304 }), 'HTTP 304');
  assert.equal(invalidReason({ ...ok, status: 199 }), 'HTTP 199');
  assert.equal(invalidReason({ ...ok, status: null }), 'no response');
});

test('an interstitial served with 200 is invalid', () => {
  assert.match(invalidReason({ ...ok, title: 'Just a moment...' }), /interstitial/);
  assert.match(invalidReason({ ...ok, title: 'Pieni hetki...' }), /interstitial/);
});

test('a load that ends on another host is invalid', () => {
  assert.match(invalidReason({ ...ok, finalUrl: 'https://login.example.com/' }), /ended on login\.example\.com/);
});
