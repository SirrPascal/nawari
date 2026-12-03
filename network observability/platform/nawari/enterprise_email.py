"""Enterprise Email Transport, Recipient Routing, Templates, and Delivery Audit for Nawari.

Implements centralized email alerting using Kenya Airways' approved sender identity:
  From: Nawari Network Observability <network.alerts@kenya-airways.com>

Safety-first defaults:
- Email delivery is DISABLED by default (`NAWARI_EMAIL_ENABLED=false`) and transport
  defaults to `unconfigured` until Exchange Online / SMTP relay authorization and
  recipient groups are verified by mail administrators.
- Distinguishes `provider_accepted` (SMTP 250 / Graph 202) from
  `confirmed_delivered`, never claiming confirmed inbox delivery prematurely.
- Never stores secrets in code or exposes credentials/tokens/SNMP/SIP secrets in
  rendered email bodies, audit rows, or logs.
"""

from __future__ import annotations

import base64
import dataclasses
import email.utils
import hashlib
import html
import json
import logging
import os
import re
import smtplib
import ssl
import time
import uuid
from datetime import datetime, timedelta, timezone
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

try:
    from zoneinfo import ZoneInfo
    NAIROBI_TZ = ZoneInfo("Africa/Nairobi")
except Exception:  # pragma: no cover
    NAIROBI_TZ = timezone(timedelta(hours=3))

logger = logging.getLogger("nawari.enterprise_email")

DEFAULT_SENDER_ADDRESS = "network.alerts@kenya-airways.com"
DEFAULT_SENDER_NAME = "Nawari Network Observability"
DEFAULT_ROUTING_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "email-routing.v1.json"

EMAIL_ADDRESS_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")
SECRET_PATTERNS = [
    re.compile(
        r"(pass(?:word)?|secret|token|bearer|client_secret|oauth_token|authpassphrase|privpassphrase|snmp_pass|api_key|key)([\s:=]+)(['\"]?)([^\s,'\"&;]+)(\3)",
        re.IGNORECASE,
    ),
    re.compile(
        r"((?:Proxy-|WWW-)?Authorization\s*:\s*)(?:Digest|Bearer|Basic)\s+[^\r\n]+",
        re.IGNORECASE,
    ),
]


class EmailTransportProvider(str, Enum):
    UNCONFIGURED = "unconfigured"
    M365_SMTP_OAUTH2 = "m365_smtp_oauth2"
    SMTP_RELAY = "smtp_relay"
    M365_GRAPH = "m365_graph"


class AlertPriority(str, Enum):
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"
    P4 = "P4"
    INFORMATIONAL = "INFORMATIONAL"


class EmptyRecipientConfigurationError(ValueError):
    """Raised when an active notification policy resolves to zero valid recipients."""


class InvalidRecipientAddressError(ValueError):
    """Raised when a configured or requested email recipient fails validation."""


class EscalationConfigurationError(ValueError):
    """Raised when escalation has no distinct target beyond the primary mailbox."""


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def sanitize_sensitive_content(text: Any) -> str:
    """Redact passwords, OAuth tokens, SNMP secrets, and SIP auth headers."""
    if text is None:
        return ""
    cleaned = str(text)
    cleaned = SECRET_PATTERNS[0].sub(r"\1\2\3********\5", cleaned)
    cleaned = SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    return cleaned


def mask_secret(value: Optional[str]) -> str:
    """Return non-reversible mask for configuration diagnostics."""
    if not value:
        return "<unset>"
    if len(value) <= 4:
        return "****"
    return f"{value[:2]}{'*' * min(8, len(value) - 4)}{value[-2:]}"


def validate_email_address(address: str) -> str:
    addr = (address or "").strip()
    if not addr or len(addr) > 254 or not EMAIL_ADDRESS_RE.fullmatch(addr):
        raise InvalidRecipientAddressError(f"Invalid email recipient address: '{sanitize_sensitive_content(addr)}'")
    return addr


def format_nairobi_timestamp(epoch_seconds: Optional[float]) -> str:
    if epoch_seconds is None:
        return "Not Observed"
    dt = datetime.fromtimestamp(float(epoch_seconds), tz=timezone.utc).astimezone(NAIROBI_TZ)
    return dt.strftime("%Y-%m-%d %H:%M:%S EAT (Africa/Nairobi)")


def format_duration_human(seconds: Optional[float]) -> str:
    if seconds is None or seconds < 0:
        return "Unknown"
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes:02d}m {secs:02d}s"
    if minutes > 0:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


