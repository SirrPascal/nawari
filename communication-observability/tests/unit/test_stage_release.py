"""Release staging preserves source while rejecting archive traversal."""

import importlib.util
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "scripts/deploy/stage_release.py"
spec = importlib.util.spec_from_file_location("stage_release", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
SHA = "a" * 40


def archive_at(path: Path, entries: list[tuple[str, bytes, str | None]]) -> None:
    with tarfile.open(path, "w") as archive:
        for name, content, link in entries:
            member = tarfile.TarInfo(name)
            if link is None:
                member.size = len(content)
                archive.addfile(member, BytesIO(content))
            else:
                member.type = tarfile.SYMTYPE
                member.linkname = link
                archive.addfile(member)


def test_stages_revision_and_safe_relative_dashboard_link(tmp_path: Path) -> None:
    bundle = tmp_path / "release.tar"
    archive_at(
        bundle,
        [
            ("docker/panel.json", b"{}", None),
            ("docker/current.json", b"", "panel.json"),
        ],
    )
    release = module.stage(bundle, SHA, tmp_path / "releases")
    assert (release / "docker/current.json").read_text() == "{}"
    assert (release / ".nawari-release.json").read_text().find('"activation": "not applied"') >= 0
    assert module.stage(bundle, SHA, tmp_path / "releases") == release


def test_same_revision_rejects_changed_archive_without_activation(tmp_path: Path) -> None:
    first = tmp_path / "first.tar"
    second = tmp_path / "second.tar"
    archive_at(first, [("README.md", b"approved\n", None)])
    archive_at(second, [("README.md", b"different\n", None)])
    root = tmp_path / "releases"
    release = module.stage(first, SHA, root)

    with pytest.raises(ValueError, match="different archive"):
        module.stage(second, SHA, root)

    assert (release / "README.md").read_text() == "approved\n"
    assert '"activation": "not applied"' in (release / ".nawari-release.json").read_text()


def test_fetches_verified_main_commit_independent_of_runner_archive(tmp_path: Path) -> None:
    source = tmp_path / "source"
    subprocess.run(["git", "init", "-b", "main", str(source)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(source), "config", "user.email", "test@example.invalid"],
        check=True,
    )
    subprocess.run(["git", "-C", str(source), "config", "user.name", "Test"], check=True)
    (source / "README.md").write_text("verified source\n")
    subprocess.run(["git", "-C", str(source), "add", "README.md"], check=True)
    subprocess.run(
        ["git", "-C", str(source), "commit", "-m", "test"], check=True, capture_output=True
    )
    sha = subprocess.check_output(
        ["git", "-C", str(source), "rev-parse", "HEAD"], text=True
    ).strip()
    state = tmp_path / "state"
    release = module.fetch_and_stage(sha, state_root=state, repository_url=str(source))
    assert (release / "README.md").read_text() == "verified source\n"
    with pytest.raises(ValueError, match="not an ancestor"):
        module.fetch_and_stage(SHA, state_root=state, repository_url=str(source))


@pytest.mark.parametrize(
    ("name", "link"),
    [("../escape", None), ("good/link", "../../escape")],
)
def test_rejects_traversal_and_escaping_links(tmp_path: Path, name: str, link: str | None) -> None:
    bundle = tmp_path / "release.tar"
    archive_at(bundle, [(name, b"x", link)])
    with pytest.raises(ValueError, match="unsafe"):
        module.stage(bundle, SHA, tmp_path / "releases")
    assert not (tmp_path / "escape").exists()
