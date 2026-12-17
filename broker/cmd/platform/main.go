// Command platform is the broker's single executable: it serves the management
// API and UI assets and runs the background operation worker and status observer.
// Startup wires persistence, authentication, the adapters, and recovery before
// serving requests and starting the worker and observer.
package main

import (
	"context"
	"crypto/rand"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"time"

	"k8s-internal-platform/broker/internal/applications"
	"k8s-internal-platform/broker/internal/auth"
	"k8s-internal-platform/broker/internal/cluster"
	"k8s-internal-platform/broker/internal/diagnostics"
	"k8s-internal-platform/broker/internal/helm"
	"k8s-internal-platform/broker/internal/httpapi"
	"k8s-internal-platform/broker/internal/metrics"
	"k8s-internal-platform/broker/internal/operations"
	"k8s-internal-platform/broker/internal/platform"
	"k8s-internal-platform/broker/internal/registry"
	"k8s-internal-platform/broker/internal/store"
	"k8s-internal-platform/broker/internal/volumes"
)

// buildVersion is set at build time via -ldflags. It defaults to "dev" for local
// builds and is reported by GET /api/v1/system.
var buildVersion = "dev"

func main() {
	if len(os.Args) == 3 && os.Args[1] == "--export-upgrade-images" {
		if err := exportUpgradeImages(os.Stdin, os.Args[2]); err != nil {
			fmt.Fprintln(os.Stderr, "recovery image export failed")
			os.Exit(1)
		}
		return
	}
	if len(os.Args) == 2 && os.Args[1] == "--upgrade-contract" {
		if err := writeUpgradeContract(os.Stdout); err != nil {
			fmt.Fprintln(os.Stderr, "upgrade contract unavailable")
			os.Exit(1)
		}
		return
	}
	if len(os.Args) > 1 {
		fmt.Fprintln(os.Stderr, "unknown platform command")
		os.Exit(2)
	}
	logger := slog.New(slog.NewJSONHandler(os.Stdout, nil))
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, logger); err != nil {
		logger.Error("platform_failed", "error", err.Error())
		os.Exit(1)
	}
}

