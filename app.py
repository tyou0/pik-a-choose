from __future__ import annotations

import asyncio
import base64
import collections
import contextlib
import hashlib
import json
import os
import secrets
import sqlite3
import time
import uuid
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from policy import POOLS, PolicyError, catalog, filter_routes, level_for, named_route, pick, selector_assessment, user_texts

ROOT = Path(__file__).resolve().parent


def load_env(path: Path):
    """Read KEY=VALUE lines into the environment; variables that are already set (systemd, a test shell) win."""
    if path.exists():
        for line in path.read_text().splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip() and not key.lstrip().startswith("#"):
                os.environ.setdefault(key.strip(), value.strip().strip("'\""))


load_env(Path(os.environ.get("PICKACHU_ENV_FILE", ROOT / ".env")))
RUNTIME = Path(os.environ.get("PICKACHU_RUNTIME", ROOT / ".runtime"))
CONFIG, DIGEST = catalog(ROOT / "catalog.json")
SECRETS = json.loads((RUNTIME / "secrets.json").read_text())
LAYA = "http://127.0.0.1:8320"
if not SECRETS.get("upstream_base_url"):
    raise RuntimeError("Run deploy/setup_runtime.py with --base-url and --key-file before starting the policy")
UPSTREAM = SECRETS["upstream_base_url"]
# System 1 picks each request's tier: local Laya, or any model behind an OpenAI-compatible endpoint (the upstream proxy by default).
SYSTEM_MODEL = os.environ.get("PICKACHU_SYSTEM_MODEL", "laya")
SYSTEM_BASE_URL = os.environ.get("PICKACHU_SYSTEM_BASE_URL", UPSTREAM).rstrip("/")
SYSTEM_API_KEY = os.environ.get("PICKACHU_SYSTEM_API_KEY") or (SECRETS["upstream_key"] if SYSTEM_BASE_URL == UPSTREAM else None)
# TypeSafe's hosted Jev speaks the same System One protocol as Laya.
JEV_URL = os.environ.get("PICKACHU_JEV_URL", "https://api.typesafe.ai/v1/systemone")
JEV_API_KEY = os.environ.get("PICKACHU_JEV_API_KEY") or os.environ.get("TYPESAFE_API_KEY", "")
SYSTEM_PROMPT_LIMIT = 32000  # characters sent to a hosted System 1; a longer request counts as truncated
LOG_LIMIT = 100
QUESTIONS = {
    "category": {"type": "choice", "instructions": "Which execution tier is appropriate for the request?",
        "criteria": {"A": "Economical: routine low-risk extraction, formatting, translation, simple questions, or short arithmetic with all facts supplied.",
                     "B": "Reference: high-stakes medical/legal/financial advice, complex coding, research, ambiguous tasks, or difficult reasoning."}},
    "mechanical": {"type": "choice", "instructions": "Is this a simple mechanical task or a task requiring complex judgment?",
        "criteria": {"A": "Simple mechanical task: exact text extraction, basic formatting, sorting, or a single addition, subtraction, multiplication or division.",
                     "B": "Complex judgment: writing or debugging substantial code, research, planning, expert advice, or resolving ambiguous requirements."}}}
selector_lock = asyncio.Lock()
route_lock = asyncio.Lock()
available_cache: tuple[float, set[str]] = (0, set())


