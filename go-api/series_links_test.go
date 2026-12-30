package main

import (
	"context"
	"os"
	"testing"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

func TestSeriesParentID(t *testing.T) {
	id := bson.NewObjectID()
	for _, value := range []any{id, id.Hex()} {
		if got, ok := seriesParentID(value); !ok || got != id {
			t.Fatalf("parent %v not read: %v %v", value, got, ok)
		}
	}
	for _, value := range []any{nil, "", "not-an-id", 42, bson.ObjectID{}, bson.A{id}} {
		if _, ok := seriesParentID(value); ok {
			t.Fatalf("invalid parent accepted: %v", value)
		}
	}
}

// The card link must be exactly the detail route's redirect target, so the
// click lands on the page the redirect would have reached.
func TestSeriesOccurrenceURL(t *testing.T) {
	parent, child := bson.NewObjectID(), bson.NewObjectID()
	want := "/demonstration/" + parent.Hex() + "/children?occurrence="
	if got := seriesOccurrenceURL(parent, bson.M{"_id": child, "slug": "tulitauko-nyt-85"}); got != want+"tulitauko-nyt-85" {
		t.Fatalf("slug link: %s", got)
	}
	for _, slug := range []any{nil, "", "has space", "ääkkönen", 7} {
		if got := seriesOccurrenceURL(parent, bson.M{"_id": child, "slug": slug}); got != want+child.Hex() {
			t.Fatalf("slug %v must fall back to the id: %s", slug, got)
		}
	}
}

func TestSeriesParentPublicRule(t *testing.T) {
	cases := []struct {
		doc    bson.M
		public bool
	}{
		{bson.M{"approved": true}, true},
		{bson.M{"approved": true, "hide": false, "rejected": false}, true},
		{bson.M{"approved": false}, false},
		{bson.M{}, false},
		{bson.M{"approved": "true"}, false},
		{bson.M{"approved": true, "hide": true}, false},
		{bson.M{"approved": true, "rejected": true}, false},
		{bson.M{"approved": true, "hide": "false"}, false},
		{bson.M{"approved": true, "hide": nil}, false},
	}
	for _, c := range cases {
		if seriesParentPublic(c.doc) != c.public {
			t.Fatalf("%v: want public=%v", c.doc, c.public)
		}
	}
}

func TestLinkSeriesOccurrences(t *testing.T) {
	public, hidden := bson.NewObjectID(), bson.NewObjectID()
	docs := []bson.M{
		{"_id": bson.NewObjectID(), "slug": "weekly-1", "parent": public},
		{"_id": bson.NewObjectID(), "slug": "weekly-2", "parent": public.Hex()},
		{"_id": bson.NewObjectID(), "slug": "hidden-series", "parent": hidden},
		{"_id": bson.NewObjectID(), "slug": "standalone"},
	}
	cards := []bson.M{}
	for _, doc := range docs {
		cards = append(cards, bson.M{"detail_url": "/demonstration/" + doc["slug"].(string)})
	}
	linkSeriesOccurrences(docs, cards, map[bson.ObjectID]bool{public: true})
	want := []string{
		"/demonstration/" + public.Hex() + "/children?occurrence=weekly-1",
		"/demonstration/" + public.Hex() + "/children?occurrence=weekly-2",
		"/demonstration/hidden-series",
		"/demonstration/standalone",
	}
	for index, card := range cards {
		if card["detail_url"] != want[index] {
			t.Fatalf("card %d: %v, want %s", index, card["detail_url"], want[index])
		}
	}
	// Fewer cards than docs must not panic.
	linkSeriesOccurrences(docs, cards[:1], map[bson.ObjectID]bool{public: true})
}

// Listing and homepage cards link straight to the series page of a public
// series, and keep the occurrence path for a private or missing parent.
func TestSeriesCardLinksMongo(t *testing.T) {
	uri := os.Getenv("TEST_MONGODB_URI")
	if uri == "" {
		t.Skip("set TEST_MONGODB_URI for isolated MongoDB integration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	defer client.Disconnect(context.Background())
	db := ciMongoDB(t, client, "moso_go_series_links_test_"+bson.NewObjectID().Hex(), "main")
	defer db.Drop(context.Background())
	store := mongoStore{db.Collection("demonstrations"), client}
	public, hidden, missing := bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID()
	if _, err := db.Collection("recu_demos").InsertMany(ctx, []any{
		bson.M{"_id": public, "approved": true, "title": "Weekly"},
		bson.M{"_id": hidden, "approved": true, "hide": true, "title": "Hidden"},
	}); err != nil {
		t.Fatal(err)
	}
	day := localDay(time.Now())
	ids := []bson.ObjectID{bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID()}
	for index, doc := range []bson.M{
		{"slug": "weekly-occurrence", "parent": public, "start_time": "10:00"},
		{"parent": public.Hex(), "start_time": "11:00"},
		{"slug": "hidden-occurrence", "parent": hidden, "start_time": "12:00"},
		{"slug": "orphan-occurrence", "parent": missing, "start_time": "13:00"},
	} {
		doc["_id"] = ids[index]
		doc["approved"] = true
		doc["date"] = day
		doc["title"] = "Event"
		doc["city"] = "Helsinki"
		if _, err := store.collection.InsertOne(ctx, doc); err != nil {
			t.Fatal(err)
		}
	}
	query, err := parseListingQuery("", time.Now())
	if err != nil {
		t.Fatal(err)
	}
	page, err := store.FindListing(ctx, query)
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{
		ids[0].Hex(): "/demonstration/" + public.Hex() + "/children?occurrence=weekly-occurrence",
		ids[1].Hex(): "/demonstration/" + public.Hex() + "/children?occurrence=" + ids[1].Hex(),
		ids[2].Hex(): "/demonstration/hidden-occurrence",
		ids[3].Hex(): "/demonstration/orphan-occurrence",
	}
	if len(page.Results) != len(want) {
		t.Fatalf("listing results: %+v", page.Results)
	}
	for _, card := range page.Results {
		if card["detail_url"] != want[card["_id"].(string)] {
			t.Fatalf("listing card %v: %v", card["_id"], card["detail_url"])
		}
	}
	home, err := store.FindHome(ctx, "fi")
	if err != nil {
		t.Fatal(err)
	}
	// Homepage cards keep id paths for standalone events.
	want[ids[2].Hex()] = "/demonstration/" + ids[2].Hex()
	want[ids[3].Hex()] = "/demonstration/" + ids[3].Hex()
	for _, event := range home["events"].([]bson.M) {
		if event["detail_url"] != want[event["_id"].(string)] {
			t.Fatalf("home card %v: %v", event["_id"], event["detail_url"])
		}
	}
}

func TestLinkRelatedOccurrences(t *testing.T) {
	public, hidden := bson.NewObjectID(), bson.NewObjectID()
	docs := []bson.M{
		{"_id": bson.NewObjectID(), "slug": "weekly-1", "parent": public},
		{"_id": bson.NewObjectID(), "slug": "hidden-series", "parent": hidden},
		{"_id": bson.NewObjectID(), "slug": "standalone"},
	}
	items := make([]relatedDemonstration, len(docs))
	linkRelatedOccurrences(docs, items, map[bson.ObjectID]bool{public: true})
	want := []string{"/demonstration/" + public.Hex() + "/children?occurrence=weekly-1", "", ""}
	for index, item := range items {
		if item.DetailURL != want[index] {
			t.Fatalf("item %d: %q, want %q", index, item.DetailURL, want[index])
		}
	}
	// Fewer items than docs must not panic.
	linkRelatedOccurrences(docs, items[:1], map[bson.ObjectID]bool{public: true})
}

// Related links to an occurrence of a public series point at the series page;
// a private series keeps the occurrence path (empty detail_url).
func TestRelatedSeriesLinksMongo(t *testing.T) {
	uri := os.Getenv("TEST_MONGODB_URI")
	if uri == "" {
		t.Skip("set TEST_MONGODB_URI for isolated MongoDB integration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	defer client.Disconnect(context.Background())
	db := ciMongoDB(t, client, "moso_go_related_links_test_"+bson.NewObjectID().Hex(), "main")
	defer db.Drop(context.Background())
	store := mongoStore{db.Collection("demonstrations"), client}
	public, hidden := bson.NewObjectID(), bson.NewObjectID()
	if _, err := db.Collection("recu_demos").InsertMany(ctx, []any{
		bson.M{"_id": public, "approved": true, "title": "Weekly"},
		bson.M{"_id": hidden, "approved": true, "hide": true, "title": "Hidden"},
	}); err != nil {
		t.Fatal(err)
	}
	source, weekly, private, standalone := bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID(), bson.NewObjectID()
	day := localDay(time.Now())
	for _, doc := range []bson.M{
		{"_id": source, "slug": "source", "related_demos": bson.A{weekly, private, standalone}},
		{"_id": weekly, "slug": "weekly-occurrence", "parent": public},
		{"_id": private, "slug": "private-occurrence", "parent": hidden},
		{"_id": standalone, "slug": "standalone"},
	} {
		doc["approved"] = true
		doc["date"] = day
		doc["title"] = "Event"
		doc["city"] = "Helsinki"
		if _, err := store.collection.InsertOne(ctx, doc); err != nil {
			t.Fatal(err)
		}
	}
	related, err := store.FindRelated(ctx, source, "fi")
	if err != nil {
		t.Fatal(err)
	}
	want := map[string]string{
		weekly.Hex():     "/demonstration/" + public.Hex() + "/children?occurrence=weekly-occurrence",
		private.Hex():    "",
		standalone.Hex(): "",
	}
	if len(related) != len(want) {
		t.Fatalf("related: %+v", related)
	}
	for _, item := range related {
		if item.DetailURL != want[item.ID] {
			t.Fatalf("related %s: %q, want %q", item.Slug, item.DetailURL, want[item.ID])
		}
	}
}
