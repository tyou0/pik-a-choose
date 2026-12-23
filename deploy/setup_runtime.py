"""Prepare private local configuration without printing credential values."""
import argparse
import json
import os
import secrets
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--base-url", help="Worker API base, including the version path, e.g. https://openrouter.ai/api/v1")
parser.add_argument("--key-file", type=Path, help="Private file containing the worker API key")
args = parser.parse_args()
if (args.base_url is None) != (args.key_file is None):
    parser.error("Supply --base-url and --key-file together")
if args.base_url is not None:
    try:
        url = urlsplit(args.base_url)
        _ = url.port  # Reject malformed ports before writing credentials.
    except ValueError:
        parser.error("Invalid worker API base URL")
    if (url.scheme not in {"https", "http"} or not url.hostname or url.username is not None
            or any(c in args.base_url for c in "?#\\") or any(c.isspace() for c in args.base_url)):
        parser.error("Use an HTTP(S) base URL without credentials, query or fragment")
    key = args.key_file.read_text().strip()
    if not key or len(key.splitlines()) != 1:
        parser.error("Expected one nonempty worker API key")


root = Path(__file__).resolve().parents[1]
runtime = Path(os.environ.get("PICKACHU_RUNTIME", root / ".runtime"))
runtime.mkdir(mode=0o700, exist_ok=True)
if runtime.stat().st_mode & 0o077:
    parser.error("Use a dedicated runtime directory with mode 0700")
secret_path = runtime / "secrets.json"
if secret_path.exists():
    values = json.loads(secret_path.read_text())
else:
    if args.base_url is None:
        parser.error("First setup requires --base-url and --key-file")
    state = json.loads(subprocess.run(["tailscale", "status", "--json"], capture_output=True, text=True, check=True).stdout)
    owner_id = str(state["Self"]["UserID"])
    owner = state.get("User", {}).get(owner_id, {}).get("LoginName", "")
    if not owner:
        raise SystemExit("Cannot identify the portal owner")
    values = {"proxy_key": secrets.token_urlsafe(40), "internal_key": secrets.token_urlsafe(40),
              "owner_login": owner}
if args.base_url is not None:
    values.update(upstream_base_url=args.base_url.rstrip("/"), upstream_key=key)
if not values.get("upstream_base_url"):
    parser.error("Upgrade this runtime with --base-url and --key-file")


def private_write(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    path.chmod(0o600)


routes = json.loads((root / "catalog.json").read_text())["routes"]
config = {"host": "127.0.0.1", "port": 8318, "auth-dir": "/runtime/proxy-auth", "api-keys": [values["proxy_key"]],
          "debug": False, "logging-to-file": False, "request-log": False, "error-logs-max-files": 0,
          "request-retry": 1, "max-retry-interval": 2, "streaming": {"keepalive-seconds": 0},
          "remote-management": {"allow-remote": False, "disable-control-panel": True},
          "plugins": {"enabled": True, "dir": "/app/plugins", "configs": {"pik-a-choose": {"enabled": True, "priority": 1}}},
          "openai-compatibility": [{"name": "subscription", "base-url": values["upstream_base_url"],
              "api-key-entries": [{"api-key": values["upstream_key"]}],
              "models": [{"name": r["id"], "alias": r["id"]} for r in routes]}]}
private_write(secret_path, json.dumps(values))
private_write(runtime / "internal-key", values["internal_key"])
(runtime / "proxy-auth").mkdir(mode=0o700, exist_ok=True)
private_write(runtime / "proxy.json", json.dumps(config, indent=2))
print("Private runtime configuration prepared; values withheld")
