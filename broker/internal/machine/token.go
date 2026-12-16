// Package machine defines the private automation API's credentials. The public
// metadata type deliberately cannot contain either the bearer or its verifier.
package machine

import (
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"regexp"
	"strings"
	"time"

	"github.com/google/go-containerregistry/pkg/name"
	"k8s-internal-platform/broker/internal/platform"
)

const (
	Read   = "read"
	Deploy = "deploy"
	prefix = "kip_mt_"
)

type Token struct {
	ID            string     `json:"id"`
	Label         string     `json:"label"`
	ApplicationID string     `json:"applicationId"`
	Repository    string     `json:"repository"`
	Scope         string     `json:"scope"`
	IssuedBy      string     `json:"issuedBy"`
	CreatedAt     time.Time  `json:"createdAt"`
	ExpiresAt     time.Time  `json:"expiresAt"`
	RevokedAt     *time.Time `json:"revokedAt,omitempty"`
}

type Deployment struct {
	Hash   [32]byte
	Digest string
}

type Create struct {
	Label         string `json:"label"`
	ApplicationID string `json:"applicationId"`
	Scope         string `json:"scope"`
	LifetimeHours int    `json:"lifetimeHours"`
}

var labelPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$`)
var digestPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

func (c Create) Validate() error {
	if !labelPattern.MatchString(c.Label) || strings.Contains(c.Label, prefix) || c.ApplicationID == "" || (c.Scope != Read && c.Scope != Deploy) || c.LifetimeHours < 1 || c.LifetimeHours > 90*24 {
		return platform.Errorf(platform.CodeInvalidInput, "provide a label (1–64 letters, digits, spaces, dots, dashes or underscores), an application, read or deploy scope and a lifetime of 1–2160 hours")
	}
	return nil
}

func Generate() string {
	var secret [32]byte
	rand.Read(secret[:])
	return prefix + hex.EncodeToString(secret[:])
}

// A uniformly random 256-bit secret can safely use a fixed-size SHA-256 lookup.
// Reject arbitrary bearer strings, including bootstrap/session credentials.
func Hash(value string) ([32]byte, bool) {
	if len(value) != len(prefix)+64 || !strings.HasPrefix(value, prefix) {
		return [32]byte{}, false
	}
	if _, err := hex.DecodeString(value[len(prefix):]); err != nil {
		return [32]byte{}, false
	}
	return sha256.Sum256([]byte(value)), true
}

func Unauthorized() error {
	return platform.Errorf(platform.CodeUnauthenticated, "a valid machine token is required")
}

func (t Token) Actor() string { return "machine:" + t.ID }

// Preserve the exact registry/repository used by the frozen revision. The
// client only supplies the digest, never an image URL or a pull credential.
func Repository(image string) (string, error) {
	repo, digest, ok := strings.Cut(image, "@")
	_, err := name.NewDigest(image)
	if !ok || !digestPattern.MatchString(digest) || err != nil || strings.Contains(repo[strings.LastIndex(repo, "/")+1:], ":") {
		return "", platform.Errorf(platform.CodeConflict, "a successful deployment with a pinned image is required")
	}
	return repo, nil
}

func (t Token) Image(digest string) (string, error) {
	if !digestPattern.MatchString(digest) {
		return "", platform.FieldErrorf(platform.CodeInvalidInput, "digest", "expected sha256 and 64 lowercase hexadecimal digits")
	}
	return t.Repository + "@" + digest, nil
}
