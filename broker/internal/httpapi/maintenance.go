package httpapi

import (
	"encoding/json"
	"k8s-internal-platform/broker/internal/platform"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
)

var upgradeMarker = regexp.MustCompile(`^upgrade-[0-9a-f]{24}$`)

// The root maintenance tool writes a request into the existing metadata PVC.
// A readiness probe acknowledges it only after every admitted mutation handler
// has returned. The worker can drain durable work while new writes are fenced.
func (r *Router) maintenanceBoundary(next http.Handler) http.Handler {
	if r.cfg.MaintenanceDirectory == "" {
		return next
	}
	request := filepath.Join(r.cfg.MaintenanceDirectory, "request")
	return http.HandlerFunc(func(w http.ResponseWriter, req *http.Request) {
		mutation := req.Method != http.MethodGet && req.Method != http.MethodHead && req.Method != http.MethodOptions
		if mutation {
			r.maintenance.RLock()
			defer r.maintenance.RUnlock()
			if _, err := os.Stat(request); !os.IsNotExist(err) {
				w.Header().Set("Retry-After", "30")
				writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "platform maintenance is active"))
				return
			}
		} else if req.URL.Path == "/readyz" {
			r.maintenance.Lock()
			defer r.maintenance.Unlock()
			raw, err := os.ReadFile(request)
			if !os.IsNotExist(err) {
				var id string
				if err == nil && len(raw) <= 128 && json.Unmarshal(raw, &id) == nil && len(id) == 32 {
					// Rename in the same PVC prevents observation of a partial acknowledgement.
					temp, e := os.CreateTemp(r.cfg.MaintenanceDirectory, "ack-")
					if e == nil {
						name := temp.Name()
						_, e = temp.Write(raw)
						if e == nil {
							e = temp.Sync()
						}
						if closeErr := temp.Close(); e == nil {
							e = closeErr
						}
						if e == nil {
							e = os.Rename(name, filepath.Join(r.cfg.MaintenanceDirectory, "ack"))
						}
						if e != nil {
							_ = os.Remove(name)
						}
					}
					// Only the root upgrade coordinator creates this marker. It
					// allows readiness verification while every mutation remains
					// fenced above. Ordinary backup markers still return 503.
					if upgradeMarker.MatchString(id) {
						next.ServeHTTP(w, req)
						return
					}
				}
				writeError(w, r.cfg.Logger, requestID(req), platform.Errorf(platform.CodeDependencyUnavailable, "platform maintenance is active"))
				return
			}
		}
		next.ServeHTTP(w, req)
	})
}
