#!/usr/bin/env node
// Markdown tables for docs/performance/velocity/competitor-benchmark.md from a
// journeys.mjs result (.json with meta and summary) and its .ndjson samples.
//
//   node scripts/perf/competitors/report.mjs <result.json> [field-crux.json]
//
// Lab and field data are printed in separate sections and never combined.
import { existsSync, readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const harnessStats = new URL('../lib/stats.mjs', import.meta.url);
const { medianDifference, percentile } = await import(existsSync(harnessStats) ? harnessStats : new URL('./stats-mirror.mjs', import.meta.url));

const [resultFile, fieldFile] = process.argv.slice(2);
if (!resultFile) { console.error('usage: report.mjs <result.json> [field.json]'); process.exit(2); }
const { meta, summary } = JSON.parse(readFileSync(resultFile, 'utf8'));
const sites = meta.sites;
const names = Object.fromEntries(JSON.parse(readFileSync(new URL('./sites.json', import.meta.url), 'utf8')).sites.map(site => [site.id, site]));
const ms = value => (value == null ? '–' : String(Math.round(value)));
const fixed = (value, digits) => (value == null ? '–' : value.toFixed(digits));
const out = [];

const cell = (row, metric, format = ms) => {
  const m = row?.metrics?.[metric];
  if (!m || !m.n) return '–';
  return `${format(m.p50)} / ${format(m.p75)} / ${format(m.p95)}`;
};

const range = d => (d?.n ? `p50 ${fixed(d.p50, 1)}, p95 ${fixed(d.p95, 1)}, max ${fixed(d.max, 1)}` : 'not recorded');
const challenged = (meta.mielenosoitukset_home ?? []).filter(check => check.cf_mitigated).length;
out.push(`Run: ${meta.started_helsinki} to ${meta.finished_helsinki}, ${meta.chunks} locked chunks${meta.chunk_errors?.length ? `, ${meta.chunk_errors.length} with errors` : ''}; Chromium ${meta.browser}, Playwright ${meta.playwright}, web-vitals ${meta.web_vitals}; ${meta.os}, ${meta.host_cpus} CPUs.`);
out.push(`Host load (1-minute average, per sample): ${range(meta.host_load_1m)}${meta.load_gate_1m ? `; a chunk started only below ${meta.load_gate_1m}, after taking the lock` : '; no load gate'}. CPU index per chunk (ms, lower is faster): ${range(meta.cpu_index_ms)}.`);
out.push(`Conditions: \`${meta.conditions_file}\` (SHA-256 ${meta.conditions_sha256.slice(0, 12)}), collector \`${meta.collector_file}\` (SHA-256 ${meta.collector_sha256.slice(0, 12)}). Runs per cell: ${meta.runs}. mielenosoitukset.fi builds seen: ${(meta.mielenosoitukset_build_sha ?? []).filter(Boolean).join(', ') || 'unknown'}. Production \`/\` answered with \`cf-mitigated\` in ${challenged} of ${(meta.mielenosoitukset_home ?? []).length} checks.`);
out.push('');
out.push('Each cell is p50 / p75 / p95 in milliseconds (CLS unitless, transfer in KiB, requests as a count). n is the number of successful samples; blocked and failed samples are excluded and counted separately.');
out.push('');

for (const profile of meta.profiles) {
  for (const cache of meta.cache_states) {
    out.push(`### ${profile}, ${cache} cache`, '');
    out.push('| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |');
    out.push('| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |');
    for (const step of meta.steps) {
      for (const site of sites) {
        const row = summary.rows.find(r => r.site === site && r.step === step && r.profile === profile && r.cache === cache);
        const outcome = summary.outcomes[[site, step, profile, cache].join('|')];
        if (!row) {
          const why = names[site]?.not_measurable?.[step] ? 'not measurable (see selection)' : outcome ? `${outcome.blocked} blocked, ${outcome.error} failed` : 'not run';
          out.push(`| ${step} | ${names[site]?.name ?? site} | 0 | ${why} |||||||| |`);
          continue;
        }
        const extra = outcome && (outcome.blocked || outcome.error) ? ` (+${outcome.blocked} blocked, ${outcome.error} failed)` : '';
        out.push(`| ${step} | ${names[site]?.name ?? site} | ${row.n}${extra} | ${cell(row, 'ttfb')} | ${cell(row, 'fcp')} | ${cell(row, 'lcp')} | ${step === 'detail' ? cell(row, 'essential_ms') : '–'} | ${fixed(row.metrics.cls?.p75, 3)} | ${cell(row, 'tbt')} | ${cell(row, 'transfer_kib', v => fixed(v, 0))} | ${cell(row, 'request_count')} |`);
      }
    }
    out.push('');
  }
}

out.push('### Median differences against mielenosoitukset.fi', '');
out.push('Other site minus mielenosoitukset.fi, median of the differences of medians with a seeded bootstrap 95% interval (10,000 resamples). Negative means the other site was faster in this sample. An interval that contains 0 is no measured difference.');
out.push('');
out.push('| Profile | Cache | Step | Site | LCP Δ ms [95% CI] | Heading visible Δ ms [95% CI] | TTFB Δ ms [95% CI] |');
out.push('| --- | --- | --- | --- | ---: | ---: | ---: |');
const delta = d => (d ? `${Math.round(d.difference)} [${Math.round(d.ci95[0])}, ${Math.round(d.ci95[1])}]` : '–');
for (const c of summary.comparisons) {
  out.push(`| ${c.profile} | ${c.cache} | ${c.step} | ${names[c.other]?.name ?? c.other} | ${delta(c.metrics.lcp)} | ${c.step === 'detail' ? delta(c.metrics.essential_ms) : '–'} | ${delta(c.metrics.ttfb)} |`);
}
out.push('');

// Fastest site per cell. A site is called fastest only when the bootstrap 95%
// interval of (runner-up median - its median) lies entirely above 0; otherwise
// the cell is reported as a tie between them.
const samplesFile = resultFile.replace(/\.json$/, '.ndjson');
if (existsSync(samplesFile)) {
  const samples = readFileSync(samplesFile, 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line))
    .filter(sample => !sample.error && !sample.blocked);
  const label = id => names[id]?.name ?? id;
  out.push('### Fastest site per step', '');
  out.push('Sites ordered by median; "fastest" only where the bootstrap 95% interval of the runner-up minus the fastest lies above 0 (10,000 resamples, seed 1). mielenosoitukset.fi\'s place is shown as rank of the sites measured in that cell.');
  out.push('');
  out.push('| Profile | Cache | Step | Metric | Order by median (ms) | Fastest | Runner-up − fastest [95% CI] | mielenosoitukset.fi |');
  out.push('| --- | --- | --- | --- | --- | --- | ---: | --- |');
  for (const profile of meta.profiles) {
    for (const cache of meta.cache_states) {
      for (const step of meta.steps) {
        for (const metric of step === 'detail' ? ['lcp', 'essential_ms'] : ['lcp']) {
          const bySite = sites.map(site => ({ site, values: samples.filter(x => x.site === site && x.step === step && x.profile === profile && x.cache === cache).map(x => x[metric]).filter(Number.isFinite) }))
            .filter(entry => entry.values.length >= 2)
            .map(entry => ({ ...entry, median: percentile(entry.values, 50) }))
            .sort((a, b) => a.median - b.median);
          if (bySite.length < 2) continue;
          const [first, second] = bySite;
          const d = medianDifference(first.values, second.values);
          const clear = d && d.ci95[0] > 0;
          const rank = bySite.findIndex(entry => entry.site === 'mielenosoitukset');
          out.push(`| ${profile} | ${cache} | ${step} | ${metric === 'lcp' ? 'LCP' : 'Heading visible'} | ${bySite.map(entry => `${label(entry.site)} ${Math.round(entry.median)}`).join(' < ')} | ${clear ? label(first.site) : `tie: ${label(first.site)}, ${label(second.site)}`} | ${d ? `${Math.round(d.difference)} [${Math.round(d.ci95[0])}, ${Math.round(d.ci95[1])}]` : '–'} | ${rank < 0 ? 'not measured' : `${rank + 1} of ${bySite.length}`} |`);
        }
      }
    }
  }
  out.push('');
}

