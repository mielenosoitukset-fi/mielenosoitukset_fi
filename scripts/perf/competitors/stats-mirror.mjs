// Copy of the mission harness statistics, scripts/perf/lib/stats.mjs at 9cdaef8c
// (PR #1632), used only while that file is not on this branch. Delete once it has merged.

// Percentiles and a seeded bootstrap, so a summary is reproducible from its samples.

/** Nearest-rank percentile of finite numbers; null when there are none. */
export function percentile(values, p) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return null;
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.ceil(p / 100 * sorted.length) - 1))];
}

export function describe(values) {
  const finite = values.filter(Number.isFinite);
  if (!finite.length) return { n: 0 };
  return {
    n: finite.length,
    p50: percentile(finite, 50), p75: percentile(finite, 75), p95: percentile(finite, 95),
    max: Math.max(...finite), min: Math.min(...finite),
    mean: finite.reduce((sum, value) => sum + value, 0) / finite.length,
  };
}

/** mulberry32: small, fast, seedable. */
export function rng(seed) {
  let state = seed >>> 0;
  return () => {
    state = (state + 0x6D2B79F5) >>> 0;
    let t = state;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** The median, averaging the two middle values when n is even; null when empty. */
export function median(values) {
  const sorted = values.filter(Number.isFinite).sort((a, b) => a - b);
  if (!sorted.length) return null;
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/**
 * Median of B minus median of A, with a percentile bootstrap 95% interval
 * (independent resampling of each side; run pairing is not used). Null when
 * either side has fewer than minN finite values: at small n the interval
 * excludes zero far more often than 5 % of the time for identical arms.
 */
export function medianDifference(a, b, { resamples = 10000, seed = 1, minN = 15 } = {}) {
  const left = a.filter(Number.isFinite);
  const right = b.filter(Number.isFinite);
  if (left.length < Math.max(2, minN) || right.length < Math.max(2, minN)) return null;
  const random = rng(seed);
  const draw = values => Array.from(values, () => values[Math.floor(random() * values.length)]);
  const diffs = Array.from({ length: resamples }, () => median(draw(right)) - median(draw(left)));
  return {
    difference: median(right) - median(left),
    ci95: [percentile(diffs, 2.5), percentile(diffs, 97.5)],
    n: [left.length, right.length],
    resamples, seed,
  };
}
