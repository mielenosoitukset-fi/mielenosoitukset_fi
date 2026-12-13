"""Seed a local MongoDB with a deterministic synthetic dataset for load tests.

Counts are flags (the stack passes the ones in its profile); the documents have
the shape the public reads expect. No production data is copied.

It drops and rewrites the seeded collections, so it refuses anything but a
MongoDB on this machine: every host in the URI must be a loopback address,
`localhost` or a Unix socket, `mongodb+srv` and replica sets are refused, only
the direct-connection and timeout URI options are accepted, and the client
connects directly to that one server. Before it drops anything, the server must
report a data directory inside the stack's work directory (--workdir), so a
different MongoDB listening on the port is left alone. It also writes only to a
database named `moso_load` or `moso_load_<suffix>`.

    python scripts/perf/load/seed.py --uri mongodb://127.0.0.1:27117 --db moso_load \
        --workdir "$L/stack" --data-out "$L/stack/data.json"    # $L: a private directory, e.g. from mktemp -d

The data file lists the placeholder values the load generator fills in
({detail}, {city}, {tag}, {org}, {year}, {month}); the first detail is the hot
event, an upcoming demonstration in Helsinki.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import random
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from bson import ObjectId
from pymongo.uri_parser import parse_uri

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stack  # noqa: E402

CITIES = [("Helsinki", 40), ("Tampere", 12), ("Turku", 10), ("Oulu", 6), ("Jyväskylä", 5), ("Espoo", 5),
          ("Vantaa", 4), ("Kuopio", 3), ("Lahti", 3), ("Joensuu", 3), ("Rovaniemi", 2), ("Vaasa", 2),
          ("Pori", 2), ("Seinäjoki", 1), ("Kotka", 1), ("Hämeenlinna", 1)]
TAGS = ["ilmasto", "palestiina", "rauha", "ihmisoikeudet", "tyovoima", "koulutus", "pride", "antirasismi",
        "luonto", "elainten-oikeudet", "sote", "asuminen", "ukraina", "demokratia", "naisten-oikeudet",
        "lakko", "nuoret", "kulttuuri", "liikenne", "vesi"]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}
LOAD_DB = re.compile(r"moso_load(_[A-Za-z0-9]+)*")
# The only URI options the seed accepts (lower case): a direct connection and
# its timeouts. Any other option, such as an authentication mechanism with a
# service host, TLS settings or compressors, could make the driver reach or
# negotiate with something off this machine.
URI_OPTIONS = {"directconnection", "serverselectiontimeoutms", "connecttimeoutms"}


def mongo_client(uri: str, workdir: Path, **kwargs):
    """The app's audited MongoDB client, opened for the stack in workdir."""
    return stack.audited_mongo_client(uri, workdir, **kwargs)


def check_local_uri(uri: str) -> None:
    """Refuse any MongoDB URI that could reach a server off this machine.

    Every host in the node list is checked, not only the first: a seed list
    such as `127.0.0.1,db.example.org` would otherwise pass and let the driver
    find a remote primary. SRV URIs are refused before parsing (parsing them
    looks the hosts up in DNS), and so is a replica set, whose members the
    driver discovers from the server."""
    if not uri.startswith("mongodb://"):
        raise SystemExit("refusing MongoDB URI: only mongodb:// to this machine is allowed (no mongodb+srv)")
    try:
        parsed = parse_uri(uri)
    except Exception as exc:  # noqa: BLE001 - any parse error is a refusal
        raise SystemExit(f"refusing MongoDB URI: {exc}") from None
    for host, _port in parsed["nodelist"]:
        if host not in LOCAL_HOSTS and not (host.startswith("/") and host.endswith(".sock")):
            raise SystemExit(f"refusing non-local MongoDB host {host!r}")
    if any(k.lower() == "replicaset" for k in parsed["options"]):
        raise SystemExit("refusing MongoDB URI with replicaSet: the driver would discover other members")
    for key, value in parsed["options"].items():
        if key.lower() not in URI_OPTIONS:
            raise SystemExit(f"refusing MongoDB URI option {key!r}: only directConnection, "
                             "serverSelectionTimeoutMS and connectTimeoutMS are allowed")
        if key.lower() == "directconnection" and value is not True:
            raise SystemExit("refusing MongoDB URI with directConnection other than true")


def check_load_db(name: str) -> None:
    """The seed drops collections, so it writes only to a load-test database."""
    if not LOAD_DB.fullmatch(name):
        raise SystemExit(f"refusing database {name!r}: use moso_load or moso_load_<suffix>")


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
    parser.add_argument("--demonstrations", type=int, default=200)
    parser.add_argument("--organizations", type=int, default=20)
    parser.add_argument("--workdir", required=True, type=Path,
                        help="the stack's work directory; the server's data directory must be inside it")
    parser.add_argument("--data-out", required=True)
    args = parser.parse_args()
    check_local_uri(args.uri)
    check_load_db(args.db)
    today = date.fromisoformat(args.today) if args.today else datetime.now(timezone(timedelta(hours=2))).date()
    orgs, demos, recommended = build(args.seed, today, args.demonstrations, args.organizations)
    client = mongo_client(args.uri, args.workdir, serverSelectionTimeoutMS=3000, directConnection=True)
    stack.check_mongo_identity(client, args.workdir)
    db = client[args.db]
    for name in ("demonstrations", "organizations", "recommended_demos", "panic"):
        db[name].drop()
    db.organizations.insert_many(orgs)
    db.demonstrations.insert_many(demos)
    db.recommended_demos.insert_many(recommended)
    db.panic.insert_many([{"name": "global", "panic": False}, {"name": "security", "panic": False}])
    # The indexes on demonstrations that the public reads rely on.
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
    stack.write_private(Path(args.data_out), json.dumps(data, indent=1))
    print(json.dumps({"demonstrations": len(demos), "upcoming": len(upcoming), "organizations": len(orgs),
                      "recommended": len(recommended), "hot": hot["slug"], "today": today.isoformat(), "data_sha": digest}))


if __name__ == "__main__":
    main()
