import base64
import importlib.util
import json
from pathlib import Path

import httpx
from fastapi.testclient import TestClient


def load_app(tmp_path, monkeypatch, env=None):
    (tmp_path / "secrets.json").write_text(json.dumps({"upstream_base_url": "https://gateway.example.org/api/v1", "upstream_key": "test-key", "internal_key": "test-internal-key"}))
    monkeypatch.setenv("PICKACHU_RUNTIME", str(tmp_path))
    monkeypatch.setenv("PICKACHU_ENV_FILE", str(tmp_path / ".env"))
    for name in ("PICKACHU_SYSTEM_MODEL", "PICKACHU_SYSTEM_BASE_URL", "PICKACHU_SYSTEM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    for key, value in (env or {}).items():
        monkeypatch.setenv(key, value)
    spec = importlib.util.spec_from_file_location("agent_routing_app", Path(__file__).resolve().parents[1] / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, url, **kwargs):
            return httpx.Response(200, request=httpx.Request("GET", url), json={
                "data": [{"id": r["id"]} for r in module.CONFIG["routes"]]})

        async def post(self, url, **kwargs):
            calls.append(url)
            if url == module.JEV_URL:
                return httpx.Response(200, request=httpx.Request("POST", url), json={
                    "answers": {"category": {"type": "choice", "choice": "A", "confidence": .96},
                                "mechanical": {"type": "choice", "choice": "A", "confidence": .96}}})
            if url.endswith("/v1/systemone"):
                return httpx.Response(200, request=httpx.Request("POST", url), json={
                    "answers": {"category": {"choice": "A", "answer_confidence": .95},
                                "mechanical": {"choice": "A", "answer_confidence": .95}}, "usage": {"truncated": False}})
            return httpx.Response(200, request=httpx.Request("POST", url), json={"choices": [{"message": {
                "content": '{"category": "A", "mechanical": "A", "confidence": 0.97}'}}]})

    monkeypatch.setattr(module.httpx, "AsyncClient", FakeClient)
    return module, calls


def route(client, body, system_model=None):
    headers = {"Authorization": "Bearer test-internal-key"}
    if system_model:
        headers["X-Pickachu-System-Model"] = system_model
    return client.post("/internal/route", headers=headers, json={
        "RequestedModel": "pickachoose", "SourceFormat": "claude", "Headers": {},
        "Body": base64.b64encode(json.dumps(body).encode()).decode()})


def test_turns_keep_their_model_and_sub_agents_get_their_own_pick(tmp_path, monkeypatch):
    module, calls = load_app(tmp_path, monkeypatch)
    task = {"role": "user", "content": [{"type": "text", "text": "Summarize the README"}]}
    tool_cycle = [task, {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {}}]},
                  {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "text"}]}]
    body = {"max_tokens": 32000, "stream": True, "tools": [{"name": "Read"}], "messages": [task]}
    with TestClient(module.app) as client:
        first = route(client, body).json()
        assert route(client, {**body, "messages": tool_cycle}).json()["model"] == first["model"]
        route(client, {**body, "messages": tool_cycle + [{"role": "user", "content": "Now shorten it"}]})
        route(client, {**body, "messages": [{"role": "user", "content": "Sub-agent task: list the tests"}]})
        route(client, {**body, "messages": tool_cycle}, system_model="gpt-6-luna")
        entries = client.get("/api/logs").json()["entries"]
    # The tool cycle reuses its pin; the follow-up turn and the sub-agent each ask System 1, and a
    # different System 1 re-picks the same turn.
    assert len([c for c in calls if c.endswith("/v1/systemone")]) == 3
    assert [e["pinned"] for e in reversed(entries)] == [False, True, False, False, False]
    assert first["family"] in ("claude", "codex")


def test_system_model_comes_from_env_or_plugin_option(tmp_path, monkeypatch):
    module, calls = load_app(tmp_path, monkeypatch, {"PICKACHU_SYSTEM_MODEL": "gpt-6-luna"})
    body = {"max_tokens": 100, "messages": [{"role": "user", "content": "What is 1 + 1?"}]}
    with TestClient(module.app) as client:
        assert client.get("/api/status").json()["system_model"] == "gpt-6-luna"
        route(client, body)
        route(client, {**body, "messages": [{"role": "user", "content": "What is 2 + 2?"}]}, system_model="laya")
        route(client, {**body, "messages": [{"role": "user", "content": "What is 3 + 3?"}]}, system_model="pickachoose")
        route(client, {**body, "messages": [{"role": "user", "content": "What is 4 + 4?"}]}, system_model="jev-latest")
        entries = list(reversed(client.get("/api/logs").json()["entries"]))
    assert calls == [module.SYSTEM_BASE_URL + "/chat/completions", module.LAYA + "/v1/systemone", module.JEV_URL]
    selectors = [e["selector"] for e in entries]
    assert selectors[0] == "gpt-6-luna" and selectors[1].startswith("Laya") and "unavailable" in selectors[2]
    assert selectors[3] == "jev-latest" and entries[3]["confidence"] == .96 and entries[3]["category"] == "simple"


def test_log_keeps_100_newest_and_prompt_text_only_in_debug(tmp_path, monkeypatch):
    module, _ = load_app(tmp_path, monkeypatch)
    with TestClient(module.app) as client:
        client.post("/api/recommend", json={"prompt": "Secret plan A", "pool": "smart-all"})
        assert "prompt" not in client.get("/api/logs").json()["entries"][0]
        assert client.post("/api/logs/debug", json={"enabled": True}).json() == {"debug": True}
        client.post("/api/recommend", json={"prompt": "Secret plan B", "pool": "smart-all"})
        logs = client.get("/api/logs").json()
        assert logs["debug"] and logs["entries"][0]["prompt"] == "Secret plan B" and logs["tally"][0][1] == 2
        for i in range(105):
            module.record({"time": i, "model": "m"}, [])
        assert len(client.get("/api/logs").json()["entries"]) == 100
        client.post("/api/logs/clear")
        assert client.get("/api/logs").json()["entries"] == []


def test_separate_classifier_never_receives_worker_key(tmp_path, monkeypatch):
    env = {"PICKACHU_SYSTEM_MODEL": "test-model", "PICKACHU_SYSTEM_BASE_URL": "https://selector.example.org/v1"}
    module, calls = load_app(tmp_path, monkeypatch, env)
    with TestClient(module.app) as client:
        decision = client.post("/api/recommend", json={"prompt": "Sort A and B"}).json()
    assert calls == []
    assert decision["level"] == "standard" and "unavailable" in decision["selector"]
    module, calls = load_app(tmp_path, monkeypatch, {**env, "PICKACHU_SYSTEM_API_KEY": "test-selector"})
    with TestClient(module.app) as client:
        decision = client.post("/api/recommend", json={"prompt": "Sort A and B"}).json()
    assert calls == ["https://selector.example.org/v1/chat/completions"]
    assert decision["level"] == "simple"
