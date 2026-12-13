// node --test 'scripts/perf/test/*.test.mjs'
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { describe, median, medianDifference, percentile, rng } from '../lib/stats.mjs';

test('percentile is nearest-rank and ignores non-finite values', () => {
  const values = [10, 1, 9, 2, 8, 3, 7, 4, 6, 5, null, Number.NaN];
  assert.equal(percentile(values, 50), 5);
  assert.equal(percentile(values, 75), 8);
  assert.equal(percentile(values, 95), 10);
  assert.equal(percentile(values, 0), 1);
  assert.equal(percentile([], 50), null);
  assert.equal(percentile([42], 95), 42);
});

test('median averages the two middle values for even n', () => {
  assert.equal(median([4, 1, 3, 2]), 2.5);
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([]), null);
});

test('describe counts only finite values', () => {
  assert.deepEqual(describe([null, undefined]), { n: 0 });
  const result = describe([1, 2, 3, 4, null]);
  assert.equal(result.n, 4);
  assert.equal(result.min, 1);
  assert.equal(result.max, 4);
  assert.equal(result.mean, 2.5);
});

test('rng is deterministic for a seed', () => {
  const first = rng(1);
  assert.deepEqual([first(), first(), first()].map(value => value.toFixed(10)),
    ['0.6270739406', '0.0027357212', '0.5274470400']);
  const again = rng(1);
  assert.equal(again().toFixed(10), '0.6270739406');
});

test('medianDifference refuses small samples', () => {
  const small = Array.from({ length: 14 }, (_, index) => index);
  const enough = Array.from({ length: 15 }, (_, index) => index);
  assert.equal(medianDifference(small, small), null);
  assert.equal(medianDifference(small, small, { minN: 10 }) !== null, true);
  // Either side below minN is enough to refuse.
  assert.equal(medianDifference(small, enough), null);
  assert.equal(medianDifference(enough, small), null);
  assert.notEqual(medianDifference(enough, enough), null);
});

test('medianDifference gives exactly these values for fixed unequal samples and seed', () => {
  // Pinned: a change to the interval percentiles or to the resampling draw changes them.
  const a = [100, 124, 125, 149, 150, 151, 175, 176, 200, 201, 202, 226, 227, 251, 252];
  const b = [150, 183, 187, 191, 195, 199, 232, 236, 240, 244, 248, 252, 285, 289, 293, 297];
  assert.deepEqual(medianDifference(a, b, { resamples: 2000, seed: 7 }),
    { difference: 62, ci95: [-4, 97], n: [15, 16], resamples: 2000, seed: 7 });
});

test('medianDifference recovers a known shift and repeats exactly for a seed', () => {
  const a = Array.from({ length: 15 }, (_, index) => 100 + index * 10);
  const b = a.map(value => value + 50);
  const result = medianDifference(a, b, { resamples: 2000, seed: 7 });
  assert.equal(result.difference, 50);
  assert.ok(result.ci95[0] <= 50 && result.ci95[1] >= 50);
  assert.deepEqual(result.n, [15, 15]);
  assert.deepEqual(medianDifference(a, b, { resamples: 2000, seed: 7 }), result);
});

test('identical arms rarely give an interval that excludes zero at n=15', () => {
  // A/A check with a seeded log-normal-ish draw: the interval should exclude
  // zero in roughly 5 % of trials; more than 15 % means the method is broken.
  const draw = rng(20261211);
  const sample = () => Array.from({ length: 15 }, () => 1000 * Math.exp(0.3 * (draw() + draw() + draw() - 1.5)));
  let excluded = 0;
  const trials = 200;
  for (let trial = 0; trial < trials; trial++) {
    const result = medianDifference(sample(), sample(), { resamples: 1000, seed: trial + 1 });
    if (result.ci95[0] > 0 || result.ci95[1] < 0) excluded++;
  }
  assert.ok(excluded / trials < 0.15, `interval excluded zero in ${excluded} of ${trials} A/A trials`);
});
