"""Checks for an MCP connection before allowing operational use."""

from collections.abc import Iterable, Mapping

# Initial safe subset. The official server denies item, interface and history
# by default because item keys and text/log values may contain credentials.
ALLOWED_TOOLS = (
    "hostgroup_get",
    "host_get",
    "trigger_get",
    "problem_get",
    "maintenance_get",
)


def check_tools(tools: Iterable[Mapping[str, object]]) -> None:
    """Fail closed if an MCP server exposes a different tool set."""
    names = [tool.get("name") for tool in tools]
    if len(names) != len(ALLOWED_TOOLS) or set(names) != set(ALLOWED_TOOLS):
        raise ValueError(
            "MCP tool inventory differs from the approved read-only subset"
        )


def check_group_scope(response: Mapping[str, object], allowed: set[str]) -> None:
    """Require a complete hostgroup_get response matching the approved scope."""
    groups = response.get("results")
    count = response.get("count")
    if (
        not isinstance(groups, list)
        or not all(isinstance(group, dict) for group in groups)
        or type(count) is not int
        or count != len(groups)
        or response.get("truncated") is not False
    ):
        raise ValueError("MCP host-group inventory is incomplete")
    observed = {str(group.get("groupid", "")) for group in groups}
    if not allowed or not observed or observed != allowed:
        raise ValueError("MCP token host-group scope differs from the approved scope")
