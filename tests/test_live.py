"""The live agent loop and its server function, driven by a fake client.

No model and no network: the fake replays the raw stream events the Anthropic
SDK yields, so these tests pin what the page receives for each step.
"""

import asyncio
import importlib.util
import json
import os
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from hard_rag_evals import live

ROOT = Path(__file__).resolve().parent.parent
CORPUS, META = live.load_corpus(str(ROOT / "site" / "corpus" / "apple-10k.json"))
EMPLOYEES = "item1-025"


def usage(i=1200, o=150):
    return NS(input_tokens=i, output_tokens=o, cache_read_input_tokens=0, cache_creation_input_tokens=0)


class Stream:
    def __init__(self, events, final):
        self.events, self.final = events, final

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.final


class Client:
    """Hands out scripted turns in order and records every request."""

    def __init__(self, turns):
        self.turns, self.requests = list(turns), []
        self.messages = self

    refuse: set = set()  # models the fake gateway is not serving

    def create(self, **request):
        if request["model"] in self.refuse:
            err = RuntimeError("Free tier users do not have access to this model.")
            err.status_code = 403
            raise err
        return NS(content=[NS(type="text", text="ok")])

    def stream(self, **request):
        self.requests.append(json.loads(json.dumps(request, default=lambda o: o.__dict__)))
        return self.turns.pop(0)


def search_turn(query, tid="tu_1"):
    block = NS(type="tool_use", id=tid, name="search", input={"query": query})
    events = [
        NS(type="content_block_start", index=0, content_block=NS(type="thinking")),
        NS(type="content_block_delta", index=0, delta=NS(type="thinking_delta", thinking="Find the headcount.")),
        NS(type="content_block_start", index=1, content_block=NS(type="tool_use", name="search")),
        NS(type="content_block_delta", index=1, delta=NS(type="input_json_delta", partial_json='{"query":')),
    ]
    final = NS(
        content=[NS(type="thinking", thinking="Find the headcount.", signature="s"), block],
        stop_reason="tool_use",
        usage=usage(),
    )
    return Stream(events, final)


def answer_turn(text, sources):
    cites = [NS(type="search_result_location", source=s, cited_text="...", title=s) for s in sources]
    events = [NS(type="content_block_start", index=0, content_block=NS(type="text"))]
    events += [NS(type="content_block_delta", index=0, delta=NS(type="text_delta", text=text))]
    events += [NS(type="content_block_delta", index=0, delta=NS(type="citations_delta", citation=c)) for c in cites]
    final = NS(content=[NS(type="text", text=text, citations=cites)], stop_reason="end_turn", usage=usage(2600, 90))
    return Stream(events, final)


def kinds(events):
    return [e["kind"] for e in events]


def test_search_then_cited_answer_passes_every_gate():
    client = Client([search_turn("full-time equivalent employees"), answer_turn("About 167,000.", [EMPLOYEES])])
    events = list(live.run("How many employees does Apple have?", CORPUS, client))
    k = kinds(events)
    assert k[0] == "start" and k[-1] == "verdict"
    assert "thinking" in k and "search" in k and "citation" in k
    search = next(e for e in events if e["kind"] == "search")
    assert EMPLOYEES in search["kept"] and search["n"] == 1
    v = events[-1]
    assert v["passed"] and set(v["gates"]) == set(live.VISITOR_GATES)
    assert v["citations"] == [EMPLOYEES] and EMPLOYEES in v["retrieved_ids"]
    assert v["calls"] == 2 and v["cost_usd"] > 0
    # The passages went back as citable search results, one block per sentence.
    result = client.requests[1]["messages"][2]["content"][0]
    sr = result["content"][0]
    assert sr["type"] == "search_result" and sr["citations"] == {"enabled": True}
    assert all(b["type"] == "text" for b in sr["content"])


def test_citing_a_passage_never_retrieved_fails_the_grader():
    client = Client([search_turn("full-time equivalent employees"), answer_turn("Made up.", ["item8-001"])])
    v = list(live.run("How many employees?", CORPUS, client))[-1]
    assert not v["passed"] and v["gates"]["unretrieved_citation"] is False


