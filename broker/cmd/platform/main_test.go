package main

import (
	"bytes"
	"context"
	"encoding/json"
	"log/slog"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/store"
)

func TestInstalledSetupCredentialRetainsAbsoluteExpiryAndStaysOutOfLogs(t *testing.T) {
	ctx := context.Background()
	db, err := store.Open(ctx, filepath.Join(t.TempDir(), "db"))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	st := store.New(db)
	path := filepath.Join(t.TempDir(), "setup.json")
	token := strings.Repeat("a", 43)
	write := func(expiry time.Time) {
		raw, _ := json.Marshal(map[string]any{"token": token, "expiresAt": expiry})
		if err := os.WriteFile(path, raw, 0600); err != nil {
			t.Fatal(err)
		}
	}
	t.Setenv("PLATFORM_BOOTSTRAP_FILE", path)
	t.Setenv("PLATFORM_BOOTSTRAP_TOKEN", "must-not-override-installed-code")
	var output bytes.Buffer
	logger := slog.New(slog.NewJSONHandler(&output, nil))
	write(time.Now().Add(-time.Minute))
	service, err := newAuthService(ctx, st, logger)
	if err != nil {
		t.Fatal(err)
	}
	if available, _ := service.SetupAvailable(ctx); available {
		t.Fatal("expired file re-enabled setup")
	}
	write(time.Now().Add(time.Hour))
	service, err = newAuthService(ctx, st, logger)
	if err != nil {
		t.Fatal(err)
	}
	if available, _ := service.SetupAvailable(ctx); !available {
		t.Fatal("unexpired setup unavailable")
	}
	if strings.Contains(output.String(), token) {
		t.Fatal("setup code leaked to structured log")
	}
	if err = service.Setup(ctx, token, "native-test-password"); err != nil {
		t.Fatal(err)
	}
	// A consumed credential cannot reopen setup, even if the original file is lost.
	if err = os.Remove(path); err != nil {
		t.Fatal(err)
	}
	service, err = newAuthService(ctx, st, logger)
	if err != nil {
		t.Fatal(err)
	}
	if available, _ := service.SetupAvailable(ctx); available {
		t.Fatal("initialized account re-enabled setup")
	}
}
