# Connect a desktop app

For a first trial, open the [portal](install.md) next to your editor and ask for a recommendation. You can choose the suggested model manually in any client that offers it. This leaves your sign-in, default model and billing unchanged.

For automatic routing, install the [policy service and isolated CLIProxyAPI plugin](install.md#optional-isolated-proxy-on-the-same-host) first. These are experimental gateway recipes. Desktop compatibility depends on the client version, provider and tool protocol.

| Client | Gateway address on the same machine | Model |
| --- | --- | --- |
| Codex app or CLI | `http://127.0.0.1:8318/v1` | `pickachoose-codex` |
| Claude Desktop or Claude Code | `http://127.0.0.1:8318` | `pickachoose-claude` |
| Chat Completions clients with a custom base URL | `http://127.0.0.1:8318/v1` | `pickachoose` |

Port 8090 serves the portal. Port 8320 serves Laya. Neither accepts desktop inference requests. The reference proxy listens on loopback. For a separate Linux host, run this on the desktop and leave it open, replacing the destination with your SSH account.

```sh
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:8318:127.0.0.1:8318 -L 127.0.0.1:8090:127.0.0.1:8090 user@policy-host
```

### Check before switching

- Use the **client-facing proxy key** (`proxy_key` for the isolated proxy). Keep the plugin's internal key and the upstream provider key on the service host. Provision credentials through a secret manager. Never paste keys into a chat or commit them.
- Check the portal's **How it picks** table for both levels in the chosen pool. A Claude-only alias requires Claude routes. The two OpenRouter examples in the [provider guide](providers.md) use the OpenAI family and metered funding, so neither desktop-specific alias fits those examples.
- The plugin defaults to subscription funding. For API-only routes, use a client or trusted gateway that sends `X-Pickachu-Funding: api` and verify the family matches. The funding label filters routes. Your upstream account determines actual charges.
- Preserve existing settings and use a fresh conversation. Never bypass a managed configuration. A gateway may receive full conversations, tool arguments and files included in requests. Use synthetic prompts for initial tests.

## Codex app and CLI

Codex uses the Responses API. A plain list of model IDs is insufficient for a new alias. This repository includes a [minimal Codex catalog](examples/codex-models.json) based on [OpenAI's gateway example](https://developers.openai.com/codex/enterprise/roll-out-a-gateway#start-with-a-local-modelsjson-file). It advertises one alias with basic coding instructions. It can replace your normal model picker, so try a CLI profile first.

1. Copy the example to `~/.codex/pik-models.json` if that filename is free. On Windows use `%USERPROFILE%\.codex`. Make the proxy credential available as `PIK_PROXY_KEY` to the client process. A GUI launched from a dock or Start menu may not inherit terminal variables.
2. For current CLI versions supporting separate profile files, save the following as `~/.codex/pik.config.toml`. Replace the catalog path with an absolute path. On Windows a TOML literal such as `'C:\Users\me\.codex\pik-models.json'` works.

```toml
model = "pickachoose-codex"
model_provider = "pik"
model_catalog_json = "/absolute/path/to/.codex/pik-models.json"
web_search = "disabled"

[model_providers.pik]
name = "Pik-a-Choose"
base_url = "http://127.0.0.1:8318/v1"
wire_api = "responses"
requires_openai_auth = false
env_key = "PIK_PROXY_KEY"
```

3. Run `codex --profile pik`. Check `/status`, then perform the [connection test](#verify-and-undo). Exit and run `codex` without the profile to return to normal.
4. For the **Codex desktop app**, back up the user `config.toml` in the same folder. Merge the settings above into it, preserving unrelated settings. Update existing keys in place. Keep top-level keys before the first table. Restart the app, start a new local chat and select **Pik-a-Choose (Codex pool)**. The CLI profile alone does not switch the app.

If a follow-up sends `previous_response_id`, this prototype rejects it. A successful first response does not establish multi-turn compatibility. Restore the original configuration if a required tool or continuation fails.

[Codex gateway configuration](https://developers.openai.com/codex/enterprise/connect-to-a-gateway) · [CLI profiles](https://developers.openai.com/codex/config-advanced/)

## Claude Desktop

Use a desktop build that offers **Third-Party Inference**. The app controls its own gateway settings. A shell variable for Claude Code alone will not switch a signed-in desktop session. The gateway needs Anthropic Messages with streaming and tool use. Gateway mode can disable hosted environments and Remote Control.

1. On an unmanaged device, use **Help → Troubleshooting → Enable Developer Mode**. After the restart, open **Developer → Configure Third-Party Inference**. If unavailable or read-only, keep using the portal or consult your administrator.
2. Select **Gateway**, choose **Static API key** for a local trial, set the gateway base URL without `/v1`, and choose **Bearer** with the client proxy key. If the app requires HTTPS, use an approved private HTTPS gateway with a trusted certificate.
3. In the model list, add `pickachoose-claude` explicitly. Discovery can hide aliases. The corresponding configuration fragment is below. Keep any existing required models in the list. Leave **Claude model behind this ID** unset because this alias can select different models.

```json
{"inferenceModels":[{"name":"pickachoose-claude"}]}
```

4. **Test connection** can send a billable request. After approval, test, choose **Apply Changes → Save & Restart**, then try a new session in the Claude or Code tab. Choose the alias and check the portal. Switching models between turns can invalidate signed thinking blocks. Start a fresh conversation or choose a fixed model for that workflow.

[Desktop gateway setup](https://claude.com/docs/third-party/claude-desktop/gateway) · [Model picker](https://claude.com/docs/third-party/claude-desktop/models) · [Gateway requirements](https://claude.com/docs/third-party/claude-desktop/gateway-requirements)

### Claude Code in a terminal

For a one-session Bash or Zsh trial, first supply `PIK_PROXY_KEY` through a trusted credential loader. The subshell keeps settings local to this run. Use a fresh terminal without conflicting Anthropic credentials.

```sh
(
  export ANTHROPIC_BASE_URL=http://127.0.0.1:8318
  export ANTHROPIC_AUTH_TOKEN="${PIK_PROXY_KEY:?Load the proxy key first}"
  claude --model pickachoose-claude
)
```

See [Claude Code gateway connection](https://code.claude.com/docs/en/llm-gateway-connect). Confirm the model in `/status`. If the client rejects the alias, use the portal until you have a compatible gateway configuration.

## Verify and undo

With permission to spend, send “Reply with exactly gateway-ok” in a new chat. Open **Recent requests** and look for a new **proxy** entry matching your alias and a concrete worker. A correct reply alone could have come from your old provider. Test a follow-up and a read-only tool call on disposable data before relying on it.

If no entry appears, check the base URL, plugin registration, active profile and credential source. For a 503, check the policy service, live model IDs, pool, funding and limits. To undo, restore the backed-up Codex file or previous Claude inference settings, restart the app, close any SSH tunnel and confirm your original model is active.
