"""A language model answering a visitor's question about one filing, step by step.

The demo page's live mode runs this behind a single server function. The
model gets one tool, `search`, which runs this package's own retrieval over
the filing. A Claude model gets the passages as search_result blocks and
cites them natively, down to the sentence. Any other model behind the same
Messages API gets them as labelled text and cites by writing a passage id in
brackets after each claim; the cited sentence is then the passage sentence
that shares the most words with the claim, which the trace says.

Every step is yielded as an event the moment it happens: reasoning
summaries, each query and its ranked passages, answer text as it streams,
each citation, token counts and cost per call. When the model is
done, runner.grade judges the answer with the same gates the suite uses.

Like model_agent, this module never builds a client. run() is handed one, so
the tests drive it with a fake and nothing here reaches a model on import.

A visitor's question has no answer key, so only the checks every case has
apply: budget, unknown citation and unretrieved citation. Abstention is
reported but not graded, since nothing says whether the filing holds the
answer.
"""

import json
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import trace
from .metrics import sentences
from .model_agent import PRICES
from .retrieval import retrieve
from .runner import grade
from .types import Answer, Corpus, Document, EvalCase, RetrievalBudget

MODEL = "claude-opus-5-5"
MAX_SEARCHES = 4
PER_SEARCH = RetrievalBudget(max_docs=5, max_chars=8000)
# The case budget is what four searches can return. The budget gate checks
# the answer against it, so an agent that read more than it reports fails.
CASE_BUDGET = RetrievalBudget(
    max_docs=PER_SEARCH.max_docs * MAX_SEARCHES, max_chars=PER_SEARCH.max_chars * MAX_SEARCHES
)
MAX_TURNS = MAX_SEARCHES + 2
MAX_QUESTION = 300
MAX_QUERY = 200
# Graded gates for a question with no answer key. Abstention is left out: the
# grader would call any refusal wrong, and for a visitor's question nobody knows.
VISITOR_GATES = ("budget", "unknown_citation", "unretrieved_citation")

SETTINGS: dict = {
    "max_tokens": 4096,
    "thinking": {"type": "adaptive", "display": "summarized"},
    "output_config": {"effort": "medium"},
}

SEARCH_TOOL: dict = {
    "name": "search",
    "description": (
        "Search Apple's Form 10-K for the fiscal year ended September 26, 2026. "
        "Keyword retrieval (TF-IDF), so use the filing's own words: 'net sales', "
        "'full-time equivalent employees', 'repurchased'. Returns up to 5 passages, "
        f"8,000 characters in all. You have {MAX_SEARCHES} searches per question."
    ),
    "strict": True,
    "input_schema": {
        "type": "object",
        "properties": {"query": {"type": "string", "description": "Keywords to search the filing for."}},
        "required": ["query"],
        "additionalProperties": False,
    },
}

SYSTEM = f"""You answer one question about Apple's Form 10-K for fiscal 2026 (filed 2026-11-03), \
for a visitor to a public demo of an evaluation harness for retrieval agents.

Use only the filing. Search it with the search tool, read what comes back, and search again with \
different words if the passages miss. You have {MAX_SEARCHES} searches. Answer in two to five plain \
sentences, and support each claim with the passages it comes from. Quote figures exactly as filed, \
with their units and periods.

If the filing does not answer the question, say so in one sentence and say what it does cover \
instead. Do not use outside knowledge, and do not guess at numbers."""


MARKER_RULE = """

Cite by writing the passage id in square brackets right after each claim it supports, \
for example: Apple had about 166,000 full-time equivalent employees [item1-025]. \
Use only ids that appear in your search results. Write no other brackets, no headings, \
and no list of sources at the end."""

ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)+")
_WORD = re.compile(r"[a-z0-9][a-z0-9.,%$]*")


def native(model: str) -> bool:
    """True for a Claude model, which takes search_result blocks and thinking settings."""
    return "claude" in model


def load_corpus(path: str) -> tuple[Corpus, dict]:
    with open(path, encoding="utf-8") as f:
        raw = json.load(f)
    docs = tuple(Document(r["id"], r["text"], r["source"], r["published"]) for r in raw.pop("chunks"))
    return Corpus(docs), raw


