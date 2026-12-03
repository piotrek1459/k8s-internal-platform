package httpapi

import (
	"crypto/sha256"
	"crypto/x509"
	"encoding/hex"
	"encoding/pem"
	"k8s-internal-platform/broker/internal/platform"
	"net"
	"net/http"
	"net/netip"
	"net/url"
	"os"
	"strings"
)

func (r *Router) registerNetwork() {
	r.mux.HandleFunc("GET /api/v1/network", r.protect(r.handleNetwork))
	r.mux.HandleFunc("PUT /api/v1/network", r.protect(r.handleNetworkUpdate))
	r.mux.HandleFunc("GET /api/v1/connection", r.handleConnection)
	r.mux.HandleFunc("GET /ca.crt", r.handleCA)
}

func (r *Router) handleConnection(w http.ResponseWriter, req *http.Request) {
	n := r.cfg.PrivateNetwork
	if n.Profile == "" {
		profile := "ssh-only"
		if n.ApplicationDomain != "" {
			profile = "provided-https"
		}
		writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"profile": profile, "managementURL": n.applicationURL(n.ManagementHostname), "encrypted": r.cfg.SecureCookies})
		return
	}
	value := map[string]any{"profile": n.Profile, "managementURL": n.applicationURL(n.ManagementHostname), "encrypted": n.Scheme == "https", "discovery": "mdns"}
	if n.Profile == "home-https" {
		raw, err := os.ReadFile(r.cfg.HomeCAFile)
		if err != nil {
			writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "public certificate is unavailable"))
			return
		}
		block, _ := pem.Decode(raw)
		if block == nil {
			writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "public certificate is invalid"))
			return
		}
		certificate, err := x509.ParseCertificate(block.Bytes)
		if err != nil || !certificate.IsCA {
			writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "public certificate is invalid"))
			return
		}
		sum := sha256.Sum256(block.Bytes)
		value["caFingerprint"] = hex.EncodeToString(sum[:])
		value["caURL"] = "/ca.crt"
	}
	if n.Profile == "home-https" && req.Header.Get("Origin") == "http://"+n.Address+":8080" {
		w.Header().Set("Access-Control-Allow-Origin", req.Header.Get("Origin"))
		w.Header().Set("Vary", "Origin")
	}
	w.Header().Set("Cache-Control", "no-store")
	writeJSON(w, r.cfg.Logger, http.StatusOK, value)
}
func (r *Router) handleCA(w http.ResponseWriter, req *http.Request) {
	if r.cfg.PrivateNetwork.Profile != "home-https" {
		http.NotFound(w, req)
		return
	}
	raw, err := os.ReadFile(r.cfg.HomeCAFile)
	if err != nil {
		http.Error(w, "Certificate is unavailable", http.StatusServiceUnavailable)
		return
	}
	block, _ := pem.Decode(raw)
	if block == nil {
		http.Error(w, "Certificate is invalid", http.StatusServiceUnavailable)
		return
	}
	certificate, err := x509.ParseCertificate(block.Bytes)
	if err != nil || !certificate.IsCA {
		http.Error(w, "Certificate is invalid", http.StatusServiceUnavailable)
		return
	}
	// Return only the parsed public certificate, never adjacent PEM/key material.
	raw = pem.EncodeToMemory(&pem.Block{Type: "CERTIFICATE", Bytes: certificate.Raw})
	w.Header().Set("Content-Type", "application/x-pem-file")
	w.Header().Set("Content-Disposition", `attachment; filename="platform-ca.crt"`)
	w.Header().Set("Cache-Control", "no-store")
	_, _ = w.Write(raw)
}
func (r *Router) handleNetwork(w http.ResponseWriter, req *http.Request) {
	if r.cfg.Network == nil || r.cfg.PrivateNetwork.Profile == "" {
		http.NotFound(w, req)
		return
	}
	state, err := r.cfg.Network.ReadNetwork(req.Context())
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]any{"configuration": r.cfg.PrivateNetwork, "managementURL": r.cfg.PrivateNetwork.applicationURL(r.cfg.PrivateNetwork.ManagementHostname), "policy": state.Policy, "status": state.Status})
}
func (r *Router) handleNetworkUpdate(w http.ResponseWriter, req *http.Request) {
	if r.cfg.Network == nil || r.cfg.PrivateNetwork.Profile == "" {
		http.NotFound(w, req)
		return
	}
	var policy platform.NetworkPolicy
	if err := decodeJSON(req, &policy); err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	if policy.Version == "" {
		writeError(w, r.cfg.Logger, requestID(req), platform.FieldErrorf(platform.CodeInvalidInput, "version", "network version is required"))
		return
	}
	subnet, err := netip.ParsePrefix(r.cfg.PrivateNetwork.Subnet)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "installation subnet is unavailable"))
		return
	}
	for field, values := range map[string][]string{"managementCIDRs": policy.ManagementCIDRs, "applicationCIDRs": policy.ApplicationCIDRs} {
		if !validSourceRanges(values, subnet) {
			writeError(w, r.cfg.Logger, requestID(req), platform.FieldErrorf(platform.CodeInvalidInput, field, "use 1–16 distinct canonical IPv4 ranges within the installation subnet"))
			return
		}
	}
	peer, _, _ := net.SplitHostPort(req.RemoteAddr)
	// Only the configured host-network gateway can supply the actual client header.
	if peer == r.cfg.PrivateNetwork.Address || (r.cfg.PrivateNetwork.GatewaySourceAddress != "" && peer == r.cfg.PrivateNetwork.GatewaySourceAddress) {
		peer = req.Header.Get("X-Real-Ip")
	}
	client, err := netip.ParseAddr(peer)
	allowed := false
	if err == nil {
		for _, value := range policy.ManagementCIDRs {
			p, _ := netip.ParsePrefix(value)
			allowed = allowed || p.Contains(client)
		}
	}
	if !allowed {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeConflict, "policy would exclude the current administrator; change it from an allowed device"))
		return
	}
	result, err := r.cfg.Network.UpdateNetwork(req.Context(), policy)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), err)
		return
	}
	writeJSON(w, r.cfg.Logger, http.StatusAccepted, result)
}
func validSourceRanges(values []string, subnet netip.Prefix) bool {
	if len(values) == 0 || len(values) > 16 {
		return false
	}
	seen := map[string]bool{}
	for _, value := range values {
		p, err := netip.ParsePrefix(value)
		if err != nil || !p.Addr().Is4() || p != p.Masked() || !p.Addr().IsPrivate() || p.Bits() < subnet.Bits() || !subnet.Contains(p.Addr()) || seen[value] {
			return false
		}
		seen[value] = true
	}
	return true
}

