"""Prepare private local configuration without printing credential values."""
import json
import os
import secrets
import subprocess
from pathlib import Path

root = Path(__file__).resolve().parents[1]
runtime = root / ".runtime"
runtime.mkdir(mode=0o700, exist_ok=True)
runtime.chmod(0o700)
secret_path = runtime / "secrets.json"
if secret_path.exists():
    values = json.loads(secret_path.read_text())
else:
    state = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, check=True).stdout)
    owner_id = str(state["Self"]["UserID"])
    owner = state.get("User", {}).get(owner_id, {}).get("LoginName", "")
    if not owner:
        raise SystemExit("Cannot identify the portal owner")
    values = {"proxy_key": secrets.token_urlsafe(40), "internal_key": secrets.token_urlsafe(40),
              "upstream_key": Path("/home/pik/.codex/credentials/cpamc-api-key").read_text().strip(), "owner_login": owner}


def private_write(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    path.chmod(0o600)


private_write(secret_path, json.dumps(values))
private_write(runtime / "internal-key", values["internal_key"])
(runtime / "proxy-auth").mkdir(mode=0o700, exist_ok=True)
routes = json.loads((root / "catalog.json").read_text())["routes"]
config = {"host": "127.0.0.1", "port": 8318, "auth-dir": "/runtime/proxy-auth", "api-keys": [values["proxy_key"]],
          "debug": False, "logging-to-file": False, "request-log": False, "error-logs-max-files": 0,
          "request-retry": 1, "max-retry-interval": 2, "streaming": {"keepalive-seconds": 0},
          "remote-management": {"allow-remote": False, "disable-control-panel": True},
          "plugins": {"enabled": True, "dir": "/app/plugins", "configs": {"pik-a-choose": {"enabled": True, "priority": 1}}},
          "openai-compatibility": [{"name": "subscription", "base-url": "http://upstream.example.com:8317/v1",
              "api-key-entries": [{"api-key": values["upstream_key"]}],
              "models": [{"name": r["id"], "alias": r["id"]} for r in routes]}]}
private_write(runtime / "proxy.json", json.dumps(config, indent=2))
print("Private runtime configuration prepared; values withheld")
