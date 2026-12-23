# Pik-a-Choose

**Can a small model tell when a task needs a stronger one?** Pik-a-Choose is a proof of concept for routing a request to the least expensive eligible model that meets a task's difficulty threshold.

For example, sorting three names might go to a budget model. Diagnosing a race condition might go to a stronger coding model. The classifier, called **System 1**, rates the task. A Python policy makes the final choice using the models your endpoint offers and the scores you supply.

[Copy the AI installation prompt](#install-with-an-ai-assistant) · [Try it offline](docs/providers.md#try-the-policy-offline) · [See desktop mockups](#desktop-setup-mockups) · [Use OpenRouter](docs/providers.md)

![Pik-a-Choose rates a concurrent job queue bug as standard work and explains the recommended model, cost and benchmark score.](docs/images/recommendation.png)

*The portal showing a synthetic debugging request. Both screenshots use the real interface with simulated availability, classifier results and timing.*

## When is it useful?

The best fit is a **mixed queue of repeatable tasks with a way to check the results**. A coding team might extract issue IDs from hundreds of tickets, then investigate the few that indicate a race condition. The first task is easy to check against the input. The second needs reasoning and a regression test. Routing gives you a way to compare that split with using one expensive model for everything.

| If you want to… | Start here |
| --- | --- |
| See the decision without installing a model | [Run the Python example](docs/providers.md#try-the-policy-offline) |
| Keep task classification on your CPU | [Install open-source Laya](docs/ai-install.md#install-open-source-system-1-locally) |
| Compare recommendations before paying for inference | [Run the private portal](docs/install.md) with local Laya |
| Route coding requests inside an existing client | [Install the plugin](docs/install.md#optional-isolated-proxy-on-the-same-host) and [connect the client](docs/desktop.md) |

Prefer a fixed, validated model for high-stakes decisions, long sessions that depend on one model's state, or work you cannot check. If all requests need the same model, classification adds overhead. Local classification keeps that step private. Executing a request still sends its contents to the chosen provider.

## Install with an AI assistant

Copy this prompt into a coding agent with terminal access on your machine. It starts with a free offline check. The [reference installation](docs/install.md) uses Linux, Docker and Tailscale. A Mac or Windows desktop can connect to that host through a [private SSH tunnel](docs/desktop.md).

```text
Install Pik-a-Choose from https://github.com/tyou0/pik-a-choose
using the latest stable tag. Read docs/ai-install.md, docs/install.md,
docs/providers.md and docs/desktop.md from that tag.

Check my OS, available ports and existing gateways. Preserve my work.
Run the offline demo first and label any simulated results.
Ask which client to connect, which worker endpoint to use and
whether the routes are subscription or metered.

Install open-source Laya on CPU in an isolated environment.
Confirm the download size and location before fetching the weights.
Verify the multilingual model is loaded. Keep listeners on loopback.
Use a private key file and the full API base for setup_runtime.py.
Never print credentials or ask me to paste them into chat.

Check live model IDs against the catalog, funding and capabilities.
If no eligible worker fits, explain what is missing and stop.
Never invent model scores. Install the policy service and CLIProxyAPI
plugin. Test the portal with a simple task and a debugging task.

Back up my settings privately. Ask before changing desktop defaults,
enabling persistent services, exposing ports or spending credits.
For Codex, try a separate CLI profile and the supplied model catalog
before changing the app. Use pickachoose-codex for the Codex pool.
For Claude Desktop, configure the gateway with pickachoose-claude.
Respect managed settings. Explain any steps that need the desktop UI.

Confirm the alias and actual worker in a new proxy log entry.
Report what passed, what remains untested and how to undo changes.
```

[Local Laya walkthrough](docs/ai-install.md#install-open-source-system-1-locally) · [Worker provider setup](docs/install.md#configure-or-change-the-worker-provider) · [Desktop setup and rollback](docs/desktop.md#verify-and-undo)

## Desktop setup mockups

These illustrations show the settings for a local or tunneled proxy. Desktop support is experimental. Use the client proxy key for both apps. Keep the upstream provider key and internal plugin key on the service host.

### Codex Desktop

Copy the [example model catalog](docs/examples/codex-models.json) to a private location and set `model_catalog_json` to its absolute path. Follow the [Codex configuration steps](docs/desktop.md#codex-app-and-cli) to merge the provider into `config.toml`. The Responses API base includes `/v1`. Make `PIK_PROXY_KEY` available to the desktop process, restart Codex and select **Pik-a-Choose (Codex pool)**.

![Codex configuration mockup showing pickachoose-codex, the Responses API at http://127.0.0.1:8318/v1 and the PIK_PROXY_KEY variable.](docs/images/codex-setup.png)

### Claude Desktop

On a supported unmanaged device, enable **Help → Troubleshooting → Enable Developer Mode**. Open **Developer → Configure Third-Party Inference** and select **Gateway**. Enter `http://127.0.0.1:8318` without `/v1`. Add `pickachoose-claude` manually if discovery hides it. [Test the connection and restart Claude](docs/desktop.md#claude-desktop) when ready. The test may incur charges.

![Claude Desktop gateway mockup showing Bearer authentication, a masked proxy key and the pickachoose-claude model ID.](docs/images/claude-setup.png)

**Check the result.** After approving any inference costs, send “Reply with exactly gateway-ok” in a fresh chat. In the portal's **Recent requests**, look for a new **proxy** entry with the requested alias and a concrete worker. A portal preview alone cannot confirm desktop routing.

## How a request gets routed

1. **Discover models.** The policy asks the upstream endpoint for `GET /v1/models` and caches the IDs for 30 seconds. Only exact matches in [the local catalog](catalog.json) can run.
2. **Check eligibility.** The requested pool, funding mode, estimated context, output budget and tool requirements narrow the list. An empty list returns HTTP 503.
3. **Rate the latest user text.** System 1 checks whether the work is both low-risk and mechanical. Both answers must be yes, confidence must reach 0.75 and the input must be untruncated to qualify as **simple**. Uncertainty or a classifier failure means **standard**.
4. **Choose by cost.** Simple work has no minimum score. Standard work requires a score of at least 45 in the bundled catalog. The cheapest qualifying model wins. If all scores fall short, the highest-scoring eligible model wins. The decision includes a reason.
5. **Use the decision.** The portal previews the pick. The CLIProxyAPI plugin forwards the request to the selected model and keeps the pick stable during a tool cycle.

A stronger System 1 may catch difficult requests that a smaller classifier misses. It can also add latency and cost. **This prototype does not check whether the answer solved the task or retry with a stronger model.** [How to measure task completion](docs/providers.md#measure-task-completion) explains how to evaluate that trade-off.

## Try the portal

**Upgrading from v0.2.1?** [Save your worker URL and key file](docs/install.md#configure-or-change-the-worker-provider) before restarting the policy. Old runtimes have no saved URL.

Configure your worker endpoint once during [installation](docs/install.md). Discovery, the isolated proxy and pilot checks share the same API base. Replace `policy.example.com` with your private host. The example service account is `pik`. The bundled routes use subscriptions. For metered API models, follow the [provider guide](docs/providers.md).

Enter a task, choose a pool and funding mode, then select **Recommend model**. Compare the candidates, selected model and reason. The portal never sends the request to the selected worker. A hosted classifier still receives the text it rates.

The portal can honor a single recognized model request such as “use Opus” when that model is eligible. It rejects an ineligible named model. Negated or ambiguous mentions fall back to normal selection. The plugin ignores model names in prompt text.

## Plugin models

The CLIProxyAPI plugin adds three models: `pickachoose` (all pools), `pickachoose-claude` and `pickachoose-codex`. A request to one of them is sent to the policy service, which picks the model, and CLIProxyAPI runs it on that model's provider. Chat Completions, Messages and Responses requests work, with tools and streaming. `smart-*` names are still accepted but not advertised.

Without client identifiers, a conversation is identified by its first user text and a turn by its latest user text. The chosen model therefore stays fixed through a tool cycle, and every sub-agent, which starts from its own task text, gets its own pick. Clients that send `x-pickachu-session-id` and `x-pickachu-turn-id` keep explicit pins instead.

## System 1

`PICKACHU_SYSTEM_MODEL` in `.env` (see `.env.example`) selects System 1:
- `laya`: the local CPU model.
- `jev-latest` or a pinned `jev-1.x`: TypeSafe's hosted System One model, which uses the same protocol as Laya and needs `PICKACHU_JEV_API_KEY`.
- Any other value: a model ID on an OpenAI-compatible endpoint (`PICKACHU_SYSTEM_BASE_URL`, default the upstream CLIProxyAPI, and `PICKACHU_SYSTEM_API_KEY`).

The plugin's `system-model` option, set under `plugins.configs.pik-a-choose`, overrides it for routed requests. A hosted System 1 receives each prompt and adds a few seconds and some tokens per new turn; Laya keeps prompts on the policy host.

A pilot on 24 labelled prompts (2026-10-30) measured agreement with human difficulty labels. It did not measure how often the selected worker completed the task.
- Laya: 18/24, including retirement-savings advice rated simple.
- GPT-6 Luna: 23/24; its one miss rated a simple prompt standard.
- Haiku: 22/24; twice it returned no rating, so both counted as standard.

A finer difficulty scale needs a better System 1. Laya sorted only 16 of 33 prompts into three levels. The public benchmark-trained difficulty model in `xrouter-llm` 0.3.7 ranked them no better than chance (Spearman 0.11) and rated "What is 1+1?" among the hardest.

## Request log

The portal shows the last 100 routing decisions from the portal and the plugin, newest first, with a tally of chosen models. Entries hold metadata only. Turning on **Debug logging** also stores the latest user text (2,000 characters) and the raw System 1 output until **Clear** is used.

![Recent requests show a standard debugging task and a simple sorting task routed to different workers. The table lists picks by pool.](docs/images/decisions.png)

*Use the source column to distinguish a portal preview from a proxy request. These two examples are previews.*

## Ability, cost and levels

`catalog.json` gives each model two published numbers from the same independent runs: Vals AI's Terminal-Bench 4.0 leaderboard, updated 2026-10-29. Every model there ran the same 66 public backend, ops, ML and security tasks in one harness.
- **ability:** the share of tasks the model solves.
- **cost:** its measured average API cost per task. This includes each model's real token use, which is why GPT-6.1 Sol ($1.72) costs less per task than Terra ($2.16) or Haiku 5.5 ($3.12) despite higher per-token prices.

| Level | Needs | All routes | Codex | Claude |
|---|---|---|---|---|
| simple | any model | Luna ($0.35) | Luna | Haiku 5.5 ($3.12) |
| standard | solves ≥ 45% | GPT-6.1 Sol ($1.72, 55%) | Sol | Opus 5.5 ($13.20, 65%) |

A task is **simple** only when System 1 is confident (≥ 0.75) that it is mechanical and low-risk. Everything else, including uncertain ratings and System 1 failures, is **standard**. If no model in the pool meets a level, the most able one is picked.

The portal lists upstream IDs missing from the catalog as unrated. To enable a model, add a complete route with comparable scores, limits and capabilities, then restart the policy service. The table assumes all bundled routes are available.

Scores measure agentic backend work. They may transfer poorly to chat or other domains. No model can guarantee a correct answer for a particular prompt, and System 1 confidence rates the task, not the answer. Costs proxy subscription quota and are not bills. `smart-openai`, `pickachoose-openai` and metered API requests remain unavailable until such routes are configured.

## Runtime

- Laya 0.4.17: loopback `127.0.0.1:8320`, multilingual checkpoint revision `55cf4c4ebb4ebe31b2550e8bdf3bd21b99753851`, CPU only.
- Portal/policy: loopback `127.0.0.1:8090`, served privately by Tailscale HTTPS. The plugin calls its `/internal/route` with the internal key.
- Isolated CLIProxyAPI on the policy host: Docker image `pik-a-choose-proxy:0.2.0`, loopback `127.0.0.1:8318`, pinned upstream commit `90c447d3a8727d115aa7552ec93ce023736ed492` plus the fallback guard in `deploy/prepare_host.py`. It forwards to the upstream CLIProxyAPI.
- Shared CLIProxyAPI on the upstream host (v8.0.28): loads the same plugin as `~/.cli-proxy-api/plugins/darwin/arm64/pik-a-choose.dylib` and runs picked models on its native Claude and Codex providers.

The plugin registers the models, routes them, and supplies a rejection-only executor, so a failed policy call returns 503 instead of falling through. The isolated build's fallback guard also rejects `smart-*` and `pickachoose*` requests if the plugin is not loaded. The plugin negotiates the host's schema version (6 on v8.0.28, 8 on the pinned build) and recovers from its own panics so it cannot crash the host.

## Scope

Media inputs are passed through but not qualified, and the context check estimates tokens from request size. Stateful Responses (`previous_response_id`) is rejected. Pins expire after 24 hours: explicit pins then reject continuation, and derived pins are re-picked. Derived pins are also re-picked when the catalog or System 1 changes.

Secrets and state stay in ignored `.runtime/` with owner-only permissions; `.env` is ignored too. Responses are never stored. Upstream providers retain their own data policies. Checkpoint caching and Python dependencies stay on the policy host.

## Development

Use Python 3.11 and install CPU-only PyTorch first from its official CPU index, then the pinned packages in `requirements.txt`. No CUDA dependencies are needed. Run `python -m pytest tests` for policy checks. `evaluate.py` runs 9 small sanity checks per model in a subscription-only catalog (117 subscription requests for 13 models) and writes results to `.runtime/evidence.json`; the portal shows them, and routing does not use them. Build the macOS plugin with `go build -buildmode=c-shared -o pik-a-choose.dylib .` in `plugin/`.

Before exposing a new route, verify its provider funding type, capabilities, context/output limits, and published ability and cost. Missing eligible routes return an explicit error.

## Sources

- [Laya source](https://github.com/NandhaKishorM/laya/tree/fe9a6c35023a7d94102e7feaaeaae8857d9d1b07) and [model](https://huggingface.co/convaiinnovations/laya/tree/55cf4c4ebb4ebe31b2550e8bdf3bd21b99753851).
- [CLIProxyAPI source](https://github.com/router-for-me/CLIProxyAPI/tree/90c447d3a8727d115aa7552ec93ce023736ed492).

## License

Pik-a-Choose is licensed under the [Apache License 2.0](LICENSE). Laya, its model weights, and CLIProxyAPI retain their upstream licenses.
