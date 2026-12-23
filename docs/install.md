# Installation guide

[AI installer prompt and local Laya](ai-install.md) · [Desktop clients](desktop.md)

This guide describes the reference deployment with a subscription proxy. For OpenRouter, another OpenAI-compatible endpoint or a local demo without any services, start with the [provider guide](providers.md).

There are two parts:
- **The test portal and policy service**, on a Linux host. It decides which model to use.
- **The CLIProxyAPI plugin**, on any CLIProxyAPI host. It adds the `pickachoose` models and asks the policy service which model to run.

The plugin needs a policy service it can reach.

## Use the running portal

Open <https://policy.example.com:8443/> from a device on the tailnet, signed in as the owner. Nothing needs installing.

## Install the test portal

Tested on Ubuntu 26.04 (amd64) with Python 3.11, `uv`, Docker and Tailscale. The service files assume user `pik` and the checkout at `/home/pik/src/pik-a-choose`. Edit `deploy/*.service` for another location.

Before you start:
- **Upstream CLIProxyAPI:** one that serves at least one eligible model in `catalog.json`. Have the API base URL and a private file containing the matching client key ready. Prefer HTTPS. For an isolated proxy, the same URL must be reachable from both the policy host and the container.
- **Resources:** about 1 GB of disk for the Laya checkpoint (647 MB) and the Python environment. Laya is allowed four CPU threads and up to 5 GB of RAM.
- **Boot start:** run `loginctl enable-linger pik` once so the user services start at boot.

1. Clone the repository.

   ```sh
   git clone https://github.com/tyou0/pik-a-choose.git /home/pik/src/pik-a-choose
   cd /home/pik/src/pik-a-choose
   ```

2. Create the Python environment, installing CPU-only PyTorch first.

   ```sh
   uv venv --python 3.11 .venv
   uv pip install --python .venv/bin/python --no-cache 'torch==2.14.0+cpu' --index-url https://download.pytorch.org/whl/cpu
   uv pip install --python .venv/bin/python --no-cache -r requirements.lock
   ```

