package main

import (
	"bytes"
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func testConfig(target string) Config {
	return Config{EnrollmentID: "endpoint", ProducerID: "nawari-plugin", ObservationPointID: "endpoint",
		ServiceID: "portal", OperationID: "page", ConfigVersion: "v1", ExecutionContext: "fixture",
		URL: target, Intake: "http://127.0.0.1:18090/api/v1/evidence", TokenFile: "token", QueueDir: "queue", IntervalMS: 15000,
		TimeoutMS: 1000, ExpectedStatuses: []int{200}, Fixture: true, StructuredEvidence: true}
}

func TestMetricsOnlyConfigurationDoesNotRequireIntake(t *testing.T) {
	c := testConfig("http://127.0.0.1/")
	c.StructuredEvidence = false
	c.Intake = ""
	c.TokenFile = ""
	c.QueueDir = ""
	if err := c.validate(); err != nil {
		t.Fatal(err)
	}
}

func TestDNSObservationPolicyRequiresProtectedPathAndThreshold(t *testing.T) {
	c := testConfig("http://127.0.0.1/")
	c.StructuredEvidence = false
	c.DNSObservationPath = filepath.Join(t.TempDir(), "dns.ndjson")
	if c.validate() == nil {
		t.Fatal("DNS observation path accepted without threshold")
	}
	c.DNSSlowThresholdMS = 1000
	if err := c.validate(); err != nil {
		t.Fatal(err)
	}
}

func TestDNSCorrelationPreservesUncertaintyAndClassifiesFailures(t *testing.T) {
	now := time.Now().UTC()
	apps := []ApplicationObservation{{Process: "Browser", DestinationIPs: []string{"192.0.2.10"}}}
	services := correlateServices(apps, []DNSObservation{
		{Domain: "portal.example", Addresses: []string{"192.0.2.10"}, ObservedAt: now, DurationMS: 1500, Status: "success"},
		{Domain: "dns.example", ObservedAt: now, Status: "SERVFAIL"},
	}, now, 1000)
	if len(services) != 2 || services[0].Classification != "critical" {
		t.Fatalf("unexpected services: %+v", services)
	}
	if services[1].Classification != "degraded" || services[1].Confidence != "probable" || services[1].Application != "Browser" {
		t.Fatalf("unexpected correlation: %+v", services[1])
	}
}

func TestDNSCorrelationMarksSharedAddressUnresolved(t *testing.T) {
	now := time.Now().UTC()
	apps := []ApplicationObservation{{Process: "Browser", DestinationIPs: []string{"2001:db8::10"}}}
	services := correlateServices(apps, []DNSObservation{
		{Domain: "cdn-a.example", Addresses: []string{"2001:db8::10"}, ObservedAt: now, Status: "success"},
		{Domain: "cdn-b.example", Addresses: []string{"2001:db8::10"}, ObservedAt: now, Status: "success"},
	}, now, 1000)
	for _, service := range services {
		if service.Confidence != "unresolved" {
			t.Fatalf("shared address was attributed: %+v", service)
		}
	}
}

func TestStructuredEvidenceRequiresSeparateSecurityConfiguration(t *testing.T) {
	c := testConfig("http://127.0.0.1/")
	c.Intake = ""
	if err := c.validate(); err == nil {
		t.Fatal("structured evidence accepted without intake configuration")
	}
}

func TestDurableQueueReceiptsExpiryAndAmbiguity(t *testing.T) {
	for _, status := range []string{"accepted", "duplicate", "invalid", "conflict", "retryable"} {
		t.Run(status, func(t *testing.T) {
			dir := t.TempDir()
			c := testConfig("http://127.0.0.1/")
			c.QueueDir = dir
			c.TokenFile = filepath.Join(t.TempDir(), "token")
			os.WriteFile(c.TokenFile, []byte(strings.Repeat("t", 36)), 0600)
			var received string
			server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
				var batch []map[string]any
				json.NewDecoder(r.Body).Decode(&batch)
				received = batch[0]["record_id"].(string)
				json.NewEncoder(w).Encode(map[string]any{"results": []map[string]string{{"record_id": received, "status": status}}})
			}))
			defer server.Close()
			c.Intake = server.URL
			now := time.Now()
			value := record(c, Result{}, now)
			if err := enqueue(dir, value, now); err != nil {
				t.Fatal(err)
			}
			drain(context.Background(), c, server.Client(), now)
			files, _ := filepath.Glob(filepath.Join(dir, "*.json"))
			if (len(files) == 1) != (status == "retryable") {
				t.Fatal(status, len(files))
			}
			if status == "retryable" {
				drain(context.Background(), c, server.Client(), now)
				if received != value["record_id"] {
					t.Fatal("ID changed")
				}
			}
			if err := enqueue(dir, record(c, Result{}, now), now.Add(-25*time.Hour)); err != nil {
				t.Fatal(err)
			}
			_, dropped := drain(context.Background(), c, server.Client(), now)
			if dropped < 1 {
				t.Fatal("expired copy retained")
			}
		})
	}
}

