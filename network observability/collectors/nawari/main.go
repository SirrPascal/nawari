// SPDX-License-Identifier: GPL-3.0-or-later
// nawari.plugin is a compiled plugins.d collector managed by the Netdata lifecycle.
package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/tls"
	"crypto/x509"
	"encoding/hex"
	"encoding/json"
	"errors"
	"flag"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/signal"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"syscall"
	"time"
)

var collectorVersion = "development"

const maxQueueBytes = 8 * 1024 * 1024
const maxQueueAge = 24 * time.Hour

var idPattern = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$`)

type Config struct {
	EnrollmentID                   string `json:"enrollment_id"`
	ProducerID                     string `json:"producer_id"`
	ObservationPointID             string `json:"observation_point_id"`
	ServiceID                      string `json:"service_id"`
	OperationID                    string `json:"operation_id"`
	ConfigVersion                  string `json:"config_version"`
	ExecutionContext               string `json:"execution_context"`
	Method                         string `json:"method"`
	URL                            string `json:"url"`
	Intake                         string `json:"intake"`
	TokenKeychain                  string `json:"token_keychain_service"`
	TokenFile                      string `json:"token_file"`
	CAFile                         string `json:"ca_file"`
	QueueDir                       string `json:"queue_dir"`
	IntervalMS                     int    `json:"interval_ms"`
	JitterMS                       int    `json:"jitter_ms"`
	TimeoutMS                      int    `json:"timeout_ms"`
	ExpectedStatuses               []int  `json:"expected_statuses"`
	Fixture                        bool   `json:"fixture"`
	StructuredEvidence             bool   `json:"structured_evidence_enabled"`
	DNSTestName                    string `json:"dns_test_name"`
	ServiceICMP                    bool   `json:"service_icmp_enabled"`
	ICMPTarget                     string `json:"icmp_target"`
	PathEnabled                    bool   `json:"path_enabled"`
	PathIntervalMS                 int    `json:"path_interval_ms"`
	PathMaxHops                    int    `json:"path_max_hops"`
	ApplicationDiscoveryEnabled    bool   `json:"application_discovery_enabled"`
	ApplicationDiscoveryIntervalMS int    `json:"application_discovery_interval_ms"`
	ApplicationDiscoveryMaxApps    int    `json:"application_discovery_max_apps"`
	DNSObservationPath             string `json:"dns_observation_path"`
	DNSSlowThresholdMS             int    `json:"dns_slow_threshold_ms"`
}

func (c Config) validate() error {
	if c.Method != "" && c.Method != http.MethodGet && c.Method != http.MethodHead {
		return errors.New("unsupported probe method")
	}
	for _, value := range []string{c.EnrollmentID, c.ProducerID, c.ObservationPointID, c.ServiceID, c.OperationID, c.ConfigVersion} {
		if !idPattern.MatchString(value) {
			return errors.New("invalid configured identity")
		}
	}
	if c.IntervalMS < 1000 || c.IntervalMS > 3600000 || c.TimeoutMS < 100 || c.TimeoutMS > 30000 || c.TimeoutMS > c.IntervalMS || c.JitterMS < 0 || c.JitterMS > c.IntervalMS {
		return errors.New("invalid request budget")
	}
	if len(c.ExpectedStatuses) == 0 {
		return errors.New("expected statuses required")
	}
	for _, status := range c.ExpectedStatuses {
		if status < 100 || status > 599 {
			return errors.New("invalid expected status")
		}
	}
	for _, target := range []string{c.DNSTestName, c.ICMPTarget} {
		if target != "" && !validProbeHost(target) {
			return errors.New("invalid diagnostic target")
		}
	}
	if c.PathEnabled && (c.PathIntervalMS < 300000 || c.PathIntervalMS > 86400000 || c.PathMaxHops < 1 || c.PathMaxHops > 16) {
		return errors.New("invalid bounded path policy")
	}
	if c.ApplicationDiscoveryEnabled && (c.ApplicationDiscoveryIntervalMS < 60000 || c.ApplicationDiscoveryIntervalMS > 900000 || c.ApplicationDiscoveryMaxApps < 1 || c.ApplicationDiscoveryMaxApps > 16) {
		return errors.New("invalid application discovery policy")
	}
	if c.DNSObservationPath != "" && (len(c.DNSObservationPath) > 1024 || c.DNSSlowThresholdMS < 1 || c.DNSSlowThresholdMS > 30000) {
		return errors.New("invalid DNS observation policy")
	}
	destinations := []string{c.URL}
	if c.StructuredEvidence {
		if c.Intake == "" || (c.TokenFile == "") == (c.TokenKeychain == "") || c.QueueDir == "" {
			return errors.New("structured evidence configuration incomplete")
		}
		destinations = append(destinations, c.Intake)
	}
	for _, raw := range destinations {
		u, err := url.Parse(raw)
		if err != nil || u.Hostname() == "" || u.User != nil || u.Fragment != "" {
			return errors.New("invalid destination")
		}
		if c.Fixture {
			ip := net.ParseIP(u.Hostname())
			if u.Scheme != "http" || ip == nil || !ip.IsLoopback() {
				return errors.New("fixtures require literal loopback HTTP destinations")
			}
		} else if u.Scheme != "https" {
			return errors.New("managed destinations require verified HTTPS")
		}
	}
	if c.ExecutionContext != "system" && !(c.Fixture && c.ExecutionContext == "fixture") {
		return errors.New("unsupported execution context")
	}
	return nil
}

type Phase struct {
	State      string   `json:"state"`
	DurationMS *float64 `json:"duration_ms"`
}

type Result struct {
	TestResult    string           `json:"test_result"`
	TotalMS       float64          `json:"total_ms"`
	Phases        map[string]Phase `json:"phases"`
	HTTPStatus    int              `json:"http_status,omitempty"`
	ProxyMode     string           `json:"proxy_mode"`
	DestinationIP string           `json:"destination_ip,omitempty"`
	Method        string           `json:"method,omitempty"`
	FQDN          string           `json:"fqdn,omitempty"`
	Network       *NetworkContext  `json:"network,omitempty"`
	ICMP          *EchoEvidence    `json:"icmp,omitempty"`
	LocalIP       string           `json:"local_ip,omitempty"`
	BodyBytes     int64            `json:"body_bytes"`
	CertDays      *int             `json:"certificate_days_remaining,omitempty"`
}

func validProbeHost(value string) bool {
	if net.ParseIP(value) != nil {
		return true
	}
	return idPattern.MatchString(value) && !strings.ContainsAny(value, "/:@")
}

func milliseconds(duration time.Duration) float64 {
	return float64(duration.Microseconds()) / 1000
}

// Each operation uses a fresh direct connection, no redirects and a bounded body.
// TTFB is measured from request start. Phase times can overlap and must not be summed.
func record(c Config, result Result, observed time.Time) map[string]any {
	identifier := randomID()
	return map[string]any{"schema_version": "1", "payload_type": "service_test", "record_id": identifier,
		"producer_id": c.ProducerID, "enrollment_id": c.EnrollmentID, "observation_point_id": c.ObservationPointID,
		"observed_at": observed.UTC().Format(time.RFC3339Nano), "config_version": c.ConfigVersion,
		"service_id": c.ServiceID, "operation_id": c.OperationID, "run_id": identifier,
		"execution_context": c.ExecutionContext, "collection_interval_ms": c.IntervalMS,
		"collection_outcome": "complete", "collector_version": collectorVersion, "payload": result}
}

func contextRecord(c Config, observed time.Time, snapshot NetworkContext) map[string]any {
	identifier := randomID()
	outcome := "complete"
	if len(snapshot.Unavailable) > 0 {
		outcome = "partial"
	}
	payload := map[string]any{
		"context_kind":           "system_network",
		"effective_from":         observed.UTC().Format(time.RFC3339Nano),
		"effective_until":        observed.Add(max(time.Duration(c.IntervalMS*2)*time.Millisecond, time.Minute)).UTC().Format(time.RFC3339Nano),
		"interface":              snapshot.Interface,
		"interface_type":         snapshot.InterfaceType,
		"default_interface":      snapshot.DefaultInterface,
		"default_interface_type": snapshot.DefaultInterfaceType,
		"local_ip":               snapshot.LocalIP,
		"gateway":                snapshot.Gateway,
		"resolvers":              snapshot.Resolvers,
		"wifi_state":             snapshot.WiFiState,
		"wifi_ssid_hash":         snapshot.WiFiSSIDHash,
		"wifi_ssid":              snapshot.WiFiSSID,
		"wifi_bssid":             snapshot.WiFiBSSID,
		"media":                  snapshot.Media,
		"wifi_signal_dbm":        snapshot.WiFiSignal,
		"wifi_noise_dbm":         snapshot.WiFiNoise,
		"wifi_channel":           snapshot.WiFiChannel,
		"wifi_phy":               snapshot.WiFiPHY,
		"wifi_transmit_mbps":     snapshot.WiFiRate,
		"active_interfaces":      snapshot.ActiveInterfaces,
		"default_gateway":        snapshot.DefaultGateway,
		"vpn_state":              snapshot.VPNState,
		"vpn_interfaces":         snapshot.VPNInterfaces,
		"system_proxy":           snapshot.SystemProxy,
		"probe_proxy_mode":       "direct",
		"unavailable":            snapshot.Unavailable,
	}
	return map[string]any{"schema_version": "1", "payload_type": "network_context", "record_id": identifier,
		"producer_id": c.ProducerID, "enrollment_id": c.EnrollmentID, "observation_point_id": c.ObservationPointID,
		"observed_at": observed.UTC().Format(time.RFC3339Nano), "config_version": c.ConfigVersion,
		"collection_outcome": outcome, "collector_version": collectorVersion, "payload": payload}
}

func randomID() string {
	var data [16]byte
	if _, err := rand.Read(data[:]); err != nil {
		panic("cryptographic random source unavailable")
	}
	return hex.EncodeToString(data[:])
}

type queued struct {
	Created time.Time      `json:"created"`
	Record  map[string]any `json:"record"`
}

func enqueue(directory string, value map[string]any, now time.Time) error {
	if err := os.MkdirAll(directory, 0700); err != nil {
		return err
	}
	content, err := json.Marshal(queued{Created: now, Record: value})
	if err != nil {
		return err
	}
	files, err := filepath.Glob(filepath.Join(directory, "*.json"))
	if err != nil {
		return err
	}
	total := int64(len(content))
	for _, file := range files {
		info, err := os.Stat(file)
		if err != nil {
			return err
		}
		total += info.Size()
	}
	if total > maxQueueBytes {
		return errors.New("queue byte budget reached")
	}
	temporary, err := os.CreateTemp(directory, ".pending-")
	if err != nil {
		return err
	}
	defer os.Remove(temporary.Name())
	_, err = temporary.Write(content)
	if err == nil {
		err = temporary.Sync()
	}
	closeErr := temporary.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(temporary.Name(), filepath.Join(directory, value["record_id"].(string)+".json"))
}

func drain(ctx context.Context, c Config, client *http.Client, now time.Time) (int, int) {
	files, _ := filepath.Glob(filepath.Join(c.QueueDir, "*.json"))
	sort.Strings(files)
	delivered, dropped := 0, 0
	type candidate struct {
		file   string
		record map[string]any
	}
	var batch []candidate
	batchBytes := 0
	for _, file := range files {
		content, err := os.ReadFile(file)
		var item queued
		if err != nil || len(content) > 32768 || json.Unmarshal(content, &item) != nil || now.Before(item.Created) || now.Sub(item.Created) >= maxQueueAge {
			os.Remove(file)
			dropped++
			continue
		}
		if len(batch) < 8 && batchBytes+len(content) <= 200*1024 {
			batch = append(batch, candidate{file: file, record: item.Record})
			batchBytes += len(content)
		}
	}
	if len(batch) == 0 {
		return delivered, dropped
	}
	token, err := collectorCredential(ctx, c)
	if err != nil {
		return delivered, dropped
	}
	records := make([]map[string]any, 0, len(batch))
	byID := make(map[string]string, len(batch))
	for _, item := range batch {
		identifier, ok := item.record["record_id"].(string)
		if !ok {
			continue
		}
		records = append(records, item.record)
		byID[identifier] = item.file
	}
	payload, _ := json.Marshal(records)
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, c.Intake, bytes.NewReader(payload))
	if err != nil {
		return delivered, dropped
	}
	request.Header.Set("Authorization", "Bearer "+strings.TrimSpace(string(token)))
	request.Header.Set("Content-Type", "application/json")
	response, err := client.Do(request)
	if err != nil {
		return delivered, dropped
	}
	var answer struct {
		Results []struct {
			RecordID string `json:"record_id"`
			Status   string `json:"status"`
		} `json:"results"`
	}
	err = json.NewDecoder(io.LimitReader(response.Body, 32768)).Decode(&answer)
	response.Body.Close()
	if response.StatusCode != 200 || err != nil || len(answer.Results) != len(records) {
		return delivered, dropped
	}
	for _, receipt := range answer.Results {
		file, exists := byID[receipt.RecordID]
		if !exists {
			return delivered, dropped
		}
		switch receipt.Status {
		case "accepted", "duplicate":
			os.Remove(file)
			delivered++
		case "expired", "invalid", "conflict", "unauthorized":
			os.Remove(file)
			dropped++
		case "retryable":
		default:
			return delivered, dropped
		}
		delete(byID, receipt.RecordID)
	}
	return delivered, dropped
}

func interfaceValue(value, expected string) string {
	if value == "unknown" || value == "" || value == "physical" {
		return ""
	}
	if value == expected {
		return "1"
	}
	return "0"
}

func passiveMain(configPath string, once, contextOnly bool) {
	content, err := os.ReadFile(configPath)
	var c Config
	if err != nil || len(content) > 16384 || json.Unmarshal(content, &c) != nil {
		fmt.Fprintln(os.Stderr, "invalid passive collector configuration")
		os.Exit(1)
	}
	if !contextOnly {
		if err := c.validate(); err != nil {
			fmt.Fprintln(os.Stderr, "invalid approved passive collector policy")
			os.Exit(1)
		}
	}
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer cancel()
	client := &http.Client{Timeout: 5 * time.Second, Transport: &http.Transport{TLSClientConfig: &tls.Config{MinVersion: tls.VersionTLS12}}}
	if c.CAFile != "" {
		pem, err := os.ReadFile(c.CAFile)
		pool, _ := x509.SystemCertPool()
		if pool == nil {
			pool = x509.NewCertPool()
		}
		if err != nil || !pool.AppendCertsFromPEM(pem) {
			os.Exit(1)
		}
		client.Transport.(*http.Transport).TLSClientConfig.RootCAs = pool
	}
	if !contextOnly {
		fmt.Fprintln(os.Stdout, "CHART nawari.passive_context '' 'Passive endpoint context' 'state' 'network' 'nawari.passive_context' line 10100 60")
		fmt.Fprintln(os.Stdout, "DIMENSION wifi '' absolute 1 1")
		fmt.Fprintln(os.Stdout, "DIMENSION ethernet '' absolute 1 1")
	}
	var lastApplications time.Time
	for {
		observed := time.Now()
		snapshot := collectNetworkContext(ctx, c, "")
		if contextOnly {
			_ = json.NewEncoder(os.Stdout).Encode(snapshot)
			return
		}
		fmt.Fprintf(os.Stdout, "BEGIN nawari.passive_context\nSET wifi = %s\nSET ethernet = %s\nEND\n", interfaceValue(snapshot.DefaultInterfaceType, "wifi"), interfaceValue(snapshot.DefaultInterfaceType, "ethernet"))
		if c.ApplicationDiscoveryEnabled && observed.Sub(lastApplications) >= time.Duration(c.ApplicationDiscoveryIntervalMS)*time.Millisecond {
			applications := discoverApplications(ctx, c, snapshot)
			if err := writeApplicationCatalog(filepath.Join(filepath.Dir(configPath), "nawari-application-catalog.json"), applications); err != nil {
				fmt.Fprintln(os.Stderr, "passive application catalog write failed")
			}
			lastApplications = observed
		}
		if c.StructuredEvidence {
			if c.Intake == "" || c.QueueDir == "" || (c.TokenFile == "") == (c.TokenKeychain == "") {
				os.Exit(1)
			}
			if err := enqueue(c.QueueDir, contextRecord(c, observed, snapshot), observed); err != nil {
				fmt.Fprintln(os.Stderr, "passive context queue admission failed")
			}
			_, _ = drain(ctx, c, client, observed)
		}
		if once {
			return
		}
		delay := max(30000, c.IntervalMS)
		select {
		case <-ctx.Done():
			return
		case <-time.After(time.Duration(delay) * time.Millisecond):
		}
	}
}

func main() {
	configPath := flag.String("config", defaultConfigPath(), "approved configuration path")
	version := flag.Bool("version", false, "display collector version")
	once := flag.Bool("once", false, "collect once for isolated validation")
	contextOnly := flag.Bool("context-json", false, "emit passive connection context")
	flag.Parse()
	if *version {
		fmt.Println(collectorVersion)
		return
	}
	// Netdata passes an update interval as the first positional argument. The manifest owns the request budget.
	if *configPath == "" {
		fmt.Fprintln(os.Stderr, "approved collector configuration required")
		os.Exit(1)
	}
	passiveMain(*configPath, *once, *contextOnly)
	return
}
