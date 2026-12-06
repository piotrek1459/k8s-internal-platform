package httpapi

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"net/netip"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"

	"k8s.io/apimachinery/pkg/util/validation"

	"k8s-internal-platform/broker/internal/platform"
)

// PrivateNetwork is installation configuration, not a DNS/TLS readiness claim.
// The private gateway supplies the configured transport; the broker never trusts forwarding headers
// to decide whether a cookie should be Secure.
type PrivateNetwork struct {
	GatewaySourceAddress string `json:"-"`
	ManagementHostname   string `json:"managementHostname"`
	ApplicationDomain    string `json:"applicationDomain"`
	HTTPSPort            int    `json:"httpsPort,omitempty"`
	Port                 int    `json:"port,omitempty"`
	Profile              string `json:"profile,omitempty"`
	Scheme               string `json:"scheme,omitempty"`
	Address              string `json:"address,omitempty"`
	Subnet               string `json:"subnet,omitempty"`
	Interface            string `json:"interface,omitempty"`
}

func (n PrivateNetwork) Validate() error {
	if n.Profile != "" && n.Profile != "home-http" && n.Profile != "home-https" {
		return fmt.Errorf("invalid home network profile")
	}
	if n.Profile != "" {
		ip, err := netip.ParseAddr(n.Address)
		subnet, serr := netip.ParsePrefix(n.Subnet)
		if err != nil || !ip.Is4() || !ip.IsPrivate() || serr != nil || !subnet.Addr().Is4() || subnet != subnet.Masked() || !subnet.Contains(ip) || !privateLANPrefix(subnet) {
			return fmt.Errorf("home network requires its assigned private IPv4 subnet")
		}
		if n.Interface == "" || len(n.Interface) > 15 || strings.ContainsAny(n.Interface, "/ \t\n") {
			return fmt.Errorf("invalid home network interface")
		}
		if !regexp.MustCompile(`^kip-[0-9a-f]{12}\.local$`).MatchString(n.ApplicationDomain) {
			return fmt.Errorf("home network requires an installation-owned local domain")
		}
		if n.Profile == "home-https" && n.ManagementHostname != "platform-"+n.ApplicationDomain {
			return fmt.Errorf("invalid home management hostname")
		}
		if n.Profile == "home-http" && n.ManagementHostname != n.Address {
			return fmt.Errorf("HTTP management must use the assigned address")
		}
	}
	if n.Profile == "home-https" && n.Port == 8080 {
		return fmt.Errorf("HTTPS listener conflicts with device enrollment")
	}
	if n.Profile == "home-http" {
		ip, err := netip.ParseAddr(n.ManagementHostname)
		if err != nil || !ip.Is4() || !ip.IsPrivate() || n.Scheme != "http" {
			return fmt.Errorf("HTTP management requires a private IPv4 address")
		}
	} else if n.Scheme != "" && n.Scheme != "https" {
		return fmt.Errorf("invalid HTTPS transport")
	}
	names := []string{n.ApplicationDomain}
	if n.Profile != "home-http" {
		names = append(names, n.ManagementHostname)
	}
	for _, name := range names {
		if len(name) > 253 || len(strings.Split(name, ".")) < 2 {
			return fmt.Errorf("private networking requires valid lowercase DNS names")
		}
		for _, label := range strings.Split(name, ".") {
			if len(validation.IsDNS1123Label(label)) != 0 {
				return fmt.Errorf("private networking requires valid lowercase DNS names")
			}
		}
	}
	if n.ManagementHostname == n.ApplicationDomain || strings.HasSuffix(n.ManagementHostname, "."+n.ApplicationDomain) {
		return fmt.Errorf("management hostname must be outside the application domain")
	}
	port := n.listenerPort()
	if port < 1024 || port > 65535 {
		return fmt.Errorf("private HTTPS port must be between 1024 and 65535")
	}
	return nil
}

func (n PrivateNetwork) applicationURL(host string) string {
	port := n.listenerPort()
	if host == "" || port == 0 {
		return ""
	}
	if port != 443 {
		host += ":" + strconv.Itoa(port)
	}
	scheme := n.Scheme
	if scheme == "" {
		scheme = "https"
	}
	return (&url.URL{Scheme: scheme, Host: host, Path: "/"}).String()
}

