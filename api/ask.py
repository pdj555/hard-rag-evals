"""POST /api/ask: a language model answers a question about Apple's 10-K, live.

One Vercel Function, no framework: a bare ASGI app that streams the events
from hard_rag_evals.live.run() as server-sent events. The model is reached
through Vercel AI Gateway with the deployment's own OIDC token, so no API key
exists to leak. Live answers are invite-only: a POST must carry one of the
codes in ACCESS_CODES (comma-separated, set on the project), so nobody spends the
owner's credit without one. With no codes set, every POST is refused. The
per-address limit below only keeps one code holder from using all of it.
"""

import asyncio
import hmac
import json
import os
import sys
import time
from collections import defaultdict, deque
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hard_rag_evals import live  # noqa: E402

GATEWAY = "https://ai-gateway.vercel.sh"
# Display names and list prices (dollars per million tokens, input and output)
# for the models this page has been run with.
MODELS: dict[str, tuple[str, tuple[float, float]]] = {
    "anthropic/claude-opus-5.5": ("Claude Opus 5.5", (4.00, 20.00)),
    "openai/gpt-6.2-sol": ("GPT-6.2 Sol", (2.00, 10.00)),
    "openai/gpt-5.2": ("GPT-5.2", (1.75, 14.00)),
    "anthropic/claude-sonnet-5.5": ("Claude Sonnet 5.5", (2.00, 10.00)),
    "anthropic/claude-haiku-5.5": ("Claude Haiku 5.5", (0.10, 0.50)),
}
# ASK_MODEL is the model to answer with. The gateway serves it only once the team
# has AI Gateway credit; until then each instance checks once every few minutes
# and answers with FALLBACK_MODEL, which the free tier serves. Adding credit
# switches answers over with no redeploy.
DEFAULT_MODEL = "openai/gpt-6.2-sol"
GATEWAY_MODEL = os.environ.get("ASK_MODEL") or DEFAULT_MODEL
FALLBACK_MODEL = os.environ.get("ASK_FALLBACK_MODEL") or "openai/gpt-5.2"
MODEL_NAME, PRICE = MODELS.get(GATEWAY_MODEL, (GATEWAY_MODEL, None))
RECHECK_S = 600.0
_served: dict[str, tuple[bool, float]] = {}  # model -> (served, checked at)
PER_ADDRESS = 3  # questions
WINDOW_S = 3600.0
MAX_BODY = 4096
ACCESS_CODES = [c.strip() for c in os.environ.get("ACCESS_CODES", "").split(",") if c.strip()]

CORPUS, META = live.load_corpus(str(ROOT / "site" / "corpus" / "apple-10k.json"))
_seen: dict[str, deque] = defaultdict(deque)


def allow(addr: str, now: float) -> float:
    """0 when `addr` may ask now, else seconds until it may. Counts per
    instance, so it is a courtesy limit, not the spend cap."""
    q = _seen[addr]
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= PER_ADDRESS:
        return WINDOW_S - (now - q[0])
    q.append(now)
    return 0.0


def admitted(headers: dict) -> bool:
    """True when the request carries one of the owner's access codes."""
    code = headers.get("x-access-code", "").strip().encode()
    return bool(code) and any(hmac.compare_digest(code, c.encode()) for c in ACCESS_CODES)


def served(client, model: str, now: float) -> bool:
    """Whether the gateway will run `model` for this team. A refusal costs
    nothing; a yes costs a few tokens. Either answer is kept for RECHECK_S."""
    seen = _served.get(model)
    if seen and now - seen[1] < RECHECK_S:
        return seen[0]
    try:
        client.messages.create(model=model, max_tokens=16, messages=[{"role": "user", "content": "ok"}])
        ok = True
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        ok = status not in (402, 403)  # only "not on your plan" switches models
        print(f"ask: {model} check: {status} {str(exc)[:160]}", file=sys.stderr)
    _served[model] = (ok, now)
    return ok


def pick(client, now: float) -> str:
    if GATEWAY_MODEL == FALLBACK_MODEL or served(client, GATEWAY_MODEL, now):
        return GATEWAY_MODEL
    return FALLBACK_MODEL


