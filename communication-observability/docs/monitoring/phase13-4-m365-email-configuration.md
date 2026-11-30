# Phase 13.4 — Microsoft 365 Email Integration & Modern Auth Runbook

## Centralized Nawari email

The Entra application **App Observability** is the registered identity for the centralized Nawari sender. Use these settings for the centralized transport. The Zabbix media types described below have their own configuration.

| Setting | Value |
| --- | --- |
| Application (client) ID | `a455aaa3-60f1-45e7-8aa9-3f07584250f4` |
| Reported object ID | `52f9759c-22ca-48b4-9e05-12dbd72af313` |
| Sender mailbox | `network.alerts@kenya-airways.com` |
| Confirmed directory (tenant) ID | `dd74aad9-c569-463a-bc17-0ba25a8fa388` |

Use the application ID for `NAWARI_EMAIL_CLIENT_ID` and the confirmed Kenya Airways directory ID for `NAWARI_EMAIL_TENANT_ID`. For Exchange application RBAC, verify the supplied object ID against the service principal under **Entra → Enterprise applications → App Observability**. [Microsoft tenant metadata](https://login.microsoftonline.com/kenya-airways.com/v2.0/.well-known/openid-configuration) · [Exchange Online application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac)

For the Graph transport, confirm app-only `Mail.Send` authorization scoped to the sender mailbox. Graph's `/users/{id | userPrincipalName}/sendMail` endpoint uses the configured sender address here, so verify it is the mailbox's user principal name. [Microsoft Graph sendMail](https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0)

### Core API commissioning

1. Build and approve an image containing the enterprise email module. Verify migration 036 in an isolated PostgreSQL upgrade and restore rehearsal before using the production review gate. [Production deployment review gate](../../../network%20observability/docs/production-deployment-review-gate.md)
2. Merge the [Graph email override](../../../network%20observability/server/core/compose.email.yaml) with the verified core release Compose file. The override configures the API with the confirmed tenant, app and sender. Provision the client secret securely as a runtime file outside Git. Set `NAWARI_EMAIL_SECRET_SOURCE` to its host path if using a different location. The container runs as UID 10001 and must be able to read the mounted file. Put the [routing policy](../../../network%20observability/config/email-routing.v1.json) at the override's expected path or set `NAWARI_EMAIL_ROUTING_SOURCE` in the release environment.
3. Verify the redacted `GET /api/v1/alerts/email/config` response on the approved deployment. After Exchange confirms the mailbox scope, set `NAWARI_EMAIL_SENDER_AUTHORIZED=true` and use `NAWARI_EMAIL_TEST_RECIPIENTS` only for the four approved communications test recipients: `John.Gacomo@kenya-airways.com`, `Robinson.Wainaina@kenya-airways.com`, `Pascal.Gathungu@kenya-airways.com`, and `Mercy.Vaati@kenya-airways.com`. Leave `NAWARI_EMAIL_ENABLED=false` for the controlled test. An authorized operator can then use `POST /api/v1/alerts/email/test` and verify delivery at each approved mailbox.
4. Review the intended recipient groups and delivery behavior before approving incident delivery. The Graph override is for the API email endpoints. The current worker entry point has no automatic enterprise-email retry loop.

On 27 November 2026 the production core database was at migration 35, and the API and worker images did not contain the enterprise email module. Read-only HTTPS checks from the running API reached both Entra tenant metadata and Microsoft Graph metadata. Those checks establish connectivity. Graph authentication and message delivery are still pending.

## 1. Overview & Current Provisioning State

To provide reliable email notification delivery for Avaya communication alerts, Nawari provisions declarative Zabbix 7.4 Media Types and user recipient configurations.

The following four communications recipients are approved for the controlled email commissioning test. They are not evidence of an enabled Zabbix media type or of completed delivery verification:
- **John Gacomo:** `John.Gacomo@kenya-airways.com`
- **Robinson Wainaina:** `Robinson.Wainaina@kenya-airways.com`
- **Pascal Gathungu:** `Pascal.Gathungu@kenya-airways.com`
- **Mercy Vaati:** `Mercy.Vaati@kenya-airways.com`

---

## 2. Configuration Parameters & Classification

| Parameter | Native SMTP Media Type | Modern Auth OAuth 2.0 AlertScript |
| :--- | :--- | :--- |
| **Media Type Name** | `Microsoft 365 Email` | `Office365 Modern Auth OAuth` |
| **Zabbix Driver** | `EMAIL` (Native Zabbix SMTP) | `SCRIPT` (`zabbix_m365_oauth_sender.py`) |
| **Host / Endpoint** | `smtp.office365.com` | `login.microsoftonline.com` / Graph API |
| **Port / Security** | Port `587` with mandatory `STARTTLS` | HTTPS Port `443` (TLS 1.3) |
| **Certificate Peer Verification** | `YES` (Strict CA validation) | `YES` (System CA trust store) |
| **Certificate Host Verification** | `YES` (Strict CN/SAN check) | `YES` (Strict hostname verification) |
| **Authentication Flow** | Basic SMTP Auth / App Password | OAuth 2.0 Client Credentials (`Mail.Send`) |
| **Current Safety State** | `status: DISABLED` (Secrets blank) | Exits cleanly (`code 0`) when unconfigured |
| **Delivery Verification Status** | `CONFIGURED_UNVERIFIED` | `CONFIGURED_UNVERIFIED` |

> [!CAUTION]
> **Safety Principle:**
> Zero unsolicited test emails are dispatched to `@kenya-airways.com` mailboxes during local staging or simulation.
> Microsoft 365 credentials remain unconfigured in Git.
> Delivery status is truthfully reported as **`CONFIGURED_UNVERIFIED`** until customer credentials are supplied and an authorized delivery rehearsal is executed.

---

## 3. Production Activation Runbook

When the customer administrator provides Microsoft 365 credentials, execute the following procedure:

### Option A: Modern Authentication OAuth 2.0 (Recommended by Microsoft)
Microsoft is deprecating legacy Basic Authentication across Exchange Online. Modern Authentication via Microsoft Entra ID provides superior token-based security:

1. **Azure App Registration:**
   - In **Microsoft Entra admin center**, register `Nawari Telephony Alerting`.
   - Grant Application Permission: `Mail.Send`.
   - Grant Admin Consent for the organization.
   - Generate Client Secret and note Application (client) ID and Directory (tenant) ID.

2. **Deploy AlertScript:**
   ```bash
   cp /Users/madeira/Desktop/Projects/nawari/scripts/zabbix_m365_oauth_sender.py /usr/lib/zabbix/alertscripts/
   chmod +x /usr/lib/zabbix/alertscripts/zabbix_m365_oauth_sender.py
   ```

3. **Set Environment Secrets (outside Git):**
   ```bash
   export M365_TENANT_ID="<tenant-guid>"
   export M365_CLIENT_ID="<client-guid>"
   export M365_CLIENT_SECRET="<client-secret>"
   export M365_SENDER_ADDRESS="telephony-noc@kenya-airways.com"
   ```

4. **Import & Enable Media Type in Zabbix:**
   - In Zabbix Frontend: **Administration -> Media types -> Import**
   - Upload `provisioning/zabbix/media_types/media_type_office365_oauth.yaml`
   - Set Status: **Enabled**.

### Option B: Native SMTP Client Submission
If the tenant retains SMTP AUTH enabled on a dedicated service mailbox:
1. Navigate to: **Administration -> Media types -> Import**
2. Upload: `provisioning/zabbix/media_types/media_type_office365.yaml`
3. Edit the media type:
   - **Username:** `telephony-noc@kenya-airways.com`
   - **Password:** `<service-account-password-or-app-password>`
   - **Status:** **Enabled**.
4. Test with an authorized staging mailbox before enabling production alerts.
