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

``--mitigations <file>`` adds the Cloudflare challenge periods (edge
challenge mode) inside the window: each Helsinki date with its covered
hours, so a day whose traffic mix changed because challenges kept crawlers
(and some people) out is visible next to its percentiles. The file is either
``{"intervals": [{"start": ISO, "end": ISO or null, "mode": "under_attack"}]}``
or a saved Cloudflare audit-log response (``{"result": [...]}`` or a bare
list) for the zone, from which the ``security_level`` changes are read. Only
the time and the setting values are read, never the actor. Without the flag
the output is unchanged.
"""
import datetime, hashlib, json, math, sys
from collections import defaultdict
from zoneinfo import ZoneInfo

HELSINKI = ZoneInfo("Europe/Helsinki")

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
    restores = 0
    for d in docs:
        a = agg.setdefault(d["metric"], {"count": 0, "sum": 0.0, "hist": defaultdict(int)})
        a["count"] += d.get("count", 0)
        a["sum"] += d.get("sum", 0)
        if d["metric"] == "TTFB":
            # bfcache restores: counted by the server, never TTFB samples.
            restores += int((d.get("quality") or {}).get("bfcache_restore", 0) or 0)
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
    if restores and "TTFB" in out:
        out["TTFB"]["bfcache_restores"] = restores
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


def _when(value):
    if value is None:
        return None
    moment = datetime.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise SystemExit(f"mitigation time without a time zone: {value}")
    return moment.astimezone(datetime.timezone.utc)


def load_mitigations(path):
    """Edge challenge intervals, ``(start or None, end or None, mode)``, sorted.

    None means the interval began before (or is still open after) the data.
    """
    data = json.load(open(path))
    if isinstance(data, dict) and "intervals" in data:
        intervals = []
        for item in data["intervals"]:
            start, end = _when(item.get("start")), _when(item.get("end"))
            if start and end and end < start:
                raise SystemExit(f"{path}: interval ends before it starts: {item}")
            intervals.append((start, end, str(item.get("mode") or "under_attack")))
        return sorted(intervals, key=lambda i: (i[0] is not None, i[0] or datetime.datetime.min))
    entries = data.get("result") if isinstance(data, dict) else data
    if not isinstance(entries, list):
        raise SystemExit(f"{path}: neither an intervals file nor a Cloudflare audit-log response")
    changes = []
    for index, entry in enumerate(entries):
        meta = (entry or {}).get("metadata") or {}
        action = (entry or {}).get("action") or {}
        if meta.get("name") != "security_level" or action.get("result") is False:
            continue
        if not entry.get("when"):
            raise SystemExit(f'{path}: security_level change at index {index} has no time ("when")')
        changes.append((_when(entry["when"]), meta.get("old_value"), meta.get("value")))
    changes.sort(key=lambda change: change[0])
    intervals, opened = [], None
    for index, (moment, old, new) in enumerate(changes):
        if new == "under_attack" and opened is None:
            opened = moment
        elif new != "under_attack":
            if opened is not None:
                intervals.append((opened, moment, "under_attack"))
            elif index == 0 and old == "under_attack":
                intervals.append((None, moment, "under_attack"))
            opened = None
    if opened is not None:
        intervals.append((opened, None, "under_attack"))
    return intervals


def mitigation_overlay(intervals, start, end):
    """Intervals touching the window and the covered hours of each Helsinki date.

    Overlapping intervals (possible in a hand-written file) are counted once.
    Every time is compared and subtracted in UTC: Python subtracts two
    datetimes of the same zone by wall clock, which would give a
    daylight-saving day 24 hours instead of 23 or 25.
    """
    utc = datetime.timezone.utc

    def midnight(day):
        return datetime.datetime.combine(day, datetime.time(), HELSINKI).astimezone(utc)

    first = midnight(datetime.date.fromisoformat(start))
    last = midnight(datetime.date.fromisoformat(end) + datetime.timedelta(days=1))
    shown, ranges = [], []
    for begin, finish, mode in intervals:
        lo = max(begin or first, first)
        hi = min(finish or last, last)
        if hi <= lo:
            continue
        shown.append({
            "start": begin.isoformat().replace("+00:00", "Z") if begin else None,
            "end": finish.isoformat().replace("+00:00", "Z") if finish else None,
            "mode": mode,
        })
        ranges.append([lo, hi])
    merged = []
    for lo, hi in sorted(ranges):
        if merged and lo <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], hi)
        else:
            merged.append([lo, hi])
    days = {}
    for lo, hi in merged:
        day = lo.astimezone(HELSINKI).date()
        while True:
            day_start, day_end = midnight(day), midnight(day + datetime.timedelta(days=1))
            covered = (min(hi, day_end) - max(lo, day_start)).total_seconds()
            if covered > 0:
                key = day.isoformat()
                days[key] = round(days.get(key, 0) + covered / 3600, 2)
            if day_end >= hi:
                break
            day += datetime.timedelta(days=1)
    return {"intervals": shown, "hours_by_date": dict(sorted(days.items()))}


def main(path, days, group, mitigations=None):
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
    if mitigations is not None:
        result["mitigations"] = mitigation_overlay(load_mitigations(mitigations), start, end)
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
    third = sys.argv[3] if len(sys.argv) > 3 else ""
    group = [g for g in (third.split(",") if third and not third.startswith("--") else [])]
    mitigations = None
    if "--mitigations" in sys.argv:
        position = sys.argv.index("--mitigations")
        if position + 1 >= len(sys.argv):
            raise SystemExit("--mitigations needs a file")
        mitigations = sys.argv[position + 1]
    r = main(path, days, group, mitigations)
    if "--json" in sys.argv:
        print(json.dumps(r))
    else:
        print("window", r["window"], "by", group or "all")
        if "mitigations" in r:
            hours = r["mitigations"]["hours_by_date"]
            print("challenge periods:", ", ".join(f"{d} {h} h" for d, h in hours.items()) or "none in window")
        for k, mets in r["groups"].items():
            for m in ("TTFB", "LCP", "INP", "CLS"):
                if m in mets:
                    s = mets[m]
                    extra = f" le0.01={s['le_first_bucket_share']}" if "le_first_bucket_share" in s else ""
                    if s.get("excluded_older"):
                        extra += f" excluded_older={s['excluded_older']}"
                    if s.get("bfcache_restores"):
                        extra += f" bfcache_restores={s['bfcache_restores']} (not in TTFB)"
                    def cell(name):
                        if s[name] is not None:
                            return str(s[name])
                        return ">" + str(s[name + "_above"]) if name + "_above" in s else "-"

                    cells = " ".join(f"{name}={cell(name):>6}" for name in ("p50", "p75", "p90", "p95", "p99"))
                    print(f"{k:28s} {m:4s} n={s['n']:6d} mean={s.get('mean', '-'):>8} {cells}{extra}")