def client_for(headers: dict):
    token = (
        headers.get("x-vercel-oidc-token")
        or os.environ.get("VERCEL_OIDC_TOKEN")
        or os.environ.get("AI_GATEWAY_API_KEY")
    )
    if not token:
        return None
    import anthropic

    return anthropic.Anthropic(api_key=token, base_url=GATEWAY, max_retries=1, timeout=90.0)


def friendly(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    if status == 402:
        return "The budget for live answers is spent. Try again tomorrow."
    if status == 429:
        return "The model is busy right now. Try again in a minute."
    if status in (401, 403):
        return "The server could not sign in to the model gateway."
    return "The model call failed. Try again in a minute."


async def _send_json(send, status: int, body: dict, extra=()) -> None:
    data = json.dumps(body).encode()
    headers = [(b"content-type", b"application/json"), (b"cache-control", b"no-store"), *extra]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": data})


async def _read(receive) -> bytes:
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if len(body) > MAX_BODY:
            return b""
        if not msg.get("more_body"):
            return body


async def app(scope, receive, send):
    if scope["type"] != "http":
        return
    headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
    if scope["method"] == "GET":
        await _send_json(
            send,
            200,
            {
                "model": GATEWAY_MODEL,
                "model_name": MODEL_NAME,
                "fallback_model": FALLBACK_MODEL,
                "max_searches": live.MAX_SEARCHES,
                "per_address_per_hour": PER_ADDRESS,
                "invite_only": True,
                "passages": len(CORPUS.documents),
                "filing": META,
            },
        )
        return
    if scope["method"] != "POST":
        await _send_json(send, 405, {"error": "POST a JSON body with a question."}, [(b"allow", b"GET, POST")])
        return

    if not admitted(headers):
        msg = "Live answers are invite-only. The recorded cases run the same pipeline."
        await _send_json(send, 401, {"error": msg})
        return

    try:
        question = json.loads(await _read(receive) or b"null")["question"]
        assert isinstance(question, str)
    except Exception:
        await _send_json(send, 400, {"error": 'Send JSON like {"question": "..."}.'})
        return
    if not question.strip() or len(question) > live.MAX_QUESTION:
        await _send_json(send, 400, {"error": f"Ask a question of 1 to {live.MAX_QUESTION} characters."})
        return

    addr = (headers.get("x-forwarded-for") or "unknown").split(",")[0].strip()
    wait = allow(addr, time.monotonic())
    if wait:
        mins = max(1, round(wait / 60))
        msg = f"You've asked {PER_ADDRESS} questions this hour. Ask again in about {mins} minutes."
        await _send_json(send, 429, {"error": msg}, [(b"retry-after", str(int(wait)).encode())])
        return

    client = client_for(headers)
    if client is None:
        await _send_json(send, 503, {"error": "Live answers are not set up on this deployment."})
        return

    await send(
        {
            "type": "http.response.start",
            "status": 200,
            "headers": [
                (b"content-type", b"text/event-stream; charset=utf-8"),
                (b"cache-control", b"no-store"),
                (b"x-accel-buffering", b"no"),
            ],
        }
    )

    model = await asyncio.to_thread(pick, client, time.monotonic())
    name, price = MODELS.get(model, (model, None))
    events = live.run(question, CORPUS, client, model=model, price=price)
    done = object()

    def step():
        try:
            return next(events)
        except StopIteration:
            return done
        except Exception as exc:  # an API or network error mid-run
            print(f"ask: {type(exc).__name__}: {exc}", file=sys.stderr)  # shows in the function's runtime logs
            return {"kind": "error", "message": friendly(exc)}

    t0 = time.perf_counter()
    while True:
        ev = await asyncio.to_thread(step)
        if ev is done:
            break
        ev["t_ms"] = round((time.perf_counter() - t0) * 1000)
        if ev["kind"] == "start":
            ev["model_name"] = name
        line = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
        await send({"type": "http.response.body", "body": line, "more_body": True})
        if ev["kind"] == "error":
            break
    await send({"type": "http.response.body", "body": b"", "more_body": False})