// Management is pinned to the configured Host, with only public connection assets
// available on the separate plaintext enrollment origin. Forwarded Host/Origin
// are never used as authorization signals.
func (r *Router) homeBoundary(next http.Handler) http.Handler {
	if r.cfg.PrivateNetwork.Profile == "" {
		return next
	}
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.URL.Path == "/readyz" || req.URL.Path == "/healthz" {
			next.ServeHTTP(w, req)
			return
		}
		host := req.Host
		if h, _, err := net.SplitHostPort(host); err == nil {
			host = h
		}
		public := req.Method == http.MethodGet && ((req.URL.Path == "/api/v1/connection" || req.URL.Path == "/api/v1/setup/status") || req.URL.Path == "/ca.crt" || req.URL.Path == "/connect" || strings.HasPrefix(req.URL.Path, "/_app/") || req.URL.Path == "/favicon.png")
		if public {
			next.ServeHTTP(w, req)
			return
		}
		if host != r.cfg.PrivateNetwork.ManagementHostname {
			http.Error(w, "Unknown management host", http.StatusMisdirectedRequest)
			return
		}
		if origin := req.Header.Get("Origin"); origin != "" {
			u, err := url.Parse(origin)
			expected := r.cfg.PrivateNetwork.applicationURL(r.cfg.PrivateNetwork.ManagementHostname)
			if err != nil || u.Scheme+"://"+u.Host != strings.TrimSuffix(expected, "/") || u.User != nil || u.Path != "" || u.RawQuery != "" || u.Fragment != "" {
				http.Error(w, "Origin is not permitted", http.StatusForbidden)
				return
			}
		}
		next.ServeHTTP(w, req)
	})
}