def db():
    conn = sqlite3.connect(RUNTIME / "routing.sqlite", timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS pins (key TEXT PRIMARY KEY, decision TEXT NOT NULL, created REAL NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY AUTOINCREMENT, entry TEXT NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return conn


def debug_enabled(conn) -> bool:
    row = conn.execute("SELECT value FROM settings WHERE key='debug'").fetchone()
    return bool(row) and row[0] == "1"


def record(entry: dict, texts: list[str], raw=None):
    """Keep the newest LOG_LIMIT decisions; prompt text and raw System 1 output only while debug logging is on."""
    with contextlib.closing(db()) as conn:
        if debug_enabled(conn):
            entry = {**entry, "prompt": texts[-1][:2000] if texts else "", "selector_raw": raw}
        conn.execute("INSERT INTO log (entry) VALUES (?)", (json.dumps(entry),))
        conn.execute("DELETE FROM log WHERE id NOT IN (SELECT id FROM log ORDER BY id DESC LIMIT ?)", (LOG_LIMIT,))
        conn.commit()


def evidence():
    try:
        return json.loads((RUNTIME / "evidence.json").read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


async def available():
    global available_cache
    if time.time() - available_cache[0] < 30:
        return available_cache[1]
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(UPSTREAM + "/models", headers={"Authorization": "Bearer " + SECRETS["upstream_key"]})
            r.raise_for_status()
        ids = {m["id"] for m in r.json().get("data", [])}
        available_cache = time.time(), ids
        return ids
    except (httpx.HTTPError, ValueError, KeyError):
        raise PolicyError("Upstream model catalog is unavailable", 503)


async def ask_laya(prompt: str):
    async with selector_lock:  # one CPU inference at a time
        async with httpx.AsyncClient(timeout=12) as client:
            r = await client.post(LAYA + "/v1/systemone", json={"model": "multilingual", "state": prompt,
                "max_len": 1024, "questions": QUESTIONS})
            r.raise_for_status()
    data = r.json()
    return data["answers"], bool(data.get("usage", {}).get("truncated")), data["answers"]


def is_jev(model: str) -> bool:
    return model.startswith("jev") or "/jev" in model


async def ask_jev(prompt: str, model: str):
    async with httpx.AsyncClient(timeout=12) as client:
        r = await client.post(JEV_URL, headers={"Authorization": "Bearer " + JEV_API_KEY},
                              json={"model": model, "state": prompt[:SYSTEM_PROMPT_LIMIT], "questions": QUESTIONS})
        r.raise_for_status()
    answers = r.json()["answers"]
    return answers, len(prompt) > SYSTEM_PROMPT_LIMIT, answers


async def ask_model(prompt: str, model: str):
    if not SYSTEM_API_KEY:
        raise ValueError("A separate classifier endpoint requires PICKACHU_SYSTEM_API_KEY")
    if model.startswith(("smart-", "pickachoose")):
        raise ValueError("System 1 must be a concrete model")  # a routed alias would recurse through the plugin
    rules = "\n".join(f'{key}: {q["instructions"]} ' + " ".join(f"{c} = {text}" for c, text in q["criteria"].items())
                      for key, q in QUESTIONS.items())
    system = ("You are System 1 for a model router. Answer each question about the user's request.\n" + rules +
              '\nReply with JSON only: {"category": "A" or "B", "mechanical": "A" or "B", "confidence": 0 to 1}')
    async with httpx.AsyncClient(timeout=12) as client:
        r = await client.post(SYSTEM_BASE_URL + "/chat/completions", headers={"Authorization": "Bearer " + SYSTEM_API_KEY},
            json={"model": model, "max_tokens": 1000, "stream": False, "messages": [
                {"role": "system", "content": system}, {"role": "user", "content": prompt[:SYSTEM_PROMPT_LIMIT]}]})
        r.raise_for_status()
    text = r.json()["choices"][0]["message"]["content"]
    reply = json.loads(text[text.index("{"):text.rindex("}") + 1])
    answers = {key: {"choice": str(reply[key]).strip().upper(), "answer_confidence": float(reply["confidence"])}
               for key in QUESTIONS}
    return answers, len(prompt) > SYSTEM_PROMPT_LIMIT, text


async def classify(prompt: str, system_model: str = SYSTEM_MODEL):
    name = "Laya multilingual 0.4.17 (local CPU)" if system_model == "laya" else system_model
    started = time.monotonic()
    try:
        async with asyncio.timeout(15):
            answers, truncated, raw = await (ask_laya(prompt) if system_model == "laya" else ask_jev(prompt, system_model)
                                             if is_jev(system_model) else ask_model(prompt, system_model))
        category, confidence = selector_assessment(answers)
        return {"category": category, "classification_confidence": confidence,
                "selector_ms": round((time.monotonic() - started) * 1000),
                "selector_truncated": truncated, "selector": name, "selector_raw": raw}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError, AttributeError, TimeoutError):
        return {"category": "unknown", "classification_confidence": 0, "selector_ms": round((time.monotonic() - started) * 1000),
                "selector_truncated": False, "selector": name + " unavailable; treated as standard work"}


async def decide(alias: str, funding: str, body: dict, session: str, turn: str, kind: str = "primary",
                 honor_named: bool = False, system_model: str = SYSTEM_MODEL):
    if len(session) > 200 or len(turn) > 200:
        raise PolicyError("Session and turn identifiers must be at most 200 characters")
    routes = filter_routes(CONFIG, alias, funding, body, await available())
    texts = user_texts(body)
    prompt = texts[-1]
    explicit = bool(session)
    if not explicit:
        # Without client identifiers a conversation is its first user text and a turn is its latest one, so a tool
        # cycle keeps its model and each sub-agent, which starts from its own task text, gets its own pick.
        # The catalog and System 1 are part of the key, so changing either re-picks instead of reusing old choices.
        session = hashlib.sha256((DIGEST + "\0" + system_model + "\0" + texts[0]).encode()).hexdigest()
        turn = f"{len(texts)}:{hashlib.sha256(prompt.encode()).hexdigest()}"
    scope = hashlib.sha256(("portal\0" + alias + "\0" + funding + "\0" + session + "\0" + kind + "\0" + (turn or "session")).encode()).hexdigest()
    async with route_lock:
        with contextlib.closing(db()) as conn:
            row = conn.execute("SELECT decision,created FROM pins WHERE key=?", (scope,)).fetchone()
        if row:
            decision = json.loads(row[0])
            expired = time.time() - row[1] > 86400
            if not expired and decision["model"] in {r["id"] for r in routes}:
                return {**decision, "pinned": True}
            if explicit:  # derived pins are re-picked instead
                raise PolicyError("Routing pin expired; begin a new turn or replay in a new session" if expired
                                  else "Pinned route is no longer eligible; begin a new compatible turn", 409)
        named = named_route(prompt, CONFIG["routes"]) if honor_named else None
        if named:
            if named["id"] not in {r["id"] for r in routes}:
                raise PolicyError(f"Your prompt names {named['id']}, which is not available in the selected pool and funding mode")
            selection = {"category": "named", "classification_confidence": None, "selector_ms": 0,
                         "selector_truncated": False, "selector": "Model named in prompt; System 1 skipped"}
            level, (selected, reason) = "named", (named, "named in your prompt")
        else:
            selection = await classify(prompt, system_model)
            level = level_for(selection["category"], selection["classification_confidence"], selection["selector_truncated"])
            selected, reason = pick(routes, level, CONFIG["levels"])
        checks = evidence().get("models", {}).get(selected["id"], {}).values()
        decision = {**selection, "selection_id": str(uuid.uuid4()), "alias": alias, "funding": funding, "level": level,
                    "model": selected["id"], "family": selected["family"], "ability": selected["ability"],
                    "cost": selected["cost"], "cost_basis": CONFIG["cost_basis"], "reason": reason, "pinned": False,
                    "catalog_version": CONFIG["version"], "catalog_sha256": DIGEST,
                    "evidence": {"passed": sum(e.get("passed", 0) for e in checks), "total": sum(e.get("total", 0) for e in checks)},
                    "candidates": [{"model": r["id"], "ability": r["ability"], "cost": r["cost"]} for r in routes]}
        with contextlib.closing(db()) as conn:
            conn.execute("DELETE FROM pins WHERE created < ?", (time.time() - 7 * 86400,))
            conn.execute("INSERT OR REPLACE INTO pins VALUES (?,?,?)",
                         (scope, json.dumps({k: v for k, v in decision.items() if k != "selector_raw"}), time.time()))
            conn.commit()
        return decision


async def logged(source: str, alias: str, body: dict, decision, fmt: str = ""):
    """Await a routing decision and record it, or its error, in the request log."""
    started = time.monotonic()
    entry = {"time": time.time(), "source": source, "format": fmt, "alias": alias, "stream": bool(body.get("stream")),
             "tools": len(body["tools"]) if isinstance(body.get("tools"), list) else 0}
    texts = user_texts(body)
    try:
        result = await decision
    except PolicyError as exc:
        record({**entry, "error": str(exc), "ms": round((time.monotonic() - started) * 1000)}, texts)
        raise
    raw = result.pop("selector_raw", None)
    record({**entry, "model": result["model"], "reason": result["reason"], "category": result.get("level", result["category"]),
            "confidence": result["classification_confidence"], "selector": result["selector"], "pinned": result["pinned"],
            "ms": round((time.monotonic() - started) * 1000)}, texts, raw)
    return result


app = FastAPI(title="Pik-a-Choose", docs_url=None, redoc_url=None, openapi_url=None)


@app.middleware("http")
async def boundary(request: Request, call_next):
    limit = 64_000_000 if request.url.path.startswith("/internal/") else 1_000_000  # routed agent conversations are large
    if request.headers.get("content-length", "").isdigit() and int(request.headers["content-length"]) > limit:
        return JSONResponse({"error": "Request is too large"}, 413)
    if request.method == "POST" and not request.url.path.startswith("/internal/"):
        origin = request.headers.get("origin")
        if origin and origin != str(request.base_url).rstrip("/"):
            return JSONResponse({"error": "Cross-origin requests are not permitted"}, 403)
    login = request.headers.get("tailscale-user-login")
    owner = SECRETS.get("owner_login")
    if login and owner and login != owner:
        return JSONResponse({"error": "This portal is owner-only"}, 403)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'"
    return response


@app.exception_handler(PolicyError)
async def policy_error(request: Request, exc: PolicyError):
    return JSONResponse({"error": str(exc)}, status_code=exc.status)


@app.get("/")
async def home():
    return FileResponse(ROOT / "portal.html")


@app.get("/health")
async def health():
    return {"status": "ok", "service": "pik-a-choose"}


@app.get("/api/status")
async def status():
    local = SYSTEM_MODEL != "laya"  # a hosted System 1 is checked per request; failures count as standard work
    try:
        if not local:
            async with httpx.AsyncClient(timeout=3) as client:
                r = await client.get(LAYA + "/health")
            local = r.status_code == 200 and "multilingual" in r.json().get("loaded", [])
    except httpx.HTTPError:
        local = False
    try:
        ids = await available()
    except PolicyError:
        ids = set()
    ev = evidence()
    live = [r for r in CONFIG["routes"] if r["id"] in ids]
    pools = {alias: [r for r in live if POOLS[alias] in ("all", r["family"])] for alias in ("smart-all", "smart-codex", "smart-claude")}
    layout = [{**level, "picks": {alias: pick(routes, level["name"], CONFIG["levels"])[0]["id"] if routes else None
                                  for alias, routes in pools.items()}} for level in CONFIG["levels"]]
    rated = {r["id"] for r in CONFIG["routes"]}
    return {"selector_online": local, "recommendation_only": True, "system_model": SYSTEM_MODEL,
            "selector": "ConvAI Laya · multilingual · CPU" if SYSTEM_MODEL == "laya" else "TypeSafe " + SYSTEM_MODEL
                        if is_jev(SYSTEM_MODEL) else SYSTEM_MODEL + " · " + SYSTEM_BASE_URL,
            "upstream_online": bool(ids), "routes": [{**r, "available": r["id"] in ids,
            "evaluations": ev.get("models", {}).get(r["id"], {})} for r in CONFIG["routes"]],
            "levels": layout, "unrated": sorted(i for i in ids - rated if not i.startswith(("pickachoose", "smart-"))),
            "ability_basis": CONFIG["ability_basis"], "cost_basis": CONFIG["cost_basis"], "evidence_date": ev.get("created"),
            "limitations": "Published benchmark scores and small pilot checks cannot guarantee a correct answer for a particular prompt."}


@app.get("/api/logs")
async def logs():
    with contextlib.closing(db()) as conn:
        entries = [json.loads(row[0]) for row in conn.execute("SELECT entry FROM log ORDER BY id DESC")]
        debug = debug_enabled(conn)
    tally = collections.Counter(e["model"] for e in entries if e.get("model")).most_common()
    return {"debug": debug, "limit": LOG_LIMIT, "tally": tally, "entries": entries}


@app.post("/api/logs/debug")
async def set_debug(request: Request):
    try:
        enabled = (await request.json()).get("enabled") is True
    except (ValueError, AttributeError):
        raise PolicyError("Send {\"enabled\": true or false}")
    with contextlib.closing(db()) as conn:
        conn.execute("INSERT OR REPLACE INTO settings VALUES ('debug', ?)", ("1" if enabled else "0",))
        conn.commit()
    return {"debug": enabled}


@app.post("/api/logs/clear")
async def clear_logs():
    with contextlib.closing(db()) as conn:
        conn.execute("DELETE FROM log")
        conn.commit()
    return {"cleared": True}


async def portal_request(request: Request):
    try:
        data = await request.json()
    except ValueError:
        raise PolicyError("Invalid JSON")
    if not isinstance(data, dict):
        raise PolicyError("A JSON object is required")
    prompt = data.get("prompt")
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 12000:
        raise PolicyError("Enter a prompt of 1–12000 UTF-8 bytes")
    session = data.get("session_id") or str(uuid.uuid4())
    turn = data.get("turn_id") or str(uuid.uuid4())
    if not isinstance(session, str) or not isinstance(turn, str):
        raise PolicyError("Identifiers must be strings")
    body = {"model": data.get("pool", "smart-all"), "messages": [{"role": "user", "content": prompt}], "max_tokens": 1024, "stream": False}
    return data, body, session, turn


@app.post("/api/recommend")
async def recommend(request: Request):
    data, body, session, turn = await portal_request(request)
    return await logged("portal", body["model"], body,
                        decide(body["model"], data.get("funding", "subscription"), body, session, turn, honor_named=True))


@app.post("/internal/route")
async def internal_route(request: Request):
    auth = request.headers.get("authorization", "")
    if not secrets.compare_digest(auth, "Bearer " + SECRETS["internal_key"]):
        raise HTTPException(403, "Internal route requires authentication")
    data = await request.json()
    body = json.loads(base64.b64decode(data["Body"], validate=True))
    if not isinstance(body, dict):
        raise PolicyError("A JSON object request body is required")
    alias = data["RequestedModel"].strip().lower()
    headers = {k.lower(): v[0] if isinstance(v, list) and v else v for k, v in data.get("Headers", {}).items()}
    # The CLIProxyAPI plugin's system-model option overrides the .env System 1 for its requests.
    system_model = request.headers.get("x-pickachu-system-model") or SYSTEM_MODEL
    decision = await logged("proxy", alias, body, decide(
        alias, headers.get("x-pickachu-funding", "subscription"), body, headers.get("x-pickachu-session-id", ""),
        headers.get("x-pickachu-turn-id", ""), headers.get("x-pickachu-request-kind", "primary"), system_model=system_model),
        data.get("SourceFormat", ""))
    return {"model": decision["model"], "family": decision["family"], "reason": decision["selection_id"]}
