"""Seed a local MongoDB with a deterministic synthetic dataset for load tests.

The sizes follow production's collection metadata (December 2026: about 650
demonstrations of about 2.2 KB, 54 organizations, 14 recommendations); no
production data is copied. Refuses any MongoDB that is not on this machine.

    python scripts/perf/load/seed.py --uri mongodb://127.0.0.1:27117 --db moso_load \
        --data-out /tmp/load/data.json

The data file lists the placeholder values the load generator fills in
({detail}, {city}, {tag}, {org}, {year}, {month}); the first detail is the hot
event, an upcoming demonstration in Helsinki.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlsplit

from bson import ObjectId
from pymongo import MongoClient

CITIES = [("Helsinki", 40), ("Tampere", 12), ("Turku", 10), ("Oulu", 6), ("Jyväskylä", 5), ("Espoo", 5),
          ("Vantaa", 4), ("Kuopio", 3), ("Lahti", 3), ("Joensuu", 3), ("Rovaniemi", 2), ("Vaasa", 2),
          ("Pori", 2), ("Seinäjoki", 1), ("Kotka", 1), ("Hämeenlinna", 1)]
TAGS = ["ilmasto", "palestiina", "rauha", "ihmisoikeudet", "tyovoima", "koulutus", "pride", "antirasismi",
        "luonto", "elainten-oikeudet", "sote", "asuminen", "ukraina", "demokratia", "naisten-oikeudet",
        "lakko", "nuoret", "kulttuuri", "liikenne", "vesi"]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


def oid(rng: random.Random) -> ObjectId:
    return ObjectId(bytes(rng.getrandbits(8) for _ in range(12)))


def weighted(rng: random.Random, pairs):
    total = sum(w for _, w in pairs)
    x = rng.uniform(0, total)
    for value, w in pairs:
        x -= w
        if x <= 0:
            return value
    return pairs[-1][0]


def build(seed: int, today: date, demonstrations: int, organizations: int):
    rng = random.Random(seed)
    now = datetime.combine(today, datetime.min.time(), tzinfo=timezone.utc)
    orgs = []
    for i in range(organizations):
        orgs.append({"_id": oid(rng), "name": f"Kuormitustestijärjestö {i + 1}", "description": "Synteettinen testijärjestö. " * 8,
                     "email": f"org{i + 1}@example.test", "verified": i % 3 == 0, "website": f"https://org{i + 1}.example.test"})
    demos = []
    upcoming = int(demonstrations * 0.2)
    for i in range(demonstrations):
        # 20 % upcoming within 90 days (denser in the next two weeks), the rest in the past year.
        if i < upcoming:
            offset = int(rng.expovariate(1 / 14)) % 90
        else:
            offset = -1 - rng.randrange(365)
        day = today + timedelta(days=offset)
        city = "Helsinki" if i == 0 else weighted(rng, CITIES)
        tags = rng.sample(TAGS, rng.randint(1, 4))
        number = 1000 + i
        org = rng.choice(orgs)
        hour = rng.choice([10, 12, 13, 14, 15, 16, 17, 18])
        demos.append({
            "_id": oid(rng), "approved": True, "rejected": False, "hide": False,
            "cancelled": i % 33 == 5,
            "title": f"Kuormitustestin mielenosoitus {number}",
            "date": day.isoformat(), "start_time": f"{hour:02d}:00", "end_time": f"{hour + 2:02d}:00",
            "city": city, "address": f"Testikatu {1 + i % 90}, {city}",
            "description": ("Tämä on synteettinen kuormitustestin kuvaus. " * 30)[: 1200 + rng.randrange(800)],
            "tags": tags, "slug": f"kuormitustesti-{number}", "running_number": number, "aliases": [],
            "organizers": [{"name": org["name"], "organization_id": org["_id"], "email": org["email"]}],
            "event_type": "marssi" if i % 4 == 0 else "mielenosoitus",
            "created_at": now - timedelta(days=400 - i % 400), "updated_at": now - timedelta(days=i % 30),
        })
    upcoming_demos = sorted((d for d in demos[:upcoming] if not d["cancelled"]), key=lambda d: d["date"])
    recommended = [{"_id": oid(rng), "demo_id": d["_id"], "recommend_till": (today + timedelta(days=30)).isoformat()}
                   for d in upcoming_demos[:14]]
    return orgs, demos, recommended


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--uri", required=True)
    parser.add_argument("--db", required=True)
    parser.add_argument("--seed", type=int, default=20261211)
    parser.add_argument("--today", default=None, help="Helsinki date the dataset is centred on (default: today)")
    parser.add_argument("--demonstrations", type=int, default=650)
    parser.add_argument("--organizations", type=int, default=54)
    parser.add_argument("--data-out", required=True)
    args = parser.parse_args()
    host = urlsplit(args.uri).hostname or ""
    if host not in LOCAL_HOSTS:
        raise SystemExit(f"refusing non-local MongoDB host {host!r}")
    today = date.fromisoformat(args.today) if args.today else datetime.now(timezone(timedelta(hours=2))).date()
    orgs, demos, recommended = build(args.seed, today, args.demonstrations, args.organizations)
    db = MongoClient(args.uri, serverSelectionTimeoutMS=3000)[args.db]
    for name in ("demonstrations", "organizations", "recommended_demos", "panic"):
        db[name].drop()
    db.organizations.insert_many(orgs)
    db.demonstrations.insert_many(demos)
    db.recommended_demos.insert_many(recommended)
    db.panic.insert_many([{"name": "global", "panic": False}, {"name": "security", "panic": False}])
    # The production indexes on demonstrations that the public reads rely on.
    db.demonstrations.create_index([("approved", 1), ("date", 1), ("cancelled", 1), ("hide", 1), ("rejected", 1)])
    db.demonstrations.create_index([("date", 1), ("_id", 1)])
    db.demonstrations.create_index("slug")
    db.demonstrations.create_index("running_number")
    db.demonstrations.create_index("aliases")
    db.demonstrations.create_index("parent")
    upcoming = sorted((d for d in demos if d["date"] >= today.isoformat() and not d["cancelled"]), key=lambda d: d["date"])
    hot = next(d for d in upcoming if d["city"] == "Helsinki")
    details = [hot["slug"]] + [d["slug"] for d in upcoming if d is not hot] + [str(d["_id"]) for d in demos[::7]]
    data = {
        "detail": details,
        "detail_id": [str(hot["_id"])] + [str(d["_id"]) for d in upcoming if d is not hot],
        "city": ["helsinki", "tampere", "turku", "oulu", "jyvaskyla", "espoo"],
        "tag": TAGS[:10],
        "org": [str(o["_id"]) for o in orgs],
        "year": [str(today.year)], "month": [str(today.month)],
        "crawl_year": [str(y) for y in range(2013, 2039)], "crawl_month": [str(m) for m in range(1, 13)],
    }
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    with open(args.data_out, "w", encoding="utf-8") as handle:
        json.dump(data, handle, indent=1)
    print(json.dumps({"demonstrations": len(demos), "upcoming": len(upcoming), "organizations": len(orgs),
                      "recommended": len(recommended), "hot": hot["slug"], "today": today.isoformat(), "data_sha": digest}))


if __name__ == "__main__":
    main()