func (r *Router) validatePrivateExposure(e platform.Exposure) error {
	if e.Mode != platform.ExposureLAN {
		return nil
	}
	if !r.cfg.PrivateIngressEnabled {
		return platform.FieldErrorf(platform.CodeUnsupportedSpec, "exposure", "private ingress is not configured on this installation")
	}
	n := r.cfg.PrivateNetwork
	if n.ApplicationDomain == "" {
		return nil // Explicit legacy/operator-managed private ingress.
	}
	if n.Profile != "" {
		suffix := "-" + n.ApplicationDomain
		label, ok := strings.CutSuffix(e.Hostname, suffix)
		if !ok || !strings.HasPrefix(label, "app-") || len(label) <= 4 || strings.Contains(label, ".") || len(strings.TrimSuffix(e.Hostname, ".local")) > 63 || e.Hostname == n.ManagementHostname {
			return platform.FieldErrorf(platform.CodeInvalidInput, "exposure.hostname", "use an automatically assigned installation-local application name")
		}
		return nil
	}
	suffix := "." + n.ApplicationDomain
	label, matches := strings.CutSuffix(e.Hostname, suffix)
	if !matches || label == "" || strings.Contains(label, ".") || e.Hostname == n.ManagementHostname {
		return platform.FieldErrorf(platform.CodeInvalidInput, "exposure.hostname",
			"LAN hostname must be one label beneath %s and cannot use the management hostname", n.ApplicationDomain)
	}
	return nil
}

func (r *Router) applicationAccess(ctx context.Context, app platform.Application) (map[string]any, error) {
	id := app.LastSuccessfulRevision
	if id == "" {
		id = app.DesiredRevisionID
	}
	revision, err := r.cfg.Store.GetRevision(ctx, id)
	if err != nil {
		return nil, fmt.Errorf("read application access revision: %w", err)
	}
	access := map[string]any{"mode": revision.Spec.Exposure.Mode, "revisionId": revision.ID}
	if revision.Spec.Exposure.Mode == platform.ExposureLAN {
		access["hostname"] = revision.Spec.Exposure.Hostname
		access["url"] = r.cfg.PrivateNetwork.applicationURL(revision.Spec.Exposure.Hostname)
		if r.cfg.PrivateNetwork.Profile != "" {
			state := "pending"
			if r.cfg.Network != nil {
				snapshot, readErr := r.cfg.Network.ReadNetwork(ctx)
				if readErr != nil {
					state = "unavailable"
				} else {
					observed, _ := snapshot.Status["observedAt"].(string)
					at, parseErr := time.Parse(time.RFC3339Nano, observed)
					if parseErr != nil || (time.Since(at) > 30*time.Second || time.Until(at) > 5*time.Second) || snapshot.Status["state"] == "degraded" {
						state = "unavailable"
					} else if snapshot.Status["appliedVersion"] == snapshot.Policy.Version {
						if names, ok := snapshot.Status["names"].(map[string]any); ok {
							if entry, ok := names[revision.Spec.Exposure.Hostname].(map[string]any); ok && entry["applicationId"] == app.ID && entry["state"] == "published" {
								state = "published"
							}
						}
					}
				}
			}
			access["discoveryState"] = state
		}
	}
	return access, nil
}

// prepareExposure allocates a deterministic hostname before atomic store acceptance.
// The store reserves it against active and rollback-eligible revisions. A retry
// therefore computes the same intent without allocating an external DNS record.
func (r *Router) prepareExposure(name string, e platform.Exposure, defaultLAN bool) platform.Exposure {
	if r.cfg.PrivateNetwork.Profile == "" {
		return e
	}
	if e.Mode == "" && defaultLAN {
		e.Mode = platform.ExposureLAN
	}
	e.Managed = e.Mode == platform.ExposureLAN
	if e.Managed && e.Hostname == "" {
		label := strings.TrimSpace(name)
		// Leave room for app- and the installation suffix in a single DNS label.
		max := 63 - len("app-") - len(strings.TrimSuffix("-"+r.cfg.PrivateNetwork.ApplicationDomain, ".local"))
		if len(label) > max {
			sum := sha256.Sum256([]byte(label))
			label = strings.TrimRight(label[:max-9], "-") + "-" + hex.EncodeToString(sum[:])[:8]
		}
		e.Hostname = "app-" + label + "-" + r.cfg.PrivateNetwork.ApplicationDomain
	}
	return e
}

func (n PrivateNetwork) listenerPort() int {
	if n.Profile != "" {
		return n.Port
	}
	return n.HTTPSPort
}

// Require the entire selected LAN to be RFC1918 and disjoint from the managed
// K3s Pod/Service networks; source allowlists must never include workload IPs.
func privateLANPrefix(p netip.Prefix) bool {
	for _, value := range []string{"10.42.0.0/16", "10.43.0.0/16"} {
		if p.Overlaps(netip.MustParsePrefix(value)) {
			return false
		}
	}
	for _, value := range []string{"10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"} {
		parent := netip.MustParsePrefix(value)
		if p.Bits() >= parent.Bits() && parent.Contains(p.Addr()) {
			return true
		}
	}
	return false
}