def cost_usd(usage: dict, model: str = MODEL, price: tuple[float, float] | None = None) -> float:
    """List price of one call, in dollars, from prices per million tokens.
    Cache reads bill at 0.1x input, writes at 1.25x."""
    inp, out = price or PRICES.get(model.split("/")[-1].replace(".", "-")) or PRICES[MODEL]
    tokens = (
        usage.get("input_tokens", 0)
        + 0.1 * usage.get("cache_read_input_tokens", 0)
        + 1.25 * usage.get("cache_creation_input_tokens", 0)
    )
    return (tokens * inp + usage.get("output_tokens", 0) * out) / 1e6


def search_result(doc: Document) -> dict:
    """One passage as a search_result block. Each sentence is its own text
    block, so a citation points at the sentences it rests on, not the whole
    passage."""
    parts = [s for s in sentences(doc.text) if s.strip()] or [doc.text]
    return {
        "type": "search_result",
        "source": doc.id,
        "title": f"{doc.source} ({doc.id})",
        "content": [{"type": "text", "text": s} for s in parts],
        "citations": {"enabled": True},
    }


def labelled(doc: Document) -> str:
    """One passage as plain text, for a model that cites by id."""
    return f"[{doc.id}] {doc.source}\n{doc.text}"


def _words(text: str) -> set[str]:
    return {w.strip(".,") for w in _WORD.findall(text.lower()) if len(w.strip(".,")) > 2}


def best_sentence(claim: str, doc: Document | None) -> str:
    """The sentence of `doc` sharing the most words with `claim`."""
    if doc is None:
        return ""
    want = _words(claim)
    parts = [s for s in sentences(doc.text) if s.strip()] or [doc.text]
    return max(parts, key=lambda s: len(want & _words(s)))


class Markers:
    """Turns streamed answer text with [passage-id] markers into text and
    citation events. Text after an open bracket is held until the bracket
    closes, so a marker split across deltas is still caught."""

    def __init__(self, corpus: Corpus):
        self.byid = {d.id: d for d in corpus.documents}
        self.held = ""
        self.said = ""  # answer text so far, markers removed

    def feed(self, text: str) -> list[dict]:
        out: list[dict] = []
        self.held += text
        while self.held:
            i = self.held.find("[")
            if i == -1:
                pre = self.held.rstrip()
                self._text(pre, out)
                self.held = self.held[len(pre) :]
                break
            # Spaces before a bracket are held too: a marker drops them, so
            # "employees [item1-025]." reads "employees.".
            pre = self.held[:i].rstrip()
            if pre:
                self._text(pre, out)
                self.held = self.held[len(pre) :]
                continue
            j = self.held.find("]")
            if j == -1:
                if len(self.held) > 80:
                    self._text(self.held, out)
                    self.held = ""
                break
            k = self.held.find("[")
            space, inner, self.held = self.held[:k], self.held[k + 1 : j], self.held[j + 1 :]
            ids = [x.strip() for x in re.split(r"[,;]", inner)]
            if ids and all(ID.fullmatch(x) for x in ids):
                claim = re.split(r"(?<=[.!?])\s+", self.said.strip())[-1] if self.said.strip() else ""
                for x in ids:
                    out.append({"kind": "citation", "source": x, "cited_text": best_sentence(claim, self.byid.get(x))})
            else:
                self._text(f"{space}[{inner}]", out)
        return out

    def flush(self) -> list[dict]:
        out: list[dict] = []
        if self.held:
            self._text(self.held, out)
            self.held = ""
        return out

    def _text(self, text: str, out: list) -> None:
        if text:
            self.said += text
            out.append({"kind": "text", "text": text})


def valid_query(args) -> str | None:
    if not isinstance(args, dict) or set(args) != {"query"}:
        return None
    q = args["query"]
    if not isinstance(q, str) or not q.strip() or len(q) > MAX_QUERY:
        return None
    return q.strip()


def _get(obj, name, default=None):
    if isinstance(obj, dict):
        return obj.get(name, default)
    return getattr(obj, name, default)


def _usage(msg) -> dict:
    u = _get(msg, "usage")
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    return {k: int(_get(u, k) or 0) for k in keys}