func run(ctx context.Context, logger *slog.Logger) error {
	if err := configureMemoryLimit(logger); err != nil {
		return err
	}
	addr := envOr("PLATFORM_LISTEN", "0.0.0.0:8080")
	dbPath := envOr("PLATFORM_DB", "/var/lib/platform/platform.db")

	var insecureRegistries []string
	if v := os.Getenv("PLATFORM_INSECURE_REGISTRIES"); v != "" {
		for _, h := range strings.Split(v, ",") {
			if h = strings.TrimSpace(h); h != "" {
				insecureRegistries = append(insecureRegistries, h)
			}
		}
	}

	registryAliases := map[string]string{}
	if v := os.Getenv("PLATFORM_REGISTRY_ALIASES"); v != "" {
		for _, pair := range strings.Split(v, ",") {
			pair = strings.TrimSpace(pair)
			if k, val, ok := strings.Cut(pair, "="); ok {
				registryAliases[strings.TrimSpace(k)] = strings.TrimSpace(val)
			}
		}
	}

	db, err := store.Open(ctx, dbPath)
	if err != nil {
		return fmt.Errorf("open database: %w", err)
	}
	defer db.Close()
	telemetry := metrics.NewRegistry(ctx)
	st := store.New(db).WithOperationObserver(telemetry.ObserveOperation)
	logger.Info("store_ready", "path", dbPath)

	authSvc, err := newAuthService(ctx, st, logger)
	if err != nil {
		return err
	}

	// Cluster access is in-cluster only. Outside a cluster (local development),
	// the observer, secret storage, and readiness cluster-check are unavailable,
	// but the API still serves so the data layer can be exercised. The namespace
	// the broker manages is configurable for tests and alternate installs.
	appsNamespace := envOr("PLATFORM_APPS_NAMESPACE", "platform-apps")
	var clusterClient *cluster.Client
	if c, cerr := cluster.NewInCluster(appsNamespace); cerr != nil {
		logger.Warn("cluster_unavailable", "error", cerr.Error(),
			"note", "running without in-cluster access; observer and secret storage are disabled")
	} else {
		clusterClient = c
		logger.Info("cluster_ready", "namespace", appsNamespace)
	}

	cfg := httpapi.Config{
		MaintenanceDirectory:  filepath.Join(filepath.Dir(dbPath), ".maintenance"),
		Logger:                logger,
		Store:                 st,
		Metrics:               telemetry,
		ActiveOperations:      st.ActiveOperationCounts,
		Machines:              st,
		Factory:               applications.Factory{IDs: platform.RandomIDGenerator{}, Clock: platform.SystemClock{}},
		Auth:                  authSvc,
		PrivateIngressEnabled: os.Getenv("PLATFORM_PRIVATE_INGRESS_ENABLED") == "true",
		SecureCookies:         os.Getenv("PLATFORM_SECURE_COOKIES") == "true",
		Inspector:             registry.NewInspector(nil).WithInsecureRegistries(insecureRegistries).WithRegistryAliases(registryAliases),
		Version:               buildVersion,
	}
	if clusterClient != nil {
		cfg.Collector = metrics.Collector{Source: clusterClient, Registry: telemetry, Counts: st.ActiveOperationCounts, DataDirectory: filepath.Dir(dbPath)}
	}
	if os.Getenv("PLATFORM_HOME_PROFILE") != "" || os.Getenv("PLATFORM_PRIVATE_MANAGEMENT_HOSTNAME") != "" || os.Getenv("PLATFORM_PRIVATE_APPLICATION_DOMAIN") != "" || os.Getenv("PLATFORM_PRIVATE_HTTPS_PORT") != "" {
		port, err := strconv.Atoi(os.Getenv("PLATFORM_PRIVATE_HTTPS_PORT"))
		if err != nil {
			return fmt.Errorf("private listener port must be an integer")
		}
		profile := os.Getenv("PLATFORM_HOME_PROFILE")
		cfg.PrivateNetwork = httpapi.PrivateNetwork{ManagementHostname: os.Getenv("PLATFORM_PRIVATE_MANAGEMENT_HOSTNAME"), ApplicationDomain: os.Getenv("PLATFORM_PRIVATE_APPLICATION_DOMAIN"), HTTPSPort: port}
		if profile != "" {
			cfg.PrivateNetwork.Profile = profile
			cfg.PrivateNetwork.Address = os.Getenv("PLATFORM_HOME_ADDRESS")
			cfg.PrivateNetwork.Interface = os.Getenv("PLATFORM_HOME_INTERFACE")
			cfg.PrivateNetwork.GatewaySourceAddress = os.Getenv("PLATFORM_HOME_GATEWAY_SOURCE")
			cfg.PrivateNetwork.Subnet = os.Getenv("PLATFORM_HOME_SUBNET")
			cfg.PrivateNetwork.Scheme = "https"
			if profile == "home-http" {
				cfg.PrivateNetwork.Scheme = "http"
			}
			cfg.PrivateNetwork.Port = port
			cfg.PrivateNetwork.HTTPSPort = 0
			cfg.HomeCAFile = os.Getenv("PLATFORM_HOME_CA_FILE")
			if clusterClient != nil {
				cfg.Network = clusterClient.WithNetworkIdentity(strings.TrimSuffix(strings.TrimPrefix(cfg.PrivateNetwork.ApplicationDomain, "kip-"), ".local"))
			}
		}
		if !cfg.PrivateIngressEnabled || (profile != "home-http" && !cfg.SecureCookies) || (profile == "home-http" && cfg.SecureCookies) {
			return fmt.Errorf("private network transport and cookie configuration disagree")
		}
		if err := cfg.PrivateNetwork.Validate(); err != nil {
			return err
		}
	}

	// The Helm adapter and the operation worker require in-cluster access. When it
	// is available, run startup recovery before serving so an interrupted mutation
	// is resumed or durably blocked before any new work is accepted, then start the
	// worker and wire its wake into the API.
	var worker *operations.Worker
	var observer *operations.Observer
	var storageService *volumes.Service
	if clusterClient != nil {
		cfg.Cluster = clusterClient
		cfg.Secrets = clusterClient
		credentials := &registry.CredentialService{Store: st, Secrets: clusterClient}
		cfg.Credentials = credentials
		cfg.Inspector = registry.NewInspector(credentials).WithInsecureRegistries(insecureRegistries).WithRegistryAliases(registryAliases)

		helmAdapter, herr := helm.NewAdapter(appsNamespace, cluster.HelmActionConfig(appsNamespace, logger))
		if herr != nil {
			return fmt.Errorf("init helm adapter: %w", herr)
		}
		inspector := registry.NewInspector(credentials).WithInsecureRegistries(insecureRegistries).WithRegistryAliases(registryAliases)
		helmAdapter.WithManifestVerifier(clusterClient.VerifyManifest)
		helmAdapter.WithReapplyPreparer(clusterClient.PrepareReapply)
		helmAdapter.WithRestorationPreparer(clusterClient.PrepareRestoration)
		helmAdapter.WithMutationGuard(clusterClient.GuardMutation)
		cfg.Diagnostics = diagnostics.New(st, clusterClient, helmAdapter)
		storageService = &volumes.Service{Store: st, Cluster: clusterClient}
		cfg.Volumes = st
		worker = operations.NewWorker(st, helmAdapter, clusterClient, inspector, platform.SystemClock{}, logger).WithStorage(storageService)
		observer = operations.NewObserver(st, clusterClient, platform.SystemClock{}, logger)

		recovery := operations.NewRecovery(st, helmAdapter, logger).WithStorage(storageService)
		if rerr := recovery.Scan(ctx); rerr != nil {
			return fmt.Errorf("startup recovery: %w", rerr)
		}
		logger.Info("recovery_complete")
		cfg.Enqueuer = worker
	}

	router := httpapi.NewRouter(cfg)
	server := &http.Server{
		Handler:           router.Handler(),
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       15 * time.Second,
		WriteTimeout:      30 * time.Second,
		IdleTimeout:       60 * time.Second,
		MaxHeaderBytes:    64 << 10,
		ErrorLog:          slog.NewLogLogger(logger.Handler(), slog.LevelError),
	}

	listener, err := net.Listen("tcp", addr)
	if err != nil {
		return fmt.Errorf("listen: %w", err)
	}
	logger.Info("platform_started", "address", listener.Addr().String())

	// Start the operation worker and the background status observer (when cluster
	// access is available). Both stop when ctx is cancelled during shutdown.
	if worker != nil {
		go worker.Run(ctx)
		logger.Info("worker_started")
	}
	if observer != nil {
		go observer.Run(ctx)
		logger.Info("observer_started")
	}
	if storageService != nil {
		go storageService.RunDeletions(ctx, logger)
	}

	result := make(chan error, 1)
	go func() { result <- server.Serve(listener) }()
	select {
	case err := <-result:
		if !errors.Is(err, http.ErrServerClosed) {
			return fmt.Errorf("serve HTTP: %w", err)
		}
		return nil
	case <-ctx.Done():
		logger.Info("platform_stopping")
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 15*time.Second)
		defer cancel()
		if err := server.Shutdown(shutdownCtx); err != nil {
			_ = server.Close()
			return fmt.Errorf("shutdown HTTP server: %w", err)
		}
		if err := <-result; !errors.Is(err, http.ErrServerClosed) {
			return fmt.Errorf("serve HTTP during shutdown: %w", err)
		}
		logger.Info("platform_stopped")
		return nil
	}
}

