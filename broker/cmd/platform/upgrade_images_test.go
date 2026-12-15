package main

import (
	"archive/tar"
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"log"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/google/go-containerregistry/pkg/authn"
	"github.com/google/go-containerregistry/pkg/name"
	reg "github.com/google/go-containerregistry/pkg/registry"
	v1 "github.com/google/go-containerregistry/pkg/v1"
	"github.com/google/go-containerregistry/pkg/v1/empty"
	"github.com/google/go-containerregistry/pkg/v1/layout"
	"github.com/google/go-containerregistry/pkg/v1/mutate"
	"github.com/google/go-containerregistry/pkg/v1/random"
	"github.com/google/go-containerregistry/pkg/v1/remote"
)

func recoveryTestImage(t *testing.T, arch string) v1.Image {
	t.Helper()
	image, err := random.Image(1024, 2)
	if err != nil {
		t.Fatal(err)
	}
	config, err := image.ConfigFile()
	if err != nil {
		t.Fatal(err)
	}
	config.OS, config.Architecture = "linux", arch
	image, err = mutate.ConfigFile(image, config)
	if err != nil {
		t.Fatal(err)
	}
	return image
}

func imageArchive(t *testing.T, path string) (v1.IndexManifest, map[string][]byte) {
	t.Helper()
	file, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	archive := tar.NewReader(file)
	entries := map[string][]byte{}
	for {
		entry, err := archive.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		if entry.Typeflag != tar.TypeReg || entries[entry.Name] != nil {
			t.Fatal("invalid archive member")
		}
		raw, err := io.ReadAll(archive)
		if err != nil {
			t.Fatal(err)
		}
		if strings.HasPrefix(entry.Name, "blobs/sha256/") {
			sum := sha256.Sum256(raw)
			if hex.EncodeToString(sum[:]) != strings.TrimPrefix(entry.Name, "blobs/sha256/") {
				t.Fatal("blob checksum differs")
			}
		}
		entries[entry.Name] = raw
	}
	var index v1.IndexManifest
	if err := json.Unmarshal(entries["index.json"], &index); err != nil {
		t.Fatal(err)
	}
	return index, entries
}

func TestRecoveryImageExportFromProtectedLayoutPreservesExactRoot(t *testing.T) {
	image := recoveryTestImage(t, "arm64")
	hash, _ := image.Digest()
	root := t.TempDir()
	path, err := layout.Write(filepath.Join(root, "layout"), empty.Index)
	if err != nil {
		t.Fatal(err)
	}
	if err := path.AppendImage(image); err != nil {
		t.Fatal(err)
	}
	reference := "platform.local/reference@" + hash.String()
	request := recoveryImages{Architecture: "arm64", MaxBytes: 4 * 1024 * 1024,
		Images: []recoveryImage{{Reference: reference, DigestReference: reference, Layout: string(path)}}}
	raw, _ := json.Marshal(request)
	output := filepath.Join(root, "images.oci.tar")
	if err := exportUpgradeImages(bytes.NewReader(raw), output); err != nil {
		t.Fatal(err)
	}
	index, entries := imageArchive(t, output)
	if len(index.Manifests) != 1 || index.Manifests[0].Digest != hash || index.Manifests[0].Annotations["org.opencontainers.image.ref.name"] != reference {
		t.Fatal("original reference was not preserved")
	}
	if len(entries) < 6 {
		t.Fatal("incomplete image archive")
	}
	info, _ := os.Stat(output)
	if info.Mode().Perm() != 0600 {
		t.Fatal("image archive is public")
	}
	if err := exportUpgradeImages(bytes.NewReader(raw), output); err == nil {
		t.Fatal("overwrote an archive")
	}
}

