// Fallback copy of the mission harness statistics (scripts/perf/lib/stats.mjs), used only
// while that harness is not on this branch. Delete once the harness has merged.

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

const median = values => percentile(values, 50);

/**
 * Median of B minus median of A, with a percentile bootstrap 95% interval
 * (independent resampling of each side).
 */
export function medianDifference(a, b, { resamples = 10000, seed = 1 } = {}) {
  const left = a.filter(Number.isFinite);
  const right = b.filter(Number.isFinite);
  if (left.length < 2 || right.length < 2) return null;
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
