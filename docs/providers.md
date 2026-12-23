# Using OpenRouter or another model endpoint

You can change the **classifier** and the **workers** independently. For example, keep Laya on your CPU and use OpenRouter for workers. Or use a hosted classifier to choose among models on your existing proxy.

| Goal | What to change |
| --- | --- |
| Understand the choice without a key | [Run the offline example](#try-the-policy-offline) |
| Replace only System 1 | [Configure a hosted classifier](#use-openrouter-as-system-1) |
| Recommend models served by an endpoint | [Connect discovery and configure routes](#use-openrouter-for-workers) |
| Send work to the chosen model | [Configure the executor](#execute-the-choice) |

## Try the policy offline

Run this from the repository root with Python 3.11. It calls the real selection functions with simulated classifier results and two fictional workers. No network, credentials or model downloads are needed.

```sh
python3 - <<'PY'
import json
from pathlib import Path
from policy import filter_routes, level_for, pick

levels = json.loads(Path("catalog.json").read_text())["levels"]
common = dict(family="openai", funding="api", context=8192, output=2048)
routes = [
    dict(common, id="budget", ability=30, cost=0.10, tools=False),
    dict(common, id="strong", ability=60, cost=0.50, tools=True),
]
for prompt, category, confidence in [
    ("Sort Zoe, Ada, Lin alphabetically.", "low-risk", 0.95),
    ("Find the race condition in this job queue.", "unknown", 0.95),
    ("Summarize this ambiguous request.", "low-risk", 0.60),
]:
    body = {"messages": [{"role": "user", "content": prompt}]}
    eligible = filter_routes({"routes": routes}, "smart-all", "api", body,
                             {"budget", "strong"})
    level = level_for(category, confidence, truncated=False)
    model, reason = pick(eligible, level, levels)
    print(level, model["id"], reason)
PY
```

Expect `simple budget`, `standard strong` and `standard strong`. Try removing `"strong"` from the available set. Standard work now goes to `budget` because it's the best remaining option. The reason tells you the threshold was missed. To require tool support, add a nonempty `tools` list to the body. With only `budget` available, the policy refuses the request.

## Use OpenRouter as System 1

Start with a working [policy service](install.md). This change affects classification only. Worker discovery and execution keep using the current upstream.

Add these settings to the policy service's private `.env` file. Supply `PICKACHU_SYSTEM_API_KEY` separately through the service environment or a protected file with mode 0600. Set it explicitly before switching hosts. If omitted, the code falls back to the worker upstream key and could send that credential to another provider.

```dotenv
PICKACHU_SYSTEM_BASE_URL=https://openrouter.ai/api/v1
PICKACHU_SYSTEM_MODEL=openai/gpt-4.1-mini
```

Leave the plugin's `system-model` override empty to inherit this choice. Restart the policy service and try a fresh turn. Check the portal's request log for the selector name, confidence and latency. A standard result with “unavailable” indicates a classifier failure.

For another provider, use its OpenAI-compatible API base including the version path and a concrete model ID. The service appends `/chat/completions` and sends a non-streaming request with a system message, user text and `max_tokens`. Avoid routed aliases such as `pickachoose`. The classifier must return JSON in `choices[0].message.content`, for example

```json
{"category":"A","mechanical":"A","confidence":0.92}
```

The first answer rates risk, the second rates whether the task is mechanical. Only two A answers with sufficient confidence can qualify as simple. The hosted classifier receives up to 32,000 characters of the latest extracted user text. Longer inputs count as standard. Check the provider's privacy terms before sending sensitive prompts.

## Use OpenRouter for workers

### Discover model IDs

OpenRouter publishes a [model list](https://openrouter.ai/docs/api-reference/models/get-models). Inspect two examples without sending a prompt or an API key.

```sh
curl -fsS https://openrouter.ai/api/v1/models | jq '
  .data[] | select(.id == "openai/gpt-4.1-mini" or .id == "openai/gpt-4.1")
  | {id, context_length, max_output: .top_provider.max_completion_tokens,
     tools: ((.supported_parameters // []) | contains(["tools"])), pricing}'
```

A listing shows what the provider advertises. It cannot establish account access, task quality or average cost per successful task. Confirm limits and tool support for your account. A gateway may rename a model, so match the ID exposed by the gateway that will run it.

### Connect discovery and configure routes

The reference deployment assumes a CLIProxyAPI upstream. **Changing the System 1 URL alone cannot switch workers.** Choose one setup.

- **Existing gateway.** Configure OpenRouter as an OpenAI-compatible provider on the upstream gateway with base URL `https://openrouter.ai/api/v1`. Keep the gateway key on the policy host and the provider key on the gateway. Check that the gateway lists the intended IDs and can execute them.
- **Direct OpenRouter experiment.** In a fresh checkout, set `UPSTREAM` in [app.py](../app.py) to `https://openrouter.ai/api`. The policy appends `/v1/models`. For the isolated proxy, change the compatibility provider's `base-url` in [deploy/setup_runtime.py](../deploy/setup_runtime.py) to `https://openrouter.ai/api/v1`. Change the script's upstream credential file path to a private file containing the OpenRouter key. Use a separate runtime directory from any existing installation. The setup script reuses existing secrets on subsequent runs. Keep the generated proxy configuration private.

For another endpoint, apply the same path rule. The discovery response must have a `data` array of objects with string `id` fields. A service with a different schema or no model listing needs a compatible gateway or adapter.

In a disposable copy of [catalog.json](../catalog.json), replace the `routes` array with the following example. Keep the two levels. **The scores and costs below are fictional test inputs.** The token limits are deliberately conservative. Update `version`, `ability_basis` and `cost_basis` to label your experiment so the portal does not attribute these numbers to the bundled benchmark.

```json
[
  {"id":"openai/gpt-4.1-mini","family":"openai","funding":"api","ability":30,"cost":0.10,"context":8192,"output":2048,"tools":false},
  {"id":"openai/gpt-4.1","family":"openai","funding":"api","ability":60,"cost":0.50,"context":8192,"output":2048,"tools":true}
]
```

Use unique IDs, scores from 0 to 100 and positive costs measured on the same workload. Raw input-token prices and measured costs per task have different units. The router reads the catalog at startup. Regenerate the isolated proxy configuration after editing routes and restart the affected services following the [installation guide](install.md). Skip `evaluate.py` until you have reviewed its separate destination and request costs.

### Preview a recommendation

On the policy host, check the intersection between the catalog and live IDs, then ask for a recommendation. With local Laya, neither command sends a prompt to a paid model.

```sh
curl -fsS http://127.0.0.1:8090/api/status |
  jq '{upstream_online, routes: [.routes[] | {id, available}], unrated_count: (.unrated | length)}'

curl -fsS http://127.0.0.1:8090/api/recommend \
  -H 'Content-Type: application/json' \
  -d '{"pool":"smart-all","funding":"api","prompt":"Sort Zoe, Ada, Lin alphabetically."}' |
  jq '{selector, classification_confidence, level, candidates, model, reason}'
```

Try a debugging task next. If both routes are available, the example scores select the mini model for simple work and the larger model for standard work. The actual classification may vary. HTTP 503 can mean discovery failed or no route fits. Check the exact ID, funding, family, tools and token limits. Allow 30 seconds for discovery to refresh.

### Execute the choice

The portal stops at the recommendation. For execution, send the alias to a plugin-enabled CLIProxyAPI instance. The following example uses the isolated proxy on the policy host and **can incur charges**. Run it from the project root using Bash or Zsh. It reads the local proxy key through a file descriptor.

```bash
curl -fsS http://127.0.0.1:8318/v1/chat/completions \
  -H @<(jq -r '"Authorization: Bearer " + .proxy_key' .runtime/secrets.json) \
  -H 'Content-Type: application/json' \
  -H 'X-Pickachu-Funding: api' \
  -d '{"model":"pickachoose","messages":[{"role":"user","content":"Sort Zoe, Ada, Lin alphabetically."}],"max_tokens":128}' |
  jq '{model, answer: .choices[0].message.content}'
```

Funding defaults to `subscription`, so include the header for metered routes. The [plugin](../plugin/main.go) prefers a provider matching the route's family and otherwise targets `openai-compatible-subscription`. Keep the isolated proxy's compatibility provider name `subscription` even for this experiment. That internal name does not control billing. Check the actual provider and returned model before scaling up. The plugin does not automatically configure a new provider from a catalog entry.

## Measure task completion

A better classifier can reduce costly mistakes, such as sending a subtle concurrency bug to a weak worker. It cannot tell whether a generated patch passed the tests. Evaluate the complete path before adopting a new selector.

1. Collect representative tasks with a success check, such as an exact sorted list, a passing regression test or a human-reviewed answer. Include ambiguous follow-ups because the classifier sees only the latest user text.
2. Run the same tasks with a fixed low-cost worker, a fixed stronger worker and each proposed System 1. Keep the worker pool, tools and budgets constant across router runs.
3. Record completion rate, failures routed as simple, total cost per successful task including classifier calls, and end-to-end latency. Include failed attempts in total spend.
4. Compare results on held-out tasks. Check whether better completion justifies extra cost and delay. Automatic answer verification and escalation after failure remain future work.
