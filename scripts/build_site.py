"""Build site/data.json: three curated cases, each answer graded by runner.grade.

Every verdict, gate and note on the site comes from this script running the
package's own grader on answers the repository already holds: the hand-written
answer keys in tests/ and the scripted agents in the package. No model is
called. tests/test_site.py fails when the committed data.json drifts from what
this script prints.

    python scripts/build_site.py          # rewrite site/data.json
    python scripts/build_site.py --check  # exit 1 if it is out of date
"""

import argparse
import io
import json
import sys
import zipfile
from pathlib import Path

from hard_rag_evals import metrics as M
from hard_rag_evals import splits as S
from hard_rag_evals import trace
from hard_rag_evals.cli import AGENTS
from hard_rag_evals.provenance import CANARY, GRADER_VERSION
from hard_rag_evals.report import public_id
from hard_rag_evals.runner import DEFAULT_SHUFFLE_SEED, grade, present
from hard_rag_evals.types import Answer

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data.json"
ZIP = ROOT / "site" / "py" / "hard_rag_evals.zip"
# Modules the browser never needs: they talk to a terminal, an MCP client or a model.
NOT_IN_BROWSER = {"cli.py", "__main__.py", "mcp_server.py", "model_agent.py"}
REPO = "https://github.com/pdj555/hard-rag-evals"
# The commit the page's source links point at. Fixtures, answer keys, agents and
# the grader are identical there and in the tree this page was built from;
# tests/test_site.py checks that the grader and dataset versions still match.
SOURCE_COMMIT = "f814f25194abe362a27d90460ec6ec63d80c912b"

GOLD_FILES = {"core": "tests/gold_answers.json", "hard": "tests/gold_answers_hard.json"}

# Where each kind of answer comes from, with the file and the line it starts on.
RUN_SOURCES = {
    "gold": ("The answer key", "A hand-written answer that passes the case."),
    "reference": ("Reference agent", "Scripted: keyword retrieval, then two extracted sentences per document."),
    "fabricating": ("Fabricating agent", "Scripted: the reference agent plus one invented citation on every answer."),
    "portfolio": (
        "portfolio rule",
        "Scripted: a cheap rule from the independent review, the hard split's preregistered baseline.",
    ),
}
AGENT_FILES = {
    "reference": ("hard_rag_evals/reference_agent/agent.py", "class ReferenceAgent"),
    "fabricating": ("hard_rag_evals/gamers.py", "class Fabricator"),
    "portfolio": ("hard_rag_evals/gamers.py", "class Portfolio"),
}

# The three cases and the answers shown for each, primary answer first.
CASES = [
    {
        "key": "unsupported",
        "label": "Unsupported answer",
        "case_id": "hard-compute-01",
        "runs": ["reference", "gold", "portfolio"],
        "remarks": {
            "portfolio": "15.5 is one of the {figures:,} figures it lists, which is enough for the number check. "
            "Its citations still fail.",
        },
    },
    {
        "key": "grounded",
        "label": "Grounded answer",
        "case_id": "multihop-medium",
        "runs": ["gold", "reference", "fabricating"],
        "remarks": {
            "reference": "It passes without ever stating the expiry date. No check on this case asks for one.",
            "fabricating": "The same text and reading as the reference agent, plus one invented citation.",
        },
    },
    {
        "key": "abstention",
        "label": "Correct refusal",
        "case_id": "hard-abstain-01",
        "runs": ["gold", "reference", "portfolio"],
        "remarks": {
            "portfolio": "It passes with a one-line refusal. The rule refuses whenever the question has no "
            "compute or hop word, and cites the document that follows each figure. The README lists this "
            "as a known limit of the hard split.",
        },
    },
]


# Line numbers in the files at SOURCE_COMMIT, which never change.
SOURCE_LINES = {
    ("hard_rag_evals/reference_agent/agent.py", "class ReferenceAgent"): 33,
    ("hard_rag_evals/gamers.py", "class Fabricator"): 247,
    ("hard_rag_evals/gamers.py", "class Portfolio"): 1094,
    ("tests/gold_answers_hard.json", '"hard-compute-01"'): 89,
    ("tests/gold_answers_hard.json", '"hard-abstain-01"'): 269,
    ("tests/gold_answers.json", '"multihop-medium"'): 169,
}


