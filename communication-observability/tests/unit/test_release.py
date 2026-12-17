"""Routine delivery through the production entry point."""

import json
import pytest
from scripts.deploy import release


class Site:
    def __init__(self):
        self.events = []
        self.fail = False

    def backup(self):
        self.events.append("backup")
        return {"version": "before"}

    def apply(self, artifact, checkpoint, before):
        self.events.append("apply")
        checkpoint({"owned": True})
        return {"owned": True}

    def verify(self, artifact, owned):
        self.events.append("verify")
        if self.fail and artifact["payload"] == 2:
            raise ValueError("unhealthy")

    def restore(self, before, owned):
        assert before == {"version": "before"} and owned == {"owned": True}
        self.events.append("restore")


def test_deploy_and_recover(tmp_path):
    site = Site()
    sha = "a" * 40
    release.run(tmp_path, site, "deploy", sha, {"payload": 1})
    assert site.events == ["backup", "apply", "verify"]
    assert json.loads((tmp_path / "active.json").read_bytes())["revision"] == sha
    site.fail = True
    with pytest.raises(ValueError, match="unhealthy"):
        release.run(tmp_path, site, "deploy", "b" * 40, {"payload": 2})
    assert site.events[-2:] == ["restore", "verify"]
    assert json.loads((tmp_path / "active.json").read_bytes())["revision"] == sha
    release.run(tmp_path, site, "rollback")
    assert not (tmp_path / "active.json").exists()


def test_lock_and_unfinished_transaction(tmp_path):
    with release.lock(tmp_path):
        with pytest.raises(BlockingIOError):
            release.run(tmp_path, Site(), "deploy", "a" * 40, {"payload": 1})
    (tmp_path / "pending.json").write_text("{}")
    with pytest.raises(ValueError, match="recovery"):
        release.run(tmp_path, Site(), "deploy", "a" * 40, {"payload": 1})


def test_build_dubai_payload(tmp_path):
    from pathlib import Path
    from scripts.deploy import dubai

    data = Path(__file__).parents[2] / "provisioning/grandstream/polling"
    site = {
        "device": "TEST-PBX",
        "hostid": "10200",
        "datasource": "test-reader",
        "loki": "test-loki",
    }
    bundle = dubai.build(data, site)
    assert len(bundle["GS-03"]) == 9
    assert sum(len(d["panels"]) for d in bundle["GS-03"]) == 109
    assert "EXAMPLE-PBX" not in json.dumps(bundle)
    for f in data.glob("GS-*.json"):
        (tmp_path / f.name).write_bytes(f.read_bytes())
    (tmp_path / "GS-01.json").write_text("{}")
    with pytest.raises(ValueError, match="unreviewed"):
        dubai.build(tmp_path, site)


def test_publish_is_reversible_and_rejects_foreign_uids():
    from scripts.deploy.dubai import DubaiTarget

    class Fake(DubaiTarget):
        def __init__(self):
            super().__init__({}, dict)
            self.stored = {}

        def dashboard(self, uid):
            return self.stored.get(uid)

        def request(self, service, method, path, body=None, missing=False):
            if method == "DELETE":
                del self.stored[path.split("/")[-1]]
                return {}
            d = body["dashboard"]
            uid = d["uid"]
            version = d.get("version", 0) + 1
            self.stored[uid] = {
                "dashboard": dict(d, id=4, version=version),
                "meta": {"folderUid": body["folderUid"], "provisioned": False},
            }
            return dict(uid=uid, id=4, version=version, status="success")

    site = Fake()
    board = {"title": "Fixture", "uid": "nawari-dubai-uc"}
    site.write(board, None)
    before = site.dashboard(board["uid"])["dashboard"]
    site.write(dict(board, title="New"), before)
    assert site.dashboard(board["uid"])["dashboard"]["title"] == "New"
    with pytest.raises(ValueError, match="drift"):
        site.write(board, before)
    site.write(board, site.dashboard(board["uid"])["dashboard"])
    assert site.dashboard(board["uid"])["dashboard"]["title"] == "Fixture"


