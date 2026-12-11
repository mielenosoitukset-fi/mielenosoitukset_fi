"""Percentiles from web_vitals_daily histogram exports (upper bucket bounds).

Input: a JSON file ``{"vitals": [<web_vitals_daily documents>]}``. The window
ends at the newest date in the export, not today. The bucket tables mirror
``_WEB_VITAL_MS_BUCKETS`` / ``_WEB_VITAL_CLS_BUCKETS`` in
``mielenosoitukset_fi/utils/site_analytics.py``; a test keeps them equal.
Bucket ``b000`` holds every value up to the first bound (CLS <= 0.01), so a
reported CLS percentile of 0.01 means "<= 0.01", not zero.

Measurement definition 2 (December 2026) adds two things this script reads
when they are present, and ignores otherwise, so a definition-1 export gives
byte-identical output:

- The overflow bucket ``b{len(bounds):03d}`` counts values above the top
  bound. A percentile whose rank lands there is reported as ``pNN: null`` with
  ``pNN_above: <top bound>``, never as the clipped top bound.
- ``by.def.v2`` histograms. When any document carries ``by.def``, CLS and INP
  use only definition-2 samples (``n`` is their count, ``excluded_older`` the
  rest), because older samples measured a different value. A group whose
  samples are all older keeps a row with ``n: 0`` and null percentiles.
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


DEFINITION_SENSITIVE = ("CLS", "INP")


def overflow_key(bounds):
    return f"b{len(bounds):03d}"


def quantile(hist, count, bounds, p):
    """``(value, above)``: ``pct`` with the overflow bucket made explicit.

    When the rank lies in the overflow bucket, ``value`` is None and ``above``
    is the top bound. Otherwise ``above`` is None and ``value`` is exactly what
    ``pct`` returns (including its top-bound fall-through for a short histogram).
    """
    target = math.ceil(count * p)
    within = sum(hist.get(f"b{i:03d}", 0) for i in range(len(bounds)))
    if within < target <= within + hist.get(overflow_key(bounds), 0):
        return None, bounds[-1]
    return pct(hist, count, bounds, p), None


def _histogram(d, definition_2):
    if definition_2 and d["metric"] in DEFINITION_SENSITIVE:
        return ((d.get("by") or {}).get("def") or {}).get("v2") or {}
    return d.get("histogram") or {}


def _valid_total(hist, bounds):
    """Samples in real buckets (the overflow bucket included); bad keys are ignored."""
    return sum(hist.get(f"b{i:03d}", 0) for i in range(len(bounds) + 1))


def summarize(docs, definition_2=False):
    agg = {}
    for d in docs:
        a = agg.setdefault(d["metric"], {"count": 0, "sum": 0.0, "hist": defaultdict(int)})
        a["count"] += d.get("count", 0)
        a["sum"] += d.get("sum", 0)
        for k, v in _histogram(d, definition_2).items():
            a["hist"][k] += v
    out = {}
    for m, a in agg.items():
        bounds = CLS if m == "CLS" else MS
        selected = definition_2 and m in DEFINITION_SENSITIVE
        n = _valid_total(a["hist"], bounds) if selected else a["count"]
        excluded = max(a["count"] - n, 0) if selected else 0
        if n == 0 and not excluded:
            continue
        out[m] = {"n": n}
        if n == a["count"]:
            # The stored sum covers every sample, so a mean is only exact when
            # nothing was left out.
            out[m]["mean"] = round(a["sum"] / a["count"], 3 if m == "CLS" else 0)
        if selected:
            out[m]["definition"] = 2
            out[m]["excluded_older"] = excluded
        if n == 0:
            # Only samples of the older definition: keep the row, so "no
            # traffic" and "not comparable yet" stay distinguishable.
            out[m].update({f"p{int(p*100)}": None for p in PCTS})
            continue
        for p in PCTS:
            value, above = quantile(a["hist"], n, bounds, p)
            out[m][f"p{int(p*100)}"] = value
            if above is not None:
                out[m][f"p{int(p*100)}_above"] = above
        if a["hist"].get(overflow_key(bounds), 0):
            out[m]["overflow_n"] = a["hist"][overflow_key(bounds)]
        if m == "CLS":
            out[m]["le_first_bucket_share"] = round(a["hist"].get("b000", 0) / n, 3)
    return out


def _check_boundaries(data, path):
    """Fail clearly when the export's bucket bounds differ from this script's."""
    bounds = data.get("boundaries")
    if not bounds:
        return
    if not isinstance(bounds, dict):
        raise SystemExit(f"{path}: export boundaries are not an object")
    if list(bounds.get("ms", MS)) != MS or list(bounds.get("cls", CLS)) != CLS:
        raise SystemExit(f"{path}: export bucket boundaries differ from field_report.py; update MS/CLS first")


def main(path, days, group):
    data = json.load(open(path))
    if not data.get("vitals"):
        raise SystemExit(f"{path}: export contains no web_vitals_daily documents")
    _check_boundaries(data, path)
    definition_2 = any("def" in (d.get("by") or {}) for d in data["vitals"])
    end = max(d["date"] for d in data["vitals"])
    start = (datetime.date.fromisoformat(end) - datetime.timedelta(days=days - 1)).isoformat()
    docs = [d for d in data["vitals"] if start <= d["date"] <= end]
    groups = defaultdict(list)
    for d in docs:
        key = tuple(d.get(g, "?") for g in group) if group else ("all",)
        groups[key].append(d)
    result = {"window": [start, end], "group_by": group, "groups": {}}
    for key, ds in sorted(groups.items()):
        result["groups"]["/".join(key)] = summarize(ds, definition_2)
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
                    if s.get("excluded_older"):
                        extra += f" excluded_older={s['excluded_older']}"
                    def cell(name):
                        if s[name] is not None:
                            return str(s[name])
                        return ">" + str(s[name + "_above"]) if name + "_above" in s else "-"

                    cells = " ".join(f"{name}={cell(name):>6}" for name in ("p50", "p75", "p90", "p95", "p99"))
                    print(f"{k:28s} {m:4s} n={s['n']:6d} mean={s.get('mean', '-'):>8} {cells}{extra}")