@dataclasses.dataclass
class EnterpriseEmailConfig:
    """Declarative enterprise email transport settings (disabled by default)."""

    enabled: bool = False
    sender_address: str = DEFAULT_SENDER_ADDRESS
    sender_name: str = DEFAULT_SENDER_NAME
    provider: EmailTransportProvider = EmailTransportProvider.UNCONFIGURED
    test_mode: bool = True
    sender_authorized_verified: bool = False
    smtp_host: str = "smtp.office365.com"
    smtp_port: int = 587
    smtp_use_starttls: bool = True
    smtp_use_ssl: bool = False
    smtp_username: str = ""
    smtp_password: str = ""
    tenant_id: str = ""
    client_id: str = ""
    client_secret: str = ""
    oauth_token: str = ""
    graph_base_url: str = "https://graph.microsoft.com"
    routing_config_path: str = ""
    allowed_test_recipients: Tuple[str, ...] = ()
    max_retries: int = 5
    initial_backoff_seconds: float = 60.0
    timeout_seconds: float = 15.0

    @classmethod
    def from_env(cls, env: Optional[Dict[str, str]] = None) -> "EnterpriseEmailConfig":
        src = env if env is not None else os.environ
        raw_provider = (src.get("NAWARI_EMAIL_PROVIDER") or "unconfigured").strip().lower()
        try:
            provider = EmailTransportProvider(raw_provider)
        except ValueError:
            provider = EmailTransportProvider.UNCONFIGURED

        relay_host = (src.get("NAWARI_SMTP_RELAY_HOST") or src.get("SMTP_HOST") or "").strip()
        if not relay_host and provider == EmailTransportProvider.M365_SMTP_OAUTH2:
            relay_host = "smtp.office365.com"

        raw_port = src.get("NAWARI_SMTP_RELAY_PORT") or src.get("SMTP_PORT") or "587"
        try:
            port = int(raw_port)
        except ValueError:
            port = 587

        allowed_raw = (src.get("NAWARI_EMAIL_TEST_RECIPIENTS") or "").strip()
        allowed = tuple(x.strip() for x in allowed_raw.split(",") if x.strip())

        client_secret_file = (src.get("NAWARI_EMAIL_CLIENT_SECRET_FILE") or "").strip()
        if client_secret_file:
            try:
                client_secret = Path(client_secret_file).read_text(encoding="utf-8").strip()
            except (OSError, UnicodeError, ValueError):
                logger.warning("Nawari email client secret file could not be read")
                client_secret = ""
        else:
            client_secret = (src.get("NAWARI_EMAIL_CLIENT_SECRET") or src.get("AZURE_CLIENT_SECRET") or "").strip()

        return cls(
            enabled=(src.get("NAWARI_EMAIL_ENABLED") or "false").strip().lower() == "true",
            sender_address=(src.get("NAWARI_EMAIL_FROM") or DEFAULT_SENDER_ADDRESS).strip(),
            sender_name=(src.get("NAWARI_EMAIL_FROM_NAME") or DEFAULT_SENDER_NAME).strip(),
            provider=provider,
            test_mode=(src.get("NAWARI_EMAIL_TEST_MODE") or "true").strip().lower() == "true",
            sender_authorized_verified=(src.get("NAWARI_EMAIL_SENDER_AUTHORIZED") or "false").strip().lower() == "true",
            smtp_host=relay_host or "smtp.office365.com",
            smtp_port=port,
            smtp_use_starttls=(src.get("NAWARI_SMTP_RELAY_USE_STARTTLS") or "true").strip().lower() == "true",
            smtp_use_ssl=(src.get("NAWARI_SMTP_RELAY_USE_SSL") or "false").strip().lower() == "true",
            smtp_username=(src.get("NAWARI_SMTP_RELAY_USER") or src.get("SMTP_USER") or "").strip(),
            smtp_password=(src.get("NAWARI_SMTP_RELAY_PASSWORD") or src.get("SMTP_PASS") or "").strip(),
            tenant_id=(src.get("NAWARI_EMAIL_TENANT_ID") or src.get("AZURE_TENANT_ID") or "").strip(),
            client_id=(src.get("NAWARI_EMAIL_CLIENT_ID") or src.get("AZURE_CLIENT_ID") or "").strip(),
            client_secret=client_secret,
            oauth_token=(src.get("NAWARI_EMAIL_OAUTH_TOKEN") or "").strip(),
            graph_base_url=(src.get("NAWARI_EMAIL_GRAPH_URL") or "https://graph.microsoft.com").strip(),
            routing_config_path=(src.get("NAWARI_EMAIL_ROUTING_CONFIG") or str(DEFAULT_ROUTING_CONFIG_PATH)).strip(),
            allowed_test_recipients=allowed,
        )

    def formatted_from_header(self) -> str:
        validate_email_address(self.sender_address)
        return email.utils.formataddr((self.sender_name, self.sender_address))

    def is_transport_ready(self) -> Tuple[bool, str]:
        try:
            validate_email_address(self.sender_address)
        except InvalidRecipientAddressError as exc:
            return False, str(exc)

        if self.provider == EmailTransportProvider.UNCONFIGURED:
            return False, "NAWARI_EMAIL_PROVIDER is unconfigured; waiting for enterprise mail transport selection."
        if self.provider == EmailTransportProvider.M365_SMTP_OAUTH2:
            if not self.smtp_host:
                return False, "Missing M365 SMTP host."
            if not self.oauth_token and not (self.tenant_id and self.client_id and self.client_secret):
                return False, "M365 SMTP OAuth2 requires OAuth token or Azure AD tenant/client credentials."
            return True, "M365 SMTP OAuth2 transport configured."
        if self.provider == EmailTransportProvider.SMTP_RELAY:
            if not self.smtp_host:
                return False, "NAWARI_SMTP_RELAY_HOST is required for internal SMTP relay."
            return True, f"Internal SMTP relay configured ({self.smtp_host}:{self.smtp_port})."
        if self.provider == EmailTransportProvider.M365_GRAPH:
            parsed = urlsplit(self.graph_base_url)
            if parsed.scheme != "https" or not parsed.netloc:
                return False, "Microsoft Graph endpoint must use HTTPS."
            if not self.oauth_token and not (self.tenant_id and self.client_id and self.client_secret):
                return False, "Microsoft Graph sendMail requires Azure AD tenant_id, client_id, and client_secret."
            return True, "Microsoft Graph sendMail transport configured."
        return False, f"Unsupported provider: {self.provider}"

    def to_redacted_dict(self) -> Dict[str, Any]:
        ready, ready_reason = self.is_transport_ready()
        return {
            "enabled": self.enabled,
            "sender_address": self.sender_address,
            "sender_name": self.sender_name,
            "formatted_from": f"{self.sender_name} <{self.sender_address}>",
            "provider": self.provider.value,
            "test_mode": self.test_mode,
            "sender_authorized_verified": self.sender_authorized_verified,
            "transport_ready": ready,
            "transport_status_detail": ready_reason,
            "smtp_host": self.smtp_host if self.provider != EmailTransportProvider.UNCONFIGURED else "<unconfigured>",
            "smtp_port": self.smtp_port,
            "tls_required": True,
            "cert_validation_required": True,
            "credentials_present": {
                "tenant_id": mask_secret(self.tenant_id) if self.tenant_id else "<unset>",
                "client_id": mask_secret(self.client_id) if self.client_id else "<unset>",
                "client_secret": "<configured>" if self.client_secret else "<unset>",
                "smtp_password": "<configured>" if self.smtp_password else "<unset>",
                "oauth_token": "<configured>" if self.oauth_token else "<unset>",
            },
        }


@dataclasses.dataclass
class TransportSendResult:
    accepted: bool
    delivery_state: str
    provider_message_id: Optional[str] = None
    response_meta: Dict[str, Any] = dataclasses.field(default_factory=dict)
    error: Optional[str] = None
    permanent_failure: bool = False


