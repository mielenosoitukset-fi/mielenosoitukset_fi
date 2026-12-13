// Reads the field-data (CrUX) panel of a PageSpeed Insights report page
// (https://pagespeed.web.dev/analysis?url=<url>) and returns one compact line per
// section. Paste into the browser console on the report page, or run it with a
// browser tool. Used for docs/performance/velocity/benchmark-results/competitors/
// field-crux-*.json because the keyless PSI API quota was exhausted.
// Output per form factor: sections in page order [This URL, Origin]; each is
// "NODATA" or "<Passed|Failed> METRIC:p75/good%/needs-improvement%/poor% ...",
// with "-" for a metric that has no data.
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const t0 = Date.now();
  const ready = () => { const p = document.querySelector('[role=tabpanel][aria-labelledby=desktop_tab]'); return p && /Discover what your real users/.test(p.textContent) && /(Core Web Vitals Assessment|does not have sufficient|No Data)/.test(p.textContent); };
  while (!ready() && Date.now() - t0 < 100000) await sleep(1000);
  await sleep(1500);
  const names = { LCP: 'Largest Contentful Paint (LCP)', INP: 'Interaction to Next Paint (INP)', CLS: 'Cumulative Layout Shift (CLS)', FCP: 'First Contentful Paint (FCP)', TTFB: 'Time to First Byte (TTFB)' };
  const parse = chunk => {
    if (!/Core Web Vitals Assessment/.test(chunk)) return 'NODATA';
    const parts = [];
    const keys = Object.keys(names); const idx = keys.map(k => chunk.indexOf(names[k]));
    keys.forEach((k, n) => {
      if (idx[n] < 0) { parts.push(k + ':-'); return; }
      const later = idx.filter(v => v > idx[n]); const end = later.length ? Math.min(...later) : chunk.length;
      const seg = chunk.slice(idx[n], end);
      const x = seg.match(/Good[^%]*?(\d+)%Needs Improvement[^%]*?(\d+)%Poor[^%]*?(\d+)%75th Percentile - ([\d.]+ ?(?:ms|s)?)/);
      parts.push(k + ':' + (x ? x[4].replace(' ', '') + '/' + x[1] + '/' + x[2] + '/' + x[3] : '-'));
    });
    const a = chunk.match(/Core Web Vitals Assessment: ?(Passed|Failed)/);
    return (a ? a[1] : '?') + ' ' + parts.join(' ');
  };
  const body = document.body.textContent.replace(/\s+/g, ' ');
  const out = { page: location.href.replace('https://pagespeed.web.dev/analysis/', ''), report: (body.match(/Report from .{0,30}?[AP]M/) || [''])[0] };
  for (const t of ['mobile', 'desktop']) {
    const p = document.querySelector(`[role=tabpanel][aria-labelledby=${t}_tab]`);
    if (!p) { out[t] = 'NOPANEL'; continue; }
    let txt = p.textContent.replace(/\s+/g, ' ');
    const i = txt.indexOf('Discover what your real users'); const j = txt.indexOf('Diagnose performance issues');
    if (i < 0) { out[t] = 'NOFIELD'; continue; }
    txt = txt.slice(i, j > i ? j : undefined);
    const tg = [...p.querySelectorAll('button,[role=tab],[role=radio]')].map(b => b.textContent.trim()).filter(s => /^(This URL|Origin)$/.test(s)).join('+');
    const chunks = txt.split(/(?=Core Web Vitals Assessment:)|(?=The Chrome User Experience Report does not have sufficient)|(?=No Data)/).slice(1);
    out[t] = { tg, s: chunks.map(parse) };
  }
  return JSON.stringify(out);
})()