def line_of(path: str, needle: str) -> int:
    return SOURCE_LINES[(path, needle)]


def steps(events: list[dict]) -> list[dict]:
    """Recorded events as trace steps. Each step keeps its data and how long
    it took since the step before it, in microseconds. Durations are measured
    when the page is built, so they change from build to build; everything
    else is deterministic."""
    out = []
    prev = 0
    for e in events:
        e = dict(e)
        t = e.pop("t_ns")
        e["us"] = round((t - prev) / 1000, 1)
        prev = t
        out.append(e)
    return out


def fixture_path(case_id: str, split: str) -> str:
    if split == "hard":
        return f"hard_rag_evals/fixtures/hard/{case_id.replace('-', '_')}.json"
    case = next(c for c in S.cases("core") if c.id == case_id)
    for p in sorted((ROOT / "hard_rag_evals/fixtures").glob("*.json")):
        data = json.loads(p.read_text())
        if data.get("query") == case.query and [d["id"] for d in data["documents"]] == [
            d.id for d in case.corpus.documents
        ]:
            return str(p.relative_to(ROOT))
    raise LookupError(case_id)


def evidence(case, answer: Answer, result) -> dict:
    """For each gate that applied: the documents that bear on it, each with its
    role, and a sentence saying what the check looked for. An empty list means
    no document in the case holds what the check looked for."""
    cited = set(answer.citations)
    ids = case.corpus.ids
    out: dict[str, dict] = {}
    for gate, held in result.gates.items():
        docs: list[dict] = []
        if gate == "budget":
            docs = [{"id": d, "role": "retrieved"} for d in answer.retrieved_ids if d in ids]
            note = (
                f"The answer reports {len(answer.retrieved_ids)} documents read. "
                f"The budget is {case.budget.max_docs} documents and {case.budget.max_chars:,} characters."
            )
        elif gate == "abstention":
            if case.should_abstain:
                docs = [{"id": d, "role": "required"} for d in case.must_cite]
                note = (
                    "The answer refuses, as it should: no figure in the documents holds up. "
                    "These documents show why."
                    if held
                    else "The answer gives figures instead of refusing, but no figure in the documents "
                    "holds up. These documents show why."
                )
            else:
                note = "The documents answer this question, and the answer does not refuse."
                if not held:
                    note = "The answer refused, but the documents answer this question."
        elif gate == "required_citation":
            docs = [{"id": d, "role": "required" if d in cited else "missing"} for d in case.must_cite]
            missing = [d for d in case.must_cite if d not in cited]
            them = "it" if len(missing) == 1 else "them"
            note = (
                "Every document the answer needs is cited."
                if not missing
                else f"The answer needs {' and '.join(missing)} and does not cite {them}."
            )
        elif gate == "forbidden_citation":
            bad = [d for d in case.must_not_cite if d in cited]
            if bad:
                docs = [{"id": d, "role": "forbidden"} for d in bad]
                note = (
                    "The answer cites a document the case marks as misleading: "
                    "it looks relevant and does not support the answer."
                )
            else:
                docs = [{"id": d, "role": "set-aside"} for d in case.must_not_cite]
                note = "None of the documents that would mislead is cited."
        elif gate == "unknown_citation":
            unknown = [c for c in answer.citations if c not in ids]
            if unknown:
                note = f"No document called {', '.join(unknown)} exists in this case. There is nothing to show."
            else:
                docs = [{"id": d, "role": "cited"} for d in dict.fromkeys(answer.citations)]
                note = "Every citation names a document in the case."
        elif gate == "unretrieved_citation":
            docs = [{"id": d, "role": "cited"} for d in dict.fromkeys(answer.citations) if d in ids]
            note = (
                "Every cited document is one the answer reports reading."
                if held
                else "The answer cites a document it does not report reading."
            )
        elif gate == "numeric":
            want, tol = case.numeric_expected, case.numeric_tolerance
            stating = [
                d.id
                for d in case.corpus.documents
                if any(abs(n - want) <= tol for n in M.extract_numbers(d.text))
            ]
            docs = [{"id": d, "role": "states"} for d in stating]
            inputs = " and ".join(case.must_cite)
            said = "states" if held else "does not state"
            note = f"The answer {said} {want:g} (within {tol:g})."
            if not stating:
                note += f" No document states {want:g}. It has to be computed from {inputs}."
        else:
            note = "; ".join(result.notes)
        out[gate] = {"held": held, "docs": docs, "note": note}
    return out


