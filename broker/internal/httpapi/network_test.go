package httpapi

import (
	"context"
	"encoding/json"
	"net/http/httptest"
	"strings"
	"testing"

	"k8s-internal-platform/broker/internal/platform"
)

type networkFake struct {
	current platform.NetworkSnapshot
	writes  int
}

func (f *networkFake) ReadNetwork(context.Context) (platform.NetworkSnapshot, error) {
	return f.current, nil
}
func (f *networkFake) UpdateNetwork(_ context.Context, p platform.NetworkPolicy) (platform.NetworkPolicy, error) {
	if p.Version != f.current.Policy.Version {
		return p, platform.Errorf(platform.CodeVersionConflict, "stale policy")
	}
	f.writes++
	p.Version = "2"
	f.current.Policy = p
	return p, nil
}

func TestNetworkPolicyRangesVersionAndActualPeer(t *testing.T) {
	valid := platform.NetworkPolicy{Version: "1", ManagementCIDRs: []string{"192.168.10.8/32"}, ApplicationCIDRs: []string{"192.168.10.0/24"}}
	for _, tc := range []struct {
		name, peer, forwarded string
		change                func(*platform.NetworkPolicy)
		want                  int
	}{
		{"direct permitted peer", "192.168.10.8:1234", "", nil, 202},
		{"CNI gateway", "10.42.0.1:1234", "192.168.10.8", nil, 202},
		{"untrusted Pod", "10.42.0.2:1234", "192.168.10.8", nil, 409},
		{"trusted gateway", "192.168.10.5:1234", "192.168.10.8", nil, 202},
		{"forged peer header", "192.168.10.9:1234", "192.168.10.8", nil, 409},
		{"missing gateway header", "192.168.10.5:1234", "", nil, 409},
		{"stale version", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.Version = "0" }, 412},
		{"missing version", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.Version = "" }, 400},
		{"broad range", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = []string{"0.0.0.0/0"} }, 400},
		{"empty range", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = nil }, 400},
		{"duplicate range", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = []string{"192.168.10.0/24", "192.168.10.0/24"} }, 400},
		{"noncanonical range", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = []string{"192.168.10.1/24"} }, 400},
		{"outside LAN", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = []string{"192.168.11.0/24"} }, 400},
		{"IPv6", "192.168.10.8:1234", "", func(p *platform.NetworkPolicy) { p.ApplicationCIDRs = []string{"fd00::/64"} }, 400},
	} {
		t.Run(tc.name, func(t *testing.T) {
			f := &networkFake{current: platform.NetworkSnapshot{Policy: valid}}
			n := homeConfig()
			n.GatewaySourceAddress = "10.42.0.1"
			r := NewRouter(Config{PrivateNetwork: n, Network: f, Logger: discardLogger()})
			p := valid
			if tc.change != nil {
				tc.change(&p)
			}
			raw, _ := json.Marshal(p)
			req := httptest.NewRequest("PUT", "http://192.168.10.5:8080/api/v1/network", strings.NewReader(string(raw)))
			req.RemoteAddr = tc.peer
			req.Header.Set("X-Real-IP", tc.forwarded)
			rec := httptest.NewRecorder()
			r.handleNetworkUpdate(rec, req)
			if rec.Code != tc.want {
				t.Fatal(rec.Code, rec.Body.String())
			}
			if (f.writes == 1) != (tc.want == 202) {
				t.Fatal("invalid policy mutated state")
			}
		})
	}
}

func TestHomeRejectsPrefixesContainingPublicOrClusterAddresses(t *testing.T) {
	for _, prefix := range []string{"10.0.0.0/7", "10.0.0.0/8", "10.42.0.0/16", "172.0.0.0/8", "192.0.0.0/8"} {
		n := homeConfig()
		n.Address = "10.1.1.2"
		n.ManagementHostname = n.Address
		n.Subnet = prefix
		if n.Validate() == nil {
			t.Fatalf("unsafe prefix accepted: %s", prefix)
		}
	}
}
