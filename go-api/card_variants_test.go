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

const variantOriginal = "https://cdn.example/DEM/demo_pics-7.jpg"

func doneVariantRecord() bson.M {
	return bson.M{
		"_id": "DEM/demo_pics-7.jpg", "status": "done", "version": int32(1), "url": variantOriginal,
		"width": int32(4080), "height": int32(1718),
		"variants": bson.A{
			bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/w400.webp"},
			bson.M{"w": int32(800), "format": "webp", "key": "DEM/v1/demo_pics-7/w800.webp"},
			bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"},
		},
	}
}

func TestPictureKeyAcceptsOnlyOriginals(t *testing.T) {
	for raw, want := range map[string]string{
		variantOriginal: "DEM/demo_pics-7.jpg",
		"https://cdn.example/DEM/demo_preview-12.jpg":      "DEM/demo_preview-12.jpg",
		"https://cdn.example/DEM/demo_pics-7.jpg?x=1":      "",
		"https://cdn.example/DEM/v1/demo_pics-7/w800.webp": "",
		"https://cdn.example/PRO/profile_picture-1.jpg":    "",
		"/static/demo_preview/abc.png":                     "",
		"https://cdn.example/x/DEM/demo_pics-7.jpg":        "",
	} {
		key, ok := pictureKey(raw)
		if key != want || ok != (want != "") {
			t.Errorf("pictureKey(%q) = %q, %v; want %q", raw, key, ok, want)
		}
	}
}

func TestPictureVariantsPayload(t *testing.T) {
	payload, ok := pictureVariants(doneVariantRecord(), variantOriginal)
	if !ok {
		t.Fatal("a finished record must produce variants")
	}
	webp := payload["webp"].([]bson.M)
	jpeg := payload["jpeg"].(bson.M)
	if payload["width"] != int64(4080) || payload["height"] != int64(1718) || len(webp) != 2 ||
		webp[1]["url"] != "https://cdn.example/DEM/v1/demo_pics-7/w800.webp" || webp[1]["w"] != int64(800) ||
		jpeg["url"] != "https://cdn.example/DEM/v1/demo_pics-7/w800.jpg" {
		t.Fatalf("payload: %#v", payload)
	}
}

func TestPictureVariantsRefusesUnfinishedOrForeignRecords(t *testing.T) {
	cases := map[string]func(bson.M) (bson.M, string){
		"pending":       func(d bson.M) (bson.M, string) { d["status"] = "pending"; return d, variantOriginal },
		"failed":        func(d bson.M) (bson.M, string) { d["status"] = "failed"; return d, variantOriginal },
		"other version": func(d bson.M) (bson.M, string) { d["version"] = int32(2); return d, variantOriginal },
		"other host":    func(d bson.M) (bson.M, string) { return d, "https://elsewhere.example/DEM/demo_pics-7.jpg" },
		"no jpeg": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/w400.webp"}}
			return d, variantOriginal
		},
		"key outside prefix": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/demo_pics-7.jpg"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"no size": func(d bson.M) (bson.M, string) { delete(d, "width"); return d, variantOriginal },
		"another picture's copy": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-70/w400.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"copy of another type": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_preview-7/w400.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"width differs from key": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/w800.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"format differs from key": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/w400.jpg"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"trailing newline": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/w400.webp\n"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"dot segment": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/demo_pics-7/../demo_pics-8/w400.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"empty segment": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1//demo_pics-7/w400.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"encoded dots": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "webp", "key": "DEM/v1/%2e%2e/demo_pics-7/w400.webp"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"unknown format": func(d bson.M) (bson.M, string) {
			d["variants"] = bson.A{bson.M{"w": int32(400), "format": "avif", "key": "DEM/v1/demo_pics-7/w400.avif"}, bson.M{"w": int32(800), "format": "jpg", "key": "DEM/v1/demo_pics-7/w800.jpg"}}
			return d, variantOriginal
		},
		"record id not an original": func(d bson.M) (bson.M, string) {
			d["_id"] = "demo_pics-7.jpg"
			return d, "https://cdn.example/demo_pics-7.jpg"
		},
		"missing": func(bson.M) (bson.M, string) { return nil, variantOriginal },
	}
	for name, change := range cases {
		doc, original := change(doneVariantRecord())
		if payload, ok := pictureVariants(doc, original); ok {
			t.Errorf("%s: got %#v", name, payload)
		}
	}
}

func TestMongoListingAddsVariantsOnlyForFinishedRecords(t *testing.T) {
	uri := os.Getenv("TEST_MONGODB_URI")
	if uri == "" {
		t.Skip("set TEST_MONGODB_URI for isolated MongoDB listing integration")
	}
	ctx, cancel := context.WithTimeout(context.Background(), 20*time.Second)
	defer cancel()
	client, err := mongo.Connect(options.Client().ApplyURI(uri))
	if err != nil {
		t.Fatal(err)
	}
	defer client.Disconnect(context.Background())
	db := ciMongoDB(t, client, "moso_go_variants_test_"+bson.NewObjectID().Hex(), "main")
	defer db.Drop(context.Background())
	store := mongoStore{db.Collection("demonstrations"), client}
	pending := "https://cdn.example/DEM/demo_pics-8.jpg"
	for _, doc := range []bson.M{
		{"_id": bson.NewObjectID(), "approved": true, "date": "2026-12-01", "start_time": "10:00", "title": "Done", "img": variantOriginal},
		{"_id": bson.NewObjectID(), "approved": true, "date": "2026-12-01", "start_time": "11:00", "title": "Pending", "img": pending},
		{"_id": bson.NewObjectID(), "approved": true, "date": "2026-12-01", "start_time": "12:00", "title": "None"},
	} {
		if _, err := store.collection.InsertOne(ctx, doc); err != nil {
			t.Fatal(err)
		}
	}
	for _, doc := range []bson.M{doneVariantRecord(), {"_id": "DEM/demo_pics-8.jpg", "status": "pending", "version": int32(1)}} {
		if _, err := db.Collection("media_variants").InsertOne(ctx, doc); err != nil {
			t.Fatal(err)
		}
	}
	query, err := parseListingQuery("", time.Date(2026, 11, 1, 12, 0, 0, 0, time.UTC))
	if err != nil {
		t.Fatal(err)
	}
	page, err := store.FindListing(ctx, query)
	if err != nil {
		t.Fatal(err)
	}
	if len(page.Results) != 3 {
		t.Fatalf("results: %+v", page.Results)
	}
	if _, ok := page.Results[0]["cover_variants"].(bson.M); !ok || page.Results[0]["cover_image"] != variantOriginal {
		t.Fatalf("finished record lost: %+v", page.Results[0])
	}
	for _, card := range page.Results[1:] {
		if _, ok := card["cover_variants"]; ok {
			t.Fatalf("unfinished or missing record produced variants: %+v", card)
		}
	}
}
