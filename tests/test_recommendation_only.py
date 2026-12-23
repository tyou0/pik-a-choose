import importlib.util
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient


def test_portal_recommends_locally_and_has_no_answer_endpoint(tmp_path, monkeypatch):
    (tmp_path / "secrets.json").write_text(json.dumps({
        "upstream_base_url": "https://gateway.example.org/api/v1", "upstream_key": "test-key", "internal_key": "test-internal-key"}))
    monkeypatch.setenv("PICKACHU_RUNTIME", str(tmp_path))
    monkeypatch.setenv("PICKACHU_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.delenv("PICKACHU_SYSTEM_MODEL", raising=False)
    spec = importlib.util.spec_from_file_location("recommendation_only_app", Path(__file__).resolve().parents[1] / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    requests = []

    class LocalSelectorClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            requests.append(("GET", url))
            assert url == "https://gateway.example.org/api/v1/models"
            return httpx.Response(200, request=httpx.Request("GET", url), json={
                "data": [{"id": r["id"]} for r in module.CONFIG["routes"]]})

        async def post(self, url, **kwargs):
            requests.append(("POST", url))
            assert url == module.LAYA + "/v1/systemone", "Portal attempted hosted inference"
            return httpx.Response(200, request=httpx.Request("POST", url), json={
                "answers": {"category": {"choice": "A", "answer_confidence": .95},
                            "mechanical": {"choice": "A", "answer_confidence": .95}},
                "usage": {"truncated": False}})

    monkeypatch.setattr(module.httpx, "AsyncClient", LocalSelectorClient)
    with TestClient(module.app) as client:
        result = client.post("/api/recommend", json={"prompt": "Extract a name", "pool": "smart-codex"})
        assert result.status_code == 200
        assert (result.json()["model"], result.json()["level"]) == ("gpt-6-luna", "simple")
        named = client.post("/api/recommend", json={"prompt": "Use opus to review this contract", "pool": "smart-all"})
        assert (named.json()["model"], named.json()["category"]) == ("claude-opus-5-5", "named")
        assert client.post("/api/recommend", json={"prompt": "Use opus here", "pool": "smart-codex"}).status_code == 422
        assert client.post("/api/answer", json={"prompt": "Answer this"}).status_code == 404
        page = client.get("/").text
        assert "Recommend model" in page
        assert "Pick and answer" not in page
        assert "/api/answer" not in page
    assert requests == [("GET", "https://gateway.example.org/api/v1/models"), ("POST", module.LAYA + "/v1/systemone")]
