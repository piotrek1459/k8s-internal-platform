package metrics

import (
	"fmt"
	"io"
	"strings"
	"sync"
	"testing"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

func TestFixedSeriesAndInclusiveBuckets(t *testing.T) {
	var r Registry
	r.ObserveRequest(200, 25*time.Millisecond)
	r.ObserveRequest(204, 11*time.Minute)
	r.ObserveRequest(600, time.Second)
	r.ObserveRequest(199, time.Second)
	r.ObserveOperation(platform.OperationUpdate, platform.OperationFailed, time.Second)
	r.ObserveOperation(platform.OperationUpdate, platform.OperationNeedsAttention, time.Second)
	r.ObserveOperation("private-app", platform.OperationSucceeded, time.Second)
	var output strings.Builder
	r.WritePrometheus(&output, map[platform.OperationState]int64{platform.OperationNeedsAttention: 2, "private-app": 5})
	seen := map[string]bool{}
	for line := range strings.Lines(output.String()) {
		if strings.HasPrefix(line, "#") {
			continue
		}
		name, _, ok := strings.Cut(line, " ")
		if !ok || seen[name] || strings.Contains(line, "private-app") {
			t.Fatalf("invalid series: %s", line)
		}
		seen[name] = true
	}
	if len(seen) != 260 {
		t.Fatalf("got %d distinct series, want 260", len(seen))
	}
	for _, sample := range []string{
		`kip_api_request_duration_seconds_bucket{class="2xx",le="0.005"} 0`,
		`kip_api_request_duration_seconds_bucket{class="2xx",le="0.025"} 1`,
		`kip_api_request_duration_seconds_bucket{class="2xx",le="600"} 1`,
		`kip_api_request_duration_seconds_bucket{class="2xx",le="+Inf"} 2`,
		`kip_api_request_duration_seconds_count{class="2xx"} 2`,
		`kip_api_request_duration_seconds_sum{class="2xx"} 660.025`,
		`kip_operation_duration_seconds_count{action="update",outcome="failed"} 1`,
		`kip_active_operations{state="needs_attention"} 2`,
		`kip_active_operations{state="queued"} 0`,
	} {
		if !strings.Contains(output.String(), "\n"+sample+"\n") {
			t.Errorf("missing sample %s", sample)
		}
	}
}

func TestConcurrentObservationsAndScrapes(t *testing.T) {
	var r Registry
	var wg sync.WaitGroup
	const workers, iterations = 8, 100
	for range workers {
		wg.Go(func() {
			for range iterations {
				r.ObserveRequest(503, time.Second)
				r.ObserveOperation(platform.OperationCreate, platform.OperationSucceeded, time.Minute)
			}
			r.WritePrometheus(io.Discard, nil)
		})
	}
	wg.Wait()
	var output strings.Builder
	r.WritePrometheus(&output, nil)
	for _, name := range []string{
		`kip_api_request_duration_seconds_count{class="5xx"}`,
		`kip_operation_duration_seconds_count{action="create",outcome="succeeded"}`,
	} {
		if !strings.Contains(output.String(), fmt.Sprintf("%s %d\n", name, workers*iterations)) {
			t.Errorf("lost observations for %s", name)
		}
	}
}
