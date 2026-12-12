"""Field report, data quality and export for first-party Web Vitals.

Everything here reads the bounded ``web_vitals_daily`` histograms and the
aggregate ``site_analytics`` pageview counters; no raw event exists to read.

Percentiles are nearest-rank values reported as the fixed bucket's upper
bound, as before. Each percentile also carries a distribution-free 95%
confidence interval from order statistics: the ranks
``n*p -/+ 1.96*sqrt(n*p*(1-p))`` mapped to the lower edge of the bucket that
holds the lower rank and the upper edge of the bucket that holds the upper
rank. A percentile that lands in the overflow bucket is reported as
``overflow: True`` with the top bound as a floor, never as a clipped number.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from datetime import timedelta

from mielenosoitukset_fi.utils import site_analytics as sa

REPORT_SCHEMA = 2
# The export holds full daily documents including marginals; longer windows
# would make one admin request serialize tens of megabytes on a worker.
EXPORT_MAX_DAYS = 90

# Core Web Vitals "good" and "poor" thresholds (web.dev). Every threshold is
# a bucket boundary, so the shares are exact for the stored histograms.
WEB_VITAL_THRESHOLDS = {
    "LCP": (2500, 4000),
    "INP": (200, 500),
    "CLS": (0.1, 0.25),
    "TTFB": (800, 1800),
}

# VELOCITY acceptance criteria (docs/performance/velocity): minimum samples
# per segment and window before a percentile may be claimed. p90 is not a
# mission target; it uses the p95 minimum.
MIN_SAMPLES = {"p50": 100, "p75": 100, "p90": 400, "p95": 400, "p99": 2000}
PERCENTILES = (("p50", 0.50), ("p75", 0.75), ("p90", 0.90), ("p95", 0.95), ("p99", 0.99))
METRICS = ("TTFB", "LCP", "INP", "CLS")
SEGMENTS = ("mobile", "desktop", "tablet")
WINDOWS = ("24h", "7d", "28d")
# Definition 2 changed how CLS and INP values are flushed; their percentiles
# use only definition-2 samples (``by.def.v2``). TTFB and LCP keep their
# meaning except at the tail: values from 60 s to 600 s were rejected before
# and now go to the overflow bucket, so TTFB and LCP rows whose window spans
# the first definition-2 day say so (``crosses_definition_marker``).
DEFINITION_SENSITIVE = ("CLS", "INP")
_Z95 = 1.959964

QUALITY_COUNTERS = (
    "overflow",
    "over_ceiling",
    "replaced",
    "replacement_stale",
    "replacement_orphaned",
    "replacement_unmatched",
    "replacement_unexpected",
    "dedupe_unavailable",
    "dedupe_full",
    "bad_sequence",
    # bfcache restores of TTFB documents: counted here, never stored as
    # samples (their TTFB is 0 by definition).
    "bfcache_restore",
    # Derived when read, not stored: bucket cells below zero. The replacement
    # guards keep this at zero; anything else means Redis and MongoDB disagreed.
    "negative_buckets",
    # Field population 2: "automated" counts excluded first beacons (or, with
    # WEB_VITALS_EXCLUDE_AUTOMATED off, recorded ones); the automation_* names
    # count each signal, weak ones included, so their reach can be checked.
    "automated",
    "automation_wd",
    "automation_hb",
    "automation_hh",
    "automation_lu",
    "automation_nd",
    "automation_pm",
)


def bucket_boundaries(metric):
    return sa._web_vital_buckets(metric)


def _bucket_index(key):
    try:
        return int(str(key)[1:])
    except (TypeError, ValueError):
        return None


def _bucket_counts(histogram, boundaries):
    """Bucket counts as a list with the overflow bucket last; ignore bad keys."""
    counts = [0] * (len(boundaries) + 1)
    for key, number in (histogram or {}).items():
        index = _bucket_index(key)
        if index is None or not 0 <= index <= len(boundaries):
            continue
        try:
            counts[index] += max(0, int(number or 0))
        except (TypeError, ValueError):
            continue
    return counts


def negative_cells(document):
    """Number of histogram, marginal and part bucket cells below zero.

    Percentiles treat such a cell as empty; this count keeps the damage
    visible instead of hiding it behind that clamp.
    """
    found = 0

    def visit(node, depth):
        nonlocal found
        if not isinstance(node, dict):
            return
        for value in node.values():
            if isinstance(value, dict):
                if depth:
                    visit(value, depth - 1)
            else:
                try:
                    found += int(value or 0) < 0
                except (TypeError, ValueError):
                    continue

    visit(document.get("histogram"), 0)
    visit(document.get("by"), 2)
    visit(document.get("parts"), 1)
    return found


def _rank_index(cumulative, rank):
    return bisect_left(cumulative, rank)


def quantile(counts, boundaries, percentile, label=None):
    """Nearest-rank percentile with a 95% order-statistic interval."""
    total = sum(counts)
    if total <= 0:
        return None
    cumulative = []
    running = 0
    for number in counts:
        running += number
        cumulative.append(running)
    top = len(boundaries)

    def upper(index):
        return boundaries[index] if index < top else None

    def lower(index):
        return 0 if index == 0 else boundaries[min(index, top) - 1]

    index = _rank_index(cumulative, math.ceil(total * percentile))
    spread = _Z95 * math.sqrt(total * percentile * (1 - percentile))
    low_rank = max(1, math.floor(total * percentile - spread))
    high_rank = min(total, math.ceil(total * percentile + spread))
    overflow = index >= top
    result = {
        "value": boundaries[-1] if overflow else boundaries[index],
        "overflow": overflow,
        "ci_low": lower(_rank_index(cumulative, low_rank)),
        "ci_high": upper(_rank_index(cumulative, high_rank)),
    }
    if label:
        result["claimable"] = total >= MIN_SAMPLES[label]
        result["min_samples"] = MIN_SAMPLES[label]
    return result


def _shares(metric, counts, boundaries):
    total = sum(counts)
    if total <= 0:
        return None
    good, poor = WEB_VITAL_THRESHOLDS[metric]
    good_index = bisect_left(boundaries, good)
    poor_index = bisect_left(boundaries, poor)
    good_count = sum(counts[: good_index + 1])
    poor_count = sum(counts[poor_index + 1:])
    return {
        "good": round(good_count / total, 4),
        "needs_improvement": round((total - good_count - poor_count) / total, 4),
        "poor": round(poor_count / total, 4),
    }


def summarize(metric, histogram, count=None, total=None):
    """Percentiles, intervals, shares and overflow for one histogram."""
    boundaries = bucket_boundaries(metric)
    counts = _bucket_counts(histogram, boundaries)
    samples = sum(counts)
    row = {
        "metric": metric,
        "n": samples,
        "mean": None,
        "overflow_count": counts[-1],
        "negative_buckets": negative_cells({"histogram": histogram}),
        "shares": _shares(metric, counts, boundaries),
    }
    if count and total is not None and count == samples:
        row["mean"] = round(total / count, 4 if metric == "CLS" else 1)
    for label, percentile in PERCENTILES:
        row[label] = quantile(counts, boundaries, percentile, label)
    return row


def _merge(target, histogram):
    for key, number in (histogram or {}).items():
        try:
            target[key] = target.get(key, 0) + int(number or 0)
        except (TypeError, ValueError):
            continue


def _dates(start, end):
    labels = []
    day = start
    while day <= end:
        labels.append(day.strftime("%Y-%m-%d"))
        day += timedelta(days=1)
    return labels


def _documents(start, end, page_type=None, projection=None):
    match = {"date": {"$gte": start.strftime("%Y-%m-%d"), "$lte": end.strftime("%Y-%m-%d")}}
    if page_type:
        if page_type not in sa.PAGE_TYPE_LABELS:
            raise ValueError("Unknown Web Vitals page type")
        match["page_type"] = page_type
    return list(sa._web_vitals_collection().find(match, projection))


def _window_bounds(window, now):
    today = now
    if window == "24h":
        return today - timedelta(days=1), today
    days = int(window.rstrip("d"))
    return today - timedelta(days=days - 1), today


def _definition_histogram(document):
    current = f"v{sa.WEB_VITALS_DEFINITION}"
    return (((document.get("by") or {}).get("def") or {}).get(current)) or {}


def _histogram_total(histogram):
    total = 0
    for number in (histogram or {}).values():
        try:
            total += int(number or 0)
        except (TypeError, ValueError):
            continue
    return total


def field_report(page_type=None, now=None):
    """p50-p99 with intervals, shares and counts per window, segment and metric.

    ``24h`` is a rolling window built from the per-hour marginal histograms of
    today and yesterday (Helsinki time). Documents written before measurement
    definition 2 have no hour marginal; the window then reports
    ``complete: False`` with the samples it could place.

    CLS and INP use only samples of the current measurement definition
    (``by.def``); ``excluded_samples`` counts the older ones left out. In the
    24-hour window hour and definition are not cross-tabulated, so
    ``mixed_definitions`` flags days that still received older samples.
    """
    now = now or sa._helsinki_today()
    start, end = _window_bounds("28d", now)
    base = {"date": 1, "device": 1, "metric": 1, "count": 1, "sum": 1, "histogram": 1,
            "by.def": 1, "defs": 1, "pop": 1}
    documents = _documents(start, end, page_type, projection=base)
    # The first day with definition-2 samples (from this page family's view).
    marker = min((document.get("date") for document in documents
                  if int((document.get("defs") or {}).get(f"v{sa.WEB_VITALS_DEFINITION}", 0) or 0) > 0),
                 default=None)
    # The first day with field-population-2 samples: before it, automated
    # browsers were still counted, so a window spanning it is no clean
    # before/after comparison (a change there is not a speed change).
    population_marker = min(
        (document.get("date") for document in documents
         if int((document.get("pop") or {}).get(f"v{sa.WEB_VITALS_POPULATION}", 0) or 0) > 0),
        default=None)
    recent_start, _recent_end = _window_bounds("24h", now)
    hourly = _documents(recent_start, end, page_type, projection={**base, "by.hour": 1})
    current_hour = now.hour
    today = now.strftime("%Y-%m-%d")
    yesterday = (now - timedelta(days=1)).strftime("%Y-%m-%d")
    windows = {}
    for window in WINDOWS:
        window_start, window_end = _window_bounds(window, now)
        labels = set(_dates(window_start, window_end))
        combined = {}
        complete = True
        for document in hourly if window == "24h" else documents:
            device = document.get("device")
            metric = document.get("metric")
            if device not in SEGMENTS or metric not in METRICS or document.get("date") not in labels:
                continue
            target = combined.setdefault((device, metric), {
                "count": 0, "sum": 0.0, "histogram": {}, "excluded": 0, "mixed": False,
                "before_marker": False, "before_population": False,
            })
            count = int(document.get("count", 0) or 0)
            if marker and count > 0 and document.get("date") < marker:
                target["before_marker"] = True
            if population_marker and count > 0 and document.get("date") < population_marker:
                target["before_population"] = True
            older = 0
            if metric in DEFINITION_SENSITIVE:
                older = max(0, count - _histogram_total(_definition_histogram(document)))
            if window == "24h":
                hours = (document.get("by") or {}).get("hour") or {}
                placed = 0
                for hour, histogram in hours.items():
                    try:
                        hour_number = int(hour)
                    except ValueError:
                        continue
                    keep = (
                        hour_number <= current_hour if document.get("date") == today
                        else hour_number > current_hour if document.get("date") == yesterday
                        else False
                    )
                    placed += _histogram_total(histogram)
                    if keep:
                        _merge(target["histogram"], histogram)
                if placed < count:
                    complete = False
                target["count"] = None
                target["excluded"] = None
                target["mixed"] = target["mixed"] or older > 0
            else:
                target["count"] += count
                target["sum"] += float(document.get("sum", 0) or 0)
                target["excluded"] += older
                _merge(
                    target["histogram"],
                    _definition_histogram(document) if metric in DEFINITION_SENSITIVE
                    else document.get("histogram"),
                )
        segments = {}
        for device in SEGMENTS:
            segments[device] = {}
            for metric in METRICS:
                values = combined.get((device, metric), {
                    "count": 0, "sum": 0.0, "histogram": {}, "excluded": 0, "mixed": False,
                    "before_marker": False, "before_population": False,
                })
                row = summarize(metric, values["histogram"], values["count"], values["sum"])
                row["crosses_population_marker"] = values["before_population"]
                if metric in DEFINITION_SENSITIVE:
                    row["definition"] = sa.WEB_VITALS_DEFINITION
                    row["excluded_samples"] = values["excluded"]
                    if window == "24h":
                        row["mixed_definitions"] = values["mixed"]
                else:
                    # Samples from before the first definition-2 day had the
                    # 60 s ingest ceiling; later ones keep values up to 600 s.
                    row["crosses_definition_marker"] = values["before_marker"]
                segments[device][metric] = row
        windows[window] = {
            "start": window_start.strftime("%Y-%m-%d"),
            "end": window_end.strftime("%Y-%m-%d"),
            "complete": complete,
            "segments": segments,
        }
        if window == "24h":
            windows[window]["end_hour"] = current_hour
    return {
        "schema": REPORT_SCHEMA,
        "definition": sa.WEB_VITALS_DEFINITION,
        "page_type": page_type or None,
        "min_samples": MIN_SAMPLES,
        "thresholds": WEB_VITAL_THRESHOLDS,
        "windows": windows,
    }


def _pageviews(start, end):
    """Pageview totals per date, page family and device (aggregate counters)."""
    pipeline = [
        {"$match": {
            "date": {"$gte": start.strftime("%Y-%m-%d"), "$lte": end.strftime("%Y-%m-%d")},
            "page_type": {"$exists": True, "$nin": [None, ""]},
        }},
        {"$group": {
            "_id": {"date": "$date", "page_type": "$page_type", "device": "$device"},
            "count": {"$sum": "$count"},
        }},
    ]
    rows = []
    for row in sa._collection().aggregate(pipeline):
        key = row.get("_id") or {}
        rows.append({
            "date": key.get("date"),
            "page_type": key.get("page_type"),
            "device": key.get("device") or "other",
            "count": int(row.get("count", 0) or 0),
        })
    return rows


def releases(documents):
    """First time each release reported a sample (deployment annotations)."""
    seen = {}
    for document in documents:
        for release, moment in (document.get("release_seen") or {}).items():
            if release == "unknown" or moment is None:
                continue
            if release not in seen or moment < seen[release]:
                seen[release] = moment
    return [
        {"release": release, "first_seen": moment.isoformat()}
        for release, moment in sorted(seen.items(), key=lambda item: item[1])
    ]


def definition_markers(documents, field="defs"):
    """First date with samples of each measurement definition.

    With ``field="pop"`` the same is done for field-population versions; the
    entries then name ``population`` instead of ``definition``.
    """
    label = "population" if field == "pop" else "definition"
    first = {}
    for document in documents:
        for definition, number in (document.get(field) or {}).items():
            if int(number or 0) <= 0:
                continue
            date = document.get("date")
            if definition not in first or date < first[definition]:
                first[definition] = date
    return [
        {label: int(definition.lstrip("v")), "first_date": date}
        for definition, date in sorted(first.items(), key=lambda item: item[1])
        if definition.lstrip("v").isdigit()
    ]


def data_quality(days=28, now=None):
    """Samples per pageview by page family, device and metric, and counters.

    Pageviews come from the server-side counters (and, on React-hosted listing
    routes, a JavaScript beacon). Pages served from the Cloudflare cache never
    reach Flask, so a ratio above 1 is possible on cached routes.
    """
    now = now or sa._helsinki_today()
    days = max(1, min(int(days), sa.WEB_VITALS_RETENTION_DAYS))
    start = now - timedelta(days=days - 1)
    documents = _documents(start, now, projection={
        "page_type": 1, "device": 1, "metric": 1, "count": 1, "date": 1,
        "quality": 1, "defs": 1, "pop": 1, "release_seen": 1, "histogram": 1, "by": 1, "parts": 1,
    })
    pageviews = {}
    for row in _pageviews(start, now):
        key = (row["page_type"], row["device"])
        pageviews[key] = pageviews.get(key, 0) + row["count"]
    groups = {}
    totals = {name: 0 for name in QUALITY_COUNTERS}
    definitions = {}
    for document in documents:
        key = (document.get("page_type"), document.get("device"))
        group = groups.setdefault(key, {"samples": {metric: 0 for metric in METRICS},
                                        "quality": {name: 0 for name in QUALITY_COUNTERS}})
        metric = document.get("metric")
        if metric in METRICS:
            group["samples"][metric] += int(document.get("count", 0) or 0)
        for name, number in (document.get("quality") or {}).items():
            if name in QUALITY_COUNTERS:
                group["quality"][name] += int(number or 0)
                totals[name] += int(number or 0)
        negative = negative_cells(document)
        group["quality"]["negative_buckets"] += negative
        totals["negative_buckets"] += negative
        for definition, number in (document.get("defs") or {}).items():
            definitions[definition] = definitions.get(definition, 0) + int(number or 0)
    rows = []
    for key in sorted(set(groups) | set(pageviews), key=lambda item: (str(item[0]), str(item[1]))):
        page, device = key
        group = groups.get(key, {"samples": {metric: 0 for metric in METRICS},
                                 "quality": {name: 0 for name in QUALITY_COUNTERS}})
        views = pageviews.get(key, 0)
        ttfb = group["samples"]["TTFB"]
        rows.append({
            "page_type": page,
            "device": device,
            "pageviews": views,
            "samples": group["samples"],
            "ttfb_per_pageview": round(ttfb / views, 3) if views else None,
            "cls_per_ttfb": round(group["samples"]["CLS"] / ttfb, 3) if ttfb else None,
            "inp_per_ttfb": round(group["samples"]["INP"] / ttfb, 3) if ttfb else None,
            "quality": group["quality"],
        })
    return {
        "start": start.strftime("%Y-%m-%d"),
        "end": now.strftime("%Y-%m-%d"),
        "rows": rows,
        "totals": totals,
        "definitions": definitions,
        "definition_markers": definition_markers(documents),
        "population_markers": definition_markers(documents, field="pop"),
        "releases": releases(documents),
    }


_EXPORT_FIELDS = (
    "date", "page_type", "device", "metric", "count", "sum", "min", "max",
    "histogram", "by", "parts", "quality", "defs", "pop", "release_seen",
)


# A daily document with fewer samples than this leaves out the fields that
# could single out one visit: the exact minimum and maximum, the hour, the
# release and the TTFB sub-parts. The histogram and counts stay.
EXPORT_K_THRESHOLD = 5
_SMALL_CELL_FIELDS = ("min", "max", "parts", "release_seen")
_SMALL_CELL_MARGINALS = ("hour", "release", "lh", "lc")


def _exportable(document):
    row = {}
    small = int(document.get("count", 0) or 0) < EXPORT_K_THRESHOLD
    for field in _EXPORT_FIELDS:
        if field not in document or (small and field in _SMALL_CELL_FIELDS):
            continue
        value = document[field]
        if field == "release_seen":
            value = {key: moment.isoformat() for key, moment in (value or {}).items()}
        if field == "by" and small and isinstance(value, dict):
            value = {name: item for name, item in value.items() if name not in _SMALL_CELL_MARGINALS}
        row[field] = value
    if small:
        row["small_cell"] = True
    return row


def export(days=28, now=None):
    """Machine-readable field data for ``scripts/perf/field_report.py``.

    ``vitals`` keeps the stored document shape (aggregates only), so existing
    readers of a database export work unchanged. ``boundaries`` and
    ``overflow_key`` describe the buckets instead of leaving readers to
    hardcode them.
    """
    now = now or sa._helsinki_today()
    days = max(1, min(int(days), EXPORT_MAX_DAYS))
    start = now - timedelta(days=days - 1)
    documents = _documents(start, now)
    boundaries = {
        "ms": list(sa._WEB_VITAL_MS_BUCKETS),
        "cls": list(sa._WEB_VITAL_CLS_BUCKETS),
        "ttfb_parts": list(sa._WEB_VITAL_PART_BUCKETS),
    }
    return {
        "schema": REPORT_SCHEMA,
        "definition": sa.WEB_VITALS_DEFINITION,
        # The population new samples join under the current setting
        # (1 in observe-only mode).
        "population": sa.web_vitals_population(),
        "generated_at": sa.utcnow().replace(microsecond=0).isoformat() + "Z",
        "window": {"start": start.strftime("%Y-%m-%d"), "end": now.strftime("%Y-%m-%d"),
                   "timezone": "Europe/Helsinki"},
        "boundaries": boundaries,
        "overflow_key": {name: f"b{len(values):03d}" for name, values in boundaries.items()},
        "bucket_semantics": "key bNNN counts values v with boundaries[NNN-1] < v <= boundaries[NNN]; "
                            "the overflow key counts values above the last boundary",
        "dimensions": {
            "nav": list(sa.WEB_VITAL_NAVIGATION_TYPES) + ["other", "unknown"],
            "ect": list(sa.WEB_VITAL_CONNECTION_TYPES) + ["other", "unknown"],
            "ttfb_parts": list(sa.WEB_VITAL_TTFB_PARTS),
            "lcp_parts": list(sa.WEB_VITAL_LCP_PARTS),
            "lcp_host": list(sa.WEB_VITAL_LCP_HOSTS) + ["unknown"],
            "lcp_cache": list(sa.WEB_VITAL_LCP_CACHE) + ["unknown"],
        },
        # TTFB and LCP sub-parts share one bucket list.
        "part_boundaries": {"TTFB": "ttfb_parts", "LCP": "ttfb_parts"},
        "vitals": [_exportable(document) for document in documents],
        "pageviews": _pageviews(start, now),
        "releases": releases(documents),
        "definition_markers": definition_markers(documents),
        "population_markers": definition_markers(documents, field="pop"),
        "report": field_report(now=now),
        "data_quality": data_quality(days=days, now=now),
    }
