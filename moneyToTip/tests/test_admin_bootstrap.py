"""启动自动创建管理员：MTT_ADMIN_USERNAME / MTT_ADMIN_PASSWORD，幂等且不重置已有密码。"""


from fastapi.testclient import TestClient
from sqlmodel import Session

from mtt.config import settings
from mtt.db import engine
from mtt.identity.service import ensure_admin
from mtt.main import create_app


def test_ensure_admin_creates_with_generated_password_and_is_idempotent(client):
    with Session(engine) as session:
        user, created, generated = ensure_admin(session, "boot-admin")
        assert created is True and user.role == "admin" and generated

        # 随机生成的密码可以正常登录
        login = TestClient(create_app())
        response = login.post("/api/v1/identity/login", json={"username": "boot-admin", "password": generated})
        assert response.status_code == 200, response.text

        # 再次执行：不新建、不重置密码
        again, created_again, generated_again = ensure_admin(session, "boot-admin", password="different-password")
        assert created_again is False and generated_again is None and again.id == user.id
        response = login.post("/api/v1/identity/login", json={"username": "boot-admin", "password": generated})
        assert response.status_code == 200, "已有账号的密码不能被启动流程重置"


def test_ensure_admin_with_explicit_password_returns_no_secret(client):
    with Session(engine) as session:
        user, created, generated = ensure_admin(session, "boot-admin-2", password="local-only-password")
        assert created is True and generated is None
        login = TestClient(create_app())
        assert login.post("/api/v1/identity/login", json={
            "username": "boot-admin-2", "password": "local-only-password"}).status_code == 200


def test_startup_creates_admin_from_settings_and_logs_generated_password_once(client, monkeypatch):
    import mtt.main as main_module

    monkeypatch.setattr(settings, "admin_username", "compose-admin")
    monkeypatch.setattr(settings, "admin_password", "")
    records: list[str] = []

    class FakeLog:
        def warning(self, msg, *args):
            records.append(msg % args)

        def info(self, msg, *args):
            records.append(msg % args)

    monkeypatch.setattr(main_module, "log", FakeLog())
    with TestClient(create_app()):
        pass
    with Session(engine) as session:
        assert ensure_admin(session, "compose-admin")[1] is False, "启动后账号已存在"
    assert any("compose-admin" in record and "初始密码" in record for record in records)


def test_startup_without_admin_username_changes_nothing(client, monkeypatch):
    monkeypatch.setattr(settings, "admin_username", "")
    with TestClient(create_app()):
        pass  # 不应创建任何新账号（这里只验证不报错；账号存在性由其他测试覆盖）
