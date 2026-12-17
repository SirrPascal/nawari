"""One atomic deployment record per application. Persistent state never holds credentials."""

from __future__ import annotations

import fcntl
import json
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator


def save(path: Path, data: dict) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        stream.write(json.dumps(data, allow_nan=False, sort_keys=True).encode())
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(stream.name, path)
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


@contextmanager
def lock(root: Path) -> Iterator[None]:
    root.mkdir(parents=True, mode=0o700, exist_ok=True)
    with (root / "lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def run(
    root: Path, site: Any, action: str, revision: str = "", artifact: dict | None = None
) -> None:
    with lock(root):
        active = root / "active.json"
        pending = root / "pending.json"
        prior = json.loads(active.read_bytes()) if active.exists() else {}

        def log(event: str) -> None:
            record = {
                "time": int(time.time()),
                "event": event,
                "revision": revision,
                "action": action,
            }
            with (root / "audit.jsonl").open("a") as stream:
                print(json.dumps(record), file=stream, flush=True)
                os.fsync(stream.fileno())
            print(json.dumps(record), flush=True)

        def recover(attempt: dict, previous: dict) -> None:
            versions = site.restore(attempt["before"], attempt["owned"])
            if previous:
                for uid, version in (versions or {}).items():
                    previous["owned"]["boards"][uid]["version"] = version
                site.verify(previous["artifact"], previous["owned"])
                save(active, previous)
            else:
                active.unlink(missing_ok=True)
            pending.unlink()

        if action in ("logs", "status"):
            if action == "logs":
                audit = root / "audit.jsonl"
                if audit.exists():
                    print(*audit.read_text().splitlines()[-30:], sep="\n")
                return
            print(json.dumps({"revision": prior.get("revision"), "pending": pending.exists()}))
            if not prior or pending.exists():
                raise ValueError("no verified active revision")
            site.verify(prior["artifact"], prior["owned"])
            return
        if pending.exists():
            raise ValueError("interrupted release needs recovery")
        if action == "rollback":
            if not prior:
                raise ValueError("no deployment to restore")
            revision = prior["revision"]
            log("rollback-start")
            previous = root / prior["previous"] if prior["previous"] else None
            old = json.loads(previous.read_bytes()) if previous else {}
            save(pending, prior)
            recover(prior, old)
            revision = old.get("revision", "baseline")
            log("rolled-back")
            return
        if action != "deploy" or not re.fullmatch("[0-9a-f]{40}", revision) or not artifact:
            raise ValueError("invalid release")
        if prior and prior["revision"] == revision:
            if prior["artifact"] != artifact:
                raise ValueError("same revision changed")
            site.verify(artifact, prior["owned"])
            log("verified")
            return
        if prior:
            site.verify(prior["artifact"], prior["owned"])
        log("preflight")
        before = site.backup()
        filename = f"backup-{time.time_ns()}.json"
        if prior:
            save(root / filename, prior)
        entry: dict[str, Any] = dict(
            revision=revision,
            artifact=artifact,
            before=before,
            owned={},
            previous=filename if prior else "",
        )

        def checkpoint(owned: dict) -> None:
            entry["owned"] = owned
            save(pending, entry)

        checkpoint({})
        try:
            log("applying")
            checkpoint(site.apply(artifact, checkpoint, before))
            site.verify(artifact, entry["owned"])
            save(active, entry)
        except BaseException:
            recover(entry, prior)
            log("recovered")
            raise
        pending.unlink()
        log("verified")
