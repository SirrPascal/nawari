"""Tests and security auditing for Zabbix 7.4 community templates."""

import os
from pathlib import Path
import re
import unittest
import urllib.request
import json
import yaml

TEMPLATES_DIR = Path(__file__).resolve().parents[2] / "communication-observability/provisioning/zabbix/templates/community"


class TestCommunityZabbixTemplates(unittest.TestCase):
    def test_community_templates_exist_and_pass_security_audit(self):
        expected_templates = [
            "template_community_advanced_icmp_ping.yaml",
            "template_upstream_advanced_icmp_ping_fping.yaml",
            "template_community_cisco_wlc_discovery.yaml",
            "template_community_cisco_catalyst_9500.yaml",
            "template_community_cisco_catalyst_poe_environmental.yaml",
        ]

        for tmpl_file in expected_templates:
            path = TEMPLATES_DIR / tmpl_file
            self.assertTrue(path.exists(), f"Missing community template {tmpl_file}")

            with open(path, "r", encoding="utf-8") as f:
                content = f.read()
                data = yaml.safe_load(content)

            # 1. Check version is 7.4
            self.assertEqual(data.get("zabbix_export", {}).get("version"), "7.4")

            # 2. Strict Security Audit: Verify no unsafe keys or commands
            self.assertNotIn("system.run", content, f"Insecure system.run found in {tmpl_file}")
            self.assertNotIn("vfs.file", content, f"Insecure file access found in {tmpl_file}")
            self.assertNotIn("/bin/sh", content, f"Shell invocation found in {tmpl_file}")
            self.assertNotIn("UserParameter", content, f"Unsafe UserParameter found in {tmpl_file}")

            # 3. Verify valid UUID format
            uuids = re.findall(r"uuid:\s*([0-9a-fA-F]+)", content)
            self.assertGreater(len(uuids), 0)
            for u in uuids:
                self.assertEqual(len(u), 32, f"UUID {u} in {tmpl_file} is not 32 characters")

    def test_live_lab_zabbix_templates_present(self):
        url = os.environ.get("NAWARI_LAB_ZABBIX_URL")
        if not url:
            self.skipTest("Set NAWARI_LAB_ZABBIX_URL to opt into read-only lab validation")
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps({"jsonrpc": "2.0", "method": "apiinfo.version", "params": {}, "id": 1}).encode(),
                headers={"Content-Type": "application/json-rpc"},
            )
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                data = json.loads(resp.read().decode())
                if not data.get("result"):
                    self.skipTest("Lab Zabbix unavailable")
        except Exception:
            self.skipTest("Lab Zabbix unavailable on 8089")

        # Login to lab Zabbix
        login_req = urllib.request.Request(
            url,
            data=json.dumps({
                "jsonrpc": "2.0",
                "method": "user.login",
                "params": {"username": "Admin", "password": "zabbix"},
                "id": 2,
            }).encode(),
            headers={"Content-Type": "application/json-rpc"},
        )
        with urllib.request.urlopen(login_req, timeout=3.0) as resp:
            token = json.loads(resp.read().decode()).get("result")

        # Query templates
        query = {
            "jsonrpc": "2.0",
            "method": "template.get",
            "params": {
                "filter": {
                    "name": [
                        "Advanced ICMP Ping by Simple Check",
                        "Advanced ICMP Ping by fping (Upstream Community Parity)",
                        "Cisco WLC Discovery by SNMP",
                        "Cisco Catalyst 9500 by SNMP",
                    ]
                },
                "output": ["templateid", "name"],
            },
            "id": 3,
        }
        req2 = urllib.request.Request(
            url,
            data=json.dumps(query).encode(),
            headers={"Content-Type": "application/json-rpc", "Authorization": f"Bearer {token}"},
        )
        with urllib.request.urlopen(req2, timeout=3.0) as resp:
            res = json.loads(resp.read().decode()).get("result", [])
            names = [t["name"] for t in res]
            self.assertIn("Advanced ICMP Ping by Simple Check", names)
            self.assertIn("Advanced ICMP Ping by fping (Upstream Community Parity)", names)
            self.assertIn("Cisco WLC Discovery by SNMP", names)
            self.assertIn("Cisco Catalyst 9500 by SNMP", names)

    def test_cisco_stackwise_and_environmental_authoritative_oids_and_triggers(self):
        """Authoritative MIB validation for Cisco StackWise bandwidth and Environmental monitoring."""
        path = TEMPLATES_DIR / "template_community_cisco_catalyst_poe_environmental.yaml"
        self.assertTrue(path.exists())

        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        items = data["zabbix_export"]["templates"][0]["items"]
        by_key = {item["key"]: item for item in items}

        # 1. StackWise Bandwidth MIB Verification
        # Authoritative OID: CISCO-STACKWISE-MIB cswStackBandWidth = 1.3.6.1.4.1.9.9.500.1.1.8 (scalar .0)
        # Type: Unsigned32, Units: Mbps (converted to bps via 1,000,000 multiplier)
        self.assertIn("cisco.stack.ring_bandwidth", by_key)
        bw_item = by_key["cisco.stack.ring_bandwidth"]
        self.assertEqual(bw_item["snmp_oid"], "1.3.6.1.4.1.9.9.500.1.1.8.0")
        self.assertEqual(bw_item["value_type"], "UNSIGNED")
        self.assertEqual(bw_item["units"], "bps")
        self.assertEqual(bw_item["preprocessing"][0]["type"], "MULTIPLIER")
        self.assertEqual(bw_item["preprocessing"][0]["parameters"][0], "1000000")

        # Explicitly verify cswMaxSwitchConfigPriority (1.3.6.1.4.1.9.9.500.1.1.2.0) is NOT used for bandwidth
        for item in items:
            self.assertNotEqual(item.get("snmp_oid"), "1.3.6.1.4.1.9.9.500.1.1.2.0")

        # 2. Environmental MIB Verification (CISCO-ENVMON-MIB)
        # ciscoEnvMonTemperatureThreshold = 1.3.6.1.4.1.9.9.13.1.3.1.4 (Emergency shutdown threshold)
        # ciscoEnvMonTemperatureState = 1.3.6.1.4.1.9.9.13.1.3.1.6 (Enum: 1=normal, 2=warning, 3=critical, 4=shutdown)
        rules = data["zabbix_export"]["templates"][0]["discovery_rules"]
        temp_rule = next(r for r in rules if r["key"] == "cisco.env.temp.discovery")
        prototypes = {p["key"]: p for p in temp_rule["item_prototypes"]}

        # Value prototype
        val_proto = prototypes["cisco.env.temp.value[{#SNMPINDEX}]"]
        shutdown_trigger = val_proto["trigger_prototypes"][0]
        self.assertIn("Emergency Shutdown Threshold Exceeded", shutdown_trigger["name"])
        self.assertEqual(shutdown_trigger["priority"], "HIGH")

        # State prototype
        state_proto = prototypes["cisco.env.temp.state[{#SNMPINDEX}]"]
        state_triggers = {t["name"]: t for t in state_proto["trigger_prototypes"]}
        self.assertEqual(len(state_triggers), 2)

        # Warning trigger: state == 2
        warn_key = next(k for k in state_triggers if "Warning State" in k)
        self.assertEqual(state_triggers[warn_key]["priority"], "WARNING")
        self.assertIn("= 2", state_triggers[warn_key]["expression"])

        # Critical/Shutdown trigger: state >= 3
        crit_key = next(k for k in state_triggers if "Critical or Shutdown State" in k)
        self.assertEqual(state_triggers[crit_key]["priority"], "HIGH")
        self.assertIn(">= 3", state_triggers[crit_key]["expression"])


if __name__ == "__main__":
    unittest.main()
