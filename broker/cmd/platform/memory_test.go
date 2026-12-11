package main

import "testing"

func TestContainerMemoryBudgetAndExplicitOverride(t *testing.T) {
	for _, test := range []struct {
		raw, explicit string
		want          int64
		invalid       bool
	}{
		{"", "", 0, false}, {"268435456", "", 134217728, false},
		{"536870912", "", 268435456, false},
		{"268435456", "160MiB", 0, false},
		{"0", "", 0, true}, {"-1", "", 0, true}, {"256Mi", "", 0, true},
	} {
		got, err := memoryBudget(test.raw, test.explicit)
		if got != test.want || (err != nil) != test.invalid {
			t.Fatalf("budget(%q,%q)=%d,%v", test.raw, test.explicit, got, err)
		}
	}
}
