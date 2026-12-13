// The mission harness's sample rules (scripts/perf/bench.mjs), applied to
// competitor samples so both runners report under the same rules:
//
// - The first `warmupRuns` runs of every cell are measured and kept in the raw
//   file but left out of all statistics.
// - A failed sample, a sample a site blocked, and an invalid sample (non-2xx,
//   cf-mitigated, an interstitial title, or a load that ended on another host)
//   are left out and counted.
// - Two sites are compared only when both have the same number of usable
//   samples and that number is at least `minN`; otherwise the comparison gives
//   its reason and no difference. Failed or invalid loads are rarely random,
//   so a site that loses its slow loads would otherwise look faster.
//
// The rules' values come from scripts/perf/bench.config.json when it is on this
// branch, and otherwise from the copy below (its values at 9cdaef8c, PR #1632).
import { existsSync, readFileSync } from 'node:fs';

const lib = async (name, mirror) => {
  const harness = new URL(`../lib/${name}.mjs`, import.meta.url);
  return import(existsSync(harness) ? harness : new URL(`./${mirror}`, import.meta.url));
};
export const { describe, median, medianDifference, percentile } = await lib('stats', 'stats-mirror.mjs');
const { invalidReason } = await lib('validity', 'validity-mirror.mjs');

const benchConfig = new URL('../bench.config.json', import.meta.url);
const config = existsSync(benchConfig) ? JSON.parse(readFileSync(benchConfig, 'utf8')) : null;
export const RULES = {
  source: config ? 'scripts/perf/bench.config.json' : 'copy of scripts/perf/bench.config.json at 9cdaef8c',
  warmupRuns: config?.warmup_runs ?? 1,
  minN: config?.min_n_for_ci ?? 15,
  bootstrap: config?.bootstrap ?? { resamples: 10000, seed: 20261211 },
};

/** Why a sample is left out of the statistics, or null when it counts. */
export function exclusion(sample, rules = RULES) {
  if (sample.error) return 'failed';
  if (sample.blocked) return 'blocked';
  const invalid = invalidReason({
    status: sample.status, mitigated: sample.cf_mitigated ?? null, title: sample.title ?? null,
    finalUrl: sample.final_url ?? null, expectedHost: new URL(sample.url).host,
  });
  if (invalid) return 'invalid';
  if (sample.run < rules.warmupRuns) return 'warm-up';
  return null;
}

const cellKey = sample => [sample.site, sample.step, sample.profile, sample.cache].join('|');

/** Samples grouped by site, step, profile and cache, with exclusion counts. */
export function cells(samples, rules = RULES) {
  const map = new Map();
  for (const sample of samples) {
    const key = cellKey(sample);
    if (!map.has(key)) map.set(key, { usable: [], excluded: { failed: 0, blocked: 0, invalid: 0, 'warm-up': 0 }, invalidReasons: [] });
    const cell = map.get(key);
    const why = exclusion(sample, rules);
    if (!why) cell.usable.push(sample);
    else {
      cell.excluded[why]++;
      if (why === 'invalid') cell.invalidReasons.push(invalidReason({ status: sample.status, mitigated: sample.cf_mitigated ?? null, title: sample.title ?? null, finalUrl: sample.final_url ?? null, expectedHost: new URL(sample.url).host }));
    }
  }
  return { get: (site, step, profile, cache) => map.get([site, step, profile, cache].join('|')), all: map };
}

/**
 * Median of `b` minus median of `a` for one metric, with the bootstrap 95%
 * interval; `{ reason }` instead when the bench rules forbid a comparison.
 */
export function compare(a, b, metric, rules = RULES) {
  if (a.length !== b.length) return { reason: `unequal n (${a.length} vs ${b.length})`, n: [a.length, b.length] };
  if (a.length < rules.minN) return { reason: `n ${a.length} is below ${rules.minN}`, n: [a.length, b.length] };
  const d = medianDifference(a.map(s => s[metric]), b.map(s => s[metric]), { ...rules.bootstrap, minN: rules.minN });
  return d ?? { reason: `fewer than ${rules.minN} values of ${metric}`, n: [a.length, b.length] };
}
