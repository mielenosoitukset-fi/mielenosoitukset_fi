#!/usr/bin/env node
// Markdown tables for docs/performance/velocity/competitor-benchmark.md from a
// journeys.mjs result (.json with meta and summary) and its .ndjson samples.
//
//   node scripts/perf/competitors/report.mjs <result.json> [field-crux.json]
//
// Lab and field data are printed in separate sections and never combined.
import { readFileSync } from 'node:fs';
import { cells, compare, describe, median, RULES } from './analysis.mjs';

const [resultFile, fieldFile] = process.argv.slice(2);
if (!resultFile) { console.error('usage: report.mjs <result.json> [field.json]'); process.exit(2); }
const { meta } = JSON.parse(readFileSync(resultFile, 'utf8'));
const samples = readFileSync(resultFile.replace(/\.json$/, '.ndjson'), 'utf8').split('\n').filter(Boolean).map(line => JSON.parse(line));
const grid = cells(samples);
const sites = meta.sites;
const names = Object.fromEntries(JSON.parse(readFileSync(new URL('./sites.json', import.meta.url), 'utf8')).sites.map(site => [site.id, site]));
const label = id => names[id]?.name ?? id;
const ms = value => (value == null ? '–' : String(Math.round(value)));
const fixed = (value, digits) => (value == null ? '–' : value.toFixed(digits));
const out = [];

const range = d => (d?.n ? `p50 ${fixed(d.p50, 1)}, p95 ${fixed(d.p95, 1)}, max ${fixed(d.max, 1)}` : 'not recorded');
const challenged = (meta.mielenosoitukset_home ?? []).filter(check => check.cf_mitigated).length;
const totals = { failed: 0, blocked: 0, invalid: 0, 'warm-up': 0 };
let usableTotal = 0;
for (const cell of grid.all.values()) { usableTotal += cell.usable.length; for (const k in totals) totals[k] += cell.excluded[k]; }
out.push(`Run: ${meta.started_helsinki} to ${meta.finished_helsinki}, ${meta.chunks} locked chunks${meta.chunk_errors?.length ? `, ${meta.chunk_errors.length} with errors` : ''}${meta.aborted_chunks?.length ? `, ${meta.aborted_chunks.length} paused and run again` : ''}${meta.provisional_chunks?.length ? `, ${meta.provisional_chunks.length} provisional (load p50 above ${meta.provisional_chunks[0].threshold}) kept apart and taken again` : ''}; Chromium ${meta.browser}, Playwright ${meta.playwright}, web-vitals ${meta.web_vitals}; ${meta.os}, ${meta.host_cpus} CPUs.`);
out.push(`Host load (1-minute average, per sample): ${range(meta.host_load_1m)}${meta.load_gate_1m ? `; a chunk started only below ${meta.load_gate_1m}, after taking the lock` : '; no load gate'}. CPU index per chunk (ms, lower is faster): ${range(meta.cpu_index_ms)}.`);
out.push(`Conditions: \`${meta.conditions_file}\` (SHA-256 ${meta.conditions_sha256.slice(0, 12)}), collector \`${meta.collector_file}\` (SHA-256 ${meta.collector_sha256.slice(0, 12)}). mielenosoitukset.fi builds seen: ${(meta.mielenosoitukset_build_sha ?? []).filter(Boolean).map(sha => sha.slice(0, 8)).join(', ') || 'unknown'}. Production \`/\` answered with \`cf-mitigated\` in ${challenged} of ${(meta.mielenosoitukset_home ?? []).length} checks. Production requests counted: ${meta.production_requests ?? 0}, peak ${meta.production_max_rpm ?? 0} a minute.`);
out.push(`Samples: ${samples.length} measured in ${meta.runs} runs; ${usableTotal} counted; left out: ${totals['warm-up']} warm-up (first ${RULES.warmupRuns} run), ${totals.failed} failed, ${totals.blocked} blocked by the site, ${totals.invalid} invalid. Rules: ${RULES.source} (warm-up runs ${RULES.warmupRuns}, minimum n ${RULES.minN}, bootstrap ${RULES.bootstrap.resamples} resamples, seed ${RULES.bootstrap.seed}).`);
out.push('');
out.push('Each cell is p50 / p75 / p95 in milliseconds (nearest rank; CLS unitless, transfer in KiB, requests as a count). n counts usable samples; left-out samples are shown after it.');
out.push('');