func TestFixtureDestinationBoundary(t *testing.T) {
	c := testConfig("https://example.com/")
	if c.validate() == nil {
		t.Fatal("external fixture allowed")
	}
	c = testConfig("http://127.0.0.1/")
	if err := c.validate(); err != nil {
		t.Fatal(err)
	}
	c.ExecutionContext = "employee"
	if c.validate() == nil {
		t.Fatal("unsupported session claimed")
	}
}

func TestContextRecordPreservesUnavailableState(t *testing.T) {
	c := testConfig("http://127.0.0.1/")
	observed := time.Now()
	value := contextRecord(c, observed, NetworkContext{Interface: "lo0", InterfaceType: "loopback", LocalIP: "127.0.0.1",
		Resolvers: []string{"127.0.0.1"}, WiFiState: "unknown", VPNState: "disconnected", SystemProxy: "not_configured",
		Unavailable: []string{"wifi"}})
	if value["collection_outcome"] != "partial" || value["payload_type"] != "network_context" {
		t.Fatal(value)
	}
	payload := value["payload"].(map[string]any)
	if payload["wifi_state"] != "unknown" || payload["interface"] != "lo0" {
		t.Fatal(payload)
	}
}

func TestDrainBatchesServiceAndContextInOneRequest(t *testing.T) {
	directory := t.TempDir()
	c := testConfig("http://127.0.0.1/")
	c.QueueDir = directory
	c.TokenFile = filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(c.TokenFile, []byte(strings.Repeat("t", 36)), 0600); err != nil {
		t.Fatal(err)
	}
	requests := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests++
		var batch []map[string]any
		if err := json.NewDecoder(r.Body).Decode(&batch); err != nil || len(batch) != 2 {
			t.Fatalf("batch: %v %d", err, len(batch))
		}
		results := make([]map[string]string, 0, len(batch))
		for _, item := range batch {
			results = append(results, map[string]string{"record_id": item["record_id"].(string), "status": "accepted"})
		}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer server.Close()
	c.Intake = server.URL
	now := time.Now()
	if err := enqueue(directory, record(c, Result{}, now), now); err != nil {
		t.Fatal(err)
	}
	if err := enqueue(directory, contextRecord(c, now, NetworkContext{}), now); err != nil {
		t.Fatal(err)
	}
	delivered, dropped := drain(context.Background(), c, server.Client(), now)
	if requests != 1 || delivered != 2 || dropped != 0 {
		t.Fatalf("requests=%d delivered=%d dropped=%d", requests, delivered, dropped)
	}
}

func TestDefaultConfigUsesNetdataConfigDirectory(t *testing.T) {
	t.Setenv("NAWARI_COLLECTOR_CONFIG", "")
	t.Setenv("NETDATA_USER_CONFIG_DIR", t.TempDir())
	if filepath.Base(defaultConfigPath()) != "nawari-collector.json" {
		t.Fatal(defaultConfigPath())
	}
}

