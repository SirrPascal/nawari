//go:build darwin

package main

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"net"
	"os/exec"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
)

var interfaceMedia = regexp.MustCompile(`(?m)^\s*media:\s*(.+)$`)
var wifiSignalPair = regexp.MustCompile(`(-?[0-9]+) dBm / (-?[0-9]+) dBm`)
var wifiSSIDValue = regexp.MustCompile(`(?m)^\s*SSID\s*:\s*(.+)$`)
var wifiBSSIDValue = regexp.MustCompile(`(?im)^\s*BSSID\s*:\s*((?:[0-9a-f]{2}:){5}[0-9a-f]{2})\s*$`)

var routeValue = regexp.MustCompile(`(?m)^\s*(interface|gateway):\s*(\S+)\s*$`)
var resolverValue = regexp.MustCompile(`(?m)^\s*nameserver\[[0-9]+\]\s*:\s*(\S+)\s*$`)
var wifiDeviceValue = regexp.MustCompile(`(?m)^Hardware Port: Wi-Fi\s*\nDevice:\s*(\S+)\s*$`)
var hardwarePortValue = regexp.MustCompile(`(?ms)^Hardware Port:\s*(.+?)\s*\nDevice:\s*(\S+)\s*$`)

func boundedCommand(parent context.Context, name string, arguments ...string) string {
	ctx, cancel := context.WithTimeout(parent, time.Second)
	defer cancel()
	value, err := exec.CommandContext(ctx, name, arguments...).Output()
	if err != nil || len(value) > 64*1024 {
		return ""
	}
	return string(value)
}

func interfaceKind(name string, hardwarePorts string) string {
	switch {
	case strings.HasPrefix(name, "utun"):
		return "tunnel"
	case strings.HasPrefix(name, "lo"):
		return "loopback"
	}
	for _, match := range hardwarePortValue.FindAllStringSubmatch(hardwarePorts, -1) {
		if match[2] != name {
			continue
		}
		port := strings.ToLower(strings.TrimSpace(match[1]))
		if strings.Contains(port, "wi-fi") || strings.Contains(port, "wifi") {
			return "wifi"
		}
		if strings.Contains(port, "ethernet") || strings.HasSuffix(port, " lan") {
			return "ethernet"
		}
		return "unknown"
	}
	if strings.HasPrefix(name, "en") {
		return "physical"
	}
	return "unknown"
}

func platformNetworkContext(ctx context.Context, _ Config, localIP string, destination ...string) NetworkContext {
	result := NetworkContext{LocalIP: localIP, InterfaceType: "unknown", WiFiState: "unknown", VPNState: "unknown", SystemProxy: "unknown"}
	hardwarePorts := boundedCommand(ctx, "/usr/sbin/networksetup", "-listallhardwareports")
	for _, match := range routeValue.FindAllStringSubmatch(boundedCommand(ctx, "/sbin/route", "-n", "get", "default"), -1) {
		if match[1] == "interface" {
			result.DefaultInterface = match[2]
			result.DefaultInterfaceType = interfaceKind(match[2], hardwarePorts)
		} else {
			result.DefaultGateway = match[2]
		}
	}
	if len(destination) > 0 && net.ParseIP(destination[0]) != nil {
		result.DestinationIP = destination[0]
		args := []string{"-n", "get"}
		if strings.Contains(destination[0], ":") {
			args = append(args, "-inet6")
		}
		var routeInterface, gateway string
		for _, match := range routeValue.FindAllStringSubmatch(boundedCommand(ctx, "/sbin/route", append(args, destination[0])...), -1) {
			if match[1] == "interface" {
				routeInterface = match[2]
			} else {
				gateway = match[2]
			}
		}
		// A route lookup is only attributed to the run when the connected socket's
		// source address belongs to the same interface.
		for _, name := range interfacesForIP(localIP) {
			if name == routeInterface {
				result.Interface, result.Gateway = name, gateway
				result.InterfaceType = interfaceKind(name, hardwarePorts)
				break
			}
		}
	}
	if result.InterfaceType == "ethernet" {
		value := boundedCommand(ctx, "/sbin/ifconfig", result.Interface)
		if match := interfaceMedia.FindStringSubmatch(value); len(match) == 2 {
			result.Media = strings.TrimSpace(match[1])
		}
	}
	dns := boundedCommand(ctx, "/usr/sbin/scutil", "--dns")
	seen := map[string]bool{}
	for _, match := range resolverValue.FindAllStringSubmatch(dns, -1) {
		if ip := net.ParseIP(strings.Trim(match[1], "[]")); ip != nil && !seen[ip.String()] {
			seen[ip.String()] = true
			result.Resolvers = append(result.Resolvers, ip.String())
		}
	}
	sort.Strings(result.Resolvers)

	proxy := boundedCommand(ctx, "/usr/sbin/scutil", "--proxy")
	switch {
	case proxy == "":
		result.SystemProxy = "unknown"
	case strings.Contains(proxy, "Enable : 1"):
		result.SystemProxy = "configured"
	default:
		result.SystemProxy = "not_configured"
	}
	vpn := boundedCommand(ctx, "/usr/sbin/scutil", "--nc", "list")
	switch {
	case vpn == "":
		result.VPNState = "unknown"
	case strings.Contains(vpn, "(Connected)"):
		result.VPNState = "connected"
	default:
		result.VPNState = "disconnected"
	}
	interfaces, _ := net.Interfaces()
	for _, item := range interfaces {
		if item.Flags&net.FlagUp != 0 {
			result.ActiveInterfaces = append(result.ActiveInterfaces, item.Name)
		}
		if strings.HasPrefix(item.Name, "utun") && item.Flags&net.FlagUp != 0 {
			result.VPNInterfaces = append(result.VPNInterfaces, item.Name)
		}
	}
	sort.Strings(result.VPNInterfaces)

	wifiDevice := ""
	if match := wifiDeviceValue.FindStringSubmatch(hardwarePorts); len(match) == 2 {
		wifiDevice = match[1]
	}
	if wifiDevice != "" {
		readWiFiContext(ctx, wifiDevice, &result)
	}
	if result.InterfaceType == "tunnel" && result.VPNState != "connected" {
		result.VPNState = "tunnel_observed"
	}
	if result.Interface == "" {
		result.Unavailable = append(result.Unavailable, "destination_route")
	}
	if len(result.Resolvers) == 0 {
		result.Unavailable = append(result.Unavailable, "resolvers")
	}
	if result.WiFiState == "unknown" {
		result.Unavailable = append(result.Unavailable, "wifi")
	}
	if result.VPNState == "unknown" {
		result.Unavailable = append(result.Unavailable, "vpn")
	}
	if result.SystemProxy == "unknown" {
		result.Unavailable = append(result.Unavailable, "system_proxy")
	}
	return result
}

