import asyncio
import json
import runpy
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

import evaluate

SETUP = Path(__file__).resolve().parents[1] / "deploy/setup_runtime.py"


def setup(monkeypatch, runtime, *args):
    monkeypatch.setenv("PICKACHU_RUNTIME", str(runtime))
    monkeypatch.setattr(sys, "argv", [str(SETUP), *args])
    runpy.run_path(str(SETUP))


def test_provider_setup_rotation_and_refresh(tmp_path, monkeypatch, capsys):
    runtime = tmp_path / "runtime"
    key = tmp_path / "credential"
    key.write_text("synthetic-first\n")
    state = {"Self": {"UserID": 1}, "User": {"1": {"LoginName": "test@example.org"}}}
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 0, json.dumps(state)))
    setup(monkeypatch, runtime, "--base-url", "https://first.example.org/v1/", "--key-file", str(key))
    original = json.loads((runtime / "secrets.json").read_text())
    assert original["upstream_base_url"] == "https://first.example.org/v1"
    key.write_text("synthetic-second")
    base = "https://second.example.org/api/v1"
    setup(monkeypatch, runtime, "--base-url", base, "--key-file", str(key))
    setup(monkeypatch, runtime)
    saved = json.loads((runtime / "secrets.json").read_text())
    assert saved == {**original, "upstream_base_url": base, "upstream_key": key.read_text()}
    provider = json.loads((runtime / "proxy.json").read_text())["openai-compatibility"][0]
    assert provider["base-url"] == base and provider["api-key-entries"][0]["api-key"] == key.read_text()
    assert "synthetic-" not in capsys.readouterr().out
    for name in ("secrets.json", "proxy.json", "internal-key"):
        assert (runtime / name).stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("args", [
    ["--base-url", "https://other.example.org/v1"], ["--key-file", "unused"],
    *[["--base-url", url, "--key-file", "unused"] for url in (
        "file:///tmp", "https://user@example.org", "https://example.org?x=1", "https://example.org:bad")],
])
def test_invalid_provider_change_preserves_runtime(tmp_path, monkeypatch, args):
    saved = tmp_path / "secrets.json"
    saved.write_text("{}")
    with pytest.raises(SystemExit) as error:
        setup(monkeypatch, tmp_path, *args)
    assert error.value.code == 2
    assert saved.read_text() == "{}"


def test_evaluation_uses_saved_endpoint_and_rejects_metered_routes(tmp_path, monkeypatch):
    monkeypatch.setenv("PICKACHU_RUNTIME", str(tmp_path))
    base = "https://gateway.example.org/api/v1"
    (tmp_path / "secrets.json").write_text(json.dumps({"upstream_base_url": base, "upstream_key": "synthetic"}))
    route = {"id": "test", "family": "codex", "funding": "api"}
    monkeypatch.setattr(evaluate, "catalog", lambda path: ({"routes": [route]}, "test"))
    monkeypatch.setattr(evaluate, "CASES", {"routine": [("Sort A", "A")]})
    calls = []

    async def post(self, url, **kwargs):
        calls.append(url)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": "A"}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    with pytest.raises(SystemExit, match="subscription-only"):
        asyncio.run(evaluate.main())
    assert calls == []
    route["funding"] = "subscription"
    asyncio.run(evaluate.main())
    assert calls == [base + "/chat/completions"]


def test_legacy_runtime_needs_explicit_provider_pair(tmp_path, monkeypatch):
    saved = tmp_path / "secrets.json"
    legacy = dict(proxy_key="client", internal_key="plugin", owner_login="owner", upstream_key="old")
    saved.write_text(json.dumps(legacy))
    with pytest.raises(SystemExit):
        setup(monkeypatch, tmp_path)
    assert json.loads(saved.read_text()) == legacy
    key = tmp_path / "credential"
    key.write_text("new")
    setup(monkeypatch, tmp_path, "--base-url", "http://127.0.0.1:8317/v1", "--key-file", str(key))
    assert json.loads(saved.read_text()) == {
        **legacy, "upstream_base_url": "http://127.0.0.1:8317/v1", "upstream_key": "new"}
