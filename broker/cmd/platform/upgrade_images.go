package main

import (
	"archive/tar"
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"time"

	"github.com/google/go-containerregistry/pkg/authn"
	"github.com/google/go-containerregistry/pkg/name"
	v1 "github.com/google/go-containerregistry/pkg/v1"
	"github.com/google/go-containerregistry/pkg/v1/layout"
	"github.com/google/go-containerregistry/pkg/v1/remote"
	"github.com/google/go-containerregistry/pkg/v1/types"
)

type recoveryImage struct {
	Reference       string           `json:"reference"`
	DigestReference string           `json:"digestReference"`
	Layout          string           `json:"layout,omitempty"`
	Insecure        bool             `json:"insecure,omitempty"`
	Auth            authn.AuthConfig `json:"auth,omitempty"`
}

type recoveryImages struct {
	Architecture string          `json:"architecture"`
	MaxBytes     int64           `json:"maxBytes"`
	Images       []recoveryImage `json:"images"`
}

type limitedImageWriter struct {
	writer io.Writer
	left   int64
}

func (w *limitedImageWriter) Write(p []byte) (int, error) {
	if int64(len(p)) > w.left {
		return 0, errors.New("image archive exceeds staging budget")
	}
	n, err := w.writer.Write(p)
	w.left -= int64(n)
	return n, err
}

