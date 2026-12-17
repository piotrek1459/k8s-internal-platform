package metrics

import (
	"bytes"
	"context"
	"fmt"
	"net/http"
	"sync/atomic"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

// Event delivery is best effort. Only a recent authorized scrape enables it.
// There is no general log input, no request body and no application metadata.
type operationLogs struct {
	until atomic.Int64
	queue chan string
}

func NewRegistry(ctx context.Context) *Registry {
	logs := &operationLogs{queue: make(chan string, 32)}
	go logs.run(ctx)
	return &Registry{logs: logs}
}

func (l *operationLogs) activate() {
	if l != nil {
		l.until.Store(time.Now().Add(45 * time.Second).UnixNano())
	}
}

// The indices are validated by ObserveOperation. Use the fixed constants,
// never an arbitrary string from a workload or the database.
func (l *operationLogs) enqueue(action platform.OperationType, outcome platform.OperationState) {
	if l == nil || time.Now().UnixNano() >= l.until.Load() {
		return
	}
	select {
	case l.queue <- fmt.Sprintf("operation action=%s outcome=%s", action, outcome):
	default:
	}
}

func (l *operationLogs) run(ctx context.Context) {
	client := &http.Client{Timeout: 2 * time.Second, Transport: &http.Transport{DisableKeepAlives: true},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	for {
		select {
		case <-ctx.Done():
			return
		case line := <-l.queue:
			now := time.Now().UnixNano()
			if now >= l.until.Load() {
				continue
			}
			body := fmt.Sprintf(`{"streams":[{"stream":{"job":"kip-operations"},"values":[["%d",%q]]}]}`, now, line)
			req, err := http.NewRequestWithContext(ctx, http.MethodPost, "http://alloy.observability.svc:3500/loki/api/v1/push", bytes.NewBufferString(body))
			if err != nil {
				continue
			}
			req.Header.Set("Content-Type", "application/json")
			if res, err := client.Do(req); err == nil {
				res.Body.Close()
			}
		}
	}
}
