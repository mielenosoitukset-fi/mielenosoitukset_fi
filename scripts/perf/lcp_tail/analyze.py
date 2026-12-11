"""Summarise bench.jsonl: per profile x arm percentiles and bootstrap CI of the median difference vs base."""
import json, random, statistics, sys
rows = [json.loads(l) for l in open(sys.argv[1]) if l.strip()]
rows = [r for r in rows if 'error' not in r and r.get('lcp') is not None]
random.seed(20261211)
def pct(xs, p):
    xs = sorted(xs); k = max(0, min(len(xs) - 1, round(p / 100 * (len(xs) - 1))))
    return xs[k]
def boot(a, b, n=5000):
    d = []
    for _ in range(n):
        d.append(statistics.median(random.choices(b, k=len(b))) - statistics.median(random.choices(a, k=len(a))))
    d.sort(); return round(d[int(0.025 * n)]), round(d[int(0.975 * n)])
out = {}
for prof in sorted({r['profile'] for r in rows}):
    base = [r['lcp'] for r in rows if r['profile'] == prof and r['arm'] == 'base']
    for arm in ['base', 'eager', 'resized', 'nofa', 'combo', 'all']:
        sel = [r for r in rows if r['profile'] == prof and r['arm'] == arm]
        if not sel: continue
        x = [r['lcp'] for r in sel]
        dec = [r['decomposition'] for r in sel if r.get('decomposition') and 'load_delay' in r['decomposition']]
        med = lambda k: round(statistics.median([d[k] for d in dec])) if dec else None
        s = {'n': len(x), 'p50': pct(x, 50), 'p75': pct(x, 75), 'p95': pct(x, 95), 'max': max(x), 'min': min(x),
             'fcp_p50': pct([r['fcp'] for r in sel], 50), 'ttfb_p50': pct([r['ttfb'] for r in sel], 50),
             'decomposition_median': {'ttfb': med('ttfb'), 'resource_load_delay': med('load_delay'), 'resource_load_time': med('load_time'), 'element_render_delay': med('render_delay')},
             'lcp_elements': sorted({r['lcpEl'] for r in sel}), 'timed_out': sum(r['timedOut'] for r in sel)}
        if arm != 'base' and base:
            s['median_diff_vs_base'] = round(statistics.median(x) - statistics.median(base))
            s['median_diff_ci95'] = boot(base, x)
        out[f'{prof}/{arm}'] = s
        print(f"{prof:8} {arm:8} n={s['n']:2} p50={s['p50']:6} p75={s['p75']:6} p95={s['p95']:6} max={s['max']:6} fcp50={s['fcp_p50']:5} dec={s['decomposition_median']} diff={s.get('median_diff_vs_base','')} ci={s.get('median_diff_ci95','')}")
if len(sys.argv) > 2: json.dump(out, open(sys.argv[2], 'w'), indent=1)
