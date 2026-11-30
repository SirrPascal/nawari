//go:build windows

package main

import (
	"context"
	"net"
	"os/exec"
	"strings"
	"time"
)

func boundedCommand(parent context.Context, name string, arguments ...string) string {
	ctx, cancel := context.WithTimeout(parent, time.Second)
	defer cancel()
	value, err := exec.CommandContext(ctx, name, arguments...).Output()
	if err != nil || len(value) > 64*1024 {
		return ""
	}
	return string(value)
}

func platformNetworkContext(ctx context.Context, c Config, localIP string, _ ...string) NetworkContext {
	result := NetworkContext{
		LocalIP:     localIP,
		WiFiState:   "unknown",
		VPNState:    "unknown",
		SystemProxy: "unknown",
	}

	// 1. Resolve interface from localIP
	wanted := net.ParseIP(localIP)
	interfaces, _ := net.Interfaces()
	for _, item := range interfaces {
		addresses, _ := item.Addrs()
		for _, address := range addresses {
			ip, _, _ := net.ParseCIDR(address.String())
			if ip != nil && ip.Equal(wanted) {
				result.Interface = item.Name
				lowerName := strings.ToLower(item.Name)
				if strings.Contains(lowerName, "wi-fi") || strings.Contains(lowerName, "wireless") || strings.Contains(lowerName, "wlan") {
					result.InterfaceType = "wifi"
				} else if strings.Contains(lowerName, "ethernet") {
					result.InterfaceType = "ethernet"
				} else if strings.Contains(lowerName, "vpn") || strings.Contains(lowerName, "tap") || strings.Contains(lowerName, "wireguard") {
					result.InterfaceType = "vpn"
				} else {
					result.InterfaceType = "physical"
				}
				break
			}
		}
		if result.Interface != "" {
			break
		}
	}

	// 2. Parse default gateway and interface via route.exe
	routeOutput := boundedCommand(ctx, "route.exe", "print", "0.0.0.0")
	if routeOutput != "" {
		gw, ifaceIP := parseWindowsRoutePrint(routeOutput)
		result.Gateway = gw
		if result.Interface == "" && ifaceIP != "" {
			result.Interface = ifaceIP
		}
	}

	// 3. Parse DNS resolvers via netsh.exe
	dnsOutput := boundedCommand(ctx, "netsh.exe", "interface", "ipv4", "show", "dnsservers")
	if dnsOutput != "" {
		result.Resolvers = parseWindowsDNSServers(dnsOutput)
	}

	// 4. Parse Wi-Fi state and SSID via netsh.exe
	wlanOutput := boundedCommand(ctx, "netsh.exe", "wlan", "show", "interfaces")
	if wlanOutput != "" {
		st, hash := parseWindowsWLAN(wlanOutput)
		result.WiFiState = st
		result.WiFiSSIDHash = hash
	}

	// Track unavailable fields
	var unavailable []string
	if result.Gateway == "" {
		unavailable = append(unavailable, "gateway")
	}
	if len(result.Resolvers) == 0 {
		unavailable = append(unavailable, "resolvers")
	}
	if result.WiFiState == "unknown" {
		unavailable = append(unavailable, "wifi")
	}
	unavailable = append(unavailable, "vpn", "system_proxy")
	result.Unavailable = unavailable

	return result
}