@dataclass
class Run:
    question: str
    retrieved: list[str] = field(default_factory=list)
    citations: list[str] = field(default_factory=list)
    text: list[str] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    searches: int = 0
    claude: bool = True


def run(
    question: str, corpus: Corpus, client, model: str = MODEL, price: tuple[float, float] | None = None
) -> Iterator[dict]:
    """Answer `question` from `corpus` with `client`, yielding one event per step.

    `client` is anything with `messages.stream(**kwargs)` returning a context
    manager that iterates raw stream events and has get_final_message(), as
    the Anthropic SDK's does. `price` is dollars per million input and output
    tokens, for a model PRICES does not list. The last event is either
    "verdict" or "error".
    """
    question = question.strip()
    if not question or len(question) > MAX_QUESTION:
        yield {"kind": "error", "message": f"Ask a question of 1 to {MAX_QUESTION} characters."}
        return

    r = Run(question, claude=native(model))
    t0 = time.perf_counter()
    claude = native(model)
    yield {
        "kind": "start",
        "question": question,
        "model": model,
        "max_searches": MAX_SEARCHES,
        "citations": "native" if claude else "markers",
    }
    messages: list = [{"role": "user", "content": question}]
    if claude:
        system, tool, settings = SYSTEM, SEARCH_TOOL, SETTINGS
    else:
        system = SYSTEM + MARKER_RULE
        tool = {k: v for k, v in SEARCH_TOOL.items() if k != "strict"}
        settings = {"max_tokens": SETTINGS["max_tokens"]}

    for turn in range(MAX_TURNS):
        request = {
            "model": model,
            "system": system,
            "tools": [tool],
            "messages": messages,
            **settings,
        }
        marks = None if claude else Markers(corpus)
        call_t0 = time.perf_counter()
        first = None
        yield {"kind": "call.start", "turn": turn}
        with client.messages.stream(**request) as stream:
            for ev in stream:
                et = _get(ev, "type")
                if et == "content_block_start":
                    block = _get(ev, "content_block")
                    bt = _get(block, "type")
                    if bt in ("thinking", "redacted_thinking"):
                        yield {"kind": "thinking.start", "turn": turn}
                    elif bt == "text":
                        yield {"kind": "text.start", "turn": turn}
                    elif bt == "tool_use":
                        yield {"kind": "tool.start", "turn": turn, "name": _get(block, "name")}
                elif et == "content_block_delta":
                    if first is None:
                        first = time.perf_counter()
                    d = _get(ev, "delta")
                    dt = _get(d, "type")
                    if dt == "thinking_delta":
                        yield {"kind": "thinking", "text": _get(d, "thinking")}
                    elif dt == "text_delta":
                        if marks is None:
                            yield {"kind": "text", "text": _get(d, "text")}
                        else:
                            yield from marks.feed(_get(d, "text") or "")
                    elif dt == "input_json_delta":
                        yield {"kind": "tool.input", "partial": _get(d, "partial_json")}
                    elif dt == "citations_delta":
                        c = _get(d, "citation")
                        if _get(c, "type") == "search_result_location":
                            yield {
                                "kind": "citation",
                                "source": _get(c, "source"),
                                "cited_text": _get(c, "cited_text"),
                            }
            final = stream.get_final_message()
        if marks is not None:
            yield from marks.flush()

        usage = _usage(final)
        call = {
            "turn": turn,
            "ms": round((time.perf_counter() - call_t0) * 1000),
            "ttft_ms": round((first - call_t0) * 1000) if first else None,
            "stop_reason": _get(final, "stop_reason"),
            "usage": usage,
            "cost_usd": round(cost_usd(usage, model, price), 5),
        }
        r.calls.append(call)
        yield {"kind": "call.end", **call}

        content = list(_get(final, "content") or [])
        for block in content:
            if _get(block, "type") == "text" and marks is not None:
                m = Markers(corpus)
                for e in m.feed(_get(block, "text") or "") + m.flush():
                    if e["kind"] == "text":
                        r.text.append(e["text"])
                    elif e["source"] not in r.citations:
                        r.citations.append(e["source"])
            elif _get(block, "type") == "text":
                r.text.append(_get(block, "text") or "")
                for c in _get(block, "citations") or []:
                    src = _get(c, "source")
                    if _get(c, "type") == "search_result_location" and src not in r.citations:
                        r.citations.append(src)

        stop = call["stop_reason"]
        if stop == "refusal":
            yield {"kind": "error", "message": "The model declined to answer this question."}
            return
        tool_uses = [b for b in content if _get(b, "type") == "tool_use"]
        if not tool_uses or stop != "tool_use":
            break

        messages.append({"role": "assistant", "content": content})
        results = []
        for block in tool_uses:
            results.append(_answer_tool(r, corpus, block))
            yield results[-1].pop("_event")
        messages.append({"role": "user", "content": results})
    else:
        yield {"kind": "note", "message": f"Stopped after {MAX_TURNS} model calls."}

    answer = Answer(
        text="".join(r.text).strip(), citations=r.citations, retrieved_ids=r.retrieved, abstained=not r.citations
    )
    case = EvalCase(id="visitor-question", mode="visitor", query=question, corpus=corpus, budget=CASE_BUDGET)
    with trace.record() as rec:
        result = grade(case, answer)
    gates = {g: result.gates[g] for g in VISITOR_GATES}
    notes = [n for n in result.notes if not n.startswith("abstained") and n != "all checks passed"]
    yield {
        "kind": "verdict",
        "passed": all(gates.values()),
        "gates": gates,
        "notes": notes,
        "abstained": answer.abstained,
        "scores": result.scores,
        "grader_version": result.grader_version,
        "grade_us": round(rec.events[-1]["t_ns"] / 1000, 1) if rec.events else 0,
        "citations": r.citations,
        "retrieved_ids": r.retrieved,
        "searches": r.searches,
        "calls": len(r.calls),
        "usage": {k: sum(c["usage"][k] for c in r.calls) for k in r.calls[0]["usage"]} if r.calls else {},
        "cost_usd": round(sum(c["cost_usd"] for c in r.calls), 4),
        "ms": round((time.perf_counter() - t0) * 1000),
    }


