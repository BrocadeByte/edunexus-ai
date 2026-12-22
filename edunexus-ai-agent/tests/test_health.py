from fastapi.testclient import TestClient

from app.core.nacos_config import get_nacos_settings


def test_health_endpoints(monkeypatch) -> None:
    """验证当前测试场景的输入、输出和兼容性行为。"""
    monkeypatch.setenv("LONG_TERM_MEMORY_ENABLED", "false")
    monkeypatch.setenv("NACOS_ENABLED", "false")
    monkeypatch.setenv("REDIS_URL", "")
    get_nacos_settings.cache_clear()
    from app.main import app

    with TestClient(app) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "UP", "service": "ai-agent-service"}
    assert ready.json() == {
        "status": "UP", "nacos": "disabled", "redis": "disabled"
    }
    assert live.headers["x-request-id"]
