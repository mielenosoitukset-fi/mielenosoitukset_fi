"""Publish lcp-tail runs: drop host fields, label runs and cells VALID or PROVISIONAL, and summarize.

Usage: python3 label.py <runs dir> <out prefix>
Reads the raw arms.mjs rows named in SERIES from <runs dir> and writes <out prefix>.jsonl and
<out prefix>-summary.json. Raw rows keep host-load fields; published rows carry labels only.
"""
import json, random, statistics, sys
from pathlib import Path

R = Path(sys.argv[1])
OUT = Path(sys.argv[2])
SERIES = [('mobile.jsonl', 'mobile'), ('400k.jsonl', '400k'), ('edge.jsonl', '128k'), ('desktop.jsonl', 'desktop'),
          ('upfirst-mobile.jsonl', 'upfirst-mobile'), ('upfirst-400k.jsonl', 'upfirst-400k')]
# Warm runs are not published: Playwright disables the HTTP cache while request routing is on, so they measured a cold load.
PROFILE = {'mobile': 'mobile', 'extreme': '400k', 'edge': '128k', 'desktop': 'desktop'}
# 2026-12-11 (UTC): other browsers ran beside the lab queue in this window.
WINDOW = ('2026-12-11T13:03:00Z', '2026-12-11T13:20:00Z')
STRIP = {'load1', 'cpus', 'worker'}
random.seed(20261211)
# A bootstrap interval from fewer runs is not meaningful; it is still drawn so later intervals keep their values.
MIN_CI_N = 10


def status(row):
    reasons = []
    if row['load1'] > row['cpus']:
        reasons.append('host load above the lab limit')
    if WINDOW[0] <= row['at'] <= WINDOW[1]:
        reasons.append('other browsers ran beside the lab queue')
    return ('PROVISIONAL', reasons) if reasons else ('VALID', [])


def pct(xs, p):
    xs = sorted(xs)
    return xs[max(0, min(len(xs) - 1, round(p / 100 * (len(xs) - 1))))]


def boot(a, b, n=5000):
    d = sorted(statistics.median(random.choices(b, k=len(b))) - statistics.median(random.choices(a, k=len(a))) for _ in range(n))
    return [round(d[int(0.025 * n)]), round(d[int(0.975 * n)])]


rows = []
for name, series in SERIES:
    path = R / name
    if not path.exists():
        print('missing', name); continue
    for line in path.read_text().splitlines():
        r = json.loads(line)
        if 'error' in r or r.get('lcp') is None:
            continue  # runs cut by a queue stop; listed in the summary as excluded
        if r.get('cache') != 'cold':
            continue  # warm runs are never published (see the note above SERIES)
        st, why = status(r)
        out = {k: v for k, v in r.items() if k not in STRIP}
        out['series'] = series; out['profile'] = PROFILE.get(r['profile'], r['profile']); out['status'] = st
        if why: out['provisional_reason'] = why
        rows.append(out)
OUT.with_name(OUT.name + '.jsonl').write_text(''.join(json.dumps(r, separators=(',', ':'), ensure_ascii=False) + '\n' for r in rows))


def cell(sel):
    x = [r['lcp'] for r in sel]
    # The decomposition times the first card's picture, so it only describes runs where that picture is the LCP element.
    dec = [r['decomposition'] for r in sel if r.get('lcpEl') == 'img card#0' and r.get('decomposition') and 'load_delay' in r['decomposition']]
    med = lambda k: round(statistics.median([d[k] for d in dec])) if dec else None
    prov = [r for r in sel if r['status'] == 'PROVISIONAL']
    c = {'n': len(x), 'status': 'PROVISIONAL' if len(prov) > 0.1 * len(sel) else 'VALID',
         'provisional_samples': len(prov), 'p50': pct(x, 50), 'p75': pct(x, 75), 'p95': pct(x, 95), 'min': min(x), 'max': max(x),
         'fcp_p50': pct([r['fcp'] for r in sel], 50),
         'decomposition_median': {'ttfb': med('ttfb'), 'resource_load_delay': med('load_delay'),
                                  'resource_load_time': med('load_time'), 'element_render_delay': med('render_delay')},
         'lcp_element': sorted({r.get('lcpEl') or '' for r in sel}), 'lcp_element_url': sorted({(r.get('lcpUrl') or '').split('/')[-1] for r in sel})}
    if not dec: c['decomposition_median'] = None
    reasons = sorted({w for r in prov for w in r.get('provisional_reason', [])})
    if reasons: c['provisional_reason'] = reasons
    return c


summary = {}
for series, profile, cache in sorted({(r['series'], r['profile'], r['cache']) for r in rows}):
    sel_all = [r for r in rows if (r['series'], r['profile'], r['cache']) == (series, profile, cache)]
    base_arm = 'upfirst' if series.startswith('upfirst') else 'base'
    base = [r['lcp'] for r in sel_all if r['arm'] == base_arm]
    for arm in sorted(dict.fromkeys(r['arm'] for r in sel_all), key=lambda a: a != base_arm):
        sel = [r for r in sel_all if r['arm'] == arm]
        c = cell(sel)
        if arm != base_arm and base:
            x = [r['lcp'] for r in sel]
            c['vs'] = base_arm; c['diff_status'] = 'VALID' if c['status'] == 'VALID' and summary[f'{series}/{profile}/{cache}/{base_arm}']['status'] == 'VALID' else 'PROVISIONAL'; c['median_diff'] = round(statistics.median(x) - statistics.median(base)); ci = boot(base, x); c['median_diff_ci95'] = ci if min(len(base), len(x)) >= MIN_CI_N else None
            valid = [r['lcp'] for r in sel if r['status'] == 'VALID']
            if c['provisional_samples'] and c['status'] == 'VALID':
                c['median_diff_valid_only'] = round(statistics.median(valid) - statistics.median(base))
        key = f'{series}/{profile}/{cache}/{arm}'
        summary[key] = c
        print(f"{key:38} {c['status']:11} prov={c['provisional_samples']:2} n={c['n']:2} p50={c['p50']:6} p95={c['p95']:6} "
              f"diff={c.get('median_diff', '')} ci={c.get('median_diff_ci95', '')} vo={c.get('median_diff_valid_only', '')} "
              f"dec={list((c['decomposition_median'] or {}).values())} fcp={c['fcp_p50']} el={c['lcp_element_url']}")
meta = {'_about': 'lcp-tail local-mirror series, 2026-12-11. Every subresource from a local mirror; the document is the frozen production markup of deployed 96d027cb. '
        'A cell is VALID when at most 10 % of its runs are PROVISIONAL, and a difference is VALID only when both cells are; a run is PROVISIONAL when host load exceeded the lab limit or other browsers ran beside the lab queue. Runs cut by a queue stop are excluded.',
        'excluded_runs': sum(1 for n, _ in SERIES if (R / n).exists() for l in (R / n).read_text().splitlines() if '"error"' in l)}
OUT.with_name(OUT.name + '-summary.json').write_text(json.dumps({**meta, **summary}, indent=1, ensure_ascii=False) + '\n')
print('rows', len(rows), 'excluded', meta['excluded_runs'])
