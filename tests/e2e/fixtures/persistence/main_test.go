package main

import (
	"bytes"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"
)

func request(t *testing.T, a *app, method, path string, body []byte) *httptest.ResponseRecorder {
	t.Helper()
	w := httptest.NewRecorder()
	a.handler().ServeHTTP(w, httptest.NewRequest(method, path, bytes.NewReader(body)))
	return w
}

func TestDataSurvivesProcessReplacement(t *testing.T) {
	dir := t.TempDir()
	a, err := openApp(dir)
	if err != nil {
		t.Fatal(err)
	}
	if r := request(t, a, "POST", "/records", []byte(`{"text":"retained note"}`)); r.Code != 201 {
		t.Fatal(r.Body.String())
	}
	payload := []byte("original upload\x00\xff")
	if r := request(t, a, "PUT", "/files/photo.bin", payload); r.Code != 201 {
		t.Fatal(r.Body.String())
	}
	before := request(t, a, "GET", "/state", nil)
	if before.Code != 200 {
		t.Fatal(before.Body.String())
	}
	if err := a.db.Close(); err != nil {
		t.Fatal(err)
	}
	a, err = openApp(dir)
	if err != nil {
		t.Fatal(err)
	}
	defer a.db.Close()
	after := request(t, a, "GET", "/state", nil)
	if before.Body.String() != after.Body.String() {
		t.Fatalf("data changed after reopening: %s vs %s", before.Body, after.Body)
	}
	var state struct {
		Integrity string   `json:"integrity"`
		Records   []record `json:"records"`
		Files     []upload `json:"files"`
	}
	if json.Unmarshal(after.Body.Bytes(), &state) != nil || state.Integrity != "ok" || len(state.Records) != 1 || len(state.Files) != 1 {
		t.Fatal("database/file evidence missing")
	}
	if r := request(t, a, "GET", "/files/photo.bin", nil); !bytes.Equal(r.Body.Bytes(), payload) {
		t.Fatal("download differs")
	}
}

func TestRejectedUploadDoesNotOverwriteExistingData(t *testing.T) {
	a, err := openApp(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	defer a.db.Close()
	request(t, a, "PUT", "/files/photo.bin", []byte("original"))
	if r := request(t, a, "PUT", "/files/photo.bin", []byte(strings.Repeat("x", (1<<20)+1))); r.Code != 400 {
		t.Fatalf("oversized upload: %d", r.Code)
	}
	if r := request(t, a, "GET", "/files/photo.bin", nil); r.Body.String() != "original" {
		t.Fatal("failed upload replaced original")
	}
	for _, name := range []string{".hidden", "..", "%2Fetc%2Fpasswd"} {
		if r := request(t, a, "PUT", "/files/"+name, []byte("bad")); r.Code == 201 {
			t.Fatalf("unsafe filename %q accepted", name)
		}
	}
}