def test_only_current_administrator_run_after_ci():
    from scripts.deploy import production

    sha = "c" * 40
    run = dict(
        actor={"login": "owner"},
        triggering_actor={"login": "owner"},
        head_branch="main",
        head_sha=sha,
        status="in_progress",
        event="workflow_dispatch",
        path=".github/workflows/deploy.yml",
        display_title="Nawari deploy monitoring manual",
        run_attempt=1,
    )
    jobs = [
        {"name": "Build release", "conclusion": "success"},
        {"name": "Activate on mon-grafana01", "status": "in_progress"},
    ]
    production.validate(run, jobs, "owner", sha, "deploy", "monitoring")
    for invalid in [
        dict(actor={"login": "other"}),
        dict(triggering_actor={"login": "other"}),
        dict(head_branch="topic"),
        dict(event="push"),
        dict(head_sha="d" * 40),
        dict(display_title="Nawari rollback monitoring"),
    ]:
        with pytest.raises(ValueError):
            production.validate(dict(run, **invalid), jobs, "owner", sha, "deploy", "monitoring")
    jobs[0]["conclusion"] = "failure"
    with pytest.raises(ValueError):
        production.validate(run, jobs, "owner", sha, "deploy", "monitoring")


def test_rollback_even_if_audit_device_fails(tmp_path):
    class WriteFailure(Site):
        def apply(self, artifact, checkpoint, before):
            checkpoint({"owned": True})
            (tmp_path / "audit.jsonl").rename(tmp_path / "old")
            (tmp_path / "audit.jsonl").mkdir()
            raise ValueError("failed write")

    site = WriteFailure()
    with pytest.raises((ValueError, OSError)):
        release.run(tmp_path, site, "deploy", "a" * 40, {"payload": 3})
    assert "restore" in site.events


def test_grafana_live_query_rejects_empty_stale_and_unreachable_data():
    from scripts.deploy.dubai import DubaiTarget
    import time

    class Grafana(DubaiTarget):
        def request(self, service, method, path, body=None, missing=False):
            assert (
                path == "api/ds/query"
                and body["queries"][0]["item"]["filter"] == "ICMP reachability"
            )
            return {"results": {"A": {"frames": self.frames}}}

    g = Grafana({"datasource": "test"}, dict)
    board = {
        "panels": [
            {
                "targets": [
                    {
                        "refId": "A",
                        "item": {"filter": "ICMP reachability"},
                        "datasource": {"uid": "test"},
                    }
                ]
            }
        ]
    }
    now = int(time.time() * 1000)

    def frame(t, v):
        return {"data": {"values": [[t], [v]]}}

    for frames in [[], [frame(now, 0)], [frame(now - 310000, 1)], [frame(now, None)]]:
        g.frames = frames
        with pytest.raises(ValueError):
            g.query_probe(board)
    g.frames = [frame(now, 1)]
    g.query_probe(board)


def test_service_regression_blocks_commit(tmp_path):
    class Fault(Site):
        def verify(self, artifact, owned):
            super().verify(artifact, owned)
            raise ValueError("existing service unhealthy")

    site = Fault()
    with pytest.raises(ValueError, match="unhealthy"):
        release.run(tmp_path, site, "deploy", "a" * 40, {"payload": 1})
    assert site.events[-1] == "restore"
    assert not (tmp_path / "active.json").exists()


def test_dispatch_requires_reusable_ci_and_successful_build():
    import yaml
    from pathlib import Path

    jobs = yaml.safe_load(
        (Path(__file__).parents[3] / ".github/workflows/deploy.yml").read_bytes()
    )["jobs"]
    assert jobs["ci"]["uses"] == "./.github/workflows/ci.yml"
    assert "ci" in jobs["build"]["needs"]
    assert "needs.ci.result == 'success'" in jobs["build"]["if"]
    assert jobs["activate"]["needs"] == ["build"]
    assert "needs.build.result == 'success'" in jobs["activate"]["if"]
    assert "EXPECTED_SHA" in jobs["authorize"]["steps"][0]["run"]
    assert "nawari-production" in jobs["activate"]["runs-on"]


def test_deploy_target_is_protected_from_writable_and_redirected_configuration(tmp_path):
    from scripts.deploy.production import read_config

    cfg = tmp_path / "target.json"
    cfg.write_text("{}")
    cfg.chmod(0o666)
    with pytest.raises(ValueError):
        read_config(cfg)
    link = tmp_path / "redirect.json"
    link.symlink_to(cfg)
    with pytest.raises(ValueError):
        read_config(link)
