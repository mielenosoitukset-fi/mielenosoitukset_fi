package main

// Smaller copies of card pictures. The Python job
// (mielenosoitukset_fi/utils/image_variants.py) stores WebP and JPEG copies of
// each uploaded picture under DEM/v1/ and records them in media_variants. A
// card offers them as cover_variants only when the record is done for the
// current version and names this exact original URL, so a copy that is not
// stored yet is never linked (cdn2 would cache the miss).

import (
	"context"
	"log/slog"
	"net/url"
	"regexp"
	"strings"

	"go.mongodb.org/mongo-driver/v2/bson"
)

const pictureVariantsVersion = 1

var originalPicturePath = regexp.MustCompile(`^/(DEM/[a-z_]+-[0-9]+\.jpg)$`)

// pictureKey returns the storage key of an original CDN picture URL.
func pictureKey(raw string) (string, bool) {
	parsed, err := url.Parse(raw)
	if err != nil || parsed.Host == "" || parsed.RawQuery != "" || parsed.Fragment != "" {
		return "", false
	}
	match := originalPicturePath.FindStringSubmatch(parsed.Path)
	if match == nil {
		return "", false
	}
	return match[1], true
}

func positiveInt(value any) (int64, bool) {
	n, ok := nonNegativeInt(value).(int64)
	return n, ok && n > 0
}

// pictureVariants turns a media_variants record into the card payload, or
// reports false when the record does not describe a finished set for original.
func pictureVariants(doc bson.M, original string) (bson.M, bool) {
	key, _ := doc["_id"].(string)
	recorded, _ := doc["url"].(string)
	version, _ := positiveInt(doc["version"])
	if status, _ := doc["status"].(string); status != "done" || version != pictureVariantsVersion || key == "" || recorded != original {
		return nil, false
	}
	base, found := strings.CutSuffix(original, "/"+key)
	if !found || base == "" {
		return nil, false
	}
	width, okWidth := positiveInt(doc["width"])
	height, okHeight := positiveInt(doc["height"])
	if !okWidth || !okHeight {
		return nil, false
	}
	webp := []bson.M{}
	var jpeg bson.M
	for _, item := range array(doc["variants"]) {
		variant := object(item)
		variantKey, _ := variant["key"].(string)
		w, okW := positiveInt(variant["w"])
		if !okW || !strings.HasPrefix(variantKey, "DEM/v1/") {
			return nil, false
		}
		entry := bson.M{"url": base + "/" + variantKey, "w": w}
		switch variant["format"] {
		case "webp":
			webp = append(webp, entry)
		case "jpg":
			jpeg = entry
		default:
			return nil, false
		}
	}
	if len(webp) == 0 || jpeg == nil {
		return nil, false
	}
	return bson.M{"width": width, "height": height, "webp": webp, "jpeg": jpeg}, true
}

// attachCardVariants adds cover_variants to the cards whose picture has a
// finished set. A failed lookup leaves the cards as they are.
func (s mongoStore) attachCardVariants(ctx context.Context, cards []bson.M) {
	keys := []string{}
	for _, card := range cards {
		if picture, ok := card["cover_image"].(string); ok {
			if key, ok := pictureKey(picture); ok {
				keys = append(keys, key)
			}
		}
	}
	if len(keys) == 0 {
		return
	}
	cursor, err := s.collection.Database().Collection("media_variants").Find(ctx,
		bson.M{"_id": bson.M{"$in": keys}, "status": "done", "version": pictureVariantsVersion})
	if err != nil {
		slog.Warn("picture variant lookup failed; cards keep the original", "kind", dbErrorKind(err))
		return
	}
	defer cursor.Close(ctx)
	records := map[string]bson.M{}
	for cursor.Next(ctx) {
		var doc bson.M
		if cursor.Decode(&doc) == nil {
			if key, ok := doc["_id"].(string); ok {
				records[key] = doc
			}
		}
	}
	if err := cursor.Err(); err != nil {
		slog.Warn("picture variant lookup failed; cards keep the original", "kind", dbErrorKind(err))
		return
	}
	for _, card := range cards {
		picture, _ := card["cover_image"].(string)
		key, ok := pictureKey(picture)
		if !ok {
			continue
		}
		if payload, ok := pictureVariants(records[key], picture); ok {
			card["cover_variants"] = payload
		}
	}
}