if (fieldFile) {
  const field = JSON.parse(readFileSync(fieldFile, 'utf8'));
  out.push('### Field data (CrUX p75, 28 days)', '');
  out.push('| URL | Form factor | Level | LCP | INP | CLS | FCP | TTFB |');
  out.push('| --- | --- | --- | ---: | ---: | ---: | ---: | ---: |');
  const fmt = m => (!m ? '–' : m.status === 'insufficient_data' ? 'n/a' : m.unit === 'unitless' ? m.p75_as_displayed : m.p75_as_displayed);
  for (const entry of field.entries) {
    for (const ff of ['phone', 'desktop']) {
      for (const level of ['this_url', 'origin']) {
        const s = entry[ff][level];
        const label = level === 'this_url' ? 'URL' : 'origin';
        if (s.status !== 'ok') { out.push(`| ${entry.input_url} | ${ff} | ${label} | ${s.status === 'insufficient_data' ? 'insufficient data' : 'not available'} ||||| `); continue; }
        const m = s.metrics;
        out.push(`| ${entry.input_url} | ${ff} | ${label} | ${fmt(m.LCP)} | ${fmt(m.INP)} | ${fmt(m.CLS)} | ${fmt(m.FCP)} | ${fmt(m.TTFB)} |`);
      }
    }
  }
  out.push('');
}
console.log(out.join('\n'));
