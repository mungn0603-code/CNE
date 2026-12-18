"""브라우저 세션(AUTH_MODE=session, INF-11 11-25) — 브라우저마다 사용자 하나, 헤더로 남의 사용자가 되지 않는다."""
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models import Account, Mail, User


@pytest.fixture
def session_mode(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "session")


def test_header_mode_is_unchanged(client):
    r = client.post("/api/session")
    assert r.json() == {"mode": "header", "user_id": None, "created": False}
    assert "cne_session" not in r.cookies


def test_each_browser_gets_own_user(db, session_mode):
    with TestClient(app) as a, TestClient(app) as b:
        ra, rb = a.post("/api/session").json(), b.post("/api/session").json()
        assert ra["created"] and rb["created"] and ra["user_id"] != rb["user_id"]
        again = a.post("/api/session").json()  # 같은 브라우저는 같은 사용자
        assert again == {"mode": "session", "user_id": ra["user_id"], "created": False}
        assert a.get("/api/accounts").status_code == 200


def test_header_is_ignored_in_session_mode(db, session_mode):
    db.add(User(id=1, name="시연"))
    db.commit()
    with TestClient(app) as c:
        assert c.get("/api/accounts", headers={"X-User-Id": "1"}).status_code == 401  # 쿠키 없이 헤더만으로는 못 들어온다
        uid = c.post("/api/session").json()["user_id"]
        assert uid != 1
        assert c.get("/api/accounts", headers={"X-User-Id": "1"}).status_code == 200  # 헤더는 무시하고 세션 사용자


def test_dashboard_shows_only_own_mail(db, session_mode):
    with TestClient(app) as a, TestClient(app) as b:
        ua = a.post("/api/session").json()["user_id"]
        b.post("/api/session")
        acc = Account(user_id=ua, provider="dummy", email="a@example.com")
        db.add(acc)
        db.flush()
        db.add(Mail(account_id=acc.id, source_id="s-a-1", direction="received", sender="x@example.com",
                    subject="A의 메일", sent_at=datetime(2026, 11, 25, 9, 0)))
        db.commit()
        subjects_a = [m["subject"] for m in a.get("/api/dashboard").json()["mails"]]
        subjects_b = [m["subject"] for m in b.get("/api/dashboard").json()["mails"]]
    assert "A의 메일" in subjects_a and "A의 메일" not in subjects_b
    with TestClient(app) as c:
        assert c.get("/api/dashboard").status_code == 401


def test_demo_link(db, session_mode, monkeypatch):
    with TestClient(app) as c:
        assert c.get("/api/session/demo", follow_redirects=False).status_code == 404  # 끄면 없음
        u = User(name="시연")
        db.add(u)
        db.commit()
        monkeypatch.setenv("DEMO_SHARE_USER_ID", str(u.id))
        r = c.get("/api/session/demo", follow_redirects=False)
        assert r.status_code == 303
        assert c.post("/api/session").json()["user_id"] == u.id


def test_bad_auth_mode_is_rejected(monkeypatch):
    from app.core.config import check_settings
    monkeypatch.setenv("AUTH_MODE", "cookie")
    monkeypatch.setenv("DEMO_SHARE_USER_ID", "x")
    monkeypatch.setenv("SESSION_CREATE_RATE_LIMIT", "abc")
    errors = check_settings()
    assert any(e.startswith("AUTH_MODE") for e in errors)
    assert any(e.startswith("DEMO_SHARE_USER_ID") for e in errors)
    assert any(e.startswith("SESSION_CREATE_RATE_LIMIT") for e in errors)


def test_session_create_rate_limit_blocks_excess_new_users_per_ip(db, session_mode, monkeypatch):
    from app.api import session as session_api

    monkeypatch.setenv("SESSION_CREATE_RATE_LIMIT", "2")
    now = [1000.0]
    monkeypatch.setattr(session_api.time, "monotonic", lambda: now[0])

    ip1 = {"X-Forwarded-For": "192.0.2.10"}
    ip2 = {"X-Forwarded-For": "198.51.100.20"}

    with TestClient(app) as a, TestClient(app) as b, TestClient(app) as c, TestClient(app) as d:
        r1 = a.post("/api/session", headers=ip1)
        r2 = b.post("/api/session", headers=ip1)
        assert r1.status_code == 200 and r1.json()["created"] is True
        assert r2.status_code == 200 and r2.json()["created"] is True

        # 같은 IP의 3번째 새 익명 세션은 429로 막힌다
        r3 = c.post("/api/session", headers=ip1)
        assert r3.status_code == 429 and int(r3.headers["Retry-After"]) >= 1

        # 이미 쿠키가 있는 브라우저는 새 사용자를 만들지 않으므로 제한에 걸리지 않는다
        again = a.post("/api/session", headers=ip1)
        assert again.status_code == 200 and again.json()["created"] is False

        # 다른 IP는 독립적으로 생성할 수 있다
        other = d.post("/api/session", headers=ip2)
        assert other.status_code == 200 and other.json()["created"] is True

        # 60초 윈도우가 지나면 같은 IP도 다시 생성할 수 있다
        now[0] += session_api.RATE_WINDOW_S + 1.0
        after_window = c.post("/api/session", headers=ip1)
        assert after_window.status_code == 200 and after_window.json()["created"] is True


def test_session_create_rate_limit_zero_disables(db, session_mode, monkeypatch):
    monkeypatch.setenv("SESSION_CREATE_RATE_LIMIT", "0")
    ip = {"X-Forwarded-For": "203.0.113.5"}
    for _ in range(5):
        with TestClient(app) as c:
            r = c.post("/api/session", headers=ip)
            assert r.status_code == 200 and r.json()["created"] is True

