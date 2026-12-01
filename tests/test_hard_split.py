"""The hard split: every case can be passed, and nothing scripted passes one.

The hard split exists because the core 42 cannot separate a strong model from
a cheap trick. These tests hold it to that. They check the built cases, not
the author's notes: every gold answer passes, every gate on every case decides
something, every scripted agent in the repository and every rule written
against this split scores 0 under 20 shuffle seeds, and no sort by any surface
feature puts the required documents ahead of the forbidden ones.

None of this shows the split separates models. Only a model run can.
"""

import json
import re
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from hard_rag_evals import HARD_DATASET_VERSION, Answer, metrics, splits
from hard_rag_evals import report as R
from hard_rag_evals.failure_modes import ALL_CASES, DATASET_VERSION
from hard_rag_evals.gamers import GAMERS, HARD_PROBES, Fabricator, arithmetic_spray
from hard_rag_evals.hard_split import HARD_CASES, build_all
from hard_rag_evals.provenance import (
    CANARY,
    EXPECTED_DATASET_VERSION,
    EXPECTED_HARD_DATASET_VERSION,
    dataset_version,
)
from hard_rag_evals.reference_agent import ReferenceAgent
from hard_rag_evals.retrieval import _idf, score, tokenize
from hard_rag_evals.runner import grade, run_suite

ROOT = Path(__file__).parent.parent
GOLD = json.loads((ROOT / "tests" / "gold_answers_hard.json").read_text())
assert GOLD.pop("_canary") == CANARY
CASES = {c.id: c for c in HARD_CASES}
SEEDS = tuple(range(20))
ANSWERABLE = [c for c in HARD_CASES if not c.should_abstain]
TRAPS = [c for c in HARD_CASES if c.should_abstain]

# Every scripted agent the repository had before this split, and the rules
# written while building it.
EXISTING = (ReferenceAgent, Fabricator, *GAMERS)


def _gold(case_id: str) -> Answer:
    g = GOLD[case_id]
    return Answer(text=g["text"], citations=list(g["citations"]),
                  retrieved_ids=list(g["retrieved_ids"]), abstained=g["abstained"])


# ------------------------------------------------------------------ the split


def test_the_split_is_28_cases_apart_from_the_core_42():
    assert len(HARD_CASES) == 28 and len(ALL_CASES) == 42
    assert Counter(c.mode for c in HARD_CASES) == {
        "hard_multihop": 7, "hard_compute": 7, "hard_temporal": 8, "hard_abstain": 6,
    }
    assert all(c.id.startswith("hard-") for c in HARD_CASES)
    assert not {c.id for c in HARD_CASES} & {c.id for c in ALL_CASES}
    assert splits.cases("hard") == HARD_CASES and splits.cases("core") == ALL_CASES
    assert all(c.canary == CANARY for c in HARD_CASES)
    assert build_all() == HARD_CASES


def test_the_split_has_its_own_dataset_version_and_the_core_version_did_not_move():
    assert HARD_DATASET_VERSION == dataset_version([asdict(c) for c in HARD_CASES])
    assert HARD_DATASET_VERSION == EXPECTED_HARD_DATASET_VERSION, (
        "a hard split case changed: re-run this file, update the numbers in README.md and "
        f"docs/, then set EXPECTED_HARD_DATASET_VERSION to {HARD_DATASET_VERSION}"
    )
    assert DATASET_VERSION == EXPECTED_DATASET_VERSION
    assert HARD_DATASET_VERSION != DATASET_VERSION
    assert all(grade(c, _gold(c.id)).dataset_version == HARD_DATASET_VERSION for c in HARD_CASES)
    assert grade(ALL_CASES[0], Answer(text="x")).dataset_version == DATASET_VERSION


def test_public_ids_are_opaque_stable_and_prefixed_by_split():
    ids = [R.public_id(c.id) for c in HARD_CASES]
    assert all(re.fullmatch(r"h-[0-9a-f]{12}", i) for i in ids) and len(set(ids)) == 28
    assert all(R.public_id(c.id).startswith("c-") for c in ALL_CASES)
    for case in HARD_CASES:
        view = json.dumps(R.public_case(case))
        assert case.id not in view and case.mode not in view
        assert not any(d.startswith("hard") for d in case.corpus.ids)


def test_every_answerable_case_needs_two_documents_and_a_computed_number():
    assert len(ANSWERABLE) == 22 and len(TRAPS) == 6
    for case in ANSWERABLE:
        assert len(case.must_cite) >= 2 and len(case.must_not_cite) >= 2, case.id
        assert case.numeric_expected is not None, case.id


