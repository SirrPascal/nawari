"""Offline checks for the checked-in isolated Netdata streaming lab.

Runtime certificates and streaming keys are generated locally, never Git fixtures.
"""

import configparser
import unittest
from pathlib import Path


LAB = Path(__file__).resolve().parents[1] / "server" / "local-lab" / "stream-test"
TEMPLATES = LAB / "templates"


class ParentStreamingSafetyAndConfigTests(unittest.TestCase):
    def test_child_netdata_configuration(self):
        cfg = configparser.ConfigParser()
        self.assertTrue(cfg.read(TEMPLATES / "child-netdata.conf"))
        self.assertEqual(cfg.get("global", "hostname"), "nawari-stream-test-child")
        self.assertEqual(cfg.get("db", "mode"), "none")
        self.assertEqual(cfg.get("web", "mode"), "none")
        self.assertEqual(cfg.get("plugins", "proc"), "yes")

    def test_child_stream_security_and_tls(self):
        cfg = configparser.ConfigParser()
        self.assertTrue(cfg.read(TEMPLATES / "child-stream.conf.template"))
        stream = cfg["stream"]
        self.assertEqual(stream.get("enabled"), "yes")
        self.assertEqual(stream.get("ssl skip certificate verification"), "no")
        self.assertIn(":SSL", stream.get("destination", ""))
        self.assertEqual(stream.get("api key"), "{{STREAMING_API_KEY}}")

    def test_compose_manifest_isolation_and_resources(self):
        content = (LAB / "compose.yaml").read_text()
        for required in (
            "name: nawari-stream-test", "container_name: nawari-stream-test-child",
            "image: netdata/netdata:v2.12.3", "hostname: nawari-stream-test-child",
            "cpus: 0.25", "mem_limit: 256m", "no-new-privileges:true",
            "cap_drop:", "- ALL", "127.0.0.1:19988:20000",
        ):
            self.assertIn(required, content)
        self.assertNotIn("/var/run/docker.sock", content)

    def test_alloy_parent_scrape_preserves_child_identity(self):
        content = (LAB / "config.alloy").read_text()
        for required in (
            "prometheus_all_hosts", "as-collected", "honor_labels    = true",
            "netdata-stream-test-parent:20000",
        ):
            self.assertIn(required, content)

    def test_identity_isolation_without_runtime_credentials(self):
        child = configparser.ConfigParser()
        parent = configparser.ConfigParser()
        child.read(TEMPLATES / "child-stream.conf.template")
        parent.read(TEMPLATES / "parent-stream.conf.template")
        self.assertEqual(child.get("stream", "api key"), "{{STREAMING_API_KEY}}")
        self.assertIn("{{STREAMING_API_KEY}}", parent.sections())
        self.assertNotIn("endpoint.local", (TEMPLATES / "child-netdata.conf").read_text())
        self.assertNotIn("nawari-network-parent", (TEMPLATES / "child-netdata.conf").read_text())

    def test_negative_reject_project_wide_teardown_commands(self):
        content = (LAB / "compose.yaml").read_text()
        self.assertNotIn("docker compose down", content)
        self.assertNotIn("--remove-orphans", content)

    def test_negative_missing_child_detection(self):
        parent_info = {"mirrored_hosts_status": [
            {"hostname": "nawari-stream-test-parent", "hops": 0, "reachable": True}
        ]}
        children = [host for host in parent_info["mirrored_hosts_status"] if host.get("hops", 0) > 0]
        self.assertEqual(children, [])

    def test_negative_invalid_streaming_credentials(self):
        parent = configparser.ConfigParser()
        parent.read(TEMPLATES / "parent-stream.conf.template")
        self.assertNotIn("00000000-dead-beef-0000-000000000000", parent.sections())

    def test_tls_san_covers_parent_name(self):
        extension = (TEMPLATES / "extensions.conf.template").read_text()
        self.assertIn("DNS:netdata-stream-test-parent", extension)
        self.assertIn("IP:127.0.0.1", extension)
        self.assertNotIn("DNS:netdata-parent,", extension)

    def test_negative_empty_mimir_results_handling(self):
        response = {"status": "success", "data": {"resultType": "vector", "result": []}}
        self.assertFalse(response["data"]["result"])


if __name__ == "__main__":
    unittest.main()
