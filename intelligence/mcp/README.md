# Official Zabbix 8.0 MCP candidate

This is a **disabled deployment candidate**. It uses the official Zabbix 8.0.0
MCP image at an immutable registry digest, exposes no host port, requires TLS,
and allows only `hostgroup_get`, `host_get`, `trigger_get`, `problem_get`, and
`maintenance_get`. The last deny rule rejects every other tool. It does not
contain an API token. Do not start it as a production service until the
deployment review gate approves the endpoint, certificate, egress route,
read-only identities, rate limits, and resource budget.

The official MCP server uses Streamable HTTP at `https://<mcp-host>:8443/mcp`.
It forwards a distinct Zabbix API bearer token on **every** request. Configure
the connection for each authorized user in Open WebUI; a shared token would
collapse Network and Communications permissions. Keep the token out of Git,
Compose environment, command arguments, and chat context. The Open WebUI
candidate currently has external tool servers disabled; a later approved
release must enable that setting and verify per-user headers and effective
host-group permissions before making the tool visible.

For an approved deployment, combine `compose.yaml` and `compose.mcp.yaml` in
one Compose project. Set the three required non-secret variables to the
validated HTTPS Zabbix API URL ending in `/api_jsonrpc.php`, the exact Open WebUI container source address
or CIDR, and a protected directory containing `tls.crt` and `tls.key`. The
certificate must be trusted by Open WebUI and match the hostname it uses to
reach the MCP service. Pin a trusted CA for the MCP container's connection to
the Zabbix API. Firewall `mcp_egress` to that endpoint only. Run the official
binary's `-T` configuration check and check the resulting tool list using
`check_tools`; verify each team's actual host-group inventory with a distinct
read-only token, passing the complete `hostgroup_get` response to
`check_group_scope`. That check rejects truncated and incomplete responses;
the authorized inventory must be obtained independently. A `tools/list`
response by itself does not prove API access.

The official server has no paging: each read response has a limit (default
100, maximum 1000) and a size cap (default 64K). A truncated result must be
narrowed by host, group, or search; it is never evidence that the remaining
entities do not exist. The official tool inventory does **not** include a
trends or generic event-history tool. Item and history tools are denied here
because item keys and text/log values can contain secrets; qualifying those
capabilities requires a separate review and narrower adapter or data policy.
No live Zabbix call or model-driven invocation is claimed by this slice.

Sources: [Zabbix 8.0 MCP server](https://www.zabbix.com/documentation/8.0/en/manual/concepts/mcp_server),
[tools and limits](https://www.zabbix.com/documentation/8.0/en/manual/concepts/mcp_server/tools),
[configuration parameters](https://www.zabbix.com/documentation/8.0/en/manual/concepts/mcp_server/mcp_server_params),
[Open WebUI MCP integration](https://docs.openwebui.com/features/extensibility/mcp/).