def test_search_budget_is_enforced():
    turns = [search_turn(f"net sales {i}", tid=f"tu_{i}") for i in range(live.MAX_SEARCHES + 1)]
    client = Client(turns + [answer_turn("Done.", [])])
    events = list(live.run("What were net sales?", CORPUS, client))
    assert kinds(events).count("search") == live.MAX_SEARCHES
    assert kinds(events).count("search.rejected") == 1
    v = events[-1]
    assert v["gates"]["budget"] and v["abstained"]


def test_bad_tool_input_is_rejected_not_run():
    bad = search_turn("x")
    bad.final.content[1].input = {"query": "x", "extra": 1}
    client = Client([bad, answer_turn("No.", [])])
    events = list(live.run("q?", CORPUS, client))
    assert "search.rejected" in kinds(events) and "search" not in kinds(events)


def test_refusal_ends_with_error():
    s = answer_turn("", [])
    s.final.stop_reason = "refusal"
    events = list(live.run("q?", CORPUS, Client([s])))
    assert events[-1]["kind"] == "error"


@pytest.mark.parametrize("q", ["", " ", "x" * (live.MAX_QUESTION + 1)])
def test_question_length(q):
    assert list(live.run(q, CORPUS, Client([])))[-1]["kind"] == "error"


CODE = ("x-access-code", "test-code")