// exportUpgradeImages reads credentials only from stdin and never opens platform
// SQLite or Kubernetes. It retains original root index digests and every native
// architecture variant. Every emitted blob is checked by SHA-256.
func exportUpgradeImages(input io.Reader, destination string) (result error) {
	var request recoveryImages
	decoder := json.NewDecoder(io.LimitReader(input, 1024*1024))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&request); err != nil {
		return err
	}
	if decoder.Decode(new(any)) != io.EOF || (request.Architecture != "arm64" && request.Architecture != "amd64") ||
		request.MaxBytes < 1024*1024 || len(request.Images) == 0 || len(request.Images) > 1000 {
		return errors.New("invalid recovery image request")
	}
	file, err := os.OpenFile(destination, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
	if err != nil {
		return err
	}
	defer func() {
		_ = file.Close()
		if result != nil {
			_ = os.Remove(destination)
		}
	}()
	archive := tar.NewWriter(&limitedImageWriter{writer: file, left: request.MaxBytes})
	seen := map[v1.Hash]bool{}
	write := func(path string, size int64, source io.Reader) error {
		if err := archive.WriteHeader(&tar.Header{Name: path, Mode: 0600, Size: size}); err != nil {
			return err
		}
		n, err := io.Copy(archive, io.LimitReader(source, size+1))
		if err != nil {
			return err
		}
		if n != size {
			return errors.New("image content size differs")
		}
		return nil
	}
	blob := func(hash v1.Hash, size int64, source io.Reader) error {
		if seen[hash] {
			return nil
		}
		if hash.Algorithm != "sha256" || len(hash.Hex) != 64 || size < 0 {
			return errors.New("unsupported content digest")
		}
		value := sha256.New()
		if err := write("blobs/sha256/"+hash.Hex, size, io.TeeReader(source, value)); err != nil {
			return err
		}
		if hex.EncodeToString(value.Sum(nil)) != hash.Hex {
			return errors.New("image content checksum differs")
		}
		seen[hash] = true
		return nil
	}
	ctx, cancel := context.WithTimeout(context.Background(), 30*time.Minute)
	defer cancel()
	var roots []v1.Descriptor
	references := map[string]bool{}
	for _, source := range request.Images {
		options := []name.Option{}
		if source.Insecure {
			options = append(options, name.Insecure)
		}
		ref, err := name.NewDigest(source.DigestReference, options...)
		if err != nil || references[source.Reference] || source.Reference == "" {
			return errors.New("invalid or duplicate recovery image identity")
		}
		references[source.Reference] = true
		var image v1.Image
		var rootRaw []byte
		var media types.MediaType
		var sourceIndex v1.ImageIndex
		if source.Layout != "" {
			path, err := layout.FromPath(source.Layout)
			if err != nil {
				return err
			}
			hash, err := v1.NewHash(ref.DigestStr())
			if err != nil {
				return err
			}
			image, err = path.Image(hash)
			if err != nil {
				return err
			}
			rootRaw, err = image.RawManifest()
			if err != nil {
				return err
			}
			media, err = image.MediaType()
			if err != nil {
				return err
			}
		} else {
			descriptor, err := remote.Get(ref, remote.WithContext(ctx), remote.WithPlatform(v1.Platform{OS: "linux", Architecture: request.Architecture}), remote.WithAuth(authn.FromConfig(source.Auth)))
			if err != nil {
				return err
			}
			rootRaw, media = descriptor.Manifest, descriptor.MediaType
			if media.IsIndex() {
				sourceIndex, err = descriptor.ImageIndex()
				if err != nil {
					return err
				}
			}
			if sourceIndex == nil {
				image, err = descriptor.Image()
				if err != nil {
					return err
				}
			}
		}
		rootHash, _, err := v1.SHA256(bytes.NewReader(rootRaw))
		if err != nil || rootHash.String() != ref.DigestStr() {
			return errors.New("source root manifest differs")
		}
		if err := blob(rootHash, int64(len(rootRaw)), bytes.NewReader(rootRaw)); err != nil {
			return err
		}
		writeNative := func(image v1.Image) error {
			config, err := image.ConfigFile()
			if err != nil || config.OS != "linux" || config.Architecture != request.Architecture {
				return errors.New("recovery image architecture differs")
			}
			manifest, err := image.RawManifest()
			if err != nil {
				return err
			}
			manifestHash, _, _ := v1.SHA256(bytes.NewReader(manifest))
			if err := blob(manifestHash, int64(len(manifest)), bytes.NewReader(manifest)); err != nil {
				return err
			}
			rawConfig, err := image.RawConfigFile()
			if err != nil {
				return err
			}
			configHash, err := image.ConfigName()
			if err != nil {
				return err
			}
			if err := blob(configHash, int64(len(rawConfig)), bytes.NewReader(rawConfig)); err != nil {
				return err
			}
			layers, err := image.Layers()
			if err != nil {
				return err
			}
			for _, layer := range layers {
				hash, err := layer.Digest()
				if err != nil {
					return err
				}
				if seen[hash] {
					continue
				}
				size, err := layer.Size()
				if err != nil {
					return err
				}
				stream, err := layer.Compressed()
				if err != nil {
					return err
				}
				err = blob(hash, size, stream)
				closeErr := stream.Close()
				if err != nil {
					return err
				}
				if closeErr != nil {
					return closeErr
				}
			}
			return nil
		}
		if sourceIndex != nil {
			visited, native := 0, 0
			var walk func(v1.ImageIndex, v1.Hash, int) error
			walk = func(index v1.ImageIndex, expected v1.Hash, depth int) error {
				visited++
				if depth > 8 || visited > 512 {
					return errors.New("image index nesting exceeds limit")
				}
				raw, err := index.RawManifest()
				if err != nil {
					return err
				}
				if err := blob(expected, int64(len(raw)), bytes.NewReader(raw)); err != nil {
					return err
				}
				value, err := index.IndexManifest()
				if err != nil {
					return err
				}
				if len(value.Manifests) > 1000 {
					return errors.New("too many image index children")
				}
				for _, child := range value.Manifests {
					if p := child.Platform; p != nil && ((p.Architecture != "" && p.Architecture != request.Architecture) || (p.OS != "" && p.OS != "linux")) {
						continue
					}
					if child.MediaType.IsIndex() {
						nested, err := index.ImageIndex(child.Digest)
						if err != nil {
							return err
						}
						if err := walk(nested, child.Digest, depth+1); err != nil {
							return err
						}
					} else {
						if !child.MediaType.IsImage() || child.Platform == nil {
							return errors.New("image index leaf lacks platform identity")
						}
						native++
						if native > 1000 {
							return errors.New("too many native image variants")
						}
						image, err := index.Image(child.Digest)
						if err != nil {
							return err
						}
						if err := writeNative(image); err != nil {
							return err
						}
					}
				}
				return nil
			}
			if err := walk(sourceIndex, rootHash, 0); err != nil {
				return err
			}
			if native == 0 {
				return errors.New("native manifest is absent from the source index")
			}
		} else if err := writeNative(image); err != nil {
			return err
		}
		root := v1.Descriptor{MediaType: media, Digest: rootHash, Size: int64(len(rootRaw)),
			Annotations: map[string]string{"org.opencontainers.image.ref.name": source.Reference}}
		if !media.IsIndex() {
			root.Platform = &v1.Platform{OS: "linux", Architecture: request.Architecture}
		}
		roots = append(roots, root)
	}
	index, err := json.Marshal(v1.IndexManifest{SchemaVersion: 2, MediaType: types.OCIImageIndex, Manifests: roots})
	if err != nil {
		return err
	}
	if err := write("index.json", int64(len(index)), bytes.NewReader(index)); err != nil {
		return err
	}
	const format = "{\"imageLayoutVersion\":\"1.0.0\"}\n"
	if err := write("oci-layout", int64(len(format)), bytes.NewBufferString(format)); err != nil {
		return err
	}
	if err := archive.Close(); err != nil {
		return err
	}
	if err := file.Sync(); err != nil {
		return err
	}
	_, err = fmt.Fprintln(os.Stdout, "Recovery image archive verified.")
	return err
}
