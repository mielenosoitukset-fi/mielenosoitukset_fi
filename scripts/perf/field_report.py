"""Percentiles from web_vitals_daily histogram exports (upper bucket bounds).

Input: a JSON file ``{"vitals": [<web_vitals_daily documents>]}``. The window
ends at the newest date in the export, not today. The bucket tables mirror
``_WEB_VITAL_MS_BUCKETS`` / ``_WEB_VITAL_CLS_BUCKETS`` in
``mielenosoitukset_fi/utils/site_analytics.py``; a test keeps them equal.
Bucket ``b000`` holds every value up to the first bound (CLS <= 0.01), so a
reported CLS percentile of 0.01 means "<= 0.01", not zero.
"""
import datetime, hashlib, json, math, sys
from collections import defaultdict

MS = list(range(50, 5001, 50)) + list(range(5250, 10001, 250)) + [15000, 30000, 60000]
CLS = [round(v / 100, 2) for v in range(1, 101)] + [round(v / 10, 1) for v in range(11, 51)]
PCTS = (0.5, 0.75, 0.9, 0.95, 0.99)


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
            out[m]["le_first_bucket_share"] = round(a["hist"].get("b000", 0) / a["count"], 3)
    return out


def main(path, days, group):
    data = json.load(open(path))
    if not data.get("vitals"):
        raise SystemExit(f"{path}: export contains no web_vitals_daily documents")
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


def build_baseline(path, pulled_at):
    """Deterministic baseline document: the same export always gives the same bytes."""
    raw = open(path, "rb").read()
    out = {
        "source": "web_vitals_daily (prod, aggregate fixed-bucket histograms; percentiles are bucket upper bounds)",
        "export_sha256": hashlib.sha256(raw).hexdigest(),
        "pulled_at": pulled_at,
        "commit_deployed_note": "field data spans many releases; not attributable to one commit",
        "cls_note": "CLS percentile 0.01 and le_first_bucket_share mean <= 0.01 (first histogram bucket), not exactly zero",
        "windows": {},
    }
    for days in (28, 7):
        window = {}
        for group in ([], ["device"], ["page_type", "device"], ["page_type"]):
            result = main(path, days, group)
            window["by_" + ("_".join(group) or "site")] = result["groups"]
            window["range"] = result["window"]
        out["windows"][f"{days}d"] = window
    return json.dumps(out, indent=1, sort_keys=True) + "\n"


if __name__ == "__main__":
    if sys.argv[1] == "--baseline":
        # field_report.py --baseline <export.json> <pulled_at ISO time>
        sys.stdout.write(build_baseline(sys.argv[2], sys.argv[3]))
        sys.exit(0)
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
                    extra = f" le0.01={s['le_first_bucket_share']}" if "le_first_bucket_share" in s else ""
                    print(f"{k:28s} {m:4s} n={s['n']:6d} mean={s['mean']:>8} p50={s['p50']:>6} p75={s['p75']:>6} p90={s['p90']:>6} p95={s['p95']:>6} p99={s['p99']:>6}{extra}")
