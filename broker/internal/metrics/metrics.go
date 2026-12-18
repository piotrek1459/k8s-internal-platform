// Package metrics records process-local broker observations. The label sets
// and histogram storage are fixed, regardless of the number of applications.
package metrics

import (
	"fmt"
	"io"
	"slices"
	"sync"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

var bounds = [...]float64{0.005, 0.025, 0.1, 0.25, 1, 2.5, 5, 15, 30, 60, 120, 300, 600}
var classes = [...]string{"2xx", "3xx", "4xx", "5xx"}
var actions = [...]platform.OperationType{
	platform.OperationCreate, platform.OperationUpdate, platform.OperationRestart,
	platform.OperationReapply, platform.OperationRollback, platform.OperationDelete,
}
var outcomes = [...]platform.OperationState{platform.OperationSucceeded, platform.OperationFailed}
var active = [...]platform.OperationState{
	platform.OperationQueued, platform.OperationRunning, platform.OperationRecovering, platform.OperationNeedsAttention,
}

type histogram struct {
	buckets [len(bounds)]uint64
	count   uint64
	sum     float64
}

func (h *histogram) add(duration time.Duration) {
	seconds := max(duration.Seconds(), 0)
	h.sum += seconds
	h.count++
	for i, limit := range bounds {
		if seconds <= limit {
			h.buckets[i]++
			break
		}
	}
}

// Registry starts at zero on broker restart. History and audit records stay
// in SQLite. An alert can use rate() or increase() on the histogram counts.
type Registry struct {
	logs       *operationLogs
	mu         sync.Mutex
	requests   [len(classes)]histogram
	operations [len(actions)][len(outcomes)]histogram
}

func (r *Registry) ObserveRequest(status int, elapsed time.Duration) {
	index := status/100 - 2
	if index < 0 || index >= len(classes) {
		return
	}
	r.mu.Lock()
	r.requests[index].add(elapsed)
	r.mu.Unlock()
}

func (r *Registry) ObserveOperation(action platform.OperationType, outcome platform.OperationState, elapsed time.Duration) {
	i, j := slices.Index(actions[:], action), slices.Index(outcomes[:], outcome)
	if i < 0 || j < 0 {
		return
	}
	r.mu.Lock()
	r.operations[i][j].add(elapsed)
	r.mu.Unlock()
	r.logs.enqueue(actions[i], outcomes[j])
}

// WritePrometheus emits the fixed Prometheus text 0.0.4 families. Only the
// constants above reach labels. A slow reader must never stall measurements.
func (r *Registry) WritePrometheus(w io.Writer, counts map[platform.OperationState]int64) {
	r.mu.Lock()
	requests, operations := r.requests, r.operations
	r.mu.Unlock()

	const api = "kip_api_request_duration_seconds"
	const operation = "kip_operation_duration_seconds"
	fmt.Fprintln(w, "# HELP", api, "Broker API request time by HTTP response class.")
	fmt.Fprintln(w, "# TYPE", api, "histogram")
	for i, class := range classes {
		requests[i].write(w, api, fmt.Sprintf("class=%q", class))
	}
	fmt.Fprintln(w, "# HELP", operation, "Time from admission to a committed terminal operation, including queue and recovery.")
	fmt.Fprintln(w, "# TYPE", operation, "histogram")
	for i, action := range actions {
		for j, outcome := range outcomes {
			operations[i][j].write(w, operation, fmt.Sprintf("action=%q,outcome=%q", action, outcome))
		}
	}
	fmt.Fprintln(w, "# HELP kip_active_operations Current nonterminal operations, including blocked operations.")
	fmt.Fprintln(w, "# TYPE kip_active_operations gauge")
	for _, state := range active {
		fmt.Fprintf(w, "kip_active_operations{state=%q} %d\n", state, counts[state])
	}
}

func (h *histogram) write(w io.Writer, name, labels string) {
	var cumulative uint64
	for i, limit := range bounds {
		cumulative += h.buckets[i]
		fmt.Fprintf(w, "%s_bucket{%s,le=\"%g\"} %d\n", name, labels, limit, cumulative)
	}
	fmt.Fprintf(w, "%s_bucket{%s,le=\"+Inf\"} %d\n", name, labels, h.count)
	fmt.Fprintf(w, "%s_sum{%s} %g\n", name, labels, h.sum)
	fmt.Fprintf(w, "%s_count{%s} %d\n", name, labels, h.count)
}
