"""시작 시 설정 검사(INF-4) · 요청 ID(INF-12)."""
import pytest

from app.core.config import check_settings, ensure_settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    for name in ("LLM_BACKEND", "LLM_TIMEOUT_S", "ROUTER_THRESHOLD", "ROUTER_MODE", "OLLAMA_BASE_URL", "LLAMACPP_BASE_URL"):
        monkeypatch.delenv(name, raising=False)


def test_check_settings_ok_by_default():
    assert check_settings() == []


def test_check_settings_rejects_bad_values(monkeypatch):
    monkeypatch.setenv("LLM_BACKEND", "openai")
    monkeypatch.setenv("LLM_TIMEOUT_S", "0")
    monkeypatch.setenv("OLLAMA_BASE_URL", "localhost:11434")
    errors = check_settings()
    assert [e.split(":")[0] for e in errors] == ["LLM_BACKEND='openai'", "LLM_TIMEOUT_S", "OLLAMA_BASE_URL"]  # ROUTER_THRESHOLD는 AI-D15에서 없어졌다


def test_check_settings_reports_non_numbers(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_S", "2m")
    assert check_settings() == ["LLM_TIMEOUT_S='2m': 숫자여야 한다"]
    with pytest.raises(RuntimeError, match="LLM_TIMEOUT_S"):
        ensure_settings()


def test_request_id_round_trip(client):
    r = client.get("/health", headers={"X-Request-ID": "be-123"})
    assert r.headers["X-Request-ID"] == "be-123"
    assert len(client.get("/health").headers["X-Request-ID"]) == 32


def test_unhandled_exception_returns_structured_500_without_leaking_details(caplog):
    import logging
    from fastapi.testclient import TestClient

    from app.api.deps import llm_dep
    from app.main import app

    def _boom():
        raise RuntimeError("secret-ai-detail")

    err_log = logging.getLogger("app.error")
    caplog.set_level(logging.ERROR, logger="app.error")
    err_log.addHandler(caplog.handler)
    app.dependency_overrides[llm_dep] = _boom
    try:
        r = TestClient(app, raise_server_exceptions=False).get(
            "/health?token=topsecret", headers={"X-Request-ID": "ai-err-500"}
        )
    finally:
        app.dependency_overrides.clear()
        err_log.removeHandler(caplog.handler)

    assert r.status_code == 500
    assert r.headers["X-Request-ID"] == "ai-err-500"
    assert r.json() == {"detail": "Internal server error", "request_id": "ai-err-500"}
    assert "secret-ai-detail" not in r.text
    assert "topsecret" not in caplog.text
    assert any("Unhandled error" in rec.getMessage() for rec in caplog.records)

