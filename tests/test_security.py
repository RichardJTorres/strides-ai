"""Request hardening: cross-site guard, nosniff, upload file names, API docs off."""

import asyncio
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.datastructures import Headers, UploadFile

from strides_ai.api.routers.chat import _process_attachment
from strides_ai.api.security import CrossSiteGuard


@pytest.fixture
def client():
    app = FastAPI()

    @app.get("/thing")
    def read_thing():
        return {"ok": True}

    @app.post("/thing")
    def write_thing():
        return {"ok": True}

    app.add_middleware(CrossSiteGuard)
    return TestClient(app, base_url="http://strides.example.com")


@pytest.mark.parametrize(
    "headers",
    [
        {"sec-fetch-site": "cross-site"},
        {"sec-fetch-site": "same-site"},
        {"origin": "https://evil.example"},
        {"origin": "null"},
    ],
)
def test_cross_site_writes_are_refused(client, headers):
    resp = client.post("/thing", headers=headers)
    assert resp.status_code == 403
    assert resp.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "headers",
    [
        {},  # scripts, curl, tests: no browser cookies to abuse
        {"sec-fetch-site": "same-origin"},
        {"sec-fetch-site": "none"},  # typed into the address bar
        {"origin": "http://strides.example.com"},
        # Sec-Fetch-Site wins over Origin: the Vite dev proxy keeps the browser's Host.
        {"sec-fetch-site": "same-origin", "origin": "http://localhost:5173"},
    ],
)
def test_same_origin_and_non_browser_writes_pass(client, headers):
    resp = client.post("/thing", headers=headers)
    assert resp.status_code == 200


def test_cross_site_reads_pass_and_every_response_is_nosniff(client):
    resp = client.get("/thing", headers={"sec-fetch-site": "cross-site"})
    assert resp.status_code == 200
    assert resp.headers["x-content-type-options"] == "nosniff"


def _upload(filename: str, content_type: str, data: bytes = b"\x89PNG") -> UploadFile:
    return UploadFile(
        io.BytesIO(data), filename=filename, headers=Headers({"content-type": content_type})
    )


@pytest.mark.parametrize(
    "filename, content_type, ext",
    [
        ("evil.html", "image/png", ".png"),
        ("evil.svg", "image/jpeg", ".jpg"),
        ("noext", "image/webp", ".webp"),
        ("photo.GIF", "image/gif", ".gif"),
    ],
)
def test_image_is_saved_under_the_extension_of_its_type(filename, content_type, ext):
    _, display = asyncio.run(_process_attachment(_upload(filename, content_type)))
    saved = display.rsplit("/uploads/", 1)[1][:-1]
    assert saved.endswith(ext)
    assert saved.count(".") == 1


def test_api_docs_are_off_by_default(monkeypatch):
    from strides_ai.config import Settings

    monkeypatch.delenv("API_DOCS", raising=False)
    assert Settings(_env_file=None).api_docs is False


def test_app_wires_docs_setting_and_guard():
    from strides_ai.api.app import app
    from strides_ai.config import get_settings

    expected = "/openapi.json" if get_settings().api_docs else None
    assert app.openapi_url == expected
    resp = TestClient(app).put("/api/settings", json={}, headers={"sec-fetch-site": "cross-site"})
    assert resp.status_code == 403