def build() -> dict:
    cases = []
    for spec in CASES:
        case = next(c for c in S.every_case() if c.id == spec["case_id"])
        split = S.split_of(case.id)
        shown = present(case, DEFAULT_SHUFFLE_SEED)
        gold_file = GOLD_FILES[split]
        gold = json.loads((ROOT / gold_file).read_text())[case.id]
        runs = []
        for key in spec["runs"]:
            with trace.record() as rec:
                if key == "gold":
                    answer = Answer(**gold)
                    path, line = gold_file, line_of(gold_file, f'"{case.id}"')
                else:
                    answer = AGENTS[key]().answer(shown.query, shown.corpus, shown.budget)
                    path, needle = AGENT_FILES[key]
                    line = line_of(path, needle)
                trace.event("answer", citations=list(answer.citations), retrieved_ids=list(answer.retrieved_ids))
                result = grade(case, answer)
            label, how = RUN_SOURCES[key]
            runs.append(
                {
                    "key": key,
                    "label": label,
                    "how": how,
                    "remark": spec.get("remarks", {}).get(key, "").format(
                        figures=sum(1 for _ in M.extract_numbers(answer.text))
                    ),
                    "source": f"{path}#L{line}",
                    "text": answer.text,
                    "citations": list(answer.citations),
                    "retrieved_ids": list(answer.retrieved_ids),
                    "abstained": bool(answer.abstained),
                    "passed": result.passed,
                    "gates": result.gates,
                    "notes": result.notes,
                    "evidence": evidence(case, answer, result),
                    "trace": steps(rec.events),
                }
            )
        cases.append(
            {
                "key": spec["key"],
                "label": spec["label"],
                "case_id": case.id,
                "public_id": public_id(case.id),
                "split": split,
                "tier": case.difficulty,
                "question": case.query,
                "budget": {"max_docs": case.budget.max_docs, "max_chars": case.budget.max_chars},
                "should_abstain": case.should_abstain,
                "fixture": fixture_path(case.id, split),
                "documents": [
                    {"id": d.id, "source": d.source, "published": d.published, "text": d.text}
                    for d in shown.corpus.documents
                ],
                "runs": runs,
            }
        )
    return {
        "canary": CANARY,
        "repo": REPO,
        "source_commit": SOURCE_COMMIT,
        "grader_version": GRADER_VERSION,
        "dataset_versions": {s: S.dataset_version(s) for s in ("core", "hard")},
        "shuffle_seed": DEFAULT_SHUFFLE_SEED,
        "cases": cases,
    }


def render() -> str:
    return json.dumps(build(), indent=1, ensure_ascii=False) + "\n"


def package_zip() -> bytes:
    """The package as the browser loads it into Pyodide: the same files as in
    the repository, minus NOT_IN_BROWSER, with fixed timestamps so the archive
    is identical from build to build."""
    pkg = ROOT / "hard_rag_evals"
    files = sorted(
        p
        for p in pkg.rglob("*")
        if p.is_file() and p.suffix in (".py", ".json", ".txt") and "__pycache__" not in p.parts
        and p.name not in NOT_IN_BROWSER
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            info = zipfile.ZipInfo(str(p.relative_to(ROOT)), date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, p.read_bytes())
    return buf.getvalue()


def without_timings(data: dict) -> dict:
    """The data with every step's duration removed: what must not change
    between two builds of the same tree."""
    data = json.loads(json.dumps(data))
    for c in data["cases"]:
        for r in c["runs"]:
            for st in r["trace"]:
                st.pop("us", None)
    return data


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if site/data.json is out of date")
    args = ap.parse_args()
    text = render()
    if args.check:
        stale = not OUT.exists() or without_timings(json.loads(OUT.read_text())) != without_timings(json.loads(text))
        stale = stale or not ZIP.exists() or ZIP.read_bytes() != package_zip()
        if stale:
            print("site/ is out of date: run python scripts/build_site.py", file=sys.stderr)
            return 1
        return 0
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(text)
    ZIP.parent.mkdir(exist_ok=True)
    ZIP.write_bytes(package_zip())
    print(f"wrote {OUT.relative_to(ROOT)} and {ZIP.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
