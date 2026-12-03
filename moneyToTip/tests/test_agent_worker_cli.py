"""mtt agent-worker CLI：心跳文件、部署检查与退出码；不访问网络。"""

import json

from typer.testing import CliRunner

import mtt.cli as cli_module
from mtt.agent_runtime import worker as worker_module
from mtt.agent_runtime.worker import deployment_check, heartbeat_age, write_heartbeat
from mtt.cli import app
from mtt.config import Settings, settings

runner = CliRunner()


class FakeGateway:
    def ping(self):
        return {"ok": True, "model": "fake", "latency_ms": 1}


def test_heartbeat_file_round_trip(tmp_path):
    assert heartbeat_age(data_dir=str(tmp_path)) is None
    write_heartbeat("w1", data_dir=str(tmp_path), now=1000.0)
    assert heartbeat_age(data_dir=str(tmp_path), now=1005.0) == 5.0
    assert json.loads((tmp_path / "agent-worker.heartbeat").read_text())["worker_id"] == "w1"
    (tmp_path / "agent-worker.heartbeat").write_text("garbage")
    assert heartbeat_age(data_dir=str(tmp_path)) is None


def test_deployment_check_reports_without_raising_or_leaking(tmp_path, monkeypatch):
    config = Settings(database_url="sqlite:///local.db", data_dir=str(tmp_path), model_api_key="")

    report = deployment_check(config, data_dir=str(tmp_path))
    assert report["ok"] is False
    assert report["checkpoint"] == "skipped (sqlite)" and report["database"] == "sqlite"
    assert "MTT_MODEL_API_KEY" in report["model"]["error"]
    assert report["data_dir"] == "ok" and (tmp_path / "agent-worker.heartbeat").exists()

    monkeypatch.setattr(worker_module, "get_gateway", lambda _config=None: FakeGateway())
    assert deployment_check(config, data_dir=str(tmp_path))["ok"] is True

    def broken(_config=None):
        raise RuntimeError("boom")

    monkeypatch.setattr(worker_module, "build_checkpointer", broken)
    report = deployment_check(config, data_dir=str(tmp_path))
    assert report["ok"] is False and report["checkpoint"].startswith("error: RuntimeError: boom")


def test_cli_healthcheck_check_and_once_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))

    stale = runner.invoke(app, ["agent-worker", "--healthcheck"])
    assert stale.exit_code == 1 and json.loads(stale.stdout)["ok"] is False

    write_heartbeat("w", data_dir=str(tmp_path))
    fresh = runner.invoke(app, ["agent-worker", "--healthcheck"])
    assert fresh.exit_code == 0 and json.loads(fresh.stdout)["ok"] is True

    monkeypatch.setattr(cli_module, "deployment_check", lambda: {"ok": True, "model": {"ok": True}})
    assert runner.invoke(app, ["agent-worker", "--check"]).exit_code == 0
    monkeypatch.setattr(cli_module, "deployment_check", lambda: {"ok": False})
    assert runner.invoke(app, ["agent-worker", "--check"]).exit_code == 1

    class FakeWorker:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def run_once(self):
            return 7 if FakeWorker.next else None

    FakeWorker.next = True  # type: ignore[attr-defined]
    monkeypatch.setattr(cli_module, "AgentWorker", FakeWorker)
    monkeypatch.setattr(cli_module, "build_checkpointer", lambda: None)
    assert runner.invoke(app, ["agent-worker", "--once", "--lease-seconds", "30"]).exit_code == 0
    FakeWorker.next = False  # type: ignore[attr-defined]
    assert runner.invoke(app, ["agent-worker", "--once"]).exit_code == 1, "队列空时 --once 退出码 1"
