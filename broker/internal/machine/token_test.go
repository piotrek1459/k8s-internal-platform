package machine

import (
	"crypto/sha256"
	"strings"
	"testing"
)

func TestOpaqueCredentialAndVerifier(t *testing.T) {
	values := map[string]bool{}
	for range 64 {
		value := Generate()
		hash, ok := Hash(value)
		if !ok || values[value] || hash != sha256.Sum256([]byte(value)) {
			t.Fatal("invalid or duplicate credential")
		}
		values[value] = true
	}
	for _, value := range []string{"", prefix, strings.Repeat("a", 64), prefix + strings.Repeat("nothex", 11), prefix + strings.Repeat("g", 64)} {
		if _, ok := Hash(value); ok {
			t.Fatal("malformed credential accepted")
		}
	}
}

func TestFrozenRepositoryCannotBeReplacedByADigest(t *testing.T) {
	digest := "sha256:" + strings.Repeat("a", 64)
	for _, repository := range []string{"registry.example:5000/org/demo", "platform.local/http-demo", "example/app", "nginx"} {
		if got, err := Repository(repository + "@" + digest); err != nil || got != repository {
			t.Fatalf("lost repository %s", repository)
		}
	}
	for _, bad := range []string{"org/app:latest", "org/app:tag@" + digest, "registry.example/app@sha256:abcd", "@" + digest, "org/app@" + digest + "@" + digest} {
		if _, err := Repository(bad); err == nil {
			t.Fatal("invalid repository accepted")
		}
	}
	token := Token{Repository: "registry.example/project"}
	for _, bad := range []string{"latest", "another.example/repo@" + digest, digest + "\n", strings.ToUpper(digest), digest + "0"} {
		if _, err := token.Image(bad); err == nil {
			t.Fatal("invalid digest accepted")
		}
	}
}
