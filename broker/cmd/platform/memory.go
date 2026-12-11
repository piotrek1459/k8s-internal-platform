package main

import (
	"fmt"
	"log/slog"
	"os"
	"runtime/debug"
	"strconv"
)

// Kubernetes supplies bytes through the downward API. Bound Go-managed memory
// to half the hard container limit so mapped pages and transient allocations
// have headroom. The reference workload includes memory-intensive password
// hashing alongside Kubernetes/Helm reads. This is a soft runtime budget, not
// an allocation or OOM guarantee; an explicit GOMEMLIMIT remains authoritative.
func memoryBudget(raw, explicit string) (int64, error) {
	if raw == "" || explicit != "" {
		return 0, nil
	}
	limit, err := strconv.ParseInt(raw, 10, 64)
	if err != nil || limit <= 0 {
		return 0, fmt.Errorf("PLATFORM_MEMORY_LIMIT_BYTES must be positive bytes")
	}
	return limit / 2, nil
}

func configureMemoryLimit(logger *slog.Logger) error {
	budget, err := memoryBudget(os.Getenv("PLATFORM_MEMORY_LIMIT_BYTES"), os.Getenv("GOMEMLIMIT"))
	if err != nil {
		return err
	}
	if budget > 0 {
		debug.SetMemoryLimit(budget)
		logger.Info("go_memory_limit", "bytes", budget)
	}
	return nil
}
