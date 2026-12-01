import time

import pytest
from fastapi.testclient import TestClient

from mdeverything.api import create_app

HEADERS = {"X-MDE-Client": "web"}


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        yield client


def wait_done(client, job):
    for _ in range(120):
        value = client.get("/api/jobs/" + job["id"]).json()
        if value["status"] in ("done", "error", "cancelled"):
            return value
        time.sleep(0.05)
    pytest.fail("Worker did not finish within 6s")


def test_demo_actual_conversion_and_all_exports(client):
    response = client.post("/api/demo", headers=HEADERS)
    assert response.status_code == 200
    job = wait_done(client, response.json())
    assert job["status"] == "done", job
    document = client.get(f"/api/jobs/{job['id']}/document").json()
    assert "Transcript" in document["markdown"]
    assert len(document["document"]["segments"]) == 8
    for fmt in ("md", "srt", "json"):
        result = client.get(f"/api/jobs/{job['id']}/download?format={fmt}")
        assert result.status_code == 200
        assert "attachment" in result.headers["content-disposition"]
    assert client.get("/api/jobs").json()["jobs"][0]["id"] == job["id"]
    assert client.delete(f"/api/jobs/{job['id']}", headers=HEADERS).status_code == 200
    assert client.get(f"/api/jobs/{job['id']}").status_code == 404


def test_upload_and_retry(client):
    text = b"1\n00:00:00,000 --> 00:00:02,000\nHello actual upload\n"
    response = client.post("/api/upload", headers=HEADERS, files={"file": ("hello.srt", text, "text/plain")})
    job = wait_done(client, response.json())
    assert job["status"] == "done", job
    retry = client.post(f"/api/jobs/{job['id']}/retry", headers=HEADERS).json()
    assert retry["id"] != job["id"]
    assert wait_done(client, retry)["status"] == "done"


def test_bad_file_has_actionable_error(client):
    response = client.post("/api/upload", headers=HEADERS, files={"file": ("bad.vtt", b"not a subtitle")})
    job = wait_done(client, response.json())
    assert job["status"] == "error"
    assert "subtitle" in job["error"].lower()


def test_api_has_no_arbitrary_file_read(client):
    response = client.post("/api/jobs", headers=HEADERS, json={"urls": ["/etc/passwd"]})
    assert response.status_code == 422
    response = client.post("/api/upload", headers=HEADERS, files={"file": ("script.py", b"print(1)")})
    assert response.status_code == 415
    assert client.get("/api/jobs/not-a-uuid/document").status_code == 404


def test_foreign_sites_cannot_submit_jobs(client):
    assert client.post("/api/demo").status_code == 403
    assert client.post("/api/demo", headers={**HEADERS, "Origin": "https://evil.example"}).status_code == 403
    assert client.get("/api/health", headers={"Host": "evil.example"}).status_code == 400


def test_batch_atomic_validation_and_limit(client):
    assert (
        client.post(
            "/api/jobs", headers=HEADERS, json={"urls": ["https://example.com/video", "file:///etc/passwd"]}
        ).status_code
        == 422
    )
    assert client.get("/api/jobs").json()["jobs"] == []
    assert (
        client.post(
            "/api/jobs", headers=HEADERS, json={"urls": ["https://example.com/video"] * 21}
        ).status_code
        == 422
    )


def test_restart_preserves_done_documents(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as one:
        job = wait_done(one, one.post("/api/demo", headers=HEADERS).json())
    with TestClient(create_app(tmp_path), base_url="http://localhost") as two:
        assert two.get("/api/jobs").json()["jobs"][0]["status"] == "done"
        assert two.get(f"/api/jobs/{job['id']}/document").status_code == 200


def test_desktop_token_protects_pages_and_read_endpoints(tmp_path, monkeypatch):
    monkeypatch.setenv("MDE_DESKTOP_TOKEN", "test-session-secret")
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        for path in ("/", "/static/app.js", "/api/health", "/api/jobs", "/api/models"):
            assert client.get(path).status_code == 403
            assert client.get(path, headers={"X-MDE-Token": "wrong"}).status_code == 403
            assert client.get(path, headers={"X-MDE-Token": "test-session-secret"}).status_code == 200
        # A token does not bypass existing origin/custom-header protections.
        assert client.post("/api/demo", headers={"X-MDE-Token": "test-session-secret"}).status_code == 403
        assert (
            client.post(
                "/api/demo",
                headers={**HEADERS, "X-MDE-Token": "test-session-secret", "Origin": "https://evil.example"},
            ).status_code
            == 403
        )


def test_model_catalog_is_offline_and_rejects_unknown_models(client):
    result = client.get("/api/models")
    assert result.status_code == 200
    names = {m["name"] for m in result.json()["models"]}
    assert names == {"tiny", "base", "small", "medium", "large-v3"}
    assert client.post("/api/models/no-such-model/cancel", headers=HEADERS).status_code == 409
    assert client.post("/api/models/tiny/download").status_code == 403


def test_preferences_persist_across_app_instances_and_validate(tmp_path):
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        assert client.put("/api/preferences", json={"locale": "zh"}).status_code == 403
        values = {"locale": "zh", "model": "tiny", "language": "zh", "notes": True}
        assert client.put("/api/preferences", headers=HEADERS, json=values).json() == values
        assert client.put("/api/preferences", headers=HEADERS, json={"model": "../escape"}).status_code == 422
    with TestClient(create_app(tmp_path), base_url="http://localhost") as client:
        assert client.get("/api/preferences").json() == values


def test_audio_upload_limit_and_multipart_size(client, monkeypatch):
    from mdeverything import api

    assert api.MAX_UPLOAD == 2 * 1024**3
    monkeypatch.setattr(api, "MAX_UPLOAD", 32)
    large = client.post("/api/upload", headers=HEADERS, files={"file": ("big.m4a", b"a" * 33)})
    assert large.status_code == 413
    ok = client.post("/api/upload", headers=HEADERS, files={"file": ("fit.m4a", b"a" * 32)})
    assert ok.status_code == 200
    assert (client.app.state.manager.path(ok.json()["id"]) / "input.m4a").read_bytes() == b"a" * 32