func envOr(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

// bootstrapTTL bounds how long the first-run setup token remains valid.
const bootstrapTTL = 60 * time.Minute

// newAuthService builds the authentication service. When no administrator exists
// yet, it generates a single-use bootstrap token and prints it to stderr for the
// local administrator to use once during setup; the token is never persisted. The
// token can be supplied explicitly via PLATFORM_BOOTSTRAP_TOKEN (for an installer
// that shows it to the operator). Once an administrator exists, no token is
// configured and the setup endpoint is closed.
func newAuthService(ctx context.Context, st platform.Store, logger *slog.Logger) (*auth.Service, error) {
	_, adminExists, err := st.GetAdministrator(ctx)
	if err != nil {
		return nil, fmt.Errorf("check administrator: %w", err)
	}
	ids := platform.RandomIDGenerator{}
	clock := platform.SystemClock{}
	if adminExists {
		return auth.NewService(st, ids, clock, "", 0), nil
	}

	token := os.Getenv("PLATFORM_BOOTSTRAP_TOKEN")
	ttl := bootstrapTTL
	if path := os.Getenv("PLATFORM_BOOTSTRAP_FILE"); path != "" {
		raw, err := os.ReadFile(path)
		if err != nil {
			return nil, fmt.Errorf("read installed setup credential")
		}
		var credential struct {
			Token     string    `json:"token"`
			ExpiresAt time.Time `json:"expiresAt"`
		}
		if err := json.Unmarshal(raw, &credential); err != nil || len(credential.Token) < 32 || credential.ExpiresAt.IsZero() {
			return nil, fmt.Errorf("invalid installed setup credential")
		}
		ttl = time.Until(credential.ExpiresAt)
		token = credential.Token
		if ttl <= 0 {
			return auth.NewService(st, ids, clock, "", 0), nil
		}
	}
	if token == "" {
		b := make([]byte, 24)
		if _, err := rand.Read(b); err != nil {
			return nil, fmt.Errorf("generate bootstrap token: %w", err)
		}
		token = base64.RawURLEncoding.EncodeToString(b)
		// Printed to stderr, not through the structured logger, so it is easy to
		// read from a console and is not mingled with JSON log shipping.
		fmt.Fprintf(os.Stderr, "\nBootstrap token (valid %s, single use):\n  %s\n\n", bootstrapTTL, token)
	}
	logger.Info("bootstrap_setup_available", "ttl", ttl.String())
	return auth.NewService(st, ids, clock, token, ttl), nil
}
