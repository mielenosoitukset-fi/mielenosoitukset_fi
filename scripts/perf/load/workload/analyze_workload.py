"""Summarise the TSV from log_stats.sh: per-minute percentiles, peaks, route families.

    python analyze_workload.py stats.tsv.gz workload.json
"""
import gzip, json, sys, collections, datetime

rows = [l.rstrip("\n").split("\t") for l in gzip.open(sys.argv[1], "rt")]
MON = {m: i for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), 1)}

def pm(s):
    d, mo, rest = s.split("/")
    y, hh, mm = rest.split(":")[:3]
    return datetime.datetime(int(y), MON[mo], int(d), int(hh), int(mm))

def pct(vals, p):
    v = sorted(vals)
    if not v: return None
    k = (len(v) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)

out = {}
# Per-minute series (web tag); fill missing minutes with zero across the covered span.
mins = collections.defaultdict(dict)
for r in rows:
    if r[0] == "M":
        tag, minute = r[1], r[2]
        tot, html, api, static, health, other, bot = map(int, r[3:10])
        sumd, dist = float(r[10]), int(r[11])
        hh_, ha_, hs_, ess = map(int, r[12:16])
        mins[tag][pm(minute)] = dict(tot=tot, html=html, api=api, static=static, health=health, other=other, bot=bot, human=tot - bot, sumd=sumd, dist=dist, hhtml=hh_, hapi=ha_, hstatic=hs_, ess=ess)

for tag, series in mins.items():
    start, end = min(series), max(series)
    # Skip the first partial day (log starts 27 Nov ~00:00) and the current partial minute.
    allm = []
    t = start
    while t <= end:
        allm.append(series.get(t, dict(tot=0, html=0, api=0, static=0, health=0, other=0, bot=0, human=0, sumd=0, dist=0, hhtml=0, hapi=0, hstatic=0, ess=0)) | {"t": t})
        t += datetime.timedelta(minutes=1)
    res = {"span": [str(start), str(end)], "minutes": len(allm)}
    for k in ["tot", "human", "bot", "html", "api", "static", "other", "dist", "hhtml", "hapi", "hstatic", "ess"]:
        vals = [m[k] for m in allm]
        mx = max(allm, key=lambda m: m[k])
        res[k] = {"p50_per_min": pct(vals, 50), "p90_per_min": pct(vals, 90), "p99_per_min": pct(vals, 99), "p999_per_min": pct(vals, 99.9),
                  "max_per_min": mx[k], "max_at": str(mx["t"]), "mean_per_min": sum(vals) / len(vals)}
    # Average in-flight origin requests (Little's law) per minute: sum of request times / 60 s.
    conc = [m["sumd"] / 60000 for m in allm]
    mx = max(range(len(allm)), key=lambda i: conc[i])
    res["avg_inflight"] = {"p50": pct(conc, 50), "p99": pct(conc, 99), "max": conc[mx], "max_at": str(allm[mx]["t"])}
    # Busiest hour and day
    hours = collections.Counter(); hh = collections.Counter(); days = collections.Counter(); dh = collections.Counter()
    for m in allm:
        hours[m["t"].replace(minute=0)] += m["tot"]; hh[m["t"].replace(minute=0)] += m["human"]
        days[m["t"].date()] += m["tot"]; dh[m["t"].date()] += m["human"]
    res["peak_hour"] = [str(k) for k in hours.most_common(1)[0]]
    res["peak_hour_human"] = [str(k) for k in hh.most_common(1)[0]]
    res["days_total"] = {str(k): v for k, v in sorted(days.items())}
    res["days_human"] = {str(k): v for k, v in sorted(dh.items())}
    # Top 10 human minutes
    res["top_human_minutes"] = [(str(m["t"]), m["human"], m["hhtml"], m["hapi"], m["hstatic"]) for m in sorted(allm, key=lambda m: -m["human"])[:10]]
    res["top_human_html_minutes"] = [(str(m["t"]), m["hhtml"], m["hapi"], m["hstatic"], m["ess"]) for m in sorted(allm, key=lambda m: -m["hhtml"])[:10]]
    out[tag] = res

fam = {r[1]: dict(count=int(r[2]), bot=int(r[3]), writes=int(r[4])) for r in rows if r[0] == "F"}
for r in rows:
    if r[0] == "S":
        fam[r[1]].setdefault("status", {})[r[2] + "xx"] = int(r[3])
lat = collections.defaultdict(list)
for r in rows:
    if r[0] == "L":
        lat[r[1]].append((float(r[2]), int(r[3])))
for f, buckets in lat.items():
    buckets.sort(); n = sum(c for _, c in buckets)
    def q(p):
        acc = 0
        for b, c in buckets:
            acc += c
            if acc >= p * n: return b
    fam[f]["latency_ms_bucket_lower"] = {"n": n, "p50": q(.5), "p95": q(.95), "p99": q(.99), "p999": q(.999)}
out["families"] = fam
ps = collections.defaultdict(dict)
for r in rows:
    if r[0] == "PS": ps[r[1]][int(r[2])] = int(r[3])
out["per_second"] = {}
for tag, h in ps.items():
    n = sum(h.values()); acc = 0; qs = {}
    for k in sorted(h):
        acc += h[k]
        for p in (0.5, 0.99, 0.999, 0.9999):
            if p not in qs and acc >= p * n: qs[p] = k
    out["per_second"][tag] = {"active_seconds": n, "p50": qs[0.5], "p99": qs[0.99], "p999": qs[0.999], "p9999": qs[0.9999], "max": max(h)}
for r in rows:
    if r[0] == "PSMAX": out["per_second"][r[1]]["max_at"] = r[2]
out["top_ua"] = sorted([(r[1], r[2], int(r[3])) for r in rows if r[0] == "UA"], key=lambda x: -x[2])[:45]
json.dump(out, open(sys.argv[2], "w"), indent=1, default=str)
