"""Exercise persisted workbench jobs and the loopback HTTP boundary without an IDE."""
from functools import partial
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
import sys
from threading import Thread

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from workbench import Handler
from workbench_jobs import Conflict, Workspace, app_visible, own_workspace


@pytest.fixture
def workspace(tmp_path):
    workspace = Workspace(tmp_path, "127.0.0.1:10001")
    yield workspace
    workspace.pool.shutdown()


def queued(workspace, monkeypatch):
    monkeypatch.setattr(workspace.pool, "submit", lambda *args: None)
    return workspace.create("demo.apk", BytesIO(b"APK"), 3)


def test_preflight_blocks_invalid_apk_and_preserves_diagnostics(workspace):
    ident = workspace.create("样例.apk", BytesIO(b"broken zip"), 10)
    workspace.pool.shutdown()
    detail = workspace.view(ident)
    assert detail["stages"]["inspect"] == "blocked" and detail["actions"] == []
    assert detail["diagnostics"] and detail["stages"]["convert"] == "pending"
    assert "project" not in detail["files"]
    assert workspace.artifact(ident, "inspect_command").is_file()
    with pytest.raises(Conflict):
        workspace.start(ident, "build")
    restored = Workspace(workspace.root, workspace.target)
    try:
        assert restored.view(ident) == detail
    finally:
        restored.pool.shutdown()


def test_concurrent_start_and_interrupted_retry(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    with pytest.raises(Conflict):
        workspace.start(ident, "analyze")
    old = workspace.view(ident)["attempt"]
    restored = Workspace(workspace.root, workspace.target)
    try:
        recovered = restored.view(ident)
        assert recovered["stages"]["inspect"] == "interrupted"
        assert recovered["actions"] == ["analyze"]
        restored.start(ident, "analyze")
        restored.pool.shutdown()
        assert restored.view(ident)["attempt"] != old
        assert (workspace.root / ident / old).is_dir()
        assert restored.view(ident)["stages"]["inspect"] == "blocked"
    finally:
        restored.pool.shutdown()


def test_restoring_completed_stage_preserves_verdict(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    workspace.update(workspace.runs[ident], stage="inspect", result="blocked")
    restored = Workspace(workspace.root, workspace.target)
    try:
        assert restored.view(ident)["stages"]["inspect"] == "blocked"
        assert not restored.view(ident)["busy"]
        assert restored.view(ident)["actions"] == []
    finally:
        restored.pool.shutdown()


def test_tampered_input_prevents_command_execution(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    run = workspace.runs[ident]
    (workspace.root / ident / "input.apk").write_bytes(b"changed")
    workspace.execute(run, "analyze", run["attempt"])
    assert run["stages"]["inspect"] == "failed"
    assert "哈希" in run["error"]
    assert not list((workspace.root / ident).rglob("execution.json"))


def test_tampered_project_cannot_build_or_download(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    run = workspace.runs[ident]
    folder = workspace.root / ident
    (folder / "project.zip").write_bytes(b"corrupt")
    workspace.update(run, stage="convert", result="passed", project_sha256="wrong",
                     files={"project": "project.zip"}, busy=False)
    workspace.start(ident, "build")
    workspace.execute(run, "build", run["attempt"])
    assert run["stages"]["build"] == "failed" and run["stages"]["install"] == "pending"
    assert workspace.view(ident)["actions"] == ["build"]
    with pytest.raises(Conflict):
        workspace.artifact(ident, "project")


def test_failed_relaunch_removes_prior_window_evidence(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    run = workspace.runs[ident]
    workspace.update(run, stage="convert", result="passed")
    workspace.update(run, stage="build", result="passed")
    workspace.update(run, stage="launch", result="passed", busy=False,
                     files=dict.fromkeys(("launch", "hdc", "screenshot", "layout"), "old"))
    def offline(*args):
        raise RuntimeError("offline")
    monkeypatch.setattr(workspace, "launch", offline)
    workspace.start(ident, "launch")
    workspace.execute(run, "launch", run["attempt"])
    assert not set(run["files"]).intersection(("launch", "screenshot", "hdc", "layout"))
    assert run["stages"]["install"] == "failed" and run["stages"]["launch"] == "pending"
    assert run["behavior"] == "not_run" and workspace.view(ident)["actions"] == ["launch"]


def test_partial_upload_keeps_evidence(workspace):
    with pytest.raises(ValueError):
        workspace.create("demo.apk", BytesIO(b"abc"), 4)
    receipt = json.loads(next(workspace.root.glob("*/upload-interrupted.json")).read_text(encoding="utf-8"))
    assert receipt["received_bytes"] == 3 and receipt["expected_bytes"] == 4
    assert not workspace.history()


def test_workspace_has_one_writer(workspace):
    with own_workspace(workspace.root):
        with pytest.raises(ValueError):
            with own_workspace(workspace.root):
                pytest.fail("Second writer acquired the same workspace")


def test_visible_bundle_must_belong_to_a_visible_window():
    child = {"attributes": {"visible": "true"}}
    tree = {"attributes": {"bundleName": "wanted"}, "children": [child]}
    assert app_visible(tree, "wanted")
    assert not app_visible(tree, "another")
    tree["attributes"]["visible"] = "false"
    assert not app_visible(tree, "wanted")


def test_http_refuses_cross_origin_and_unlisted_files(workspace, monkeypatch):
    ident = queued(workspace, monkeypatch)
    workspace.update(workspace.runs[ident], files={"outside": "../.workbench.lock"})
    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, workspace=workspace)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(method, url, headers=None):
            conn = HTTPConnection("127.0.0.1", server.server_port, timeout=3)
            try:
                conn.request(method, url, headers=headers or {})
                reply = conn.getresponse()
                reply.read()
                return reply.status
            finally:
                conn.close()
        try:
            assert request("GET", "/api/workspace") == 200
            assert request("GET", "/api/runs", {"Host": "other.local"}) == 403
            assert request("POST", "/api/runs") == 403
            assert request("POST", "/api/runs", {"Origin": "https://other.local",
                                                 "X-HongQian-Action": "local"}) == 403
            assert request("POST", "/api/runs", {"X-HongQian-Action": "local", "Content-Length": str(101 << 20)}) == 413
            assert request("GET", f"/api/runs/{ident}/files/input") == 404
            assert request("GET", f"/api/runs/{ident}/files/outside") == 404
            assert request("POST", f"/api/runs/{ident}/build", {"X-HongQian-Action": "local"}) == 409
        finally:
            server.shutdown()
            thread.join()
