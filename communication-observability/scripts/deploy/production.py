"""Installed server entry point. Read release data exclusively from the configured GitHub origin."""

from __future__ import annotations
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import pwd
import re
import socket
import sys
import tempfile
import stat
from ipaddress import IPv4Address
from scripts.deploy import dubai, release
from scripts.deploy.core import Core, invoke
from scripts.deploy.dubai import require

STATE = Path("/var/lib/nawari-deploy")
CONFIG = Path("/etc/nawari-deploy")
BUILD = "Build release"
ACTIVATE = "Activate on mon-grafana01"


def validate(run: dict, jobs: list, owner: str, sha: str, action: str, component: str) -> None:
    require(
        action in {"status", "logs", "deploy", "rollback"} and component in {"monitoring", "core"},
        "scope",
    )
    require(
        run["actor"]["login"] == run["triggering_actor"]["login"] == owner and owner != "",
        "administrator",
    )
    require(
        run["status"] == "in_progress"
        and run["event"] == "workflow_dispatch"
        and run["path"] == ".github/workflows/deploy.yml"
        and run["head_branch"] == "main"
        and run["head_sha"] == sha
        and re.fullmatch("[0-9a-f]{40}", sha) is not None,
        "workflow identity",
    )
    require(
        re.fullmatch(f"Nawari {action} {component} (manual|[0-9a-f]{{24}})", run["display_title"])
        is not None,
        "operation",
    )
    require(
        any(j["name"] == BUILD and j.get("conclusion") == "success" for j in jobs), "build failed"
    )
    require(
        any(j["name"] == ACTIVATE and j.get("status") == "in_progress" for j in jobs),
        "no active deployment",
    )


def github(repo: str, path: str, token: str, raw: bool = False):
    h = HTTPSConnection("api.github.com", timeout=20)
    try:
        headers = {
            "User-Agent": "nawari-delivery",
            "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
            "Authorization": "Bearer " + token,
        }
        h.request("GET", "/repos/" + repo + "/" + path, headers=headers)
        response = h.getresponse()
        require(response.status == 200, "GitHub read failed " + str(response.status))
        data = response.read(5_000_001)
        require(len(data) <= 5_000_000, "oversize response")
        return data if raw else json.loads(data)
    finally:
        h.close()


def read_config(path: Path) -> dict:
    for parent in (path.parent, path):
        status = parent.lstat()
        kind = stat.S_ISREG if parent == path else stat.S_ISDIR
        require(
            kind(status.st_mode) and status.st_uid == 0 and status.st_mode & 0o027 == 0,
            "unprotected target",
        )
    site = json.loads(path.read_bytes())
    for field in ("server_ip", "ip"):
        require(
            IPv4Address(site[field]).is_private and not IPv4Address(site[field]).is_loopback,
            "invalid address",
        )
    require(site["server_ip"] != site["ip"] and site["port"] == 18443, "invalid endpoint")
    for field in ("hostid", "interfaceid"):
        require(re.fullmatch("[1-9][0-9]{0,19}", site[field]) is not None, "invalid identifier")
    for field in ("device", "datasource", "loki"):
        require(
            re.fullmatch("[a-zA-Z0-9_-]{1,64}", site[field]) is not None, "invalid site binding"
        )
    return site


def main() -> None:
    os.umask(0o077)
    require(
        socket.gethostname().split(".")[0] == "mon-grafana01"
        and pwd.getpwuid(os.geteuid()).pw_name == "nawari-deploy",
        "server identity",
    )
    site = read_config(CONFIG / "target.json")
    repo = site["repository"]
    require(re.fullmatch(r"[a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+", repo) is not None, "repository")
    number, action, component = sys.argv[1:]
    require(re.fullmatch("[1-9][0-9]{0,18}", number) is not None, "run id")
    token = sys.stdin.readline(4096).strip()
    require(bool(token), "missing workflow credential")
    run = github(repo, "actions/runs/" + number, token)
    jobs = github(
        repo, f"actions/runs/{number}/attempts/{int(run['run_attempt'])}/jobs?per_page=100", token
    )["jobs"]
    sha = github(repo, "commits/main", token)["sha"]
    validate(run, jobs, site["administrator"], sha, action, component)
    with release.lock(STATE):
        key = STATE / ("run-" + number)
        with key.open("x") as f:
            print(sha, action, component, file=f)
        root = STATE / component
        payload = {}
        target: Core | dubai.DubaiTarget
        if component == "monitoring":
            target = dubai.DubaiTarget(site, lambda: invoke("health"))
            if action == "deploy":
                with tempfile.TemporaryDirectory() as tmp:
                    for name in ("GS-01.json", "GS-02.json", "GS-03.json"):
                        data = github(
                            repo,
                            "contents/communication-observability/provisioning/grandstream/polling/"
                            + name
                            + "?ref="
                            + sha,
                            token,
                            True,
                        )
                        (Path(tmp) / name).write_bytes(data)
                    payload = dubai.build(Path(tmp), site)
        else:
            target = Core()
            if action == "deploy":
                jobs_with_digest = [
                    s["name"]
                    for j in jobs
                    if j["name"] == ACTIVATE
                    for s in j["steps"]
                    if s["name"].startswith("Image sha256:")
                ]
                require(len(jobs_with_digest) == 1, "missing immutable image digest")
                payload = {"digest": jobs_with_digest[0].split(" ", 1)[1], "revision": sha}
        release.run(root, target, action, sha, payload)


if __name__ == "__main__":
    main()