3. [Configure the worker provider](#configure-or-change-the-worker-provider). Replace the example URL and key file path. The first run uses Tailscale to identify the portal owner.

   ```sh
   .venv/bin/python deploy/setup_runtime.py \
     --base-url https://gateway.example.com/v1 \
     --key-file "$HOME/.codex/credentials/cpamc-api-key"
   ```

4. Optionally, choose System 1 in `.env`; Laya is the default. See `.env.example` for Jev and hosted models.

   ```sh
   install -m 600 .env.example .env
   ```

5. Start the services and the private HTTPS route.

   ```sh
   install -m 0644 deploy/pik-a-choose-laya.service deploy/pik-a-choose-portal.service ~/.config/systemd/user/
   systemctl --user daemon-reload
   systemctl --user enable --now pik-a-choose-laya pik-a-choose-portal
   tailscale serve --bg --https=8443 http://127.0.0.1:8090
   ```

   On first start Laya downloads its pinned checkpoint into `.runtime/huggingface`. When it is ready, the portal badge reads "Laya local · catalog connected".

6. Optionally, run the sanity checks: 9 small requests per catalog model, 117 for the bundled catalog, including expensive models. These checks use the saved worker endpoint and refuse catalogs containing metered routes. Verify billing with the provider first. Routing uses the published scores in `catalog.json`; these checks only appear in the portal.

   ```sh
   .venv/bin/python evaluate.py
   ```

7. Check the install, then open `https://<host>.<tailnet>.ts.net:8443/`.

   ```sh
   .venv/bin/python -m pytest -q tests
   curl -s http://127.0.0.1:8090/health
   ```

### Configure or change the worker provider

For a new install, an upgrade from v0.2.1 or a provider change, run step 3 with both options. Use the full API base including its version prefix, such as `https://openrouter.ai/api/v1`. Supply only the key file path. Keep its contents private (mode 0600). Setup saves the URL and key together under `.runtime/` and regenerates the isolated proxy configuration. The internal key, client proxy key and owner stay the same.

- **Refresh model routes** by running `.venv/bin/python deploy/setup_runtime.py` without arguments after changing `catalog.json`. This reuses the saved provider and key. To rotate a key, repeat step 3 with both options.
- **Switch providers** by first confirming the new endpoint's model IDs, funding and score data. Stop the isolated proxy and policy before changing providers. Check any hosted classifier settings in `.env` too. Restart the policy and any isolated proxy after setup. A separately managed CLIProxyAPI requires its own provider update.
- **Verify** by opening the portal and checking the available models. A missing URL in a legacy runtime blocks startup until setup has saved it. To revert, repeat step 3 with the previous endpoint and its matching key file, restore the previous catalog and restart.

### Optional: isolated proxy on the same host

This is a separate CLIProxyAPI with the plugin built in. It listens on loopback `127.0.0.1:8318`, uses the `proxy_key` from `.runtime/secrets.json`, and forwards to the upstream CLIProxyAPI.

```sh
python3 deploy/fetch_proxy.py && python3 deploy/prepare_host.py
docker build -f deploy/Proxy.Dockerfile -t pik-a-choose-proxy:0.2.0 .build/CLIProxyAPI
install -m 0644 deploy/pik-a-choose-proxy.service ~/.config/systemd/user/
systemctl --user daemon-reload && systemctl --user enable --now pik-a-choose-proxy
```

## Install the plugin on a CLIProxyAPI

This adds `pickachoose`, `pickachoose-claude` and `pickachoose-codex` to an existing CLIProxyAPI. You need:
- **CLIProxyAPI v8.0.28 or newer, built with cgo.** Check that `go version -m "$(command -v cli-proxy-api)" | grep CGO_ENABLED` shows `1`.
- **Network access:** the proxy host must reach the policy service at `https://policy.example.com:8443` over Tailscale.
- **Build tools:** Go 1.23 or newer and a C compiler where you build the plugin (on macOS, the Xcode Command Line Tools).

1. Build the plugin for the proxy's platform.

   ```sh
   cd plugin
   CGO_ENABLED=1 go build -trimpath -buildmode=c-shared -o pik-a-choose.dylib .   # macOS
   CGO_ENABLED=1 go build -trimpath -buildmode=c-shared -o pik-a-choose.so .      # Linux
   ```

2. Put it where CLIProxyAPI looks: `<plugins dir>/<os>/<arch>/`. The file name is the plugin ID. For Apple silicon:

   ```sh
   mkdir -m 700 -p ~/.cli-proxy-api/plugins/darwin/arm64
   install -m 600 pik-a-choose.dylib ~/.cli-proxy-api/plugins/darwin/arm64/
   ```

3. Copy the policy service's internal key into a private file. It is never displayed.

   ```sh
   (umask 077; scp pik@policy.example.com:/home/pik/src/pik-a-choose/.runtime/internal-key ~/.cli-proxy-api/pik-a-choose-internal-key)
   ```

4. Back up `~/.cli-proxy-api/config.yaml`, then add this block at the top level.

   ```yaml
   plugins:
     enabled: true
     dir: /Users/pik/.cli-proxy-api/plugins
     configs:
       pik-a-choose:
         enabled: true
         priority: 1
         policy-url: https://policy.example.com:8443
         internal-key-file: /Users/pik/.cli-proxy-api/pik-a-choose-internal-key
         system-model: ""
   ```

   - Keep it as block YAML with no inline comments, because the plugin reads simple `key: value` lines.
   - An empty `system-model` uses the policy service's `.env`. Set it to `laya`, `jev-latest` or a model ID to override that for requests routed through this proxy.

5. CLIProxyAPI reloads the config by itself; no restart is needed. A few seconds later, `/v1/models` lists the three models. These commands pass the key through a file descriptor, so it never appears on a command line.

   ```sh
   curl -s http://127.0.0.1:8317/v1/models \
     -H @<(printf 'Authorization: Bearer %s\n' "$(cat ~/.codex/credentials/cpamc-api-key)") | grep -o '"pickachoose[^"]*"'
   ```

6. Send a test request. The reply's `model` field shows the model that actually ran, and the portal's **Recent requests** panel shows the decision.

   ```sh
   curl -s http://127.0.0.1:8317/v1/chat/completions -H 'Content-Type: application/json' \
     -H @<(printf 'Authorization: Bearer %s\n' "$(cat ~/.codex/credentials/cpamc-api-key)") \
     -d '{"model": "pickachoose", "messages": [{"role": "user", "content": "What is 17 multiplied by 23? Return only the number."}]}'
   ```

### Use it from clients

Point the client at this CLIProxyAPI and select `pickachoose`. If the client keeps a fixed model list, add the model there first, for example T3's Codex catalog or Claude Code's `availableModels`. Sub-agents that inherit the model each get their own pick, and every tool cycle keeps its model.

### Turn it off

Set `enabled: false` under `plugins.configs.pik-a-choose`, or delete the `plugins:` block; the proxy reloads by itself. Then delete the library and the key file. If the policy service is unreachable, only the three `pickachoose` models fail (HTTP 503); every other model keeps working.