class EnterpriseMailTransport:
    """Executes TLS-enforced delivery across M365 SMTP OAuth2, SMTP Relay, or Microsoft Graph."""

    def __init__(
        self,
        config: EnterpriseEmailConfig,
        *,
        smtp_factory: Optional[Callable[..., Any]] = None,
        http_opener: Optional[Any] = None,
    ) -> None:
        self.config = config
        self._smtp_factory = smtp_factory
        self._http_opener = http_opener or build_opener(_NoRedirect())

    @staticmethod
    def _tls_context() -> ssl.SSLContext:
        ctx = ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        return ctx

    @staticmethod
    def _is_permanent_smtp_code(code: Optional[int]) -> bool:
        return code is not None and code in {500, 501, 502, 503, 504, 530, 535, 550, 551, 552, 553, 554}

    def _acquire_oauth_token(self, scope: str) -> str:
        if self.config.oauth_token:
            return self.config.oauth_token
        token_url = f"https://login.microsoftonline.com/{quote(self.config.tenant_id, safe='')}/oauth2/v2.0/token"
        body = urlencode({
            "grant_type": "client_credentials",
            "client_id": self.config.client_id,
            "client_secret": self.config.client_secret,
            "scope": scope,
        }).encode("utf-8")
        req = Request(token_url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}, method="POST")
        with self._http_opener.open(req, timeout=self.config.timeout_seconds) as resp:
            data = json.loads(resp.read(1024 * 1024).decode("utf-8"))
        token = data.get("access_token")
        if not token:
            raise RuntimeError("OAuth token endpoint returned no access_token.")
        return token

    @staticmethod
    def _build_mime_message(
        config: EnterpriseEmailConfig,
        recipients: List[str],
        subject: str,
        plain_text: str,
        html_body: str,
        cc_recipients: Optional[List[str]] = None,
        incident_id: str = "",
    ) -> Tuple[MIMEMultipart, str]:
        message_id = f"<{uuid.uuid4().hex}@nawari.kenya-airways.com>"
        msg = MIMEMultipart("alternative")
        msg["Subject"] = sanitize_sensitive_content(subject)
        msg["From"] = config.formatted_from_header()
        msg["To"] = ", ".join(recipients)
        if cc_recipients:
            msg["Cc"] = ", ".join(cc_recipients)
        msg["Date"] = email.utils.formatdate(localtime=True)
        msg["Message-ID"] = message_id
        if incident_id:
            msg["X-Nawari-Incident-ID"] = incident_id
        msg.attach(MIMEText(sanitize_sensitive_content(plain_text), "plain", "utf-8"))
        msg.attach(MIMEText(sanitize_sensitive_content(html_body), "html", "utf-8"))
        return msg, message_id

    def send(
        self,
        *,
        recipients: List[str],
        subject: str,
        plain_text: str,
        html_body: str,
        cc_recipients: Optional[List[str]] = None,
        incident_id: str = "",
    ) -> TransportSendResult:
        ready, reason = self.config.is_transport_ready()
        if not ready:
            return TransportSendResult(
                accepted=False,
                delivery_state="suppressed_disabled",
                error=reason,
                permanent_failure=False,
            )

        clean_to = [validate_email_address(r) for r in recipients]
        clean_cc = [validate_email_address(r) for r in (cc_recipients or [])]
        all_rcpts = list(dict.fromkeys(clean_to + clean_cc))
        if not all_rcpts:
            raise EmptyRecipientConfigurationError("Cannot send email to an empty recipient list.")

        if self.config.provider == EmailTransportProvider.M365_GRAPH:
            return self._send_graph(clean_to, clean_cc, subject, plain_text, html_body, incident_id)
        return self._send_smtp(clean_to, clean_cc, all_rcpts, subject, plain_text, html_body, incident_id)

    def _send_smtp(
        self,
        clean_to: List[str],
        clean_cc: List[str],
        all_rcpts: List[str],
        subject: str,
        plain_text: str,
        html_body: str,
        incident_id: str,
    ) -> TransportSendResult:
        msg, msg_id = self._build_mime_message(
            self.config, clean_to, subject, plain_text, html_body, clean_cc, incident_id=incident_id
        )
        tls_ctx = self._tls_context()
        try:
            if self._smtp_factory is not None:
                server = self._smtp_factory(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                    use_ssl=self.config.smtp_use_ssl,
                    context=tls_ctx,
                )
            elif self.config.smtp_use_ssl:
                server = smtplib.SMTP_SSL(
                    self.config.smtp_host,
                    self.config.smtp_port,
                    timeout=self.config.timeout_seconds,
                    context=tls_ctx,
                )
            else:
                server = smtplib.SMTP(self.config.smtp_host, self.config.smtp_port, timeout=self.config.timeout_seconds)

            with server as smtp:
                smtp.ehlo()
                if not self.config.smtp_use_ssl and self.config.smtp_use_starttls:
                    if hasattr(smtp, "has_extn") and not smtp.has_extn("STARTTLS"):
                        return TransportSendResult(
                            accepted=False,
                            delivery_state="failed_permanent",
                            error="SMTP endpoint does not advertise mandatory STARTTLS.",
                            permanent_failure=True,
                        )
                    smtp.starttls(context=tls_ctx)
                    smtp.ehlo()

                if self.config.provider == EmailTransportProvider.M365_SMTP_OAUTH2:
                    token = self._acquire_oauth_token("https://outlook.office365.com/.default")
                    auth_user = self.config.smtp_username or self.config.sender_address
                    xoauth2_raw = f"user={auth_user}\x01auth=Bearer {token}\x01\x01"
                    xoauth2_b64 = base64.b64encode(xoauth2_raw.encode("utf-8")).decode("ascii")
                    code, resp = smtp.docmd("AUTH", f"XOAUTH2 {xoauth2_b64}")
                    if int(code) != 235:
                        return TransportSendResult(
                            accepted=False,
                            delivery_state="failed_permanent" if int(code) == 535 else "retry_scheduled",
                            error=sanitize_sensitive_content(f"SMTP XOAUTH2 rejected ({code}): {resp}"),
                            permanent_failure=(int(code) == 535),
                        )
                elif self.config.smtp_username and self.config.smtp_password:
                    smtp.login(self.config.smtp_username, self.config.smtp_password)

                refused = smtp.sendmail(self.config.sender_address, all_rcpts, msg.as_string())
                if refused:
                    return TransportSendResult(
                        accepted=False,
                        delivery_state="failed_permanent",
                        error=sanitize_sensitive_content(f"SMTP server refused recipients: {list(refused.keys())}"),
                        response_meta={"refused": {k: str(v) for k, v in refused.items()}},
                        permanent_failure=True,
                    )

            return TransportSendResult(
                accepted=True,
                delivery_state="provider_accepted",
                provider_message_id=msg_id,
                response_meta={
                    "provider": self.config.provider.value,
                    "host": self.config.smtp_host,
                    "port": self.config.smtp_port,
                    "tls": True,
                    "note": "Provider accepted message for relay; end-recipient inbox delivery is tracked separately.",
                },
            )
        except smtplib.SMTPAuthenticationError as exc:
            return TransportSendResult(
                accepted=False,
                delivery_state="failed_permanent",
                error=sanitize_sensitive_content(f"SMTP authentication error ({exc.smtp_code}): {exc.smtp_error}"),
                permanent_failure=True,
            )
        except smtplib.SMTPRecipientsRefused as exc:
            return TransportSendResult(
                accepted=False,
                delivery_state="failed_permanent",
                error=sanitize_sensitive_content(f"Recipients refused: {list(exc.recipients.keys())}"),
                permanent_failure=True,
            )
        except smtplib.SMTPResponseException as exc:
            perm = self._is_permanent_smtp_code(getattr(exc, "smtp_code", None))
            return TransportSendResult(
                accepted=False,
                delivery_state="failed_permanent" if perm else "retry_scheduled",
                error=sanitize_sensitive_content(f"SMTP error ({exc.smtp_code}): {exc.smtp_error}"),
                permanent_failure=perm,
            )
        except Exception as exc:
            return TransportSendResult(
                accepted=False,
                delivery_state="retry_scheduled",
                error=sanitize_sensitive_content(f"SMTP transport exception: {exc}"),
                permanent_failure=False,
            )

    def _send_graph(
        self,
        clean_to: List[str],
        clean_cc: List[str],
        subject: str,
        plain_text: str,
        html_body: str,
        incident_id: str,
    ) -> TransportSendResult:
        parsed = urlsplit(self.config.graph_base_url)
        if parsed.scheme != "https" or not parsed.netloc:
            return TransportSendResult(
                accepted=False,
                delivery_state="failed_permanent",
                error="Microsoft Graph base URL must use HTTPS.",
                permanent_failure=True,
            )

        try:
            token = self._acquire_oauth_token("https://graph.microsoft.com/.default")
            sender_quoted = quote(self.config.sender_address, safe="")
            url = f"{self.config.graph_base_url.rstrip('/')}/v1.0/users/{sender_quoted}/sendMail"
            payload = {
                "message": {
                    "subject": sanitize_sensitive_content(subject),
                    "body": {
                        "contentType": "HTML",
                        "content": sanitize_sensitive_content(html_body),
                    },
                    "toRecipients": [{"emailAddress": {"address": r}} for r in clean_to],
                    "ccRecipients": [{"emailAddress": {"address": r}} for r in clean_cc],
                    "internetMessageHeaders": [
                        {"name": "X-Nawari-Incident-ID", "value": incident_id or "TEST"},
                    ],
                },
                "saveToSentItems": False,
            }
            req = Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                },
                method="POST",
            )
            with self._http_opener.open(req, timeout=self.config.timeout_seconds) as resp:
                status = getattr(resp, "status", 202)
                req_id = resp.headers.get("request-id") or f"graph-{uuid.uuid4().hex[:12]}"
            return TransportSendResult(
                accepted=True,
                delivery_state="provider_accepted",
                provider_message_id=req_id,
                response_meta={
                    "provider": "m365_graph",
                    "http_status": status,
                    "tls": True,
                    "note": "Microsoft Graph accepted sendMail request; end-recipient inbox delivery is tracked separately.",
                },
            )
        except HTTPError as exc:
            perm = exc.code in {400, 401, 403, 404, 422}
            return TransportSendResult(
                accepted=False,
                delivery_state="failed_permanent" if perm else "retry_scheduled",
                error=sanitize_sensitive_content(f"Microsoft Graph HTTP {exc.code}: {exc.reason}"),
                permanent_failure=perm,
            )
        except (URLError, Exception) as exc:
            return TransportSendResult(
                accepted=False,
                delivery_state="retry_scheduled",
                error=sanitize_sensitive_content(f"Microsoft Graph transport exception: {exc}"),
                permanent_failure=False,
            )


