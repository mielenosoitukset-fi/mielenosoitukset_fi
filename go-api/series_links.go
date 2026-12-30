package main

// Direct links to recurring occurrences.
//
// An occurrence of a public series lives on the series page: the React host
// answers /demonstration/<occurrence> with a 301 to
// /demonstration/<parent>/children?occurrence=<slug or id>. Card links used to
// point at the occurrence path, so a click from a list, today or the homepage
// cost a redirect round trip before the page started. Cards now carry the series
// URL when the parent is public under the same rule as the series endpoint
// (seriesParentPublic). A private or missing parent, or a failed lookup, keeps
// the occurrence path, which still works through the redirect.

import (
	"context"
	"log/slog"
	"net/url"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

const seriesLinkLookupTimeout = 500 * time.Millisecond

// seriesParentID reads a demonstration's parent, stored as an ObjectId or its hex.
func seriesParentID(value any) (bson.ObjectID, bool) {
	switch parent := value.(type) {
	case bson.ObjectID:
		return parent, !parent.IsZero()
	case string:
		id, err := bson.ObjectIDFromHex(parent)
		return id, err == nil && !id.IsZero()
	}
	return bson.ObjectID{}, false
}

// seriesOccurrenceURL is the series page for one occurrence, exactly the target
// of the detail route's redirect: the slug when it is a valid identifier,
// otherwise the id.
func seriesOccurrenceURL(parent bson.ObjectID, doc bson.M) string {
	occurrence := ""
	if slug, ok := doc["slug"].(string); ok && validIdentifier(slug) {
		occurrence = slug
	} else if id, ok := doc["_id"].(bson.ObjectID); ok {
		occurrence = id.Hex()
	}
	target := "/demonstration/" + parent.Hex() + "/children"
	if occurrence != "" {
		target += "?occurrence=" + url.QueryEscape(occurrence)
	}
	return target
}

// publicSeriesParents returns which of the docs' parents are public, in one read.
func (s mongoStore) publicSeriesParents(ctx context.Context, docs []bson.M) (map[bson.ObjectID]bool, error) {
	ids := bson.A{}
	seen := map[bson.ObjectID]bool{}
	for _, doc := range docs {
		if parent, ok := seriesParentID(doc["parent"]); ok && !seen[parent] {
			seen[parent] = true
			ids = append(ids, parent)
		}
	}
	public := map[bson.ObjectID]bool{}
	if len(ids) == 0 {
		return public, nil
	}
	ctx, cancel := context.WithTimeout(ctx, seriesLinkLookupTimeout)
	defer cancel()
	cursor, err := s.collection.Database().Collection("recu_demos").Find(ctx, bson.M{"_id": bson.M{"$in": ids}},
		options.Find().SetProjection(bson.M{"approved": 1, "hide": 1, "rejected": 1}))
	if err != nil {
		return public, err
	}
	defer cursor.Close(ctx)
	for cursor.Next(ctx) {
		var parent bson.M
		if err := cursor.Decode(&parent); err != nil {
			return public, err
		}
		if id, ok := parent["_id"].(bson.ObjectID); ok && seriesParentPublic(parent) {
			public[id] = true
		}
	}
	return public, cursor.Err()
}

// linkSeriesOccurrences points each card whose source document belongs to a
// public series at the series page. docs and cards are parallel.
func linkSeriesOccurrences(docs []bson.M, cards []bson.M, public map[bson.ObjectID]bool) {
	for index, doc := range docs {
		if index >= len(cards) {
			return
		}
		if parent, ok := seriesParentID(doc["parent"]); ok && public[parent] {
			cards[index]["detail_url"] = seriesOccurrenceURL(parent, doc)
		}
	}
}

// linkSeriesCards looks the parents up and rewrites the links. A failed lookup
// leaves the occurrence paths, which still redirect.
func (s mongoStore) linkSeriesCards(ctx context.Context, docs []bson.M, cards []bson.M) {
	public, err := s.publicSeriesParents(ctx, docs)
	if err != nil {
		slog.Warn("series link lookup failed; cards keep occurrence links", "kind", dbErrorKind(err))
		return
	}
	linkSeriesOccurrences(docs, cards, public)
}
