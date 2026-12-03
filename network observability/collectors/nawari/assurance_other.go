//go:build !darwin

package main

import (
	"context"
	"os"
)

func collectorCredential(_ context.Context, c Config) ([]byte, error) {
	return os.ReadFile(c.TokenFile)
}

func defaultInterface(_ context.Context) string {
	return ""
}
