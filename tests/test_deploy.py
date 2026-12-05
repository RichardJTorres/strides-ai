"""Container-facing behaviour: the health check and the CORS origin setting."""

from fastapi.testclient import TestClient

from strides_ai.api import app as app_module
from strides_ai.config import Settings


def test_health_is_ok_when_the_database_answers(tmp_db):
    client = TestClient(app_module.app)  # no `with`: the lifespan (LLM backend) is not started
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.head("/api/health").status_code == 200


def test_health_is_503_when_the_database_fails(tmp_db, monkeypatch):
    def broken_engine():
        raise RuntimeError("disk gone")

    monkeypatch.setattr(app_module.db, "get_engine", broken_engine)
    response = TestClient(app_module.app).get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "error", "detail": "RuntimeError"}


def test_cors_origins_are_comma_separated_and_empty_means_none(monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    assert Settings(cors_origins="").cors_origin_list == []
    assert Settings(cors_origins=" https://a.example, ,https://b.example ").cors_origin_list == [
        "https://a.example",
        "https://b.example",
    ]
    assert Settings(_env_file=None).cors_origin_list == ["http://localhost:5173"]
