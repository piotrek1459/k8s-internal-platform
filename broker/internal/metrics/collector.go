package metrics

import (
	"bytes"
	"context"
	"crypto/sha256"
	"crypto/subtle"
	"encoding/hex"
	"fmt"
	"net/http"
	"os"
	"strconv"
	"strings"
	"syscall"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

// Workloads is deliberately a cluster-wide sum over the owned applications.
// Restarts is a gauge because replacing a Pod discards its restart count.
type Workloads struct {
	Desired, Ready, Restarts int64
}

type Source interface {
	ScrapeDigest(context.Context) (string, error)
	WorkloadTotals(context.Context) (Workloads, error)
}

// Collector is a separate capability from an administrator or machine token.
// No HTTP credential supplied to it is accepted by the management API.
type Collector struct {
	Source        Source
	Registry      *Registry
	Counts        func(context.Context) (map[platform.OperationState]int64, error)
	DataDirectory string
}

const CollectorPath = "/internal/metrics"

func (c Collector) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	w.Header().Set("Cache-Control", "no-store")
	if r.Method != http.MethodGet || r.URL.RequestURI() != CollectorPath ||
		(r.Host != "platform.platform-system.svc" && r.Host != "platform.platform-system.svc:80") {
		http.NotFound(w, r)
		return
	}
	ctx, cancel := context.WithTimeout(r.Context(), 4*time.Second)
	defer cancel()
	if !c.authorized(ctx, r) {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	counts, err := c.Counts(ctx)
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	workloads, err := c.Source.WorkloadTotals(ctx)
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	host, err := readHost(c.DataDirectory)
	if err != nil {
		w.WriteHeader(http.StatusServiceUnavailable)
		return
	}
	var buf bytes.Buffer
	c.Registry.WritePrometheus(&buf, counts)
	for name, value := range map[string]int64{
		"kip_application_desired_replicas": workloads.Desired,
		"kip_application_ready_replicas":   workloads.Ready,
		"kip_application_pod_restarts":     workloads.Restarts,
	} {
		fmt.Fprintf(&buf, "# TYPE %s gauge\n%s %d\n", name, name, value)
	}
	for name, value := range host {
		kind := "gauge"
		if strings.HasSuffix(name, "_total") {
			kind = "counter"
		}
		fmt.Fprintf(&buf, "# TYPE %s %s\n%s %d\n", name, kind, name, value)
	}
	c.Registry.logs.activate()
	w.Header().Set("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
	w.Header().Set("X-Content-Type-Options", "nosniff")
	_, _ = w.Write(buf.Bytes())
}

func (c Collector) authorized(ctx context.Context, r *http.Request) bool {
	for key := range r.Header {
		if key == "Cookie" || key == "Origin" || key == "Forwarded" || strings.HasPrefix(key, "X-Forwarded-") {
			return false
		}
	}
	values := r.Header.Values("Authorization")
	if len(values) != 1 {
		return false
	}
	token, ok := strings.CutPrefix(values[0], "Bearer ")
	raw, okPrefix := strings.CutPrefix(token, "kip_ob_")
	if !ok || !okPrefix || len(raw) != 64 {
		return false
	}
	if _, err := hex.DecodeString(raw); err != nil {
		return false
	}
	expected, err := c.Source.ScrapeDigest(ctx)
	if err != nil {
		return false
	}
	sum := sha256.Sum256([]byte(token))
	return subtle.ConstantTimeCompare([]byte(hex.EncodeToString(sum[:])), []byte(expected)) == 1
}

// The broker already mounts the local-path metadata filesystem. No hostPath,
// Kubernetes node proxy, privileged container or cluster credentials are needed.
func readHost(directory string) (map[string]uint64, error) {
	mem, err := os.ReadFile("/proc/meminfo")
	if err != nil {
		return nil, err
	}
	stat, err := os.ReadFile("/proc/stat")
	if err != nil {
		return nil, err
	}
	var fs syscall.Statfs_t
	if err = syscall.Statfs(directory, &fs); err != nil {
		return nil, err
	}
	data, err := parseHost(string(mem), string(stat))
	if err != nil {
		return nil, err
	}
	data["kip_storage_available_bytes"] = uint64(fs.Bavail) * uint64(fs.Bsize)
	data["kip_storage_capacity_bytes"] = uint64(fs.Blocks) * uint64(fs.Bsize)
	return data, nil
}

func parseHost(mem, stat string) (map[string]uint64, error) {
	values := map[string]uint64{}
	for _, line := range strings.Split(mem, "\n") {
		fields := strings.Fields(line)
		if len(fields) != 3 || fields[2] != "kB" {
			continue
		}
		name := map[string]string{"MemTotal:": "kip_host_memory_capacity_bytes", "MemAvailable:": "kip_host_memory_available_bytes"}[fields[0]]
		if name == "" {
			continue
		}
		n, err := strconv.ParseUint(fields[1], 10, 64)
		if err != nil {
			return nil, err
		}
		values[name] = n * 1024
	}
	line, _, _ := strings.Cut(stat, "\n")
	fields := strings.Fields(line)
	if len(values) != 2 || values["kip_host_memory_capacity_bytes"] == 0 || len(fields) < 9 || fields[0] != "cpu" {
		return nil, fmt.Errorf("host counters unavailable")
	}
	// Guest time is already included in user/nice. Idle includes iowait.
	for i, v := range fields[1:9] {
		n, err := strconv.ParseUint(v, 10, 64)
		if err != nil {
			return nil, err
		}
		values["kip_host_cpu_ticks_total"] += n
		if i != 3 && i != 4 {
			values["kip_host_cpu_busy_ticks_total"] += n
		}
	}
	return values, nil
}