def classify_incident_priority(
    *,
    raw_severity: int | str = 2,
    notification_class: str = "",
    domain: str = "network",
    is_redundant_peer_healthy: Optional[bool] = None,
    dual_node_or_core_outage: bool = False,
    is_synthetic_only: bool = False,
    infrastructure_corroborated: bool = False,
    is_monitoring_failure: bool = False,
    critical_monitoring_coverage_failure: bool = False,
    is_informational_event: bool = False,
) -> Tuple[AlertPriority, str]:
    """
    Derive Nawari incident priority from business impact and verified evidence,
    not solely from a raw Zabbix trigger severity.
    Returns (AlertPriority, impact_classification).
    """
    nclass = (notification_class or "").strip().lower()
    if is_informational_event or nclass == "informational":
        return AlertPriority.INFORMATIONAL, "informational_state_change"

    if is_monitoring_failure or nclass == "monitoring_failure":
        if critical_monitoring_coverage_failure:
            return AlertPriority.P4, "critical_monitoring_coverage_failure"
        return AlertPriority.P4, "monitoring_collection_failure"

    if is_synthetic_only or nclass == "synthetic_failure":
        if infrastructure_corroborated and dual_node_or_core_outage:
            return AlertPriority.P1, "corroborated_voice_service_outage"
        if infrastructure_corroborated:
            return AlertPriority.P2, "corroborated_voice_degradation"
        return AlertPriority.P3, "synthetic_probe_alert_uncorroborated"

    if dual_node_or_core_outage or nclass == "total_outage":
        if is_redundant_peer_healthy is True:
            return AlertPriority.P2, "loss_of_redundancy"
        return AlertPriority.P1, "confirmed_service_outage"

    if is_redundant_peer_healthy is True or nclass == "service_outage":
        return AlertPriority.P2, "loss_of_redundancy_or_service_impairment"

    sev_int = 2
    if isinstance(raw_severity, int):
        sev_int = raw_severity
    elif isinstance(raw_severity, str):
        sev_map = {"info": 1, "information": 1, "warning": 2, "average": 3, "high": 4, "critical": 4, "disaster": 5}
        sev_int = sev_map.get(raw_severity.lower(), 2)

    if sev_int >= 5 and is_redundant_peer_healthy is not True:
        return AlertPriority.P1, "critical_service_impact"
    if sev_int == 4 or nclass == "component_failure":
        return AlertPriority.P2, "high_component_or_redundancy_impact"
    if sev_int == 3 or nclass == "degradation":
        return AlertPriority.P3, "sustained_performance_degradation"
    if sev_int == 2:
        return AlertPriority.P4, "low_warning_condition"
    return AlertPriority.INFORMATIONAL, "informational_event"


DEFAULT_NOTIFICATION_POLICIES: Dict[str, Dict[str, Any]] = {
    "P1": {"dispatch_mode": "immediate", "persistence_seconds": 0, "ack_escalation_seconds": 300, "cooldown_seconds": 900},
    "P2": {"dispatch_mode": "immediate", "persistence_seconds": 0, "ack_escalation_seconds": 900, "cooldown_seconds": 1800},
    "P3": {"dispatch_mode": "after_persistence", "persistence_seconds": 300, "ack_escalation_seconds": 3600, "cooldown_seconds": 3600},
    "P4": {"dispatch_mode": "digest_or_delayed", "persistence_seconds": 900, "ack_escalation_seconds": 7200, "cooldown_seconds": 7200},
    "INFORMATIONAL": {"dispatch_mode": "record_only", "persistence_seconds": 0, "ack_escalation_seconds": 0, "cooldown_seconds": 0},
}


