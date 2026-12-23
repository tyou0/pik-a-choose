# Pik-a-Choose — Pick and Choose

A private test portal and CLIProxyAPI routing plugin. A System 1 model (CPU-hosted ConvAI Laya by default) classifies each request, and code picks the cheapest qualified model.

Before installing, replace `upstream.example.com` and `policy.example.com` with your private hosts. The example service account is `pik`.

**Install:** see the [installation guide](docs/install.md) for opening or installing the test portal and for adding the plugin to a CLIProxyAPI.

Enter a task, select subscriptions or metered API and an allowed pool, then select **Recommend model**. System 1 rates the task **simple** or **standard**. Code then picks the cheapest available model whose published ability meets that level, from every model the provider serves that has a published score. If the prompt names exactly one model (“use Opus”, “GPT-6.1 Sol”, `claude-sonnet-5-5`), the portal returns it without asking System 1, or an error if it is outside the selected pool or funding mode. Negated mentions (“don't use Opus”) and prompts naming several models get a normal recommendation; the proxy routing path ignores names in prompts. The portal does not execute the recommended model or generate an answer; `/api/answer` is removed.

## Plugin models

The CLIProxyAPI plugin adds three models: `pickachoose` (all pools), `pickachoose-claude` and `pickachoose-codex`. A request to one of them is sent to the policy service, which picks the model, and CLIProxyAPI runs it on that model's provider. Chat Completions, Messages and Responses requests work, with tools and streaming. `smart-*` names are still accepted but not advertised.

Without client identifiers, a conversation is identified by its first user text and a turn by its latest user text. The chosen model therefore stays fixed through a tool cycle, and every sub-agent, which starts from its own task text, gets its own pick. Clients that send `x-pickachu-session-id` and `x-pickachu-turn-id` keep explicit pins instead.

## System 1

`PICKACHU_SYSTEM_MODEL` in `.env` (see `.env.example`) selects System 1:
- `laya`: the local CPU model.
- `jev-latest` or a pinned `jev-1.x`: TypeSafe's hosted System One model, which uses the same protocol as Laya and needs `PICKACHU_JEV_API_KEY`.
- Any other value: a model ID on an OpenAI-compatible endpoint (`PICKACHU_SYSTEM_BASE_URL`, default the upstream CLIProxyAPI, and `PICKACHU_SYSTEM_API_KEY`).

The plugin's `system-model` option, set under `plugins.configs.pik-a-choose`, overrides it for routed requests. A hosted System 1 receives each prompt and adds a few seconds and some tokens per new turn; Laya keeps prompts on the policy host.

On 24 labelled prompts (2026-10-30), System 1 rated simple and standard prompts as follows:
- Laya: 18/24, including retirement-savings advice rated simple.
- GPT-6 Luna: 23/24; its one miss rated a simple prompt standard.
- Haiku: 22/24; twice it returned no rating, so both counted as standard.

A finer difficulty scale needs a better System 1. Laya sorted only 16 of 33 prompts into three levels. The public benchmark-trained difficulty model in `xrouter-llm` 0.3.7 ranked them no better than chance (Spearman 0.11) and rated "What is 1+1?" among the hardest.

## Request log

The portal shows the last 100 routing decisions from the portal and the plugin, newest first, with a tally of chosen models. Entries hold metadata only. Turning on **Debug logging** also stores the latest user text (2,000 characters) and the raw System 1 output until **Clear** is used.

## Ability, cost and levels

`catalog.json` gives each model two published numbers from the same independent runs: Vals AI's Terminal-Bench 4.0 leaderboard, updated 2026-10-29. Every model there ran the same 66 public backend, ops, ML and security tasks in one harness.
- **ability:** the share of tasks the model solves.
- **cost:** its measured average API cost per task. This includes each model's real token use, which is why GPT-6.1 Sol ($1.72) costs less per task than Terra ($2.16) or Haiku 5.5 ($3.12) despite higher per-token prices.

| Level | Needs | All routes | Codex | Claude |
|---|---|---|---|---|
| simple | any model | Luna ($0.35) | Luna | Haiku 5.5 ($3.12) |
| standard | solves ≥ 45% | GPT-6.1 Sol ($1.72, 55%) | Sol | Opus 5.5 ($13.20, 65%) |

A task is **simple** only when System 1 is confident (≥ 0.75) that it is mechanical and low-risk. Everything else, including uncertain ratings and System 1 failures, is **standard**. If no model in the pool meets a level, the most able one is picked.

Models without a published Terminal-Bench 4.0 score are listed in the portal but not routed. Today that covers the Claude 3.x–4.7 models, `gpt-6` and image models. To route a new model, add its published ability and cost to `catalog.json`; it then wins whenever it is the cheapest model that meets a level.

Scores measure agentic backend work, so they are conservative for chat prompts. No model can guarantee a correct answer for a particular prompt, and System 1 confidence rates the task, not the answer. Costs proxy subscription quota and are not bills. `smart-openai`, `pickachoose-openai` and metered API requests remain unavailable until such routes are configured.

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

Use Python 3.11 and install CPU-only PyTorch first from its official CPU index, then the pinned packages in `requirements.txt`. No CUDA dependencies are needed. Run `python -m pytest tests` for policy checks. `evaluate.py` runs 9 small sanity checks per catalog model (117 subscription requests for 13 models) and writes results to `.runtime/evidence.json`; the portal shows them, and routing does not use them. Build the macOS plugin with `go build -buildmode=c-shared -o pik-a-choose.dylib .` in `plugin/`.

Before exposing a new route, verify its provider funding type, capabilities, context/output limits, and published ability and cost. Missing eligible routes return an explicit error.

## Sources

- [Laya source](https://github.com/NandhaKishorM/laya/tree/fe9a6c35023a7d94102e7feaaeaae8857d9d1b07) and [model](https://huggingface.co/convaiinnovations/laya/tree/55cf4c4ebb4ebe31b2550e8bdf3bd21b99753851).
- [CLIProxyAPI source](https://github.com/router-for-me/CLIProxyAPI/tree/90c447d3a8727d115aa7552ec93ce023736ed492).

## License

Pik-a-Choose is licensed under the [Apache License 2.0](LICENSE). Laya, its model weights, and CLIProxyAPI retain their upstream licenses.