func TestDurableQueueDisconnectionContinuousBufferingAndReplay(t *testing.T) {
	queueDir := t.TempDir()
	c := testConfig("http://127.0.0.1/")
	c.QueueDir = queueDir
	c.TokenFile = filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(c.TokenFile, []byte(strings.Repeat("k", 36)), 0600); err != nil {
		t.Fatal(err)
	}

	// 1. Outage Phase: Server is offline / unreachable
	c.Intake = "http://127.0.0.1:59998/api/v1/evidence"
	baseTime := time.Now().Add(-5 * time.Minute)

	// Enqueue 5 continuous measurement samples during disconnection outage
	recordIDs := make([]string, 5)
	for i := 0; i < 5; i++ {
		tSample := baseTime.Add(time.Duration(i*30) * time.Second)
		rec := record(c, Result{TestResult: "healthy", TotalMS: float64(10 + i)}, tSample)
		recordIDs[i] = rec["record_id"].(string)
		if err := enqueue(queueDir, rec, tSample); err != nil {
			t.Fatalf("enqueue failed during outage: %v", err)
		}
	}

	// Verify all 5 files buffered on disk
	files, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(files) != 5 {
		t.Fatalf("expected 5 buffered files during outage, got %d", len(files))
	}

	// Attempt drain while offline - client must fail gracefully and drop zero records
	delivered, dropped := drain(context.Background(), c, &http.Client{Timeout: 100 * time.Millisecond}, time.Now())
	if delivered != 0 || dropped != 0 {
		t.Fatalf("expected 0 delivered, 0 dropped during outage; got delivered=%d dropped=%d", delivered, dropped)
	}

	// All 5 files must still be buffered on disk intact
	filesAfterFailedDrain, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(filesAfterFailedDrain) != 5 {
		t.Fatalf("expected 5 files preserved after failed drain, got %d", len(filesAfterFailedDrain))
	}

	// 2. Reconnection Phase: Upstream server becomes available
	receivedRecords := make([]string, 0, 5)
	reconnectedServer := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var batch []map[string]any
		if err := json.NewDecoder(r.Body).Decode(&batch); err != nil {
			t.Fatalf("batch decode failed: %v", err)
		}
		results := make([]map[string]string, 0, len(batch))
		for _, item := range batch {
			rid := item["record_id"].(string)
			receivedRecords = append(receivedRecords, rid)
			results = append(results, map[string]string{"record_id": rid, "status": "accepted"})
		}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer reconnectedServer.Close()

	c.Intake = reconnectedServer.URL

	// 3. Replay Phase: Drain executes idempotent batch flush
	deliveredReconnected, droppedReconnected := drain(context.Background(), c, reconnectedServer.Client(), time.Now())
	if deliveredReconnected != 5 || droppedReconnected != 0 {
		t.Fatalf("expected 5 delivered and 0 dropped upon reconnection; got delivered=%d dropped=%d", deliveredReconnected, droppedReconnected)
	}

	// Verify all records received by upstream
	if len(receivedRecords) != 5 {
		t.Fatalf("expected 5 records received by upstream server, got %d", len(receivedRecords))
	}

	// Verify local queue directory is completely drained and clean
	finalFiles, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(finalFiles) != 0 {
		t.Fatalf("expected queue directory empty after replay, found %d files remaining", len(finalFiles))
	}
}

func TestDurableQueueCorruptionRecovery(t *testing.T) {
	queueDir := t.TempDir()
	c := testConfig("http://127.0.0.1/")
	c.QueueDir = queueDir
	c.TokenFile = filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(c.TokenFile, []byte(strings.Repeat("k", 36)), 0600); err != nil {
		t.Fatal(err)
	}

	now := time.Now()

	// 1. Enqueue 2 valid records
	rec1 := record(c, Result{TestResult: "healthy", TotalMS: 15.0}, now)
	rec2 := record(c, Result{TestResult: "healthy", TotalMS: 18.0}, now)
	if err := enqueue(queueDir, rec1, now); err != nil {
		t.Fatal(err)
	}
	if err := enqueue(queueDir, rec2, now); err != nil {
		t.Fatal(err)
	}

	// 2. Introduce corrupt files:
	// A: Truncated / malformed JSON
	corruptFile1 := filepath.Join(queueDir, "corrupt-01.json")
	if err := os.WriteFile(corruptFile1, []byte("{invalid json, truncated..."), 0600); err != nil {
		t.Fatal(err)
	}
	// B: Oversized corrupted file exceeding 32KB limit
	corruptFile2 := filepath.Join(queueDir, "corrupt-02.json")
	if err := os.WriteFile(corruptFile2, bytes.Repeat([]byte("A"), 35000), 0600); err != nil {
		t.Fatal(err)
	}

	// 3. Upstream mock server accepting valid records
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var batch []map[string]any
		json.NewDecoder(r.Body).Decode(&batch)
		results := make([]map[string]string, 0, len(batch))
		for _, item := range batch {
			results = append(results, map[string]string{"record_id": item["record_id"].(string), "status": "accepted"})
		}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer server.Close()
	c.Intake = server.URL

	// Drain: must drop 2 corrupt files and deliver 2 valid records without panicking
	delivered, dropped := drain(context.Background(), c, server.Client(), now)
	if delivered != 2 || dropped != 2 {
		t.Fatalf("expected delivered=2 dropped=2, got delivered=%d dropped=%d", delivered, dropped)
	}

	// Corrupt files must have been cleaned up
	files, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(files) != 0 {
		t.Fatalf("expected queue empty, remaining files: %v", files)
	}
}