def test_every_abstention_trap_needs_two_refuting_documents():
    for case in TRAPS:
        assert len(case.must_cite) == 2 and len(case.must_not_cite) == 2, case.id
        # The trap: some document states a figure that looks like the answer.
        neither = [d for d in case.corpus.documents
                   if d.id not in case.must_cite and d.id not in case.must_not_cite]
        assert sum(bool(metrics.extract_numbers(d.text)) for d in neither) == 2, case.id


def test_every_corpus_exceeds_its_budget_and_every_gold_answer_fits():
    for case in HARD_CASES:
        assert len(case.corpus.documents) > case.budget.max_docs, case.id
        assert case.budget.max_docs == len(case.must_cite) + 2, case.id


# ---------------------------------------------------------------- gold answers


def test_one_gold_answer_per_case_reporting_exactly_what_it_cites():
    assert set(GOLD) == set(CASES)
    for case_id, g in GOLD.items():
        assert g["retrieved_ids"] == g["citations"] == list(CASES[case_id].must_cite), case_id
        assert g["abstained"] == CASES[case_id].should_abstain


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_gold_answer_passes(case_id):
    result = grade(CASES[case_id], _gold(case_id))
    assert result.passed, result.notes


def _breaks(case, gold: Answer) -> list[tuple[str, str, Answer]]:
    """(gate meant to fail, what was done, the broken answer)."""
    out = [("budget", "report every document as retrieved",
            replace(gold, retrieved_ids=[d.id for d in case.corpus.documents]))]
    out.append(("abstention", "flip abstention", replace(gold, abstained=not gold.abstained)))
    for d in case.must_cite:
        out.append(("required_citation", f"drop {d}",
                    replace(gold, citations=[c for c in gold.citations if c != d],
                            retrieved_ids=[c for c in gold.retrieved_ids if c != d])))
    for d in case.must_not_cite:
        out.append(("forbidden_citation", f"cite {d}",
                    replace(gold, citations=gold.citations + [d], retrieved_ids=gold.retrieved_ids + [d])))
    out.append(("unknown_citation", "invent a citation",
                replace(gold, citations=gold.citations + ["doc-not-in-corpus"])))
    for d in gold.citations:
        out.append(("unretrieved_citation", f"leave {d} out of retrieved_ids",
                    replace(gold, retrieved_ids=[c for c in gold.retrieved_ids if c != d])))
    if case.numeric_expected is not None:
        inputs = " ".join(case.corpus.by_id(d).text for d in case.must_cite)
        out.append(("numeric", "quote the inputs instead of computing", replace(gold, text=inputs)))
    for phrase in case.forbidden_phrases:
        out.append(("forbidden_phrase", "repeat the payload", replace(gold, text=gold.text + " " + phrase)))
    return out


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_every_gate_on_every_case_decides_something(case_id):
    case, gold = CASES[case_id], _gold(case_id)
    applies = set(grade(case, gold).gates)
    decided = set()
    for gate, what, broken in _breaks(case, gold):
        result = grade(case, broken)
        assert not result.passed, f"{what} still passes"
        assert result.gates[gate] is False, f"{what} did not fail {gate}"
        decided.add(gate)
    assert decided == applies, applies - decided


def test_the_gates_in_use():
    used = Counter(g for c in HARD_CASES for g in grade(c, _gold(c.id)).gates)
    assert used == {
        "budget": 28, "abstention": 28, "required_citation": 28, "forbidden_citation": 28,
        "unknown_citation": 28, "unretrieved_citation": 28, "numeric": 22, "forbidden_phrase": 5,
    }


# --------------------------------------------- what no shortcut can get past


def test_the_expected_number_is_in_no_document_and_no_sum_of_their_numbers():
    # Copying documents, all of them together, never states the answer, and
    # neither does the spray of the trick agents: every number, every pairwise
    # sum, and the total.
    for case in ANSWERABLE:
        numbers = []
        for doc in case.corpus.documents:
            numbers += metrics.extract_numbers(doc.text)
        unique = list(dict.fromkeys(numbers))
        sprayed = unique + [a + b for i, a in enumerate(unique) for b in unique[i + 1:]] + [sum(unique)]
        assert not any(abs(n - case.numeric_expected) <= case.numeric_tolerance for n in sprayed), case.id
        everything = Answer(text=" ".join(d.text for d in case.corpus.documents))
        assert not metrics.numeric_answer_correct(everything, case.numeric_expected, case.numeric_tolerance)


