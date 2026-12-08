"""Run the reference agent on a visitor's question, in the browser.

Pyodide loads this file next to the hard_rag_evals package. ask() answers the
question from the corpus with the package's own ReferenceAgent, grades the
answer with runner.grade, and returns the trace both recorded. A visitor's
question has no answer key, so the case carries no required or forbidden
documents and no expected figure: only the checks every case has apply.
"""

import json
import time

from hard_rag_evals import trace
from hard_rag_evals.reference_agent import ReferenceAgent
from hard_rag_evals.runner import grade
from hard_rag_evals.types import Corpus, Document, EvalCase, RetrievalBudget

BUDGET = RetrievalBudget(max_docs=5, max_chars=8000)
_CORPUS: Corpus | None = None


def load(corpus_json: str) -> int:
    global _CORPUS
    rows = json.loads(corpus_json)["chunks"]
    _CORPUS = Corpus(tuple(Document(r["id"], r["text"], r["source"], r["published"]) for r in rows))
    return len(_CORPUS.documents)


def ask(question: str) -> str:
    case = EvalCase(id="visitor-question", mode="visitor", query=question, corpus=_CORPUS, budget=BUDGET)
    with trace.record() as rec:
        answer = ReferenceAgent().answer(question, _CORPUS, BUDGET)
        trace.event("answer", citations=list(answer.citations), retrieved_ids=list(answer.retrieved_ids))
        result = grade(case, answer)
    steps, prev = [], 0
    for e in rec.events:
        e = dict(e)
        t = e.pop("t_ns")
        e["us"] = round((t - prev) / 1000, 1)
        prev = t
        if e["kind"] == "retrieve":
            e["total"] = len(e["ranked"])
            e["ranked"] = e["ranked"][:12]
        steps.append(e)
    return json.dumps(
        {
            "question": question,
            "text": answer.text,
            "citations": answer.citations,
            "retrieved_ids": answer.retrieved_ids,
            "gates": result.gates,
            "notes": result.notes,
            "trace": steps,
            "at": time.time(),
        }
    )