func TestDurableQueuePartialAckAndRetry(t *testing.T) {
	queueDir := t.TempDir()
	c := testConfig("http://127.0.0.1/")
	c.QueueDir = queueDir
	c.TokenFile = filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(c.TokenFile, []byte(strings.Repeat("k", 36)), 0600); err != nil {
		t.Fatal(err)
	}

	now := time.Now()
	rec1 := record(c, Result{TestResult: "healthy", TotalMS: 10.0}, now)
	rec2 := record(c, Result{TestResult: "healthy", TotalMS: 12.0}, now)
	rec3 := record(c, Result{TestResult: "healthy", TotalMS: 14.0}, now)
	enqueue(queueDir, rec1, now)
	enqueue(queueDir, rec2, now)
	enqueue(queueDir, rec3, now)

	// Round 1: Server accepts rec1 and rec2, but returns retryable for rec3
	r3ID := rec3["record_id"].(string)

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var batch []map[string]any
		json.NewDecoder(r.Body).Decode(&batch)
		results := make([]map[string]string, 0, len(batch))
		for _, item := range batch {
			rid := item["record_id"].(string)
			if rid == r3ID {
				results = append(results, map[string]string{"record_id": rid, "status": "retryable"})
			} else {
				results = append(results, map[string]string{"record_id": rid, "status": "accepted"})
			}
		}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer server.Close()
	c.Intake = server.URL

	delivered, dropped := drain(context.Background(), c, server.Client(), now)
	if delivered != 2 || dropped != 0 {
		t.Fatalf("expected delivered=2 dropped=0, got delivered=%d dropped=%d", delivered, dropped)
	}

	// rec3 must still remain in queue
	remainingFiles, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(remainingFiles) != 1 || filepath.Base(remainingFiles[0]) != r3ID+".json" {
		t.Fatalf("expected rec3 remaining on disk, got %v", remainingFiles)
	}

	// Round 2: Server accepts all
	serverAccepted := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var batch []map[string]any
		json.NewDecoder(r.Body).Decode(&batch)
		results := []map[string]string{{"record_id": batch[0]["record_id"].(string), "status": "accepted"}}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer serverAccepted.Close()
	c.Intake = serverAccepted.URL

	delivered2, dropped2 := drain(context.Background(), c, serverAccepted.Client(), now)
	if delivered2 != 1 || dropped2 != 0 {
		t.Fatalf("expected delivered=1 dropped=0 on retry, got delivered=%d dropped=%d", delivered2, dropped2)
	}

	// Queue directory is now clean
	finalFiles, _ := filepath.Glob(filepath.Join(queueDir, "*.json"))
	if len(finalFiles) != 0 {
		t.Fatalf("expected queue empty, remaining: %v", finalFiles)
	}
}

func TestDurableQueueMaxAgeExpiryAndCollectorRestart(t *testing.T) {
	queueDir := t.TempDir()
	c := testConfig("http://127.0.0.1/")
	c.QueueDir = queueDir
	c.TokenFile = filepath.Join(t.TempDir(), "token")
	if err := os.WriteFile(c.TokenFile, []byte(strings.Repeat("k", 36)), 0600); err != nil {
		t.Fatal(err)
	}

	now := time.Now()
	// Enqueue record created 30 hours ago (exceeding maxQueueAge of 24h)
	oldTime := now.Add(-30 * time.Hour)
	oldRec := record(c, Result{TestResult: "healthy", TotalMS: 11.0}, oldTime)
	enqueue(queueDir, oldRec, oldTime)

	// Enqueue fresh record
	freshRec := record(c, Result{TestResult: "healthy", TotalMS: 9.0}, now)
	enqueue(queueDir, freshRec, now)

	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		var batch []map[string]any
		json.NewDecoder(r.Body).Decode(&batch)
		results := make([]map[string]string, 0, len(batch))
		for _, item := range batch {
			results = append(results, map[string]string{"record_id": item["record_id"].(string), "status": "accepted"})
		}
		json.NewEncoder(w).Encode(map[string]any{"results": results})
	}))
	defer server.Close()
	c.Intake = server.URL

	// Simulate collector starting/draining now: old record dropped as expired, fresh record delivered
	delivered, dropped := drain(context.Background(), c, server.Client(), now)
	if delivered != 1 || dropped != 1 {
		t.Fatalf("expected delivered=1 dropped=1 (expired), got delivered=%d dropped=%d", delivered, dropped)
	}
}