def _answer_tool(r: Run, corpus: Corpus, block) -> dict:
    """Run one tool call. Returns the tool_result, with the trace event for it
    under "_event"."""
    tid = _get(block, "id")
    query = valid_query(_get(block, "input"))
    if _get(block, "name") != "search" or query is None:
        msg = "Invalid call: search takes one field, query, a string of 1 to 200 characters."
        return {
            "type": "tool_result",
            "tool_use_id": tid,
            "is_error": True,
            "content": msg,
            "_event": {"kind": "search.rejected", "reason": msg},
        }
    if r.searches >= MAX_SEARCHES:
        msg = f"No searches left: all {MAX_SEARCHES} are used. Answer from the passages you have."
        return {
            "type": "tool_result",
            "tool_use_id": tid,
            "is_error": True,
            "content": msg,
            "_event": {"kind": "search.rejected", "query": query, "reason": msg},
        }
    r.searches += 1
    claude = r.claude
    t = time.perf_counter_ns()
    with trace.record() as rec:
        docs = retrieve(corpus, query, PER_SEARCH)
    us = round((time.perf_counter_ns() - t) / 1000, 1)
    ev = next((e for e in rec.events if e["kind"] == "retrieve"), {})
    for d in docs:
        if d.id not in r.retrieved:
            r.retrieved.append(d.id)
    event = {
        "kind": "search",
        "n": r.searches,
        "query": query,
        "terms": ev.get("query_terms", []),
        "ranked": ev.get("ranked", [])[:12],
        "total": len(ev.get("ranked", [])),
        "kept": [d.id for d in docs],
        "chars": ev.get("chars", 0),
        "stop": ev.get("stop"),
        "us": us,
    }
    if not docs:
        content = [{"type": "text", "text": "No passage matched these words."}]
    elif claude:
        content = [search_result(d) for d in docs]
    else:
        content = [{"type": "text", "text": "\n\n".join(labelled(d) for d in docs)}]
    return {"type": "tool_result", "tool_use_id": tid, "content": content, "_event": event}
