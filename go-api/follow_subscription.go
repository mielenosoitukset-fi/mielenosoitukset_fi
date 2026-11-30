package main

import (
	"context"
	"errors"
	"log"
	"net/http"
	"os"
	"strings"
	"time"

	"go.mongodb.org/mongo-driver/v2/bson"
	"go.mongodb.org/mongo-driver/v2/mongo"
	"go.mongodb.org/mongo-driver/v2/mongo/options"
)

// Following tags and cities by e-mail (docs/follow-subscriptions.md, #117, #121).
//
// A fourth list on the signup system of docs/fundraising-reminder.md: the same
// guards, rate limits, double opt-in, hashed one-time tokens and one-click
// removal, with its own collection, routes and fields. Go stores the signup and
// consumes the links; Flask mints the tokens, sends every mail and builds the
// digests. No IP address or user agent is stored.
//
// One row per address. `follows` holds what the address has confirmed;
// `pending_follows` holds what a later signup asked for and waits for the
// confirmation link, so nobody can add follows to someone else's address.

const (
	followPath            = "/api/follow"
	followConfirmPath     = followPath + "/confirm"
	followUnsubscribePath = followPath + "/unsubscribe"
	followCollection      = "follow_subscriptions"
	followMaxBody         = 4 << 10
	// followConsentVersion names the consent text on the form; change it together
	// with the copy in frontend/src/app/follow.ts.
	followConsentVersion = "2026-11-29"
	followMaxPerSignup   = 5
	followMaxPending     = 10
	followMaxConfirmed   = 20
	followMaxEvents      = 50
)

var followAcceptedMessage = "Jos osoite on kelvollinen, lähetämme siihen vahvistusviestin. Seuranta alkaa vasta, kun olet vahvistanut sen viestin linkistä."

var followFrequencies = map[string]bool{"weekly": true, "instant": true}

func followEnabledFromEnv() bool {
	return strings.EqualFold(strings.TrimSpace(os.Getenv("FOLLOW_SIGNUP_ENABLED")), "true")
}

// startFollowSignup decides at startup whether the routes are on. Like the
// other lists they need public submissions and the unique e-mail index.
func startFollowSignup(db *mongo.Database, config submissionConfig) *reminderState {
	state := &reminderState{}
	if !followEnabledFromEnv() {
		return state
	}
	if config.Origin == "" {
		log.Print("Follow signup disabled: public submissions are not configured")
		return state
	}
	ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
	defer cancel()
	if err := checkListEmailIndex(ctx, db, followCollection, "follow signup"); err != nil {
		log.Print("Follow signup disabled: ", err)
		return state
	}
	state.available.Store(true)
	return state
}

func followHandler(next http.Handler, db *mongo.Database, config submissionConfig, state *reminderState) http.Handler {
	return reminderListHandler(next, db, config, state, reminderList{
		signupPath: followPath, confirmPath: followConfirmPath, unsubscribePath: followUnsubscribePath,
		collection: followCollection, rateScope: "follow",
		unavailable: "Seuranta ei ole käytettävissä.",
		signup:      serveFollowSignup,
		confirm:     serveFollowConfirm,
	})
}

type followItem struct {
	Kind string `json:"kind" bson:"kind"`
	Key  string `json:"key" bson:"key"`
}

type followSignupInput struct {
	Email     string       `json:"email"`
	Follows   []followItem `json:"follows"`
	Frequency string       `json:"frequency"`
	Consent   bool         `json:"consent"`
	Locale    string       `json:"locale"`
	Website   string       `json:"website"`
}

// cleanFollowItems normalises and de-duplicates the requested follows. A city
// must be in the city catalog (its key is stored); a tag is stored as typed by
// the visitor after trimming, lower-cased, and is checked against real events
// by the caller. Returns false for anything else.
func cleanFollowItems(items []followItem) ([]followItem, bool) {
	if len(items) == 0 || len(items) > followMaxPerSignup {
		return nil, false
	}
	seen := map[string]bool{}
	out := make([]followItem, 0, len(items))
	for _, item := range items {
		var key string
		switch item.Kind {
		case "city":
			city, known := cityCatalog[normalizeCityKey(item.Key)]
			if !known {
				return nil, false
			}
			key = city.Key
		case "tag":
			text, ok := cleanOpeningText(item.Key, 40, false)
			if !ok || text == "" {
				return nil, false
			}
			key = strings.ToLower(text)
		default:
			return nil, false
		}
		id := item.Kind + "\x00" + key
		if !seen[id] {
			seen[id] = true
			out = append(out, followItem{Kind: item.Kind, Key: key})
		}
	}
	return out, true
}

