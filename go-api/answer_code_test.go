package main

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func answerFields(t *testing.T, rec *httptest.ResponseRecorder) map[string]any {
	t.Helper()
	var out map[string]any
	if err := json.Unmarshal(rec.Body.Bytes(), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

// The stable `code` sits next to the unchanged Finnish message and error_code.
func TestFailureAnswersCarryStableCode(t *testing.T) {
	cases := []struct {
		name          string
		write         func(http.ResponseWriter)
		code, message string
	}{
		{"org name", func(w http.ResponseWriter) { applicationFailure(w, 400, "ORG_NAME", "Kirjoita organisaation nimi.") }, "org_name", "Kirjoita organisaation nimi."},
		{"city apply", func(w http.ResponseWriter) {
			applicationFailure(w, 400, "APPLY_CONSENT", "Hyväksy hakemuksen käsittely ennen lähettämistä.")
		}, "apply_consent", "Hyväksy hakemuksen käsittely ennen lähettämistä."},
		{"reminder", func(w http.ResponseWriter) { reminderFailure(w, 400, "REMINDER_EMAIL", "Tarkista sähköpostiosoite.") }, "reminder_email", "Tarkista sähköpostiosoite."},
		{"form session", func(w http.ResponseWriter) {
			submissionFailure(w, 400, "SUBMIT_INVALID_FIELD", submissionSessionMessage)
		}, "form_session_expired", submissionSessionMessage},
		{"other field", func(w http.ResponseWriter) {
			submissionFailure(w, 400, "SUBMIT_INVALID_FIELD", "Tarkista lomakkeen tiedot.")
		}, "submit_invalid_field", "Tarkista lomakkeen tiedot."},
	}
	for _, c := range cases {
		rec := httptest.NewRecorder()
		c.write(rec)
		got := answerFields(t, rec)
		if got["code"] != c.code || got["message"] != c.message || got["error_code"] == nil {
			t.Errorf("%s: %v", c.name, got)
		}
	}
}

func TestDeveloperErrorCarriesCode(t *testing.T) {
	rec := httptest.NewRecorder()
	writeCodedError(rec, http.StatusBadRequest, "developer_name_required", "Nimi vaaditaan")
	got := answerFields(t, rec)
	if rec.Code != 400 || got["error"] != "Nimi vaaditaan" || got["code"] != "developer_name_required" {
		t.Fatalf("%d %v", rec.Code, got)
	}
}

func TestSettingsRefusalCodes(t *testing.T) {
	cases := map[string]string{
		"Näyttönimessä saa olla 1–40 merkkiä.": "settings_name_length",
		"Valitse kaupunki luettelosta.":        "settings_city_unknown",
		settingsReservedText:                   "settings_name_reserved",
		"Virheellinen pyyntö.":                 "settings_bad_request",
	}
	for message, want := range cases {
		if got := settingsRefusalCode(message); got != want {
			t.Errorf("%q: got %q, want %q", message, got, want)
		}
	}
}
