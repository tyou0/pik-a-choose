from pathlib import Path

import pytest

from policy import PolicyError, catalog, filter_routes, level_for, named_route, pick, selector_assessment, user_texts

DATA, DIGEST = catalog(Path(__file__).resolve().parents[1] / "catalog.json")
LEVELS = DATA["levels"]
BODY = {"messages": [{"role": "user", "content": "hello"}], "max_tokens": 100}
IDS = {r["id"] for r in DATA["routes"]}


def test_pools_and_funding_are_hard_filters():
    routes = filter_routes(DATA, "smart-claude", "subscription", BODY, IDS)
    assert routes and all(r["family"] == "claude" for r in routes)
    with pytest.raises(PolicyError):
        filter_routes(DATA, "smart-openai", "subscription", BODY, IDS)
    with pytest.raises(PolicyError):
        filter_routes(DATA, "smart-all", "api", BODY, IDS)


def test_agent_requests_fit_but_stateful_or_oversized_ones_are_rejected():
    for change in [{"tools": [{"type": "function"}]}, {"stream": True}, {"max_tokens": 64000},
                   {"messages": [{"role": "user", "content": [{"type": "text", "text": "hi"}]}]}]:
        assert filter_routes(DATA, "smart-all", "subscription", {**BODY, **change}, IDS)
    for change in [{"previous_response_id": "resp_1"}, {"max_tokens": 200000}, {"max_tokens": 0},
                   {"messages": [{"role": "assistant", "content": "no user text"}]},
                   {"messages": [{"role": "user", "content": "x" * 3_100_000}]}]:
        with pytest.raises(PolicyError):
            filter_routes(DATA, "smart-all", "subscription", {**BODY, **change}, IDS)


def test_user_texts_cover_chat_messages_and_responses_without_tool_results():
    chat = {"messages": [{"role": "system", "content": "s"}, {"role": "user", "content": "first"},
                         {"role": "assistant", "content": "a"}, {"role": "tool", "content": "out"},
                         {"role": "user", "content": [{"type": "text", "text": "second"}, {"type": "image_url"}]}]}
    claude = {"messages": [{"role": "user", "content": [{"type": "text", "text": "<system-reminder>ctx</system-reminder>task"}]},
                           {"role": "user", "content": [{"type": "tool_result", "content": "ok"}, {"type": "text", "text": "note"}]}]}
    responses = {"input": [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": "do it"}]},
                           {"type": "function_call_output", "output": "x"}]}
    assert user_texts(chat) == ["first", "second"]
    assert user_texts(claude) == ["task"]
    assert user_texts(responses) == ["do it"] and user_texts({"input": "plain"}) == ["plain"]


def test_pickachoose_aliases_use_their_pools():
    assert {r["family"] for r in filter_routes(DATA, "pickachoose-claude", "subscription", BODY, IDS)} == {"claude"}
    assert len(filter_routes(DATA, "pickachoose", "subscription", BODY, IDS)) == len(DATA["routes"])


def test_each_level_gets_the_cheapest_model_able_enough_for_it():
    expected = {"smart-all": ("gpt-6-luna", "gpt-6.1-sol"), "smart-codex": ("gpt-6-luna", "gpt-6.1-sol"),
                "smart-claude": ("claude-haiku-5-5", "claude-opus-5-5")}
    for pool, models in expected.items():
        routes = filter_routes(DATA, pool, "subscription", BODY, IDS)
        assert tuple(pick(routes, level, LEVELS)[0]["id"] for level in ("simple", "standard")) == models
    # Without Sol, Terra (49% for $2.16) is the cheapest Codex model left that solves 45%.
    without_sol = filter_routes(DATA, "smart-codex", "subscription", BODY, IDS - {"gpt-6.1-sol"})
    assert pick(without_sol, "standard", LEVELS)[0]["id"] == "gpt-6.1-terra"


def test_any_cheaper_capable_model_wins_and_an_unmet_level_takes_the_most_able():
    routes = filter_routes(DATA, "smart-all", "subscription", BODY, IDS)
    newcomer = {"id": "deepseek-v9", "family": "deepseek", "ability": 50, "cost": 0.50}
    assert pick(routes + [newcomer], "standard", LEVELS)[0]["id"] == "deepseek-v9"
    weak = [r for r in routes if r["ability"] < 40]
    selected, reason = pick(weak, "standard", LEVELS)
    assert selected["id"] == "claude-haiku-5-5" and "most able" in reason


def test_only_a_confident_simple_rating_counts_as_simple():
    assert level_for("low-risk", .785, False) == "simple"  # Laya's score for "what is 1 +1"
    for args in [("low-risk", .74, False), ("low-risk", .99, True), ("unknown", .99, False), ("low-risk", float("nan"), False)]:
        assert level_for(*args) == "standard"


def test_reference_check_vetoes_a_confident_mechanical_misclassification():
    category, confidence = selector_assessment({
        "category": {"choice": "B", "answer_confidence": .8983},
        "mechanical": {"choice": "A", "answer_confidence": .883}})
    assert level_for(category, confidence, False) == "standard"


def test_prompt_can_name_one_model():
    for prompt, model in [("Use opus to review this contract", "claude-opus-5-5"),
                          ("Use opus 5 for this", "claude-opus-5"),
                          ("6.1 sol: refactor this function", "gpt-6.1-sol"),
                          ("use sol", "gpt-6.1-sol"),
                          ("GPT-6 Sol, please", "gpt-6-sol"),
                          ("Ask Claude Haiku 5.5 for a summary", "claude-haiku-5-5"),
                          ("@terra sort these words", "gpt-6.1-terra"),
                          ("Use Opus 5.5, not Sonnet 5.5", "claude-opus-5-5"),
                          ("This is not hard. Use haiku.", "claude-haiku-5-5")]:
        assert named_route(prompt, DATA["routes"])["id"] == model, prompt
    for prompt in ["Write a haiku about autumn", "My cat Luna is sick", "Don't use opus for this",
                   "Compare Claude Opus with GPT-6.1 Sol", "Compare opus 5 and opus 5.5", "What is 17 multiplied by 23?"]:
        assert named_route(prompt, DATA["routes"]) is None, prompt
