package main

import (
	"context"
	"os"
	"path/filepath"
)

type NetworkContext struct {
	Interface            string   `json:"interface,omitempty"`
	InterfaceType        string   `json:"interface_type,omitempty"`
	DefaultInterface     string   `json:"default_interface,omitempty"`
	DefaultInterfaceType string   `json:"default_interface_type,omitempty"`
	DefaultGateway       string   `json:"default_gateway,omitempty"`
	LocalIP              string   `json:"local_ip,omitempty"`
	Gateway              string   `json:"gateway,omitempty"`
	Resolvers            []string `json:"resolvers,omitempty"`
	WiFiState            string   `json:"wifi_state,omitempty"`
	WiFiSSIDHash         string   `json:"-"`
	WiFiSSID             string   `json:"wifi_ssid,omitempty"`
	WiFiBSSID            string   `json:"wifi_bssid,omitempty"`
	Media                string   `json:"media,omitempty"`
	VPNState             string   `json:"vpn_state,omitempty"`
	VPNInterfaces        []string `json:"vpn_interfaces,omitempty"`
	ActiveInterfaces     []string `json:"active_interfaces,omitempty"`
	WiFiSignal           *int     `json:"wifi_signal_dbm,omitempty"`
	WiFiNoise            *int     `json:"wifi_noise_dbm,omitempty"`
	WiFiChannel          string   `json:"wifi_channel,omitempty"`
	WiFiPHY              string   `json:"wifi_phy,omitempty"`
	WiFiRate             *float64 `json:"wifi_transmit_mbps,omitempty"`
	DestinationIP        string   `json:"-"`
	DefaultRouteChanged  bool     `json:"default_route_changed,omitempty"`
	SystemProxy          string   `json:"system_proxy,omitempty"`
	Unavailable          []string `json:"unavailable,omitempty"`
}

type EchoEvidence struct {
	Status        string    `json:"status"`
	SourceIP      string    `json:"source_ip,omitempty"`
	DestinationIP string    `json:"destination_ip"`
	SamplesMS     []float64 `json:"samples_ms,omitempty"`
	Sent          int       `json:"sent,omitempty"`
	Received      int       `json:"received"`
	RTTMS         *float64  `json:"rtt_ms"`
	LossPct       *float64  `json:"loss_pct"`
}

func defaultConfigPath() string {
	if value := os.Getenv("NAWARI_COLLECTOR_CONFIG"); value != "" {
		return value
	}
	if directory := os.Getenv("NETDATA_USER_CONFIG_DIR"); directory != "" {
		return filepath.Join(directory, "nawari-collector.json")
	}
	return ""
}

func collectNetworkContext(ctx context.Context, c Config, localIP string, destination ...string) NetworkContext {
	return platformNetworkContext(ctx, c, localIP, destination...)
}