// followTagExists reports whether a public event carries the tag, so only real
// site values (never free text) end up in mails to a typed address.
func followTagExists(ctx context.Context, db *mongo.Database, tag string) (bool, error) {
	filter := publicVisibility()
	filter["$and"] = appendTranslatedMatch(filter["$and"].(bson.A), []string{"tags"}, tag, true)
	err := db.Collection("demonstrations").FindOne(ctx, filter, options.FindOne().SetProjection(bson.M{"_id": 1})).Err()
	if errors.Is(err, mongo.ErrNoDocuments) {
		return false, nil
	}
	return err == nil, err
}

func serveFollowSignup(ctx context.Context, w http.ResponseWriter, r *http.Request, db *mongo.Database, config submissionConfig) {
	var input followSignupInput
	if err := readListJSON(w, r, &input, followMaxBody); err != nil {
		reminderFailure(w, http.StatusBadRequest, "REMINDER_FORMAT", "Tarkista tiedot ja yritä uudelleen.")
		return
	}
	// A filled honeypot gets the normal answer and stores nothing.
	if strings.TrimSpace(input.Website) != "" {
		writeJSON(w, http.StatusAccepted, bson.M{"success": true, "message": followAcceptedMessage})
		return
	}
	if !input.Consent {
		reminderFailure(w, http.StatusBadRequest, "FOLLOW_CONSENT", "Hyväksy sähköpostiosoitteen käsittely ennen lähettämistä.")
		return
	}
	frequency := input.Frequency
	if frequency == "" {
		frequency = "weekly"
	}
	items, itemsOK := cleanFollowItems(input.Follows)
	if !itemsOK || !followFrequencies[frequency] {
		reminderFailure(w, http.StatusBadRequest, "FOLLOW_FORMAT", "Valitse seurattava kaupunki tai aihetunniste.")
		return
	}
	email := normalizeReminderEmail(input.Email)
	if email == "" {
		reminderFailure(w, http.StatusBadRequest, "REMINDER_EMAIL", "Tarkista sähköpostiosoite.")
		return
	}
	for _, item := range items {
		if item.Kind != "tag" {
			continue
		}
		exists, err := followTagExists(ctx, db, item.Key)
		if err != nil {
			reminderFailure(w, http.StatusServiceUnavailable, "REMINDER_UNAVAILABLE", "Yritä uudelleen hetken kuluttua.")
			return
		}
		if !exists {
			reminderFailure(w, http.StatusBadRequest, "FOLLOW_TAG_UNKNOWN", "Aihetunnistetta ei löytynyt. Valitse jokin tunniste, jota tapahtumissa on käytetty.")
			return
		}
	}
	locale := "fi"
	if config.Locales[input.Locale] {
		locale = input.Locale
	}
	// Past the per-address limit the answer stays the same: nothing is stored
	// and the caller learns nothing about the address.
	perAddress, err := windowedRate(ctx, db, listEmailKey("follow-email", email, config.Secret), 2, 4)
	if err != nil {
		reminderFailure(w, http.StatusServiceUnavailable, "REMINDER_UNAVAILABLE", "Yritä uudelleen hetken kuluttua.")
		return
	}
	if perAddress {
		if err := storeFollowSignup(ctx, db, email, locale, frequency, items); err != nil {
			log.Print("Follow signup could not be stored")
			reminderFailure(w, http.StatusServiceUnavailable, "REMINDER_SAVE_FAILED", "Seurantaa ei voitu tallentaa. Yritä uudelleen.")
			return
		}
	}
	// The same answer for a new, a pending and an already confirmed address.
	writeJSON(w, http.StatusAccepted, bson.M{"success": true, "message": followAcceptedMessage})
}

