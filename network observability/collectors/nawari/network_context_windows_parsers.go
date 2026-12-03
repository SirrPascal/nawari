package main

import (
	"crypto/sha256"
	"encoding/hex"
	"net"
	"regexp"
	"strings"
)

var (
	route0Pattern    = regexp.MustCompile(`(?m)^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\S+)\s+(\S+)\s+(\d+)`)
	netshDNSPattern  = regexp.MustCompile(`(?i)(?:DNS servers configured through DHCP|Statically Configured DNS Servers|DNS Servers[\s.]*):\s*(\S+)`)
	wlanStatePattern = regexp.MustCompile(`(?i)^\s*State\s*:\s*(\S+)`)
	wlanSSIDPattern  = regexp.MustCompile(`(?i)^\s*SSID\s*:\s*(.+)$`)
)

// parseWindowsRoutePrint extracts the default gateway and interface IP from "route print 0.0.0.0".
func parseWindowsRoutePrint(output string) (gateway string, ifaceIP string) {
	matches := route0Pattern.FindAllStringSubmatch(output, -1)
	if len(matches) == 0 {
		return "", ""
	}
	for _, m := range matches {
		gw := m[1]
		ip := m[2]
		if gw == "On-link" {
			gw = ip
		}
		// Validate that gateway is a valid IP
		if net.ParseIP(gw) != nil {
			if gateway == "" {
				gateway = gw
				ifaceIP = ip
			}
		}
	}
	return gateway, ifaceIP
}

// parseWindowsDNSServers parses DNS resolver IPs from "netsh interface ipv4 show dnsservers" or "ipconfig /all".
func parseWindowsDNSServers(output string) []string {
	var resolvers []string
	seen := make(map[string]bool)

	lines := strings.Split(output, "\n")
	collecting := false

	for _, line := range lines {
		trimmed := strings.TrimSpace(line)
		if trimmed == "" {
			collecting = false
			continue
		}

		if match := netshDNSPattern.FindStringSubmatch(line); len(match) > 1 {
			ipStr := strings.TrimSpace(match[1])
			if ip := net.ParseIP(ipStr); ip != nil && !seen[ipStr] {
				seen[ipStr] = true
				resolvers = append(resolvers, ipStr)
			}
			collecting = true
			continue
		}

		// Subsequent lines in netsh may list additional DNS servers indented with just the IP
		if collecting {
			tokens := strings.Fields(trimmed)
			if len(tokens) == 1 {
				ipStr := tokens[0]
				if ip := net.ParseIP(ipStr); ip != nil && !seen[ipStr] {
					seen[ipStr] = true
					resolvers = append(resolvers, ipStr)
					continue
				}
			}
			// If not a standalone IP, stop collecting for this section
			if !strings.HasPrefix(line, " ") && !strings.HasPrefix(line, "\t") {
				collecting = false
			}
		}
	}

	return resolvers
}

// parseWindowsWLAN extracts Wi-Fi connection state and SHA-256 hashed SSID from "netsh wlan show interfaces".
func parseWindowsWLAN(output string) (state string, ssidHash string) {
	state = "disconnected"
	var rawSSID string

	lines := strings.Split(output, "\n")
	for _, line := range lines {
		if m := wlanStatePattern.FindStringSubmatch(line); len(m) > 1 {
			st := strings.ToLower(strings.TrimSpace(m[1]))
			if st == "connected" {
				state = "connected"
			} else if st == "disconnected" {
				state = "disconnected"
			} else {
				state = st
			}
		}
		if m := wlanSSIDPattern.FindStringSubmatch(line); len(m) > 1 {
			// Ignore "BSSID"
			if !strings.HasPrefix(strings.TrimSpace(strings.ToUpper(line)), "BSSID") {
				val := strings.TrimSpace(m[1])
				if val != "" && val != "none" {
					rawSSID = val
				}
			}
		}
	}

	if rawSSID != "" {
		hash := sha256.Sum256([]byte(rawSSID))
		ssidHash = hex.EncodeToString(hash[:])
	}

	return state, ssidHash
}