func TestRecoveryImageExportUsesPrivateAuthAndRetainsMultiarchRoot(t *testing.T) {
	registry := reg.New(reg.Logger(log.New(io.Discard, "", 0)))
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		user, password, ok := r.BasicAuth()
		if !ok || user != "operator" || password != "private-fixture-password" {
			w.Header().Set("WWW-Authenticate", `Basic realm="recovery"`)
			w.WriteHeader(401)
			return
		}
		registry.ServeHTTP(w, r)
	}))
	defer server.Close()
	host := strings.TrimPrefix(server.URL, "http://")
	auth := authn.AuthConfig{Username: "operator", Password: "private-fixture-password"}
	amd, arm := recoveryTestImage(t, "amd64"), recoveryTestImage(t, "arm64")
	variant := recoveryTestImage(t, "amd64")
	index := mutate.AppendManifests(empty.Index,
		mutate.IndexAddendum{Add: amd, Descriptor: v1.Descriptor{Platform: &v1.Platform{OS: "linux", Architecture: "amd64"}}},
		mutate.IndexAddendum{Add: variant, Descriptor: v1.Descriptor{Platform: &v1.Platform{OS: "linux", Architecture: "amd64", Variant: "v3"}}},
		mutate.IndexAddendum{Add: arm, Descriptor: v1.Descriptor{Platform: &v1.Platform{OS: "linux", Architecture: "arm64"}}})
	innerHash, _ := index.Digest()
	index = mutate.AppendManifests(empty.Index, mutate.IndexAddendum{Add: index, Descriptor: v1.Descriptor{Platform: &v1.Platform{OS: "linux", Architecture: "amd64"}}})
	tag, _ := name.NewTag(host+"/app:reference", name.Insecure)
	if err := remote.WriteIndex(tag, index, remote.WithAuth(authn.FromConfig(auth))); err != nil {
		t.Fatal(err)
	}
	hash, _ := index.Digest()
	reference := "original.private/app@" + hash.String()
	request := recoveryImages{Architecture: "amd64", MaxBytes: 4 * 1024 * 1024, Images: []recoveryImage{{
		Reference: reference, DigestReference: host + "/app@" + hash.String(), Auth: auth, Insecure: true}}}
	raw, _ := json.Marshal(request)
	output := filepath.Join(t.TempDir(), "images.oci.tar")
	if err := exportUpgradeImages(bytes.NewReader(raw), output); err != nil {
		t.Fatal(err)
	}
	roots, entries := imageArchive(t, output)
	if roots.Manifests[0].Digest != hash || roots.Manifests[0].Annotations["org.opencontainers.image.ref.name"] != reference {
		t.Fatal("multiarch root identity changed")
	}
	if entries["blobs/sha256/"+innerHash.Hex] == nil {
		t.Fatal("native index chain was not retained")
	}
	amdHash, _ := amd.Digest()
	variantHash, _ := variant.Digest()
	armHash, _ := arm.Digest()
	if entries["blobs/sha256/"+amdHash.Hex] == nil || entries["blobs/sha256/"+armHash.Hex] != nil {
		t.Fatal("native platform filtering failed")
	}
	if entries["blobs/sha256/"+variantHash.Hex] == nil {
		t.Fatal("native CPU variant was omitted")
	}
	request.Images[0].Auth.Password = "wrong"
	raw, _ = json.Marshal(request)
	failed := filepath.Join(t.TempDir(), "wrong-key.tar")
	if err := exportUpgradeImages(bytes.NewReader(raw), failed); err == nil {
		t.Fatal("private export without valid credentials")
	}
	if _, err := os.Stat(failed); !os.IsNotExist(err) {
		t.Fatal("failed export retained an archive")
	}
}

func TestRecoveryImageExportRemovesPartiallyWrittenOverBudgetArchive(t *testing.T) {
	image, err := random.Image(2*1024*1024, 1)
	if err != nil {
		t.Fatal(err)
	}
	config, _ := image.ConfigFile()
	config.OS, config.Architecture = "linux", "arm64"
	image, err = mutate.ConfigFile(image, config)
	if err != nil {
		t.Fatal(err)
	}
	hash, _ := image.Digest()
	root := t.TempDir()
	path, err := layout.Write(filepath.Join(root, "layout"), empty.Index)
	if err != nil {
		t.Fatal(err)
	}
	if err := path.AppendImage(image); err != nil {
		t.Fatal(err)
	}
	request := recoveryImages{Architecture: "arm64", MaxBytes: 1024 * 1024, Images: []recoveryImage{{
		Reference: "platform.local/big@" + hash.String(), DigestReference: "platform.local/big@" + hash.String(), Layout: string(path)}}}
	raw, _ := json.Marshal(request)
	output := filepath.Join(root, "partial.tar")
	if err := exportUpgradeImages(bytes.NewReader(raw), output); err == nil {
		t.Fatal("accepted an over-budget archive")
	}
	if _, err := os.Stat(output); !os.IsNotExist(err) {
		t.Fatal("partial image archive retained")
	}
}

func TestRecoveryImageExportRejectsWrongArchitectureAndInsufficientBudget(t *testing.T) {
	image := recoveryTestImage(t, "arm64")
	hash, _ := image.Digest()
	root := t.TempDir()
	path, err := layout.Write(filepath.Join(root, "layout"), empty.Index)
	if err != nil {
		t.Fatal(err)
	}
	if err := path.AppendImage(image); err != nil {
		t.Fatal(err)
	}
	for _, request := range []recoveryImages{
		{Architecture: "amd64", MaxBytes: 4 * 1024 * 1024, Images: []recoveryImage{{Reference: "platform.local/app@" + hash.String(), DigestReference: "platform.local/app@" + hash.String(), Layout: string(path)}}},
		{Architecture: "arm64", MaxBytes: 1, Images: []recoveryImage{{Reference: "platform.local/app@" + hash.String(), DigestReference: "platform.local/app@" + hash.String(), Layout: string(path)}}},
	} {
		raw, _ := json.Marshal(request)
		output := filepath.Join(t.TempDir(), "failed.tar")
		if err := exportUpgradeImages(bytes.NewReader(raw), output); err == nil {
			t.Fatal("accepted incompatible recovery input")
		}
		if _, err := os.Stat(output); !os.IsNotExist(err) {
			t.Fatal("retained partial recovery image")
		}
	}
}
