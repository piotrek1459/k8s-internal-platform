package httpapi

import (
	"bytes"
	"context"
	"net/http"
	"strings"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

func (r *Router) registerMetrics() {
	// An unwired authenticator must not silently turn metrics into a public
	// endpoint. Reserve the exact path even when the SPA is present.
	if r.cfg.Auth == nil || r.cfg.Metrics == nil || r.cfg.ActiveOperations == nil {
		r.mux.HandleFunc("GET /metrics", http.NotFound)
		return
	}
	r.mux.HandleFunc("GET /metrics", r.requireAuth(r.handleMetrics))
}

func (r *Router) handleMetrics(w http.ResponseWriter, req *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	ctx, cancel := context.WithTimeout(req.Context(), 2*time.Second)
	defer cancel()
	counts, err := r.cfg.ActiveOperations(ctx)
	if err != nil {
		writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "operation counts unavailable"))
		return
	}
	var buf bytes.Buffer
	r.cfg.Metrics.WritePrometheus(&buf, counts)
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = w.Write(buf.Bytes())
}

type statusWriter struct {
	http.ResponseWriter
	status int
}

func (w *statusWriter) Unwrap() http.ResponseWriter { return w.ResponseWriter }

func (w *statusWriter) WriteHeader(code int) {
	if w.status == 0 && code >= 200 {
		w.status = code
	}
	w.ResponseWriter.WriteHeader(code)
}

func (w *statusWriter) Write(data []byte) (int, error) {
	if w.status == 0 {
		w.status = http.StatusOK
	}
	return w.ResponseWriter.Write(data)
}

// Measure the whole API path, including authentication and maintenance
// refusals. Scrapes, probes and static files must not create artificial load.
func (r *Router) measureAPI(next http.Handler) http.Handler {
	if r.cfg.Metrics == nil {
		return next
	}
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		if !strings.HasPrefix(req.URL.Path, "/api/v1/") {
			next.ServeHTTP(w, req)
			return
		}
		start := time.Now()
		rec := &statusWriter{ResponseWriter: w}
		next.ServeHTTP(rec, req)
		if rec.status == 0 {
			rec.status = http.StatusOK
		}
		r.cfg.Metrics.ObserveRequest(rec.status, time.Since(start))
	})
}
