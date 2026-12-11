"""Percentiles from web_vitals_daily histogram exports (upper bucket bounds)."""
import json, math, sys, datetime
from collections import defaultdict

MS = list(range(50, 5001, 50)) + list(range(5250, 10001, 250)) + [15000, 30000, 60000]
CLS = [round(v / 100, 2) for v in range(1, 101)] + [round(v / 10, 1) for v in range(11, 51)]
PCTS = (0.5, 0.75, 0.95, 0.99)


def pct(hist, count, bounds, p):
    target = math.ceil(count * p)
    seen = 0
    for i, b in enumerate(bounds):
        seen += hist.get(f"b{i:03d}", 0)
        if seen >= target:
            return b
    return bounds[-1]


def summarize(docs):
    agg = {}
    for d in docs:
        a = agg.setdefault(d["metric"], {"count": 0, "sum": 0.0, "hist": defaultdict(int)})
        a["count"] += d.get("count", 0)
        a["sum"] += d.get("sum", 0)
        for k, v in (d.get("histogram") or {}).items():
            a["hist"][k] += v
    out = {}
    for m, a in agg.items():
        bounds = CLS if m == "CLS" else MS
        if a["count"] == 0:
            continue
        out[m] = {"n": a["count"], "mean": round(a["sum"] / a["count"], 3 if m == "CLS" else 0)}
        for p in PCTS:
            out[m][f"p{int(p*100)}"] = pct(a["hist"], a["count"], bounds, p)
        if m == "CLS":
            out[m]["zero_share"] = round(a["hist"].get("b000", 0) / a["count"], 3)
    return out


def main(path, days, group):
    data = json.load(open(path))
    end = max(d["date"] for d in data["vitals"])
    start = (datetime.date.fromisoformat(end) - datetime.timedelta(days=days - 1)).isoformat()
    docs = [d for d in data["vitals"] if start <= d["date"] <= end]
    groups = defaultdict(list)
    for d in docs:
        key = tuple(d.get(g, "?") for g in group) if group else ("all",)
        groups[key].append(d)
    result = {"window": [start, end], "group_by": group, "groups": {}}
    for key, ds in sorted(groups.items()):
        result["groups"]["/".join(key)] = summarize(ds)
    return result


if __name__ == "__main__":
    path, days = sys.argv[1], int(sys.argv[2])
    group = [g for g in (sys.argv[3].split(",") if len(sys.argv) > 3 and sys.argv[3] else [])]
    r = main(path, days, group)
    if "--json" in sys.argv:
        print(json.dumps(r))
    else:
        print("window", r["window"], "by", group or "all")
        for k, mets in r["groups"].items():
            for m in ("TTFB", "LCP", "INP", "CLS"):
                if m in mets:
                    s = mets[m]
                    extra = f" zero={s['zero_share']}" if "zero_share" in s else ""
                    print(f"{k:28s} {m:4s} n={s['n']:6d} mean={s['mean']:>8} p50={s['p50']:>6} p75={s['p75']:>6} p95={s['p95']:>6} p99={s['p99']:>6}{extra}")
