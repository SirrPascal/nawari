package main

import (
	"crypto/sha256"
	"encoding/hex"
	"testing"
)

func TestParseWindowsRoutePrint(t *testing.T) {
	sampleOutput := `
===========================================================================
Interface List
 14...00 15 5d 12 34 56 ......Hyper-V Virtual Ethernet Adapter
  1...........................Software Loopback Interface 1
===========================================================================

IPv4 Route Table
===========================================================================
Active Routes:
Network Destination        Netmask          Gateway       Interface  Metric
          0.0.0.0          0.0.0.0      192.168.1.1    192.168.1.50      25
        127.0.0.0        255.0.0.0         On-link         127.0.0.1    331
        127.0.0.1  255.255.255.255         On-link         127.0.0.1    331
      192.168.1.0    255.255.255.0         On-link      192.168.1.50    281
     192.168.1.50  255.255.255.255         On-link      192.168.1.50    281
===========================================================================
Persistent Routes:
  None
`
	gw, ifaceIP := parseWindowsRoutePrint(sampleOutput)
	if gw != "192.168.1.1" {
		t.Fatalf("expected gateway 192.168.1.1, got %q", gw)
	}
	if ifaceIP != "192.168.1.50" {
		t.Fatalf("expected interface IP 192.168.1.50, got %q", ifaceIP)
	}

	emptyGw, emptyIP := parseWindowsRoutePrint("")
	if emptyGw != "" || emptyIP != "" {
		t.Fatalf("expected empty result for empty input")
	}
}

func TestParseWindowsDNSServers(t *testing.T) {
	sampleOutput := `
Configuration for interface "Wi-Fi"
    DNS servers configured through DHCP:  192.168.1.1
    Register with which suffix:           Primary only

Configuration for interface "vEthernet (Default Switch)"
    Statically Configured DNS Servers:    10.0.0.2
                                          10.0.0.3
                                          8.8.8.8
    Register with which suffix:           Primary only
`
	resolvers := parseWindowsDNSServers(sampleOutput)
	expected := []string{"192.168.1.1", "10.0.0.2", "10.0.0.3", "8.8.8.8"}

	if len(resolvers) != len(expected) {
		t.Fatalf("expected %d resolvers, got %d: %v", len(expected), len(resolvers), resolvers)
	}
	for i, exp := range expected {
		if resolvers[i] != exp {
			t.Errorf("resolver %d: expected %s, got %s", i, exp, resolvers[i])
		}
	}
}

func TestParseWindowsWLAN(t *testing.T) {
	sampleOutput := `
There is 1 interface on the system:

    Name                   : Wi-Fi
    Description            : Intel(R) Wi-Fi 6 AX200 160MHz
    GUID                   : 7a82b991-8840-42f2-895d-2b4a530f7899
    Physical address       : 00:11:22:33:44:55
    Interface type         : Primary
    State                  : connected
    SSID                   : Nawari-Corporate-Secure
    BSSID                  : 00:aa:bb:cc:dd:ee
    Network type           : Infrastructure
    Radio type             : 802.11ax
    Authentication         : WPA2-Enterprise
    Cipher                 : CCMP
    Connection mode        : Auto Connect
    Channel                : 36
    Receive rate (Mbps)    : 1201
    Transmit rate (Mbps)   : 1201
    Signal                 : 98%
`
	state, hash := parseWindowsWLAN(sampleOutput)
	if state != "connected" {
		t.Fatalf("expected state 'connected', got %q", state)
	}

	expectedSSID := "Nawari-Corporate-Secure"
	expectedSum := sha256.Sum256([]byte(expectedSSID))
	expectedHash := hex.EncodeToString(expectedSum[:])
	if hash != expectedHash {
		t.Fatalf("expected hash %q, got %q", expectedHash, hash)
	}

	discOutput := `
    Name                   : Wi-Fi
    State                  : disconnected
`
	stateDisc, hashDisc := parseWindowsWLAN(discOutput)
	if stateDisc != "disconnected" {
		t.Fatalf("expected state 'disconnected', got %q", stateDisc)
	}
	if hashDisc != "" {
		t.Fatalf("expected empty hash when disconnected, got %q", hashDisc)
	}
}