// storeFollowSignup is idempotent: a new address gets a pending row; later
// signups only add to `pending_follows` (never to `follows`) and may ask for
// the confirmation again (at most three times, 15 minutes apart, until it is
// confirmed). Flask sends the mail.
func storeFollowSignup(ctx context.Context, db *mongo.Database, email, locale, frequency string, items []followItem) error {
	rows := db.Collection(followCollection)
	now := time.Now().UTC()
	result, err := rows.UpdateOne(ctx, bson.M{"email": email}, bson.M{"$setOnInsert": bson.M{
		"email": email, "status": "pending", "locale": locale, "frequency": frequency,
		"follows": bson.A{}, "pending_follows": bson.A{}, "pending_frequency": frequency,
		"consent_at": now, "consent_version": followConsentVersion,
		"created_at": now, "confirmation_requested_at": now, "confirmation_sent_at": nil, "confirmation_count": 0,
		"events": bson.A{bson.M{"at": now, "type": "signup"}},
	}}, options.UpdateOne().SetUpsert(true))
	if mongo.IsDuplicateKeyError(err) {
		err = nil
		result = &mongo.UpdateResult{UpsertedCount: 0}
	}
	if err != nil {
		return err
	}
	inserted := result.UpsertedCount > 0
	pending := bson.A{}
	for _, item := range items {
		pending = append(pending, item)
	}
	// Room check in the filter: a row at its limits stays as it is.
	added, err := rows.UpdateOne(ctx, bson.M{
		"email":             email,
		"pending_follows.9": bson.M{"$exists": false},
		"follows.19":        bson.M{"$exists": false},
	}, bson.M{
		"$addToSet": bson.M{"pending_follows": bson.M{"$each": pending}},
		"$set":      bson.M{"pending_frequency": frequency},
		"$push":     bson.M{"events": bson.M{"$each": bson.A{bson.M{"at": now, "type": "follow_requested"}}, "$slice": -followMaxEvents}},
	})
	if err != nil || added.MatchedCount == 0 || inserted {
		return err
	}
	_, err = rows.UpdateOne(ctx, bson.M{
		"email":                email,
		"confirmation_sent_at": bson.M{"$lt": now.Add(-reminderResendAfter)},
		"confirmation_count":   bson.M{"$lt": reminderMaxSends},
	}, bson.M{"$set": bson.M{"confirmation_requested_at": now, "confirmation_sent_at": nil}})
	return err
}

// serveFollowConfirm atomically checks and consumes the token and moves the
// pending follows (and frequency) into the confirmed ones.
func serveFollowConfirm(ctx context.Context, w http.ResponseWriter, r *http.Request, db *mongo.Database, collection string) {
	var input reminderTokenInput
	if err := readReminderJSON(w, r, &input); err != nil {
		var invalid reminderError
		errors.As(err, &invalid)
		reminderFailure(w, http.StatusBadRequest, invalid.code, invalid.message)
		return
	}
	hash, ok := reminderTokenHash(input.Token)
	invalidLink := func() {
		reminderFailure(w, http.StatusGone, "REMINDER_LINK_INVALID", "Linkki on vanhentunut tai jo käytetty. Jos olet jo vahvistanut seurannan, sinun ei tarvitse tehdä mitään. Muuten voit tilata uuden vahvistusviestin lomakkeella.")
	}
	if !ok {
		invalidLink()
		return
	}
	now := time.Now().UTC()
	empty := bson.A{}
	update := mongo.Pipeline{
		{{Key: "$set", Value: bson.M{
			"status":       "confirmed",
			"confirmed_at": now,
			"follows": bson.M{"$slice": bson.A{bson.M{"$setUnion": bson.A{
				bson.M{"$ifNull": bson.A{"$follows", empty}}, bson.M{"$ifNull": bson.A{"$pending_follows", empty}}}}, followMaxConfirmed}},
			"pending_follows":    empty,
			"frequency":          bson.M{"$ifNull": bson.A{"$pending_frequency", "$frequency"}},
			"confirmation_count": 0,
			"events": bson.M{"$slice": bson.A{bson.M{"$concatArrays": bson.A{
				bson.M{"$ifNull": bson.A{"$events", empty}}, bson.A{bson.M{"at": now, "type": "confirmed"}}}}, -followMaxEvents}},
		}}},
		{{Key: "$unset", Value: bson.A{"confirm_hash", "confirm_expires_at", "pending_frequency"}}},
	}
	err := db.Collection(collection).FindOneAndUpdate(ctx,
		bson.M{"confirm_hash": hash, "confirm_expires_at": bson.M{"$gt": now}},
		update, options.FindOneAndUpdate().SetProjection(bson.M{"_id": 1})).Err()
	if errors.Is(err, mongo.ErrNoDocuments) {
		invalidLink()
		return
	}
	if err != nil {
		reminderFailure(w, http.StatusServiceUnavailable, "REMINDER_UNAVAILABLE", "Yritä uudelleen hetken kuluttua.")
		return
	}
	writeJSON(w, http.StatusOK, bson.M{"success": true, "status": "confirmed"})
}
