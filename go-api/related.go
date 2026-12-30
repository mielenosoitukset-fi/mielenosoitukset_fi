package main

import (
	"context"
	"errors"
	"log"
	"log/slog"
	"net/http"
	"sort"
	"strings"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Related demonstrations are practically the same event, linked by an admin
// ("Liittyy mielenosoitukseen"). The link is a symmetric list of ids on the
// demonstration (related_demos); titles and dates are read here, at request
// time, so a renamed or rescheduled target never shows stale text. Only public
// targets are returned, whatever the stored list holds.

const relatedLimit = 10

type relatedDemonstration struct {
	ID            string `json:"id"`
	Title         string `json:"title"`
	Date          string `json:"date,omitempty"`
	StartTime     string `json:"start_time,omitempty"`
	City          string `json:"city,omitempty"`
	Slug          string `json:"slug,omitempty"`
	RunningNumber int64  `json:"running_number,omitempty"`
	Parent        string `json:"parent,omitempty"`
	// DetailURL is set for an occurrence of a public series: the series page,
	// where the occurrence path would redirect. Empty means the occurrence path.
	DetailURL string `json:"detail_url,omitempty"`
	Cancelled bool   `json:"cancelled"`
}

type relatedPayload struct {
	ID      string                 `json:"id"`
	Related []relatedDemonstration `json:"related"`
}

// relatedStore is implemented by mongoStore and delegated by the cached store.
type relatedStore interface {
	FindRelated(ctx context.Context, id bson.ObjectID, lang string) ([]relatedDemonstration, error)
}

func (s mongoStore) FindRelated(ctx context.Context, id bson.ObjectID, lang string) ([]relatedDemonstration, error) {
	var holder bson.M
	sourceFilter := publicFilter(id)
	sourceFilter["taken_down"] = bson.M{"$ne": true}
	err := s.collection.FindOne(ctx, sourceFilter, options.FindOne().SetProjection(bson.M{"related_demos": 1})).Decode(&holder)
	if err != nil {
		return nil, err
	}
	ids := bson.A{}
	for _, item := range array(holder["related_demos"]) {
		if oid, ok := item.(bson.ObjectID); ok && oid != id && len(ids) < relatedLimit {
			ids = append(ids, oid)
		}
	}
	result := []relatedDemonstration{}
	if len(ids) == 0 {
		return result, nil
	}
	filter := publicVisibility()
	filter["_id"] = bson.M{"$in": ids}
	filter["taken_down"] = bson.M{"$ne": true}
	projection := bson.M{"_id": 1, "title": 1, "date": 1, "start_time": 1, "city": 1, "slug": 1,
		"running_number": 1, "parent": 1, "cancelled": 1, "default_language": 1}
	for _, code := range []string{"fi", "en", "sv"} {
		projection["translations."+code+".title"] = 1
	}
	cursor, err := s.collection.Find(ctx, filter, options.Find().SetProjection(projection).SetLimit(relatedLimit))
	if err != nil {
		return nil, err
	}
	defer cursor.Close(ctx)
	docs := []bson.M{}
	for cursor.Next(ctx) {
		var doc bson.M
		if err := cursor.Decode(&doc); err != nil {
			return nil, err
		}
		if entry, ok := relatedEntry(doc, lang); ok {
			result = append(result, entry)
			docs = append(docs, doc)
		}
	}
	if err := cursor.Err(); err != nil {
		return nil, err
	}
	public, err := s.publicSeriesParents(ctx, docs)
	if err != nil {
		slog.Warn("series link lookup failed; related links keep occurrence paths", "kind", dbErrorKind(err))
	} else {
		linkRelatedOccurrences(docs, result, public)
	}
	sortRelated(result)
	return result, nil
}

func relatedEntry(doc bson.M, lang string) (relatedDemonstration, bool) {
	oid, ok := doc["_id"].(bson.ObjectID)
	if !ok {
		return relatedDemonstration{}, false
	}
	seen, _ := seriesEntry(doc)
	title, _ := text(doc["title"]).(string)
	if localized, ok := object(object(doc["translations"])[lang])["title"].(string); ok && strings.TrimSpace(localized) != "" {
		title = strings.TrimSpace(localized)
	}
	if strings.TrimSpace(title) == "" {
		return relatedDemonstration{}, false
	}
	entry := relatedDemonstration{ID: oid.Hex(), Title: title, Date: seen.Date, StartTime: seen.StartTime, Cancelled: seen.Cancelled}
	entry.Slug, entry.RunningNumber = seen.Slug, seen.RunningNumber
	entry.City, _ = doc["city"].(string)
	if parent, ok := identifier(doc["parent"]).(string); ok {
		entry.Parent = parent
	}
	return entry, true
}

// linkRelatedOccurrences points each related occurrence of a public series at
// the series page, as linkSeriesOccurrences does for cards. docs and items are
// parallel.
func linkRelatedOccurrences(docs []bson.M, items []relatedDemonstration, public map[bson.ObjectID]bool) {
	for index, doc := range docs {
		if index >= len(items) {
			return
		}
		if parent, ok := seriesParentID(doc["parent"]); ok && public[parent] {
			items[index].DetailURL = seriesOccurrenceURL(parent, doc)
		}
	}
}

func sortRelated(items []relatedDemonstration) {
	sort.Slice(items, func(i, j int) bool {
		if items[i].Date != items[j].Date {
			return items[i].Date < items[j].Date
		}
		return items[i].ID < items[j].ID
	})
}

func (s *cachedDetailStore) FindRelated(ctx context.Context, id bson.ObjectID, lang string) ([]relatedDemonstration, error) {
	source, ok := s.source.(relatedStore)
	if !ok {
		return nil, errors.New("related store unavailable")
	}
	return source.FindRelated(ctx, id, lang)
}

func (a *API) getRelated(w http.ResponseWriter, r *http.Request) {
	lang, err := parseQuery(r.URL.RawQuery)
	if err != nil {
		writeError(w, 400, "invalid query parameters")
		return
	}
	if lang == "" {
		lang = "fi"
	}
	source, ok := a.store.(relatedStore)
	if !ok {
		// A store without links (a test fake) has nothing to show.
		writeJSON(w, 200, relatedPayload{Related: []relatedDemonstration{}})
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 3*time.Second)
	defer cancel()
	id, err := a.store.ResolvePublicID(ctx, r.PathValue("id"))
	switch {
	case errors.Is(err, errInvalidIdentifier):
		writeError(w, 400, "invalid demonstration ID")
		return
	case errors.Is(err, mongo.ErrNoDocuments):
		writeError(w, 404, "demonstration not found")
		return
	case err != nil:
		log.Printf("Related identifier lookup failed (%s)", dbErrorKind(err))
		writeError(w, 503, "service unavailable")
		return
	}
	related, err := source.FindRelated(ctx, id, lang)
	switch {
	case err == nil:
		if related == nil {
			related = []relatedDemonstration{}
		}
		// Short browser cache: a new link shows within a minute without a purge.
		w.Header().Set("Cache-Control", "public, max-age=60")
		writeJSON(w, 200, relatedPayload{ID: id.Hex(), Related: related})
	case errors.Is(err, mongo.ErrNoDocuments):
		writeError(w, 404, "demonstration not found")
	default:
		log.Printf("Related database read failed (%s)", dbErrorKind(err))
		writeError(w, 503, "service unavailable")
	}
}