func interfacesForIP(value string) []string {
	wanted := net.ParseIP(value)
	var result []string
	interfaces, _ := net.Interfaces()
	for _, item := range interfaces {
		addresses, _ := item.Addrs()
		for _, address := range addresses {
			ip, _, _ := net.ParseCIDR(address.String())
			if ip != nil && ip.Equal(wanted) {
				result = append(result, item.Name)
			}
		}
	}
	return result
}

func readWiFiContext(ctx context.Context, name string, result *NetworkContext) {
	summary := boundedCommand(ctx, "/usr/sbin/ipconfig", "getsummary", name)
	if match := wifiSSIDValue.FindStringSubmatch(summary); len(match) == 2 {
		result.WiFiSSID = visibleSSID(match[1])
		result.WiFiState = "connected"
	} else if strings.Contains(summary, "LinkStatusActive : FALSE") {
		result.WiFiState = "disconnected"
	}
	if match := wifiBSSIDValue.FindStringSubmatch(summary); len(match) == 2 {
		if address, err := net.ParseMAC(match[1]); err == nil && address.String() != "00:00:00:00:00:00" {
			result.WiFiBSSID = address.String()
		}
	}
	if result.WiFiState == "connected" {
		ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
		defer cancel()
		output, _ := exec.CommandContext(ctx, "/usr/sbin/system_profiler", "SPAirPortDataType", "-json").Output()
		var data struct {
			AirPort []struct {
				Interfaces []struct {
					Name    string `json:"_name"`
					Current struct {
						SSID    string   `json:"_name"`
						Signal  string   `json:"spairport_signal_noise"`
						Channel string   `json:"spairport_network_channel"`
						PHY     string   `json:"spairport_network_phymode"`
						Rate    *float64 `json:"spairport_network_rate"`
					} `json:"spairport_current_network_information"`
				} `json:"spairport_airport_interfaces"`
			} `json:"SPAirPortDataType"`
		}
		if len(output) < 128*1024 && json.Unmarshal(output, &data) == nil {
			for _, radio := range data.AirPort {
				for _, item := range radio.Interfaces {
					if item.Name == name {
						if result.WiFiSSID == "" {
							result.WiFiSSID = visibleSSID(item.Current.SSID)
						}
						if signal := wifiSignalPair.FindStringSubmatch(item.Current.Signal); len(signal) == 3 {
							rssi, _ := strconv.Atoi(signal[1])
							noise, _ := strconv.Atoi(signal[2])
							result.WiFiSignal, result.WiFiNoise = &rssi, &noise
						}
						result.WiFiChannel, result.WiFiPHY, result.WiFiRate = item.Current.Channel, item.Current.PHY, item.Current.Rate
					}
				}
			}
		}
	}
	if result.WiFiSSID == "" && result.WiFiState == "connected" {
		result.WiFiState = "permission_required"
	} else if result.WiFiSSID != "" {
		digest := sha256.Sum256([]byte(result.WiFiSSID))
		result.WiFiSSIDHash = hex.EncodeToString(digest[:8])
	}
}

func visibleSSID(value string) string {
	value = strings.TrimSpace(value)
	switch strings.ToLower(value) {
	case "<redacted>", "<hidden>", "redacted", "(null)", "<none>", "unknown":
		return ""
	}
	return value
}

func defaultInterface(ctx context.Context) string {
	for _, match := range routeValue.FindAllStringSubmatch(boundedCommand(ctx, "/sbin/route", "-n", "get", "default"), -1) {
		if match[1] == "interface" {
			return match[2]
		}
	}
	return ""
}
