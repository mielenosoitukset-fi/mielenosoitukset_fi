"""Seed a throwaway local database for the TTFB load test. Synthetic data only."""
import datetime, random, sys
from bson import ObjectId
from pymongo import MongoClient

uri, name = sys.argv[1], sys.argv[2]
db = MongoClient(uri)[name]
db.demonstrations.drop(); db.organizations.drop(); db.recu_demos.drop()
r = random.Random(7)
cities = ["Helsinki", "Tampere", "Turku", "Oulu", "Jyväskylä", "Kuopio", "Lahti", "Pori", "Vaasa", "Joensuu",
          "Espoo", "Vantaa", "Rovaniemi", "Seinäjoki", "Kotka", "Hämeenlinna", "Lappeenranta", "Mikkeli", "Kajaani", "Savonlinna"]
tags = ["ilmasto", "rauha", "työ", "koulutus", "terveys", "asuminen", "eläimet", "tasa-arvo", "pride", "luonto", "liikenne", "kulttuuri"]
orgs = []
for i in range(40):
    oid = ObjectId()
    orgs.append(oid)
    db.organizations.insert_one({"_id": oid, "name": f"Yhdistys {i}", "description": "Synteettinen järjestö. " * 20,
                                 "email": f"org{i}@example.invalid", "verified": True, "website": "https://example.invalid"})
today = datetime.date.today()
now = datetime.datetime.now(datetime.timezone.utc)
docs = []
for i in range(900):
    day = today + datetime.timedelta(days=r.randint(-30, 90))
    city = r.choice(cities)
    doc = {"_id": ObjectId(), "approved": True, "hide": False, "rejected": False, "cancelled": r.random() < 0.05,
           "title": f"Mielenosoitus {i} {city}", "date": day.isoformat(), "start_time": f"{r.randint(9, 19):02d}:00",
           "end_time": f"{r.randint(20, 22):02d}:00", "city": city, "address": f"Testikatu {i}, {city}",
           "tags": r.sample(tags, r.randint(1, 3)), "description": ("Synteettinen kuvaus mielenosoituksesta. " * r.randint(5, 60)).strip(),
           "event_type": "marssi", "updated_at": now, "created_at": now, "in_past": day < today, "recurs": False,
           "organizers": [{"organization_id": r.choice(orgs), "name": "Järjestäjä"}] if r.random() < 0.6 else [],
           "aliases": []}
    docs.append(doc)
db.demonstrations.insert_many(docs)
db.demonstrations.create_index([("date", 1)])
db.demonstrations.create_index([("updated_at", -1)])
print(len(docs), "demonstrations,", len(orgs), "organizations")
