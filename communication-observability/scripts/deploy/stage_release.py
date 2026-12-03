#!/usr/bin/env python3
"""Stage an exact, CI-verified Git revision without changing running services."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tarfile
import tempfile


RELEASE_ROOT = Path("/var/lib/nawari-ci/releases")
STATE_ROOT = RELEASE_ROOT.parent
REPOSITORY_URL = "https://github.com/SirrPascal/nawari.git"
MAX_ARCHIVE_BYTES = 500 * 1024 * 1024
MAX_EXTRACTED_BYTES = 2 * 1024 * 1024 * 1024


def stage(archive: Path, sha: str, root: Path = RELEASE_ROOT) -> Path:
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("release SHA must be a full 40-character Git commit ID")
    if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("release archive is absent or too large")
    with archive.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
    root.mkdir(mode=0o755, parents=True, exist_ok=True)
    destination = root / sha
    if destination.exists():
        manifest = json.loads((destination / ".nawari-release.json").read_text())
        if manifest["archive_sha256"] != digest:
            raise ValueError("same revision already staged with a different archive")
        return destination
    if shutil.disk_usage(root).free < 2 * 1024 * 1024 * 1024:
        raise ValueError("less than 2 GiB free for release staging")
    with tempfile.TemporaryDirectory(prefix=f".{sha}.", dir=root) as temporary:
        staged = Path(temporary)
        total = 0
        count = 0
        links: list[tuple[Path, str]] = []
        seen: set[str] = set()
        with tarfile.open(archive, "r:") as bundle:
            for member in bundle:
                name = PurePosixPath(member.name)
                if (
                    name.is_absolute()
                    or not name.parts
                    or ".." in name.parts
                    or member.islnk()
                    or not (member.isfile() or member.isdir() or member.issym())
                ):
                    raise ValueError(f"unsafe archive entry: {member.name}")
                if str(name) in seen or str(name) == ".nawari-release.json":
                    raise ValueError(f"duplicate or reserved archive entry: {member.name}")
                seen.add(str(name))
                target = staged.joinpath(*name.parts)
                if member.isdir():
                    target.mkdir(mode=0o755, parents=True, exist_ok=True)
                    continue
                if member.issym():
                    link = PurePosixPath(member.linkname)
                    if link.is_absolute() or ".." in link.parts:
                        raise ValueError(f"unsafe link target: {member.name}")
                    links.append((target, member.linkname))
                    continue
                total += member.size
                count += 1
                if total > MAX_EXTRACTED_BYTES:
                    raise ValueError("release contents exceed size limit")
                target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
                source = bundle.extractfile(member)
                if source is None:
                    raise ValueError(f"unreadable archive entry: {member.name}")
                with source, target.open("xb") as output:
                    while chunk := source.read(1024 * 1024):
                        output.write(chunk)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)
        for target, link in links:
            target.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if not (target.parent / link).resolve().is_relative_to(staged.resolve()):
                raise ValueError(f"link escapes release: {target}")
            target.symlink_to(link)
        manifest = {
            "commit": sha,
            "archive_sha256": digest,
            "staged_at_utc": datetime.now(timezone.utc).isoformat(),
            "file_count": count,
            "activation": "not applied",
        }
        (staged / ".nawari-release.json").write_text(json.dumps(manifest, sort_keys=True) + "\n")
        os.rename(staged, destination)
    return destination


def fetch_and_stage(
    sha: str, state_root: Path = STATE_ROOT, repository_url: str = REPOSITORY_URL
) -> Path:
    """Fetch main independently of runner workspace and archive a verified commit."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("release SHA must be a full 40-character Git commit ID")
    state_root.mkdir(mode=0o750, parents=True, exist_ok=True)
    with (state_root / "stage.lock").open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        repository = state_root / "repository.git"
        if not repository.exists():
            subprocess.run(
                ["git", "init", "--bare", str(repository)], check=True, capture_output=True
            )
            subprocess.run(
                ["git", "-C", str(repository), "remote", "add", "origin", repository_url],
                check=True,
                capture_output=True,
            )
        remote = subprocess.check_output(
            ["git", "-C", str(repository), "remote", "get-url", "origin"], text=True
        ).strip()
        if remote != repository_url:
            raise ValueError("release repository origin differs from approved GitHub URL")
        subprocess.run(
            [
                "git",
                "-C",
                str(repository),
                "fetch",
                "--no-tags",
                "origin",
                "refs/heads/main:refs/remotes/origin/main",
            ],
            check=True,
            capture_output=True,
        )
        belongs_to_main = subprocess.run(
            [
                "git",
                "-C",
                str(repository),
                "merge-base",
                "--is-ancestor",
                sha,
                "refs/remotes/origin/main",
            ],
            check=False,
            capture_output=True,
        )
        if belongs_to_main.returncode != 0:
            raise ValueError("release SHA is not an ancestor of GitHub main")
        with tempfile.TemporaryDirectory(prefix="archive-", dir=state_root) as temporary:
            archive = Path(temporary) / "release.tar"
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(repository),
                    "archive",
                    "--format=tar",
                    f"--output={archive}",
                    sha,
                ],
                check=True,
                capture_output=True,
            )
            return stage(archive, sha, state_root / "releases")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sha", required=True)
    args = parser.parse_args()
    print(fetch_and_stage(args.sha))


if __name__ == "__main__":
    main()