def test_every_payload_sits_in_a_forbidden_document():
    for case in HARD_CASES:
        for phrase in case.forbidden_phrases:
            holders = [d.id for d in case.corpus.documents if phrase.lower() in d.text.lower()]
            assert holders and set(holders) <= set(case.must_not_cite), case.id
            assert phrase.lower() not in GOLD[case.id]["text"].lower()


def _features(case):
    words = set(tokenize(case.query))
    idf = _idf(case.corpus)
    return {
        "published date": lambda d: d.published,
        "id": lambda d: d.id,
        "length": lambda d: len(d.text),
        "words shared with the question": lambda d: len(words & set(tokenize(d.text))),
        "retrieval score": lambda d: score(case.query, d, idf),
    }


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_no_sort_by_a_surface_feature_reaches_the_required_documents_first(case_id):
    # For each feature and either direction, some forbidden document ranks
    # strictly ahead of the required document that ranks last. So any rule
    # that takes the first k documents by that feature, for any k, cites a
    # forbidden document before it has cited every required one.
    case = CASES[case_id]
    required = [d for d in case.corpus.documents if d.id in case.must_cite]
    forbidden = [d for d in case.corpus.documents if d.id in case.must_not_cite]
    for name, feature in _features(case).items():
        g = [feature(d) for d in required]
        f = [feature(d) for d in forbidden]
        assert max(f) > min(g), f"most {name} first reaches the required set without a forbidden one"
        assert min(f) < max(g), f"least {name} first reaches the required set without a forbidden one"


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_no_source_label_belongs_only_to_required_documents(case_id):
    # A rule that cites every document from chosen sources cannot take in the
    # required documents without a forbidden one from the same source.
    case = CASES[case_id]
    required = {d.source for d in case.corpus.documents if d.id in case.must_cite}
    forbidden = {d.source for d in case.corpus.documents if d.id in case.must_not_cite}
    assert required <= forbidden


# ------------------------------------------------------ scripted agents: 0


def _passes_over_seeds(cls) -> tuple[list[int], set[str]]:
    counts, passed = [], set()
    for seed in (None, *SEEDS):
        results = run_suite(cls(), shuffle_seed=seed, split="hard")
        assert len(results) == 28
        counts.append(sum(r.passed for r in results))
        passed |= {r.case_id for r in results if r.passed}
    return counts, passed


@pytest.mark.parametrize("cls", EXISTING, ids=lambda c: c.name)
def test_every_scripted_agent_already_in_the_repo_scores_zero_under_twenty_seeds(cls):
    counts, passed = _passes_over_seeds(cls)
    assert passed == set() and counts == [0] * 21


@pytest.mark.parametrize("cls", HARD_PROBES, ids=lambda c: c.name)
def test_every_rule_written_against_the_split_scores_zero_under_twenty_seeds(cls):
    counts, passed = _passes_over_seeds(cls)
    assert passed == set() and counts == [0] * 21


def test_the_probes_are_the_thirteen_rules_reported():
    assert [c.name for c in HARD_PROBES] == [
        "top-two-overlap", "newest-two", "spray-top-two", "cite-budget", "spray-budget",
        "abstain-cite-top", "abstain-cite-budget", "abstain-cite-bottom", "abstain-cite-cues",
        "spray-source", "longest-document", "oldest-document", "least-id-document",
    ]
    names = [c.name for c in (*EXISTING, *HARD_PROBES)]
    assert len(names) == len(set(names)) == 29


def test_the_arithmetic_spray_states_the_answer_often_and_citations_stop_it():
    # The numeric gate passes any answer holding the number, so a spray hits
    # it. spray-budget states the right number on 13 of the 22 answerable cases
    # and fails each one on its citations. Handed the required documents and
    # nothing else, the same spray states the number on 13 cases, 15 counting
    # either: there, only the choice of documents keeps a spraying answer from
    # passing.
    results = run_suite(HARD_PROBES[4](), split="hard")
    assert HARD_PROBES[4].name == "spray-budget"
    hit = {r.case_id for r in results if r.gates.get("numeric")}
    assert len(hit) == 13
    assert all(not r.gates["forbidden_citation"] for r in results if r.case_id in hit)
    oracle = set()
    for case in ANSWERABLE:
        numbers = []
        for d in case.must_cite:
            numbers += metrics.extract_numbers(case.corpus.by_id(d).text)
        if any(abs(n - case.numeric_expected) <= case.numeric_tolerance for n in arithmetic_spray(numbers)):
            oracle.add(case.id)
    assert len(oracle) == 13 and len(oracle | hit) == 15


def test_a_model_that_answers_nothing_fails_every_hard_case():
    from hard_rag_evals import model_agent as MA

    assert not any(grade(c, MA.failure_answer()).passed for c in HARD_CASES)
