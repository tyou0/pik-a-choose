# Install with an AI assistant

Paste this into a coding agent with terminal access on the machine you want to use. A chat without access to your files can explain the steps but cannot install services. Start with the portal. Add the proxy only when you want another application to send real work.

```text
Help me try https://github.com/tyou0/pik-a-choose with local Laya as System 1.
Read docs/ai-install.md, docs/install.md, docs/providers.md and docs/desktop.md.
Inspect my OS, CPU architecture, tools, available ports and any existing setup.
Reuse an existing checkout safely or clone into a new folder. Preserve local changes.
Start with the offline demo. Explain what ran and which results were simulated.

Ask which client I want (portal, Codex, Claude Desktop, Claude Code or another
OpenAI-compatible client), where the worker endpoint runs and which funding
mode I intend. Do not ask me to paste credentials into chat. Use a secret
manager or private local file and never print keys or full configuration.

Install the local CPU classifier in an isolated environment. Confirm the
download size and location before downloading weights. Verify multilingual
is loaded and test it with synthetic text. Keep listeners on loopback.
For a portal install, check my upstream model IDs and match them to the
catalog. Do not invent scores or mix metered and subscription routes.
If there is no eligible worker, report the missing route and stop there.

Before changing a desktop default, enabling persistent services, exposing
a port, or making a paid request, explain the change and get my approval.
Back up existing settings privately. Prefer a separate CLI profile first.
For automatic routing verify the plugin, client protocol and funding mode.
Prove the selected model in Recent requests. Report what passed, what
remains untested, changed files and exact steps to undo the installation.
```

## Install open-source System 1 locally

[ConvAI Laya](https://pypi.org/project/laya/0.4.17/) and its [multilingual checkpoint](https://huggingface.co/convaiinnovations/laya/tree/55cf4c4ebb4ebe31b2550e8bdf3bd21b99753851) are published under Apache-2.0. Laya classifies requests on a CPU. It does not generate the final answer. You can try it without a provider key.

The reference **Linux** installation uses [Python 3.11 and the pinned dependencies](install.md#install-the-test-portal). For a standalone experiment on macOS or Linux, use [uv](https://docs.astral.sh/uv/getting-started/installation/) in a fresh directory. On Windows, use WSL2 for these shell commands. The Linux service files and pinned CPU wheels are specific to the Linux deployment. This standalone recipe lets uv choose compatible wheels.

```sh
uv venv --python 3.11 .venv-laya
uv pip install --python .venv-laya/bin/python --torch-backend=cpu 'laya[serve]==0.4.17'
LAYA_DEVICE=cpu LAYA_HOST=127.0.0.1 LAYA_PORT=8320 \
LAYA_PRELOAD=1 LAYA_MODELS=multilingual LAYA_THREADS=4 \
LAYA_REVISION=55cf4c4ebb4ebe31b2550e8bdf3bd21b99753851 \
.venv-laya/bin/laya-serve
```

Allow for the checkpoint download (about 647 MB) plus Python dependencies and cache space. Leave this terminal open. In another terminal, check that `loaded` includes `multilingual`, then send one classification question.

```sh
curl -fsS http://127.0.0.1:8320/health | jq '.loaded'
curl -fsS http://127.0.0.1:8320/v1/systemone \
  -H 'Content-Type: application/json' \
  -d '{"model":"multilingual","state":"Sort Zoe, Ada, Lin alphabetically.","questions":{"mechanical":{"type":"choice","instructions":"Does the task require complex judgment?","criteria":{"A":"Simple mechanical work","B":"Complex judgment"}}}}' |
  jq '.answers.mechanical | {choice, answer_confidence}'
```

A choice and confidence show that inference responded. The actual policy asks two questions. Stop this test with Ctrl+C before starting a service on the same port.

## Hook it up

1. **Policy host.** Follow the [reference installation](install.md). Laya and the policy service share loopback on the same host. Set `PICKACHU_SYSTEM_MODEL=laya` in the policy's private `.env` and leave the plugin's `system-model` empty. Existing process variables take precedence. Restart the policy service after edits.
2. **Workers.** Use the [provider guide](providers.md) to configure model discovery, funding, scores and execution. The upstream must serve at least one eligible worker. Laya alone cannot populate the catalog.
3. **Verify the portal.** Open `http://127.0.0.1:8090` on the host. Look for **Laya local · catalog connected**. Submit an unnamed task, inspect the actual selector and reason, then check **Recent requests**. A standard pick marked “unavailable” is a fallback. The portal health endpoint alone only confirms the web process is alive.
4. **Optional desktop routing.** Install the [isolated proxy](install.md#optional-isolated-proxy-on-the-same-host), then follow the [desktop guide](desktop.md). Keep the portal private. If your desktop and policy host differ, use the SSH tunnel in that guide.

For a no-download trial, start with the [offline example](providers.md#try-the-policy-offline). It exercises policy logic with simulated ratings and needs only Python.
