"""Write the request mixes for load.mjs from the seeded local database."""
import datetime
import json
import sys

from pymongo import MongoClient

uri, name, out = sys.argv[1], sys.argv[2], sys.argv[3]
db = MongoClient(uri)[name]
today = datetime.date.today()
ids = [str(d["_id"]) for d in db.demonstrations.find({"date": {"$gte": today.isoformat()}}, {"_id": 1}).limit(400)]
orgs = [str(d["_id"]) for d in db.organizations.find({}, {"_id": 1})]
cities = ["helsinki", "tampere", "turku", "oulu", "kuopio", "lahti", "pori", "vaasa", "espoo", "vantaa"]
tags = ["ilmasto", "rauha", "koulutus", "terveys", "pride", "luonto"]
# Weights follow the production access-log mix of page families (10-11 Dec 2026).
html = [
    {"family": "home", "weight": 15, "paths": ["/"]},
    {"family": "listing", "weight": 5, "paths": ["/demonstrations"]},
    {"family": "detail", "weight": 30, "paths": [f"/demonstration/{i}" for i in ids]},
    {"family": "city", "weight": 10, "paths": [f"/city/{c}" for c in cities]},
    {"family": "city-calendar", "weight": 20, "paths": [f"/city/{c}/calendar/{today.year}/{m}/" for c in cities for m in range(1, 13)]},
    {"family": "tag", "weight": 8, "paths": [f"/tag/{t}" for t in tags]},
    {"family": "organization", "weight": 5, "paths": [f"/organization/{o}" for o in orgs]},
    {"family": "today", "weight": 2, "paths": ["/mielenosoitukset-tanaan"]},
    {"family": "cities", "weight": 2, "paths": ["/cities"]},
    {"family": "info", "weight": 3, "paths": ["/info", "/ohjeet", "/privacy", "/terms"]},
]
api = [
    {"family": "api-detail", "weight": 60, "paths": [f"/api/demonstrations/{i}" for i in ids]},
    {"family": "api-list", "weight": 30, "paths": ["/api/demonstrations", "/api/demonstrations?city=Helsinki", "/api/demonstrations?tag=ilmasto", "/api/demonstrations?page=2"]},
    {"family": "api-health", "weight": 10, "paths": ["/health"]},
]
burst = [{"family": "detail-cold", "weight": 1, "paths": [f"/demonstration/{i}" for i in ids[:200]]}]
for file, mix in (("mix-html.json", html), ("mix-api.json", api), ("mix-burst.json", burst)):
    with open(f"{out}/{file}", "w", encoding="utf-8") as handle:
        json.dump(mix, handle)
print(len(ids), "detail ids,", len(orgs), "organizations")
