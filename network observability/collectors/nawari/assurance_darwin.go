//go:build darwin

package main

import (
	"context"
	"os"
	"os/exec"
	"regexp"
	"strconv"
	"time"
)

func collectorCredential(ctx context.Context, c Config) ([]byte, error) {
	if c.TokenKeychain == "" {
		return os.ReadFile(c.TokenFile)
	}
	ctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	return exec.CommandContext(ctx, "/usr/bin/security", "find-generic-password", "-s", c.TokenKeychain, "-w").Output()
}

var echoCounts = regexp.MustCompile(`(\d+) packets transmitted,\s*(\d+) (?:packets )?received`)
var echoSample = regexp.MustCompile(`icmp_seq=(\d+).*?time=([0-9.]+)\s*ms`)

func parseServiceEcho(output, source, destination string) *EchoEvidence {
	result := &EchoEvidence{Status: "not_measured", SourceIP: source, DestinationIP: destination}
	counts := echoCounts.FindStringSubmatch(output)
	if len(counts) == 0 {
		return result
	}
	sent, _ := strconv.Atoi(counts[1])
	received, _ := strconv.Atoi(counts[2])
	if sent < 1 || received > sent {
		return result
	}
	result.Sent, result.Received = sent, received
	loss := float64(sent-received) * 100 / float64(sent)
	result.LossPct = &loss
	if received == 0 {
		result.Status = "unreachable"
		return result
	}
	seen := make(map[string]bool)
	var sum float64
	for _, match := range echoSample.FindAllStringSubmatch(output, -1) {
		if !seen[match[1]] {
			seen[match[1]] = true
			if sample, err := strconv.ParseFloat(match[2], 64); err == nil {
				sum += sample
				result.SamplesMS = append(result.SamplesMS, sample)
			}
		}
	}
	if len(result.SamplesMS) == received {
		average := sum / float64(received)
		result.RTTMS = &average
		result.Status = "measured"
	}
	return result
}
