package store

import (
	"context"
	"time"

	"k8s-internal-platform/broker/internal/platform"
)

// WithOperationObserver returns a store that reports completed operations
// after commit. Metrics are never part of a write transaction.
func (s *Store) WithOperationObserver(fn func(platform.OperationType, platform.OperationState, time.Duration)) *Store {
	return &Store{db: s.db, observe: fn}
}

// Read these columns alongside the existing transaction's operation lookup.
// A replayed terminal transition must not produce a second observation.
type operationStart struct {
	action  platform.OperationType
	state   platform.OperationState
	created string
}

func (s *Store) completed(start operationStart, outcome platform.OperationState, ended string) {
	if s.observe == nil || start.state == "" || start.state.IsTerminal() || !outcome.IsTerminal() {
		return
	}
	created, finished := parseTime(start.created), parseTime(ended)
	if created.IsZero() || finished.IsZero() {
		return
	}
	s.observe(start.action, outcome, max(finished.Sub(created), 0))
}

// ActiveOperationCounts uses operations_state_idx. Only current work is read,
// so a scrape does not walk completed operations or load their payloads.
func (s *Store) ActiveOperationCounts(ctx context.Context) (map[platform.OperationState]int64, error) {
	rows, err := s.db.sql.QueryContext(ctx, `SELECT state, COUNT(*) FROM operations
		WHERE state IN ('queued', 'running', 'recovering', 'needs_attention') GROUP BY state`)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	counts := make(map[platform.OperationState]int64, 4)
	for rows.Next() {
		var state platform.OperationState
		var count int64
		if err := rows.Scan(&state, &count); err != nil {
			return nil, err
		}
		counts[state] = count
	}
	return counts, rows.Err()
}
