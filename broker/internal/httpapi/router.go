package httpapi

import (
	"context"
	"log/slog"
	"net/http"
	"sync"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/metrics"
	"k8s-internal-platform/broker/internal/platform"
)

// ClusterPinger reports whether the Kubernetes API is reachable. Readiness
// reports this separately from process health, per docs/api-and-data.md: the API
// process can be up and serving while the cluster is temporarily unreachable.
type ClusterPinger interface {
	Ping(ctx context.Context) error
}

// Enqueuer wakes the operation worker after new work is accepted. Persistence is
// the source of truth; this is only a latency optimization, so a nil Enqueuer is
// valid (the worker's ticker will pick the work up).
type Enqueuer interface {
	Wake()
}

// Config wires the HTTP layer to application policy, persistence, authentication
// and optional cluster/image/Secret capabilities.
type Config struct {
	MaintenanceDirectory  string
	PrivateIngressEnabled bool
	PrivateNetwork        PrivateNetwork
	Logger                *slog.Logger
	Collector             http.Handler
	Metrics               *metrics.Registry
	ActiveOperations      func(context.Context) (map[platform.OperationState]int64, error)
	Cluster               ClusterPinger // optional; nil means cluster connectivity is reported unknown
	Store                 platform.Store
	Factory               applications.Factory
	Enqueuer              Enqueuer // optional
	Machines              MachineStore
	Auth                  Authenticator           // required for authenticated routes
	SecureCookies         bool                    // set Secure on session cookies (true behind HTTPS)
	Inspector             platform.ImageInspector // optional; enables POST /images/inspect
	Secrets               platform.SecretManager  // optional; enables the secret endpoints
	Credentials           platform.RegistryCredentials
	Diagnostics           platform.ApplicationDiagnostics
	HomeCAFile            string
	Network               platform.NetworkControl
	Volumes               platform.VolumeLifecycleStore
	Version               string // reported by GET /api/v1/system
}

// Router builds the HTTP handler with all registered routes.
type Router struct {
	cfg         Config
	maintenance sync.RWMutex
	mux         *http.ServeMux
	// One broker owns SQLite. Serialize Secret writes across the external
	// Kubernetes call so version creation cannot race a deletion reservation.
	secretMutations chan struct{}
}

// NewRouter registers probes, management routes and the embedded SPA when its
// generated assets are available.
func NewRouter(cfg Config) *Router {
	if cfg.Logger == nil {
		cfg.Logger = slog.Default()
	}
	r := &Router{cfg: cfg, mux: http.NewServeMux(), secretMutations: make(chan struct{}, 1)}
	r.registerHealth()
	r.registerMetrics()
	if cfg.Auth != nil {
		r.registerAuth()
		if cfg.Machines != nil && cfg.Store != nil {
			r.registerMachines()
		}
	}
	r.registerApplications()
	r.registerApplicationMutations()
	r.registerImages()
	r.registerSystem()
	r.registerNetwork()
	r.registerDiagnostics()
	r.registerVolumes()
	if cfg.Store != nil {
		r.registerSecrets()
		r.registerCredentials()
	}
	// SPA catch-all: must be registered last so API routes win.
	r.registerUI()
	return r
}

// Handler returns the composed http.Handler with request-ID correlation applied.
func (r *Router) Handler() http.Handler {
	management := r.measureAPI(r.homeBoundary(r.maintenanceBoundary(r.mux)))
	return withRequestID(http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if req.URL.Path == metrics.CollectorPath {
			if r.cfg.Collector == nil {
				http.NotFound(w, req)
				return
			}
			r.cfg.Collector.ServeHTTP(w, req)
			return
		}
		management.ServeHTTP(w, req)
	}))
}

func (r *Router) registerHealth() {
	// Liveness: the process is running. No sensitive information, no cluster call.
	r.mux.HandleFunc("GET /healthz", func(w http.ResponseWriter, req *http.Request) {
		writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]string{"status": "ok"})
	})

	// Readiness: the API can serve requests. Cluster connectivity is reported as a
	// separate field and does not by itself fail readiness, so the API stays
	// available to inspect and recover applications while the cluster is degraded.
	r.mux.HandleFunc("GET /readyz", func(w http.ResponseWriter, req *http.Request) {
		cluster := "unknown"
		if r.cfg.Cluster != nil {
			if err := r.cfg.Cluster.Ping(req.Context()); err != nil {
				cluster = "unavailable"
			} else {
				cluster = "available"
			}
		}
		writeJSON(w, r.cfg.Logger, http.StatusOK, map[string]string{
			"status":  "ready",
			"cluster": cluster,
		})
	})
}
