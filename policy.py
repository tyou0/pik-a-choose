"""Allowlisted routing by published ability and measured cost, independent of inference runtimes."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path

# Pool per alias; the pickachoose names are the models the CLIProxyAPI plugin advertises.
POOLS = {"smart-all": "all", "smart-codex": "codex", "smart-claude": "claude", "smart-openai": "openai",
         "pickachoose": "all", "pickachoose-codex": "codex", "pickachoose-claude": "claude", "pickachoose-openai": "openai"}
# "what is 1 +1" scores 0.785 with Laya; no labelled hard prompt scored between 0.75 and 0.80.
SIMPLE_CONFIDENCE = .75
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
SEP = r"[\s_-]*"
CUE = r"(?:\b(?:use|using|with|via|ask|model)\W{1,3}|@)"
# A negation within two words before a mention ("don't use opus", "not Opus 5.5") cancels it.
NEGATED = re.compile(r"(?:\b(?:not|no|never|cannot|without|avoid|except|instead\s+of|rather\s+than|other\s+than)|n['’]t)"
                     r"[^\w.,!?;:\n]+(?:\w+[^\w.,!?;:\n]+){0,2}$", re.I)


def version_key(route: dict) -> tuple[int, ...]:
    return tuple(int(n) for p in route["id"].split("-")[1:] if not p.isalpha() for n in p.split(".") if n.isdigit())


def named_route(prompt: str, routes: list[dict]) -> dict | None:
    """Return the one route a prompt names by ID, vendor or version ("Opus 5.5"), or cue ("use opus").

    A bare name ("use opus") means that family's newest version; naming two different models returns None.
    """
    named = {}
    for route in routes:
        vendor, *parts = route["id"].split("-")
        words = [p for p in parts if p.isalpha()]
        if len(words) != 1:
            continue
        name, version = words[0], r"[.\s-]?".join(re.escape(p) for p in parts if not p.isalpha())
        vendor = re.escape(vendor)
        versioned = [rf"{vendor}{SEP}{version}{SEP}{name}", rf"{vendor}{SEP}{name}{SEP}{version}",
                     rf"{version}{SEP}{name}", rf"{name}{SEP}{version}"] if version else []
        for forms, exact in ((versioned, True), ([rf"{vendor}{SEP}{name}", rf"{CUE}{name}"], False)):
            # The lookarounds stop "opus 5" from matching inside "opus 5.5".
            for match in re.finditer(rf"(?<![a-z0-9.])(?:{'|'.join(forms)})(?![a-z0-9]|\.\d)", prompt, re.I) if forms else ():
                if not NEGATED.search(prompt[:match.start()][-60:]):
                    named.setdefault(name, {})[route["id"]] = exact or named.get(name, {}).get(route["id"], False)
    if len(named) != 1:
        return None
    (matches,) = named.values()
    by_id = {r["id"]: r for r in routes}
    exact = [by_id[i] for i, is_exact in matches.items() if is_exact]
    if exact:
        return exact[0] if len(exact) == 1 else None
    return max((by_id[i] for i in matches), key=version_key)


def selector_assessment(answers: dict) -> tuple[str, float]:
    mechanical = answers["mechanical"]
    reference_check = answers["category"]
    confidence = float(mechanical.get("answer_confidence", mechanical.get("confidence")))  # Laya's field; Jev's is "confidence"
    low_risk = mechanical["choice"] == "A" and reference_check["choice"] == "A"
    return ("low-risk" if low_risk else "unknown"), confidence


class PolicyError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def catalog(path: Path) -> tuple[dict, str]:
    raw = path.read_bytes()
    data = json.loads(raw)
    ids = [r["id"] for r in data["routes"]]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate model IDs")
    for r in data["routes"]:
        if not (math.isfinite(r["ability"]) and 0 <= r["ability"] <= 100 and math.isfinite(r["cost"]) and r["cost"] > 0):
            raise ValueError(f"{r['id']}: ability must be 0-100 and cost positive")
    if [l["name"] for l in data["levels"]] != ["simple", "standard"]:
        raise ValueError("Levels must be simple, then standard")
    return data, hashlib.sha256(raw).hexdigest()


def user_texts(body: dict) -> list[str]:
    """User-written texts in order from Chat Completions, Messages or Responses bodies; tool results are skipped."""
    items = body.get("messages", body.get("input"))
    if isinstance(items, str):
        items = [{"role": "user", "content": items}]
    texts = []
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict) or item.get("role") != "user":
            continue
        content = item.get("content")
        parts = [{"type": "text", "text": content}] if isinstance(content, str) else content if isinstance(content, list) else []
        if any(isinstance(p, dict) and p.get("type") == "tool_result" for p in parts):
            continue
        text = REMINDER.sub("", "\n".join(p["text"] for p in parts if isinstance(p, dict)
                                          and p.get("type") in ("text", "input_text") and isinstance(p.get("text"), str)))
        if text.strip():
            texts.append(text.strip())
    return texts


def filter_routes(data: dict, alias: str, funding: str, body: dict, available: set[str]) -> list[dict]:
    if alias not in POOLS:
        raise PolicyError("Unknown smart pool")
    if funding not in {"subscription", "api"}:
        raise PolicyError("Unknown funding mode")
    if not user_texts(body):
        raise PolicyError("No user request is present")
    if body.get("previous_response_id"):
        raise PolicyError("Stateful Responses is not supported in this pilot")
    output = body.get("max_completion_tokens", body.get("max_tokens", body.get("max_output_tokens", 1024)))
    if isinstance(output, bool) or not isinstance(output, int) or output < 1:
        raise PolicyError("Output budget must be a positive token count")
    # shortcut: 3 UTF-8 bytes per token overestimates real tokenization; use provider token counts if fitting requests get refused.
    input_bound = len(json.dumps(body, ensure_ascii=False).encode()) // 3 + 256
    family = POOLS[alias]
    routes = [r for r in data["routes"] if r["funding"] == funding
              and (family == "all" or r["family"] == family)
              and r["id"] in available and r["context"] >= input_bound + output
              and r["output"] >= output and (not body.get("tools") or r["tools"])]
    if not routes:
        raise PolicyError("No enabled route fits this pool, funding mode, context, and required capabilities", 503)
    return routes


def level_for(category: str, confidence: float, truncated: bool) -> str:
    """Simple only when System 1 is confident; uncertainty, truncation or failure count as standard work."""
    simple = category == "low-risk" and not truncated and math.isfinite(confidence) and confidence >= SIMPLE_CONFIDENCE
    return "simple" if simple else "standard"


def pick(routes: list[dict], level: str, levels: list[dict]) -> tuple[dict, str]:
    """The cheapest route whose published ability meets the level; if none does, the most able route."""
    need = next(l["min_ability"] for l in levels if l["name"] == level)
    capable = [r for r in routes if r["ability"] >= need]
    if capable:
        best = min(capable, key=lambda r: (r["cost"], -r["ability"], r["id"]))
        if not need:
            return best, f"cheapest per task of all {len(capable)} models; {level} work needs no minimum ability"
        return best, f"cheapest per task of the {len(capable)} models that solve at least {need:g}% ({level} work)"
    best = max(routes, key=lambda r: (r["ability"], -r["cost"], r["id"]))
    return best, f"no model in this pool solves {need:g}%; the most able one"