const stat = (values, format = ms) => {
  const d = describe(values);
  return d.n ? `${format(d.p50)} / ${format(d.p75)} / ${format(d.p95)}` : '–';
};
for (const profile of meta.profiles) {
  for (const cache of meta.cache_states) {
    out.push(`### ${profile}, ${cache} cache`, '');
    out.push('| Step | Site | n | TTFB | FCP | LCP | Heading visible | CLS p75 | TBT | Transfer KiB | Requests |');
    out.push('| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |');
    for (const step of meta.steps) {
      for (const site of sites) {
        const cell = grid.get(site, step, profile, cache);
        if (!cell) {
          const why = names[site]?.not_measurable?.[step] || !names[site]?.steps?.[step] ? 'not measurable (see selection)' : 'not run';
          out.push(`| ${step} | ${label(site)} | 0 | ${why} |||||||| |`);
          continue;
        }
        const lost = Object.entries(cell.excluded).filter(([k, v]) => v && k !== 'warm-up').map(([k, v]) => `${v} ${k}`);
        const u = cell.usable;
        const values = metric => u.map(sample => sample[metric]);
        out.push(`| ${step} | ${label(site)} | ${u.length}${lost.length ? ` (+${lost.join(', ')})` : ''} | ${stat(values('ttfb'))} | ${stat(values('fcp'))} | ${stat(values('lcp'))} | ${step === 'detail' ? stat(values('essential_ms')) : '–'} | ${fixed(describe(values('cls')).p75, 3)} | ${stat(values('tbt'))} | ${stat(values('transfer_kib'), v => fixed(v, 0))} | ${stat(values('request_count'))} |`);
      }
    }
    out.push('');
  }
}

const delta = d => (d.reason ? `no comparison: ${d.reason}` : `${Math.round(d.difference)} [${Math.round(d.ci95[0])}, ${Math.round(d.ci95[1])}]`);
out.push('### Median differences against mielenosoitukset.fi', '');
out.push(`Other site's median minus mielenosoitukset.fi's median, with a seeded bootstrap 95% interval (${RULES.bootstrap.resamples} resamples, seed ${RULES.bootstrap.seed}, each side resampled independently). Negative means the other site was faster in this sample. An interval that contains 0 is no measured difference. A pair is compared only when both sides have the same usable n of at least ${RULES.minN}.`);
out.push('');
out.push('| Profile | Cache | Step | Site | LCP Δ ms [95% CI] | Heading visible Δ ms [95% CI] | TTFB Δ ms [95% CI] |');
out.push('| --- | --- | --- | --- | ---: | ---: | ---: |');
for (const profile of meta.profiles) {
  for (const cache of meta.cache_states) {
    for (const step of meta.steps) {
      const base = grid.get('mielenosoitukset', step, profile, cache);
      if (!base) continue;
      for (const site of sites.filter(id => id !== 'mielenosoitukset')) {
        const other = grid.get(site, step, profile, cache);
        if (!other) continue;
        const d = metric => delta(compare(base.usable, other.usable, metric));
        out.push(`| ${profile} | ${cache} | ${step} | ${label(site)} | ${d('lcp')} | ${step === 'detail' ? d('essential_ms') : '–'} | ${d('ttfb')} |`);
      }
    }
  }
}
out.push('');

// Fastest site per cell: called only when the runner-up can be compared with the
// leader under the rules above and the interval of (runner-up - leader) lies
// entirely above 0; otherwise the cell is reported as not separated.
out.push('### Fastest site per step', '');
out.push(`Sites ordered by median. A site is called fastest only where the bootstrap 95% interval of the runner-up's median minus its median lies above 0 under the rules above. mielenosoitukset.fi's place is its rank among the sites measured in that cell.`);
out.push('');
out.push('| Profile | Cache | Step | Metric | Order by median (ms) | Fastest | Runner-up − fastest [95% CI] | mielenosoitukset.fi |');
out.push('| --- | --- | --- | --- | --- | --- | ---: | --- |');
for (const profile of meta.profiles) {
  for (const cache of meta.cache_states) {
    for (const step of meta.steps) {
      for (const metric of step === 'detail' ? ['lcp', 'essential_ms'] : ['lcp']) {
        const ranked = sites.map(site => ({ site, usable: grid.get(site, step, profile, cache)?.usable ?? [] }))
          .map(entry => ({ ...entry, median: median(entry.usable.map(sample => sample[metric])) }))
          .filter(entry => entry.median != null)
          .sort((a, b) => a.median - b.median);
        if (ranked.length < 2) continue;
        const [first, second] = ranked;
        const d = compare(first.usable, second.usable, metric);
        const clear = !d.reason && d.ci95[0] > 0;
        const rank = ranked.findIndex(entry => entry.site === 'mielenosoitukset');
        out.push(`| ${profile} | ${cache} | ${step} | ${metric === 'lcp' ? 'LCP' : 'Heading visible'} | ${ranked.map(entry => `${label(entry.site)} ${Math.round(entry.median)}`).join(' < ')} | ${clear ? label(first.site) : `not separated: ${label(first.site)}, ${label(second.site)}`} | ${delta(d)} | ${rank < 0 ? 'not measured' : `${rank + 1} of ${ranked.length}`} |`);
      }
    }
  }
}
out.push('');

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