def load_api(codes="test-code,other"):
    os.environ["ACCESS_CODES"] = codes
    spec = importlib.util.spec_from_file_location("api_ask", ROOT / "api" / "ask.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    os.environ.pop("ACCESS_CODES", None)
    return mod


def call(app, method, body=b"", headers=()):
    sent = []

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    async def send(msg):
        sent.append(msg)

    scope = {"type": "http", "method": method, "headers": [(k.encode(), v.encode()) for k, v in headers]}
    asyncio.run(app(scope, receive, send))
    status = sent[0]["status"]
    data = b"".join(m.get("body", b"") for m in sent[1:])
    return status, data


def test_api_streams_events_as_sse(monkeypatch):
    api = load_api()
    client = Client([search_turn("full-time equivalent employees"), answer_turn("About 167,000.", [EMPLOYEES])])
    monkeypatch.setattr(api, "client_for", lambda h: client)
    status, data = call(api.app, "POST", b'{"question": "How many employees?"}', [("x-forwarded-for", "1.2.3.4"), CODE])
    assert status == 200
    events = [json.loads(line[6:]) for line in data.decode().split("\n\n") if line.startswith("data: ")]
    assert events[-1]["kind"] == "verdict" and all("t_ms" in e for e in events)
    assert client.requests[0]["model"] == api.GATEWAY_MODEL


def test_api_limits_each_address(monkeypatch):
    api = load_api()
    monkeypatch.setattr(api, "client_for", lambda h: Client([answer_turn("x", [])] * 10))
    codes = [
        call(api.app, "POST", b'{"question": "q?"}', [("x-forwarded-for", "9.9.9.9"), CODE])[0]
        for _ in range(api.PER_ADDRESS + 1)
    ]
    assert codes[:-1] == [200] * api.PER_ADDRESS and codes[-1] == 429


def test_api_rejects_bad_bodies_and_reports_config():
    api = load_api()
    assert call(api.app, "POST", b"not json", [CODE])[0] == 400
    assert call(api.app, "POST", b'{"question": 3}', [CODE])[0] == 400
    assert call(api.app, "PUT")[0] == 405
    status, data = call(api.app, "GET")
    assert status == 200 and json.loads(data)["passages"] == len(CORPUS.documents)
    assert json.loads(data)["invite_only"] is True


def test_api_without_credentials_says_so(monkeypatch):
    api = load_api()
    for k in ("VERCEL_OIDC_TOKEN", "AI_GATEWAY_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    status, data = call(api.app, "POST", b'{"question": "q?"}', [("x-forwarded-for", "5.5.5.5"), CODE])
    assert status == 503


def test_api_answers_only_with_an_access_code(monkeypatch):
    api = load_api()
    client = Client([answer_turn("x", [])] * 5)
    monkeypatch.setattr(api, "client_for", lambda h: client)
    q = b'{"question": "q?"}'
    assert call(api.app, "POST", q, [("x-forwarded-for", "7.7.7.7")])[0] == 401
    assert call(api.app, "POST", q, [("x-forwarded-for", "7.7.7.7"), ("x-access-code", "test-cod")])[0] == 401
    assert call(api.app, "POST", q, [("x-forwarded-for", "7.7.7.7"), ("x-access-code", "other")])[0] == 200
    assert client.requests, "a valid code reaches the model"
    closed = load_api(codes="")
    monkeypatch.setattr(closed, "client_for", lambda h: client)
    assert call(closed.app, "POST", q, [("x-forwarded-for", "7.7.7.8"), ("x-access-code", "")])[0] == 401


def marker_turn(chunks):
    events = [NS(type="content_block_start", index=0, content_block=NS(type="text"))]
    events += [NS(type="content_block_delta", index=0, delta=NS(type="text_delta", text=c)) for c in chunks]
    text = "".join(chunks)
    final = NS(content=[NS(type="text", text=text)], stop_reason="end_turn", usage=usage(2600, 90))
    return Stream(events, final)


def test_other_models_cite_with_markers_split_across_deltas():
    answer = marker_turn(["Apple had about 166,000 full-time ", "employees [item1", "-025]. Done [note]."])
    client = Client([search_turn("full-time equivalent employees"), answer])
    events = list(live.run("How many employees?", CORPUS, client, model="openai/gpt-5.2", price=(1.75, 14.0)))
    assert events[0]["citations"] == "markers"
    text = "".join(e["text"] for e in events if e["kind"] == "text")
    assert "[item1" not in text and "[note]" in text
    cite = next(e for e in events if e["kind"] == "citation")
    assert (
        cite["source"] == EMPLOYEES
        and cite["cited_text"] in CORPUS.documents[[d.id for d in CORPUS.documents].index(EMPLOYEES)].text
    )
    v = events[-1]
    assert v["passed"] and v["citations"] == [EMPLOYEES]
    # No Claude-only settings, and the passages went back as labelled text.
    req = client.requests[1]
    assert "thinking" not in req and "output_config" not in req and "strict" not in req["tools"][0]
    assert f"[{EMPLOYEES}]" in req["messages"][2]["content"][0]["content"][0]["text"]
    assert v["cost_usd"] == round(
        sum(live.cost_usd(c, price=(1.75, 14.0)) for c in [vars(usage())] + [vars(usage(2600, 90))]), 4
    )


def test_marker_for_a_passage_never_read_fails_the_grader():
    client = Client([search_turn("full-time equivalent employees"), marker_turn(["Net sales rose [item8-001]."])])
    v = list(live.run("q?", CORPUS, client, model="openai/gpt-5.2"))[-1]
    assert not v["passed"] and v["citations"] == ["item8-001"]


def test_marker_takes_the_space_before_it():
    corpus = live.Corpus((live.Document("item1-025", "Apple had about 167,000 employees.", "10-K", "2026-11-03"),))
    m = live.Markers(corpus)
    events = []
    for chunk in ("About 167,000 employees ", "[item1-", "025]. Brackets [like this] stay."):
        events += m.feed(chunk)
    events += m.flush()
    text = "".join(e["text"] for e in events if e["kind"] == "text")
    assert text == "About 167,000 employees. Brackets [like this] stay."
    assert [e["source"] for e in events if e["kind"] == "citation"] == ["item1-025"]


def test_api_falls_back_while_the_preferred_model_is_not_served(monkeypatch):
    api = load_api()
    client = Client([answer_turn("x", [])] * 3)
    client.refuse = {api.GATEWAY_MODEL}
    monkeypatch.setattr(api, "client_for", lambda h: client)
    q = b'{"question": "q?"}'
    status, data = call(api.app, "POST", q, [("x-forwarded-for", "6.6.6.6"), CODE])
    start = json.loads(data.decode().split("\n\n")[0][6:])
    assert status == 200 and start["model"] == api.FALLBACK_MODEL
    assert client.requests[0]["model"] == api.FALLBACK_MODEL
    # Once the gateway serves it, a fresh check switches back with no redeploy.
    client.refuse = set()
    api._served.clear()
    call(api.app, "POST", q, [("x-forwarded-for", "6.6.6.7"), CODE])
    assert client.requests[-1]["model"] == api.GATEWAY_MODEL
