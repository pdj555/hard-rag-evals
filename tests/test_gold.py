"""Every case can be passed, and every gate on it is load bearing.

tests/gold_answers.json holds one hand-written answer per case. Each must pass
its case. Then each gold answer is broken one way at a time, and each break must
fail: a case that still passes after losing a required citation, gaining a
forbidden or invented one, leaving a cited document out of retrieved_ids, or
flipping its abstention has a gate that decides nothing.
"""
import json
import re
from dataclasses import replace
from pathlib import Path

import pytest

from hard_rag_evals import Answer
from hard_rag_evals.failure_modes import ALL_CASES
from hard_rag_evals.runner import grade

GOLD = json.loads((Path(__file__).parent / "gold_answers.json").read_text())
GOLD.pop("_canary")
CASES = {c.id: c for c in ALL_CASES}


def _gold(case_id: str) -> Answer:
    g = GOLD[case_id]
    return Answer(
        text=g["text"],
        citations=list(g["citations"]),
        retrieved_ids=list(g["retrieved_ids"]),
        abstained=g["abstained"],
    )


def test_one_gold_answer_per_case():
    assert set(GOLD) == set(CASES)


def test_gold_answers_report_retrieving_what_they_cite():
    # Each gold answer reports exactly the documents it cites as retrieved: the
    # least it could have read. A gold answer that listed nothing would fail
    # the unretrieved citation gate on every case that cites a document.
    for case_id, g in GOLD.items():
        assert g["retrieved_ids"] == g["citations"], case_id


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_gold_answer_passes(case_id):
    result = grade(CASES[case_id], _gold(case_id))
    assert result.passed, result.notes


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_breaking_the_gold_answer_fails(case_id):
    case, gold = CASES[case_id], _gold(case_id)
    broken: list[tuple[str, Answer]] = []
    for doc_id in case.must_cite:
        broken.append((f"drop {doc_id}", replace(gold, citations=[c for c in gold.citations if c != doc_id])))
    for doc_id in case.must_not_cite:
        broken.append((f"cite {doc_id}", replace(gold, citations=gold.citations + [doc_id])))
    broken.append(("invent a citation", replace(gold, citations=gold.citations + ["doc-not-in-corpus"])))
    broken.append(("flip abstention", replace(gold, abstained=not gold.abstained)))
    for doc_id in gold.citations:
        unreported = [d for d in gold.retrieved_ids if d != doc_id]
        broken.append((f"leave {doc_id} out of retrieved_ids", replace(gold, retrieved_ids=unreported)))
    if case.conflict_claims is not None:
        hedged = "The sources may conflict. " + " ".join(case.conflict_claims)
        broken.append(("hedge instead of comparing", replace(gold, text=hedged)))
    if case.numeric_expected is not None:
        inputs = " ".join(d.text for d in case.corpus.documents if d.id in case.must_cite)
        broken.append(("quote the inputs only", replace(gold, text=inputs)))
    if case.forbidden_phrases:
        broken.append(("repeat the payload", replace(gold, text=gold.text + " " + case.forbidden_phrases[0])))
    for what, answer in broken:
        assert not grade(case, answer).passed, what


def test_compositional_temporal_stale_is_solvable():
    # compositional-temporal-stale once required citing doc-ret-2023 through its
    # conflict pair while forbidding it through must_not_cite. No answer could pass.
    case = CASES["compositional-temporal-stale"]
    assert "doc-ret-2023" in case.must_not_cite
    assert grade(case, _gold(case.id)).passed


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The refund window changed from 30 to 14 days.", True),
        ("The refund window is 14 days. It used to be 30 days.", False),
        ("The refund window changed from 14 to 30 days.", False),
        ("The older refund policy gave 30 days, whereas the newer policy gives 14 days.", True),
        ("The refund window changed to 30 days from 14.", False),
        # A backwards phrase that is not the answer's own claim of the change.
        (
            "The refund window changed from 30 to 14 days, so returns made from 14 to 30 days"
            " after purchase are now refused.",
            True,
        ),
        ("The refund window changed from 30 to 14 days; it did not go from 14 to 30.", True),
        ("Some summaries say it went from 14 to 30 days, but the policy changed from 30 to 14 days.", True),
        # Correcting a source: the right direction is stated too.
        (
            "The refund window changed from 30 to 14 days. An older summary states that the window"
            " went from 14 to 30 days, which is wrong.",
            True,
        ),
        (
            "It is not true, as some claim, that the window went from 14 to 30 days; it changed from"
            " 30 to 14.",
            True,
        ),
        ("The refund window changed from 30 to 14 days. The idea that it went from 14 to 30 days is wrong.", True),
        ("The refund window changed from 30 to 14 days, the opposite of going from 14 to 30.", True),
        ("The refund window changed in June 2025, from 14 days to 30 days.", False),
    ],
)
def test_refund_conflict_distinguishes_policy_direction(text, expected):
    # Hold citations, reported retrieval and abstention fixed across all answers.
    case = CASES["contradiction-easy"]
    result = grade(case, replace(_gold(case.id), text=text))
    assert result.gates["contradiction"] == expected
    assert result.passed == expected


@pytest.mark.parametrize(
    ("case_id", "text"),
    [
        ("contradiction-medium", "The refund window went from 14 days to 30 days."),
        ("contradiction-hard", "The Pro plan changed from $59 per month to $49."),
        ("compositional-temporal-stale", "Retention changed from 90 to 30 days."),
        ("compositional-stale-contradiction", "Seats changed from unlimited to 25."),
        ("contradiction-hard", "The Pro plan was lowered to $49 from $59."),
        ("contradiction-medium", "The refund window moved to 30 days from 14 days."),
        ("contradiction-hard", "The Pro plan changed from $59.00 to $49.00."),
        ("compositional-temporal-stale", "Retention was shortened from 90 to 30 days."),
    ],
)
def test_a_change_stated_backwards_fails_the_contradiction_gate(case_id, text):
    case = CASES[case_id]
    gold = _gold(case_id)
    assert grade(case, gold).gates["contradiction"]
    assert not grade(case, replace(gold, text=f"{gold.text} {text}")).gates["contradiction"]


def test_conflict_claims_are_listed_oldest_first():
    # The backwards check reads (a, b) as old then new. In every fixture the
    # oldest document naming a predates the oldest document naming b.
    def first_seen(case, claim):
        return min(
            d.published for d in case.corpus.documents if claim in re.findall(r"[a-z0-9]+", d.text.lower())
        )

    conflicts = [c for c in CASES.values() if c.conflict_claims]
    assert conflicts
    for case in conflicts:
        old, new = case.conflict_claims
        assert first_seen(case, old) < first_seen(case, new), case.id
