"""Release staging preserves source while rejecting archive traversal."""

import importlib.util
from io import BytesIO
from pathlib import Path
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
