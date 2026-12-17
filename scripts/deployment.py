"""Dispatch and wait for the exact default-branch workflow. No local deploy shortcut."""

import json
import os
import re
import secrets
import subprocess
import sys
import time
from http.client import HTTPSConnection


def main():
    action = sys.argv[1]
    component = os.environ["COMPONENT"]
    if action not in {"deploy", "status", "logs", "rollback"} or component not in {
        "monitoring",
        "core",
    }:
        sys.exit("Unknown action or component")

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    match = re.fullmatch(
        r"(?:https://github.com/|git@github.com:)([a-zA-Z0-9_-]+/[a-zA-Z0-9_-]+)(?:\.git)?",
        git("remote", "get-url", "origin"),
    )
    if not match:
        sys.exit("Expected a GitHub origin")
    repo = match[1]
    sha = git("rev-parse", "HEAD")
    if action == "deploy" and (
        git("status", "--porcelain")
        or git("ls-remote", "origin", "refs/heads/main").split()[0] != sha
    ):
        sys.exit("Deploy requires a clean checkout at GitHub main. Nothing dispatched.")
    token = os.getenv("GH_TOKEN") or os.getenv("GITHUB_TOKEN")
    if not token:
        try:
            token = subprocess.check_output(
                ["gh", "auth", "token", "--hostname", "github.com"],
                text=True,
                stderr=subprocess.DEVNULL,
            ).strip()
        except (OSError, subprocess.CalledProcessError):
            sys.exit("Configure GitHub CLI login or GH_TOKEN with workflow dispatch access.")

    def api(path, body=None):
        conn = HTTPSConnection("api.github.com", timeout=25)
        try:
            conn.request(
                "GET" if body is None else "POST",
                f"/repos/{repo}/actions/" + path,
                None if body is None else json.dumps(body),
                {
                    "Authorization": "Bearer " + token,
                    "User-Agent": "nawari",
                    "Content-Type": "application/json",
                },
            )
            response = conn.getresponse()
            if response.status not in (200, 201, 204):
                sys.exit(f"GitHub returned {response.status} for {path}")
            return json.loads(response.read() or b"{}")
        finally:
            conn.close()

    key = secrets.token_hex(12)
    workflow = "workflows/deploy.yml/"
    api(
        workflow + "dispatches",
        {
            "ref": "main",
            "inputs": {
                "action": action,
                "component": component,
                "request": key,
                "expected_sha": sha if action == "deploy" else "",
            },
        },
    )
    number = None
    for _ in range(480):
        if not number:
            for run in api(workflow + "runs?branch=main&event=workflow_dispatch&per_page=50")[
                "workflow_runs"
            ]:
                if run["display_title"] == f"Nawari {action} {component} {key}":
                    number = run["id"]
                    print(run["html_url"], flush=True)
                    break
        if number:
            run = api(f"runs/{number}")
            if run["status"] == "completed":
                print(action, component, run["conclusion"])
                if run["conclusion"] != "success":
                    sys.exit(1)
                jobs = api(f"runs/{number}/jobs")["jobs"]
                if not any(
                    j["name"] == "Activate on mon-grafana01" and j["conclusion"] == "success"
                    for j in jobs
                ):
                    sys.exit("No verified deployment job")
                if action == "deploy" and run["head_sha"] != sha:
                    sys.exit("main advanced during dispatch, verify the run revision")
                if action == "deploy":
                    print("Verified revision", sha)
                else:
                    # Only display explicitly whitelisted server event fields.
                    try:
                        output = subprocess.check_output(
                            ["gh", "run", "view", str(number), "--repo", repo, "--log"],
                            env={**os.environ, "GH_TOKEN": token},
                            text=True,
                            stderr=subprocess.DEVNULL,
                            timeout=40,
                        )
                    except (OSError, subprocess.SubprocessError):
                        print("See the server summary at", run["html_url"])
                        return
                    for line in output.splitlines():
                        try:
                            event = json.loads(line[line.index("{") :])
                        except ValueError:
                            continue
                        if not isinstance(event, dict) or not re.fullmatch(
                            r"[a-f0-9]{40}|baseline", str(event.get("revision", ""))
                        ):
                            continue
                        if (
                            event.get("event")
                            in (
                                "verified",
                                "rolled-back",
                                "recovered",
                                "rollback-start",
                                "applying",
                                "preflight",
                            )
                            or "pending" in event
                        ):
                            print(
                                event["revision"],
                                event.get("event", "verified"),
                                int(event.get("time", 0)),
                            )
                return
        time.sleep(10)
    sys.exit("Timed out waiting. Check GitHub Actions before retrying.")


if __name__ == "__main__":
    main()