class IncidentEmailTemplateRenderer:
    """Renders safe HTML and plain-text incident lifecycle emails."""

    @staticmethod
    def build_subject(
        *,
        event_type: str,
        priority: AlertPriority,
        incident_id: str,
        display_name: str,
        summary_short: str,
        duration_human: Optional[str] = None,
    ) -> str:
        et = event_type.lower()
        clean_title = sanitize_sensitive_content(summary_short).strip()
        if et == "test":
            return f"[TEST][NAWARI] Enterprise Email Delivery Verification — {DEFAULT_SENDER_ADDRESS}"
        if et in ("recovery", "recovered", "resolved", "resolution"):
            dur = f" (Duration: {duration_human})" if duration_human else ""
            return f"[RECOVERED][{priority.value}][NAWARI][{incident_id}] {display_name} — {clean_title}{dur}"
        if et == "escalation":
            return f"[ESCALATION][{priority.value}][NAWARI][{incident_id}] {display_name} — {clean_title}"
        if et == "update":
            return f"[UPDATE][{priority.value}][NAWARI][{incident_id}] {display_name} — {clean_title}"
        return f"[{priority.value}][NAWARI][{incident_id}] {display_name} — {clean_title}"

    @classmethod
    def render(
        cls,
        *,
        event_type: str,
        priority: AlertPriority,
        incident_id: str,
        status: str,
        affected_service: str,
        display_name: str,
        management_ip: Optional[str],
        first_detected_at: float,
        last_observed_at: float,
        summary: str,
        impact_classification: str,
        confidence_label: str,
        supporting_measurements: List[str],
        related_alerts_grouped: List[str],
        troubleshooting_checks: List[str],
        responsible_team: str,
        incident_url: str,
        recovered_at: Optional[float] = None,
        current_service_state: Optional[str] = None,
    ) -> Tuple[str, str, str]:
        et = event_type.lower()
        is_recovery = et in ("recovery", "recovered", "resolved", "resolution")
        duration_str = format_duration_human((recovered_at - first_detected_at) if recovered_at else None)
        subject = cls.build_subject(
            event_type=et,
            priority=priority,
            incident_id=incident_id,
            display_name=display_name,
            summary_short=summary.splitlines()[0][:90],
            duration_human=duration_str if is_recovery else None,
        )

        first_eat = format_nairobi_timestamp(first_detected_at)
        last_eat = format_nairobi_timestamp(last_observed_at)
        rec_eat = format_nairobi_timestamp(recovered_at) if recovered_at else None
        ip_str = management_ip or "N/A (Logical / Service Target)"
        meas_list = [sanitize_sensitive_content(m) for m in (supporting_measurements or ["No numeric sample attached"])]
        grouped_list = [sanitize_sensitive_content(g) for g in (related_alerts_grouped or [])]
        checks_list = [sanitize_sensitive_content(c) for c in (troubleshooting_checks or ["Review device status and recent telemetry in Nawari / Zabbix."])]

        plain_lines = [
            f"{'[TEST] ' if et == 'test' else ''}NAWARI ENTERPRISE OBSERVABILITY — INCIDENT NOTIFICATION",
            "=" * 72,
            f"Incident ID:                {incident_id}",
            f"Priority & Status:          {priority.value} | {status}",
            f"Affected Device / Service:  {affected_service}",
            f"Standardized Display Name:  {display_name}",
            f"Management IP:              {ip_str}",
            f"First Detected:             {first_eat}",
            f"Last Observed:              {last_eat}",
        ]
        if is_recovery:
            plain_lines.extend([
                f"Recovery Timestamp:         {rec_eat or last_eat}",
                f"Outage Duration:            {duration_str}",
                f"Current Service State:      {current_service_state or 'Operational / Recovered'}",
            ])
        plain_lines.extend([
            f"Responsible Team / Owner:   {responsible_team}",
            f"Impact & Confidence:        {impact_classification} (Confidence: {confidence_label})",
            f"Incident Link:              {incident_url}",
            "",
            "Problem Summary:",
            sanitize_sensitive_content(summary),
            "",
            "Primary Supporting Measurements:",
            *[f"  - {m}" for m in meas_list],
            "",
            f"Related Alerts Suppressed or Grouped ({len(grouped_list)}):",
            *([f"  - {g}" for g in grouped_list] if grouped_list else ["  - None"]),
            "",
            "Recommended Initial Troubleshooting Checks:",
            *[f"  - {c}" for c in checks_list],
            "-" * 72,
            f"Sender: {DEFAULT_SENDER_NAME} <{DEFAULT_SENDER_ADDRESS}>",
        ])
        plain_text = sanitize_sensitive_content("\n".join(plain_lines))

        banner_color = "#15803d" if is_recovery else (
            "#b91c1c" if priority == AlertPriority.P1 else (
                "#c2410c" if priority == AlertPriority.P2 else (
                    "#d97706" if priority == AlertPriority.P3 else "#2563eb"
                )
            )
        )

        recovery_rows_html = ""
        if is_recovery:
            recovery_rows_html = (
                f"<tr><td><b>Recovery Time</b></td><td>{html.escape(rec_eat or last_eat)}</td></tr>"
                f"<tr><td><b>Outage Duration</b></td><td>{html.escape(duration_str)}</td></tr>"
                f"<tr><td><b>Current Service State</b></td><td>{html.escape(current_service_state or 'Operational / Recovered')}</td></tr>"
            )

        meas_html = "".join(f"<li>{html.escape(m)}</li>" for m in meas_list)
        grouped_html = "".join(f"<li>{html.escape(g)}</li>" for g in grouped_list) or "<li>None</li>"
        checks_html = "".join(f"<li>{html.escape(c)}</li>" for c in checks_list)

        test_banner = (
            "<div style='background:#fef3c7;color:#92400e;padding:8px 16px;font-weight:bold;'>"
            "[CONTROLLED TEST MESSAGE — NO PRODUCTION INCIDENT CREATED]</div>"
            if et == "test"
            else ""
        )

        html_body = sanitize_sensitive_content(
            f"""<!DOCTYPE html>
<html>
<head><meta charset="utf-8"></head>
<body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Arial, sans-serif; background:#f8fafc; color:#0f172a; padding:16px;">
  <div style="max-width:680px;margin:0 auto;background:#ffffff;border:1px solid #cbd5e1;border-radius:6px;overflow:hidden;">
    {test_banner}
    <div style="background:{banner_color};color:#ffffff;padding:14px 20px;font-size:16px;font-weight:700;">
      [{html.escape(priority.value)}] {html.escape(incident_id)} — {html.escape(display_name)}
    </div>
    <div style="padding:18px 20px;font-size:14px;line-height:1.5;">
      <p><b>Summary:</b> {html.escape(sanitize_sensitive_content(summary))}</p>
      <table style="width:100%;border-collapse:collapse;margin:12px 0;font-size:13px;">
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;width:36%;"><b>Incident ID</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><code>{html.escape(incident_id)}</code></td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Priority &amp; Status</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(priority.value)} | {html.escape(status)}</td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Affected Device / Service</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(affected_service)}</td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Standardized Display Name</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><code>{html.escape(display_name)}</code></td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Management IP</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><code>{html.escape(ip_str)}</code></td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>First Detected (EAT)</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(first_eat)}</td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Last Observed (EAT)</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(last_eat)}</td></tr>
        {recovery_rows_html}
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Impact &amp; Confidence</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(impact_classification)} (Confidence: {html.escape(confidence_label)})</td></tr>
        <tr><td style="padding:6px;border-bottom:1px solid #e2e8f0;"><b>Responsible Team</b></td><td style="padding:6px;border-bottom:1px solid #e2e8f0;">{html.escape(responsible_team)}</td></tr>
      </table>
      <p><b>Primary Supporting Measurements:</b></p><ul>{meas_html}</ul>
      <p><b>Related Alerts Suppressed or Grouped ({len(grouped_list)}):</b></p><ul>{grouped_html}</ul>
      <p><b>Recommended Initial Troubleshooting Checks:</b></p><ul>{checks_html}</ul>
      <p><a href="{html.escape(incident_url, quote=True)}" style="display:inline-block;padding:8px 16px;background:#1d4ed8;color:#ffffff;text-decoration:none;border-radius:4px;font-weight:600;">Open Incident in Nawari / Zabbix</a></p>
    </div>
    <div style="background:#f1f5f9;color:#475569;padding:10px 20px;font-size:12px;">
      {html.escape(DEFAULT_SENDER_NAME)} &lt;{html.escape(DEFAULT_SENDER_ADDRESS)}&gt;
    </div>
  </div>
</body>
</html>"""
        )
        return subject, plain_text, html_body


