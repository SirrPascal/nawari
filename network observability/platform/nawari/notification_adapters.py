"""Notification Adapters for Microsoft Teams Workflows and Enterprise Delivery Channels.

Provides formatted message payloads for Microsoft Teams (Adaptive Cards via Power Automate),
Email, and generic Webhooks, while enforcing fail-closed Shadow Mode protection.
"""

from __future__ import annotations
import json
import time
from typing import Dict, Any, Optional


class TeamsAdaptiveCardAdapter:
    """Formats incident and alert notifications into Microsoft Teams Adaptive Cards.

    Compatible with Power Automate Workflows webhooks (replacing retired Office 365 connectors).
    """

    @staticmethod
    def format_card(incident: Dict[str, Any], event: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        severity = incident.get("severity", "warning").upper()
        theme_color = "Attention" if severity == "CRITICAL" else ("Warning" if severity == "WARNING" else "Accent")

        inc_id = incident.get("incident_id", "INC-UNKNOWN")
        title = incident.get("title") or incident.get("summary") or f"Incident {inc_id}"
        domain = incident.get("suspected_domain", "network")
        tenant = incident.get("tenant", "default")
        dev_id = incident.get("device_id") or "Multiple Devices"
        created_at_str = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(incident.get("created_at", time.time())))

        card = {
            "type": "message",
            "attachments": [
                {
                    "contentType": "application/vnd.microsoft.card.adaptive",
                    "contentUrl": None,
                    "content": {
                        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
                        "type": "AdaptiveCard",
                        "version": "1.4",
                        "msteams": {"width": "Full"},
                        "body": [
                            {
                                "type": "Container",
                                "style": theme_color,
                                "items": [
                                    {
                                        "type": "TextBlock",
                                        "text": f"🚨 [{severity}] {title}",
                                        "weight": "Bolder",
                                        "size": "Medium",
                                        "wrap": True,
                                    },
                                    {
                                        "type": "TextBlock",
                                        "text": f"Incident ID: {inc_id} | Domain: {domain.upper()} | Tenant: {tenant}",
                                        "isSubtle": True,
                                        "spacing": "None",
                                    },
                                ],
                            },
                            {
                                "type": "FactSet",
                                "facts": [
                                    {"title": "Device/Target:", "value": str(dev_id)},
                                    {"title": "Severity:", "value": severity},
                                    {"title": "State:", "value": incident.get("state", "active")},
                                    {"title": "Detected At:", "value": created_at_str},
                                    {"title": "Root Cause:", "value": incident.get("root_cause_summary", "Under automated investigation")},
                                ],
                            },
                        ],
                        "actions": [
                            {
                                "type": "Action.OpenUrl",
                                "title": "Investigate in Nawari",
                                "url": f"http://127.0.0.1:18090/?section=incidents&incident={inc_id}",
                            },
                            {
                                "type": "Action.Submit",
                                "title": "Acknowledge Incident",
                                "data": {
                                    "action": "acknowledge",
                                    "incident_id": inc_id,
                                },
                            },
                        ],
                    },
                }
            ],
        }
        return card


class EmailNotificationAdapter:
    """Formats incident notifications into enterprise email payloads."""

    @staticmethod
    def format_email(incident: Dict[str, Any], recipient: str) -> Dict[str, Any]:
        severity = incident.get("severity", "warning").upper()
        inc_id = incident.get("incident_id", "INC-UNKNOWN")
        title = incident.get("title") or f"Incident {inc_id}"

        subject = f"[{severity}] Nawari Alert: {title} ({inc_id})"
        html_body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">
            <div style="background-color: {'#d9534f' if severity == 'CRITICAL' else '#f0ad4e'}; color: white; padding: 12px; font-size: 18px; font-weight: bold;">
                Nawari Observability: [{severity}] {title}
            </div>
            <div style="padding: 15px; border: 1px solid #ddd;">
                <p><strong>Incident ID:</strong> {inc_id}</p>
                <p><strong>Domain:</strong> {incident.get('suspected_domain', 'network')}</p>
                <p><strong>Impacted Device:</strong> {incident.get('device_id', 'Multiple')}</p>
                <p><strong>State:</strong> {incident.get('state', 'active')}</p>
                <p><strong>Summary:</strong> {incident.get('root_cause_summary', 'Automated investigation in progress.')}</p>
                <hr/>
                <p><a href="http://127.0.0.1:18090/?section=incidents&incident={inc_id}" style="color: #0275d8;">Open Incident in Nawari Platform</a></p>
            </div>
        </body>
        </html>
        """
        return {
            "recipient": recipient,
            "subject": subject,
            "html": html_body,
            "text": f"{subject}\n\nIncident ID: {inc_id}\nTarget: {incident.get('device_id')}\nState: {incident.get('state')}",
        }


class NotificationDispatcher:
    """Dispatches notifications through configured adapters with strict fail-closed shadow mode."""

    def __init__(self, store, is_shadow_mode: bool = True):
        self.store = store
        self.is_shadow_mode = is_shadow_mode

    def dispatch_teams(self, incident: Dict[str, Any], webhook_url: str = "") -> Dict[str, Any]:
        card = TeamsAdaptiveCardAdapter.format_card(incident)
        if self.is_shadow_mode:
            # Record receipt safely in shadow delivery receipts table
            receipt_id = self.store.record_shadow_receipt(
                payload={
                    "receiver": "teams_power_automate_shadow",
                    "status": "delivered_shadow",
                    "alerts": [{"incident_id": incident.get("incident_id")}],
                    "incident_id": incident.get("incident_id"),
                    "card": card,
                },
                headers={"X-Nawari-Adapter": "TeamsAdaptiveCardAdapter", "X-Shadow-Mode": "true"},
            )
            return {
                "status": "delivered_shadow",
                "adapter": "teams_adaptive_card",
                "receipt_id": receipt_id,
                "shadow_mode": True,
                "target": webhook_url or "shadow_teams_sink",
            }

        # In actual production (when explicitly authorized), requests.post(webhook_url, json=card)
        return {"status": "production_dispatch_disabled_by_safety_policy"}