class EnterpriseEmailService:
    """Coordinates recipient routing, flood prevention, email transport, and DB audit."""

    def __init__(
        self,
        store: Any,
        config: Optional[EnterpriseEmailConfig] = None,
        transport: Optional[EnterpriseMailTransport] = None,
        *,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self.store = store
        self.config = config or EnterpriseEmailConfig.from_env()
        self.transport = transport or EnterpriseMailTransport(self.config)
        self.clock = clock or getattr(store, "clock", time.time)
        self._routing_defaults = self._load_routing_defaults()
        self._seed_recipient_groups()

    def _load_routing_defaults(self) -> Dict[str, Any]:
        cfg_path = Path(self.config.routing_config_path or DEFAULT_ROUTING_CONFIG_PATH)
        if cfg_path.is_file():
            try:
                return json.loads(cfg_path.read_text(encoding="utf-8"))
            except Exception as exc:
                logger.warning("Failed to parse routing config %s: %s", cfg_path, exc)
        return {
            "recipient_groups": {
                "network_operations": {"display_name": "Network Operations", "category": "network_outage"},
                "communications_engineering": {"display_name": "Communications Engineering", "category": "voice_and_sip"},
                "infrastructure_operations": {"display_name": "Infrastructure Operations", "category": "server_infrastructure"},
                "nawari_platform_administration": {"display_name": "Nawari Platform Administration", "category": "monitoring_system"},
                "major_incident_response": {"display_name": "Major Incident Response", "category": "major_business_service"},
            },
            "notification_policies": DEFAULT_NOTIFICATION_POLICIES,
            "flood_protection": {
                "dedup_window_seconds": 300,
                "flap_threshold_count": 4,
                "flap_window_seconds": 600,
                "max_emails_per_incident_per_hour": 4,
                "max_retries": 5,
                "initial_retry_backoff_seconds": 60,
            },
        }

    def _seed_recipient_groups(self) -> None:
        groups = self._routing_defaults.get("recipient_groups", {})
        now = self.clock()
        with self.store.db.transaction() as s:
            for gid, meta in groups.items():
                s.execute(
                    "INSERT INTO email_recipient_groups ("
                    "group_id, display_name, category, primary_recipients_json, secondary_recipients_json, "
                    "escalation_contacts_json, cc_recipients_json, active, verified, updated_at"
                    ") VALUES (?, ?, ?, ?, ?, ?, ?, TRUE, ?, ?) "
                    "ON CONFLICT (group_id) DO NOTHING",
                    (
                        gid,
                        meta.get("display_name", gid),
                        meta.get("category", "network_outage"),
                        json.dumps(meta.get("primary_recipients", [])),
                        json.dumps(meta.get("secondary_recipients", [])),
                        json.dumps(meta.get("escalation_contacts", [])),
                        json.dumps(meta.get("cc_recipients", [])),
                        bool(meta.get("verified", False)),
                        now,
                    ),
                )

    def list_recipient_groups(self) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as s:
            rows = s.all("SELECT * FROM email_recipient_groups ORDER BY group_id ASC")
        result = []
        for row in rows:
            item = dict(row)
            item["primary_recipients"] = json.loads(item.pop("primary_recipients_json", "[]"))
            item["secondary_recipients"] = json.loads(item.pop("secondary_recipients_json", "[]"))
            item["escalation_contacts"] = json.loads(item.pop("escalation_contacts_json", "[]"))
            item["cc_recipients"] = json.loads(item.pop("cc_recipients_json", "[]"))
            result.append(item)
        return result

    def configure_recipient_group(
        self,
        group_id: str,
        *,
        primary_recipients: List[str],
        secondary_recipients: Optional[List[str]] = None,
        escalation_contacts: Optional[List[str]] = None,
        cc_recipients: Optional[List[str]] = None,
        verified: bool = True,
        require_non_empty: bool = True,
    ) -> Dict[str, Any]:
        primary = [validate_email_address(a) for a in primary_recipients]
        secondary = [validate_email_address(a) for a in (secondary_recipients or [])]
        escalation = [validate_email_address(a) for a in (escalation_contacts or [])]
        cc = [validate_email_address(a) for a in (cc_recipients or [])]
        if require_non_empty and not primary:
            raise EmptyRecipientConfigurationError(
                f"Recipient group '{group_id}' requires at least one valid primary recipient."
            )
        now = self.clock()
        with self.store.db.transaction() as s:
            existing = s.one("SELECT group_id, display_name, category FROM email_recipient_groups WHERE group_id=?", (group_id,))
            if not existing:
                raise ValueError(f"Unknown recipient group: {group_id}")
            s.execute(
                "UPDATE email_recipient_groups SET primary_recipients_json=?, secondary_recipients_json=?, "
                "escalation_contacts_json=?, cc_recipients_json=?, verified=?, updated_at=? WHERE group_id=?",
                (json.dumps(primary), json.dumps(secondary), json.dumps(escalation), json.dumps(cc), verified, now, group_id),
            )
        return next(g for g in self.list_recipient_groups() if g["group_id"] == group_id)

    def resolve_recipient_group_id(self, category: str, priority: AlertPriority) -> str:
        cat = (category or "").lower()
        if priority == AlertPriority.P1 and any(k in cat for k in ("major", "dcs", "flight", "total_outage", "business_service")):
            return "major_incident_response"
        if any(k in cat for k in ("voice", "sip", "avaya", "sbce", "g450", "cms", "telephony")):
            return "communications_engineering"
        if any(k in cat for k in ("monitoring", "zabbix", "telemetry", "collector", "nawari")):
            return "nawari_platform_administration"
        if any(k in cat for k in ("server", "infra", "hardware", "cpu", "memory", "disk", "os")):
            return "infrastructure_operations"
        return "network_operations"

    def resolve_recipients(
        self,
        *,
        category: str,
        priority: AlertPriority,
        event_type: str = "problem",
        group_override: Optional[str] = None,
        enforce_non_empty: bool = False,
    ) -> Tuple[str, List[str], List[str], Dict[str, Any]]:
        group_id = group_override or self.resolve_recipient_group_id(category, priority)
        groups = {g["group_id"]: g for g in self.list_recipient_groups()}
        grp = groups.get(group_id)
        if not grp:
            raise ValueError(f"Unknown recipient group '{group_id}'")

        if event_type.lower() == "escalation":
            esc = [validate_email_address(a) for a in grp.get("escalation_contacts", [])]
            if not esc:
                raise EscalationConfigurationError(
                    f"Escalation for group '{group_id}' cannot proceed without dedicated escalation_contacts."
                )
            if set(esc) == set(grp.get("primary_recipients", [])):
                raise EscalationConfigurationError(
                    f"Escalation contacts for '{group_id}' must differ from the primary mailbox."
                )
            to_list = esc
            cc_list = [validate_email_address(a) for a in grp.get("secondary_recipients", [])]
        else:
            to_list = [validate_email_address(a) for a in grp.get("primary_recipients", [])]
            cc_list = [validate_email_address(a) for a in (grp.get("secondary_recipients", []) + grp.get("cc_recipients", []))]

        if enforce_non_empty and not to_list:
            raise EmptyRecipientConfigurationError(
                f"Production notification policy rejected: recipient group '{group_id}' has zero configured recipients."
            )
        return group_id, to_list, cc_list, grp

    def record_lifecycle_event(
        self,
        *,
        tenant: str,
        incident_id: str,
        event_type: str,
        old_value: Optional[str],
        new_value: Optional[str],
        actor: str,
        notes: str = "",
    ) -> str:
        audit_id = f"ila-{uuid.uuid4().hex[:12]}"
        now = self.clock()
        with self.store.db.transaction() as s:
            s.execute(
                "INSERT INTO incident_lifecycle_audit (audit_id, tenant, incident_id, event_type, old_value, new_value, actor, notes, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (audit_id, tenant, incident_id, event_type, old_value, new_value, actor, sanitize_sensitive_content(notes), now),
            )
        return audit_id

    def _should_dampen_for_rate_limit(self, tenant: str, incident_id: str, event_type: str, now: float) -> Optional[str]:
        if event_type.lower() in ("problem", "recovery", "resolved", "escalation", "test"):
            return None
        flood_cfg = self._routing_defaults.get("flood_protection", {})
        max_per_hour = int(flood_cfg.get("max_emails_per_incident_per_hour", 4))
        with self.store.db.transaction() as s:
            recent = s.all(
                "SELECT created_at FROM email_notification_audit WHERE tenant=? AND incident_id=? "
                "AND created_at>=? AND delivery_state IN ('provider_accepted','confirmed_delivered','shadow_recorded','pending')",
                (tenant, incident_id, now - 3600.0),
            )
        if len(recent) >= max_per_hour:
            return f"Rate limit exceeded ({len(recent)}/{max_per_hour} emails in 1h for incident {incident_id})"
        return None

    def dispatch_incident_notification(
        self,
        *,
        tenant: str,
        incident_id: str,
        event_type: str,
        priority: AlertPriority,
        status: str,
        affected_service: str,
        display_name: str,
        management_ip: Optional[str],
        category: str,
        first_detected_at: float,
        last_observed_at: float,
        summary: str,
        impact_classification: str,
        confidence_label: str,
        supporting_measurements: List[str],
        related_alerts_grouped: Optional[List[str]] = None,
        troubleshooting_checks: Optional[List[str]] = None,
        incident_url: str = "",
        group_override: Optional[str] = None,
        lifecycle_seq: str = "1",
        recovered_at: Optional[float] = None,
        current_service_state: Optional[str] = None,
        in_maintenance: bool = False,
        is_flapping: bool = False,
        critical_monitoring_coverage_failure: bool = False,
        persistence_elapsed_seconds: float = 0.0,
    ) -> Dict[str, Any]:
        """Evaluate policy, check flood controls, render template, and dispatch/journal email."""
        now = self.clock()
        policies = self._routing_defaults.get("notification_policies", DEFAULT_NOTIFICATION_POLICIES)
        policy = policies.get(priority.value, DEFAULT_NOTIFICATION_POLICIES["P3"])

        group_id, to_list, cc_list, grp = self.resolve_recipients(
            category=category,
            priority=priority,
            event_type=event_type,
            group_override=group_override,
            enforce_non_empty=bool(self.config.enabled and not self.config.test_mode and priority != AlertPriority.INFORMATIONAL),
        )
        responsible_team = grp.get("display_name", group_id)

        subject, plain_text, html_body = IncidentEmailTemplateRenderer.render(
            event_type=event_type,
            priority=priority,
            incident_id=incident_id,
            status=status,
            affected_service=affected_service,
            display_name=display_name,
            management_ip=management_ip,
            first_detected_at=first_detected_at,
            last_observed_at=last_observed_at,
            summary=summary,
            impact_classification=impact_classification,
            confidence_label=confidence_label,
            supporting_measurements=supporting_measurements,
            related_alerts_grouped=related_alerts_grouped or [],
            troubleshooting_checks=troubleshooting_checks or [],
            responsible_team=responsible_team,
            incident_url=incident_url or f"https://mon-grafana01.kenya-airways.com/?section=incidents&incident={incident_id}",
            recovered_at=recovered_at,
            current_service_state=current_service_state,
        )

        idemp_raw = f"{tenant}|{incident_id}|{event_type.lower()}|{lifecycle_seq}|{','.join(sorted(to_list))}"
        idempotency_key = hashlib.sha256(idemp_raw.encode("utf-8")).hexdigest()

        with self.store.db.transaction() as s:
            existing = s.one(
                "SELECT audit_id, delivery_state, notification_id FROM email_notification_audit WHERE idempotency_key=?",
                (idempotency_key,),
            )
            if existing:
                return {
                    "status": "deduplicated_idempotent",
                    "audit_id": existing["audit_id"],
                    "notification_id": existing["notification_id"],
                    "delivery_state": existing["delivery_state"],
                    "deduplicated": True,
                }

        # Policy suppression checks
        suppress_reason: Optional[str] = None
        if priority == AlertPriority.INFORMATIONAL:
            suppress_reason = "Informational event stored in history; routine email suppressed by policy."
        elif in_maintenance:
            suppress_reason = "Host/service is within an active maintenance window."
        elif is_flapping and event_type.lower() in ("problem", "update"):
            suppress_reason = "Flapping detected; repeated alerts dampened."
        elif policy.get("dispatch_mode") == "after_persistence" and event_type.lower() == "problem":
            req_sec = float(policy.get("persistence_seconds", 300))
            if persistence_elapsed_seconds < req_sec:
                suppress_reason = f"Awaiting P3 persistence window ({persistence_elapsed_seconds:.0f}s < {req_sec:.0f}s)."
        elif policy.get("dispatch_mode") == "digest_or_delayed" and event_type.lower() == "problem" and not critical_monitoring_coverage_failure:
            suppress_reason = "P4 condition deferred to delayed digest policy."
        else:
            suppress_reason = self._should_dampen_for_rate_limit(tenant, incident_id, event_type, now)

        audit_id = f"ema-{uuid.uuid4().hex[:12]}"
        notif_id = f"ntf-em-{uuid.uuid4().hex[:10]}"

        if suppress_reason:
            state = "suppressed_policy"
            send_res = TransportSendResult(accepted=False, delivery_state=state, error=suppress_reason)
        elif not self.config.enabled or self.config.provider == EmailTransportProvider.UNCONFIGURED or not self.config.sender_authorized_verified:
            state = "suppressed_disabled"
            reason = (
                "Email delivery disabled by NAWARI_EMAIL_ENABLED=false."
                if not self.config.enabled
                else (
                    "Transport provider unconfigured."
                    if self.config.provider == EmailTransportProvider.UNCONFIGURED
                    else "Exchange sending authorization pending verification (NAWARI_EMAIL_SENDER_AUTHORIZED=false)."
                )
            )
            send_res = TransportSendResult(accepted=False, delivery_state=state, error=reason)
        elif not to_list:
            raise EmptyRecipientConfigurationError(
                f"Cannot dispatch live notification for group '{group_id}' with zero configured recipients."
            )
        else:
            send_res = self.transport.send(
                recipients=to_list,
                cc_recipients=cc_list,
                subject=subject,
                plain_text=plain_text,
                html_body=html_body,
                incident_id=incident_id,
            )

        next_retry = (now + self.config.initial_backoff_seconds) if send_res.delivery_state == "retry_scheduled" else None
        attempts = 1 if send_res.delivery_state in ("provider_accepted", "retry_scheduled", "failed_permanent") else 0

        with self.store.db.transaction() as s:
            s.execute(
                "INSERT INTO email_notification_audit ("
                "audit_id, tenant, incident_id, notification_id, idempotency_key, event_type, priority, "
                "recipient_group_id, recipients_json, sender_address, transport_provider, subject, delivery_state, "
                "provider_message_id, provider_response_json, attempts, next_retry_at, last_error, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    audit_id,
                    tenant,
                    incident_id,
                    notif_id,
                    idempotency_key,
                    event_type.lower(),
                    priority.value,
                    group_id,
                    json.dumps(to_list),
                    self.config.sender_address,
                    self.config.provider.value,
                    subject,
                    send_res.delivery_state,
                    send_res.provider_message_id,
                    json.dumps(send_res.response_meta),
                    attempts,
                    next_retry,
                    send_res.error,
                    now,
                    now,
                ),
            )
            s.execute(
                "INSERT INTO notification_outbox ("
                "notification_id, tenant, incident_id, destination, channel, state, payload_json, attempts, created_at, delivered_at, last_error"
                ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    notif_id,
                    tenant,
                    incident_id,
                    group_id,
                    f"email:{self.config.provider.value}",
                    "delivered" if send_res.accepted else ("failed" if send_res.permanent_failure else "pending" if send_res.delivery_state == "retry_scheduled" else "shadow_suppressed"),
                    json.dumps({"subject": subject, "recipient_group": group_id, "recipients": to_list, "delivery_state": send_res.delivery_state}),
                    attempts,
                    now,
                    now if send_res.accepted else None,
                    send_res.error,
                ),
            )

        return {
            "status": send_res.delivery_state,
            "audit_id": audit_id,
            "notification_id": notif_id,
            "recipient_group_id": group_id,
            "recipients": to_list,
            "subject": subject,
            "delivery_state": send_res.delivery_state,
            "provider_accepted": send_res.accepted,
            "confirmed_delivered": False,
            "error": send_res.error,
            "deduplicated": False,
        }

    def send_test_email(
        self,
        *,
        tenant: str,
        recipient: str,
        actor: str = "admin",
        force_preview_only: bool = False,
    ) -> Dict[str, Any]:
        """
        Safe controlled test mode: validates recipient, renders a clearly identified [TEST]
        email without opening a production incident, and sends only if transport is authorized.
        """
        clean_recipient = validate_email_address(recipient)
        if self.config.allowed_test_recipients and clean_recipient not in self.config.allowed_test_recipients:
            raise InvalidRecipientAddressError(
                f"Test recipient '{clean_recipient}' is not in NAWARI_EMAIL_TEST_RECIPIENTS."
            )

        now = self.clock()
        subject, plain_text, html_body = IncidentEmailTemplateRenderer.render(
            event_type="test",
            priority=AlertPriority.INFORMATIONAL,
            incident_id="TEST-CONTROLLED",
            status="CONTROLLED_DELIVERY_TEST",
            affected_service="Nawari Enterprise Email Pipeline",
            display_name="mon-grafana01-10.2.1.58-HUB",
            management_ip="10.2.1.58",
            first_detected_at=now,
            last_observed_at=now,
            summary="Controlled end-to-end email transport test for Nawari Network Observability. No production incident has been created.",
            impact_classification="controlled_test",
            confidence_label="VERIFIED_TEST",
            supporting_measurements=[f"Provider: {self.config.provider.value}", f"Sender: {self.config.sender_address}"],
            related_alerts_grouped=[],
            troubleshooting_checks=["Confirm receipt of this [TEST] email and verify SPF/DKIM/DMARC headers."],
            responsible_team="Nawari Platform Administration",
            incident_url="https://10.2.1.58:18443/",
        )

        ready, reason = self.config.is_transport_ready()
        if force_preview_only or not ready or not self.config.sender_authorized_verified:
            state = "suppressed_disabled"
            note = reason if not ready else "Controlled test rendered; live send blocked until Exchange sending authorization is verified."
            send_res = TransportSendResult(accepted=False, delivery_state=state, error=note)
        else:
            send_res = self.transport.send(
                recipients=[clean_recipient],
                subject=subject,
                plain_text=plain_text,
                html_body=html_body,
                incident_id="TEST-CONTROLLED",
            )

        audit_id = f"ema-test-{uuid.uuid4().hex[:10]}"
        notif_id = f"ntf-test-{uuid.uuid4().hex[:8]}"
        with self.store.db.transaction() as s:
            s.execute(
                "INSERT INTO email_notification_audit ("
                "audit_id, tenant, incident_id, notification_id, idempotency_key, event_type, priority, "
                "recipient_group_id, recipients_json, sender_address, transport_provider, subject, delivery_state, "
                "provider_message_id, provider_response_json, attempts, next_retry_at, last_error, created_at, updated_at"
                ") VALUES (?, ?, ?, ?, ?, 'test', 'INFORMATIONAL', 'test_recipient', ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)",
                (
                    audit_id,
                    tenant,
                    "TEST-CONTROLLED",
                    notif_id,
                    f"test-{uuid.uuid4().hex}",
                    json.dumps([clean_recipient]),
                    self.config.sender_address,
                    self.config.provider.value,
                    subject,
                    send_res.delivery_state,
                    send_res.provider_message_id,
                    json.dumps(send_res.response_meta),
                    1 if send_res.accepted else 0,
                    send_res.error,
                    now,
                    now,
                ),
            )

        return {
            "audit_id": audit_id,
            "recipient": clean_recipient,
            "sender": self.config.formatted_from_header(),
            "subject": subject,
            "delivery_state": send_res.delivery_state,
            "provider_accepted": send_res.accepted,
            "confirmed_delivered": False,
            "error": send_res.error,
            "production_incident_created": False,
            "actor": actor,
        }

    def retry_due_notifications(
        self,
        *,
        tenant: str,
        render_callback: Optional[Callable[[Dict[str, Any]], Tuple[str, str]]] = None,
    ) -> Dict[str, Any]:
        """Retry scheduled notifications with exponential backoff and dead-letter escalation."""
        now = self.clock()
        with self.store.db.transaction() as s:
            due = s.all(
                "SELECT * FROM email_notification_audit WHERE tenant=? AND delivery_state='retry_scheduled' "
                "AND (next_retry_at IS NULL OR next_retry_at<=?) ORDER BY created_at ASC LIMIT 50",
                (tenant, now),
            )

        retried = 0
        accepted = 0
        dead_lettered = 0
        for row in due:
            retried += 1
            rcpts = json.loads(row["recipients_json"])
            plain, html_body = (
                render_callback(dict(row))
                if render_callback
                else (f"Retry notification for {row['incident_id']}: {row['subject']}", f"<p>{html.escape(row['subject'])}</p>")
            )
            res = self.transport.send(
                recipients=rcpts,
                subject=row["subject"],
                plain_text=plain,
                html_body=html_body,
                incident_id=row["incident_id"],
            )
            attempts = int(row["attempts"]) + 1
            if res.accepted:
                new_state = "provider_accepted"
                next_retry = None
                accepted += 1
            elif res.permanent_failure or attempts >= self.config.max_retries:
                new_state = "dead_letter"
                next_retry = None
                dead_lettered += 1
            else:
                new_state = "retry_scheduled"
                next_retry = now + self.config.initial_backoff_seconds * (2 ** (attempts - 1))

            with self.store.db.transaction() as s:
                s.execute(
                    "UPDATE email_notification_audit SET delivery_state=?, attempts=?, next_retry_at=?, "
                    "provider_message_id=?, provider_response_json=?, last_error=?, updated_at=? WHERE audit_id=?",
                    (
                        new_state,
                        attempts,
                        next_retry,
                        res.provider_message_id,
                        json.dumps(res.response_meta),
                        res.error,
                        now,
                        row["audit_id"],
                    ),
                )
        return {"retried": retried, "accepted": accepted, "dead_lettered": dead_lettered}

    def list_audit_records(self, tenant: str, limit: int = 50) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as s:
            rows = s.all(
                "SELECT * FROM email_notification_audit WHERE tenant=? ORDER BY created_at DESC LIMIT ?",
                (tenant, max(1, min(limit, 200))),
            )
        return [dict(r) for r in rows]

    def list_lifecycle_audit(self, tenant: str, incident_id: Optional[str] = None, limit: int = 100) -> List[Dict[str, Any]]:
        with self.store.db.transaction() as s:
            if incident_id:
                rows = s.all(
                    "SELECT * FROM incident_lifecycle_audit WHERE tenant=? AND incident_id=? ORDER BY created_at DESC LIMIT ?",
                    (tenant, incident_id, max(1, min(limit, 200))),
                )
            else:
                rows = s.all(
                    "SELECT * FROM incident_lifecycle_audit WHERE tenant=? ORDER BY created_at DESC LIMIT ?",
                    (tenant, max(1, min(limit, 200))),
                )
        return [dict(r) for r in rows]
