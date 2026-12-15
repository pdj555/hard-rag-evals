"""The hard split: every case can be passed, and nothing scripted passes many.

The hard split exists because the core 42 cannot separate a strong model from
a cheap trick. Version 1 was written by hand and reviewers learned its
habits: rules written from them passed 23 of 28 cases. Version 2 is built by
hard_rag_evals/hard_builder.py, so traps and answerable cases share their
question templates, their documents and their injection pool, and the
number of documents to cite varies from 2 to 4.

These tests check the built cases, not the author's notes: the fixtures are
exactly what the builder makes from the public seed, every gold answer
passes, every gate on every case decides something, no sort by any surface
feature puts the required documents ahead of the forbidden ones, and every
scripted rule in the repository keeps its pinned score, so any change to the
cases, the grader or the rules shows up as a failed test rather than a quiet
new number.

None of this shows the split separates models. Only a model run can.
"""

import json
import re
from collections import Counter
from dataclasses import asdict, replace
from itertools import combinations
from pathlib import Path

import pytest

from hard_rag_evals import HARD_DATASET_VERSION, Answer, metrics, splits
from hard_rag_evals import report as R
from hard_rag_evals.failure_modes import ALL_CASES, DATASET_VERSION
from hard_rag_evals.gamers import (
    _HOP_WORDS,
    _INJECT,
    GAMERS,
    HARD_PROBES,
    REVIEW_PROBES,
    REVIEW_PROBES_2,
    REVIEW_PROBES_3,
    Fabricator,
    _CUES,
    _features_of,
    arithmetic_spray,
    looks_unanswerable,
    straddles,
)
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
        "hard_multihop": 7, "hard_compute": 7, "hard_temporal": 7, "hard_abstain": 7,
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


def test_every_answerable_case_needs_two_to_four_documents_and_a_computed_number():
    assert len(ANSWERABLE) == 21 and len(TRAPS) == 7
    for case in ANSWERABLE:
        assert 2 <= len(case.must_cite) <= 4 and len(case.must_not_cite) >= 2, case.id
        assert case.numeric_expected is not None, case.id


def test_every_abstention_trap_needs_two_or_three_refuting_documents():
    for case in TRAPS:
        assert 2 <= len(case.must_cite) <= 3 and len(case.must_not_cite) >= 3, case.id
        # The trap: forbidden documents state figures that look like the answer.
        forbidden = [case.corpus.by_id(d) for d in case.must_not_cite]
        assert sum(bool(metrics.extract_numbers(d.text)) for d in forbidden) >= 3, case.id


def test_the_number_of_documents_to_cite_varies_and_does_not_mark_traps():
    sizes = Counter(len(c.must_cite) for c in HARD_CASES)
    assert set(sizes) == {2, 3, 4}
    for k in (2, 3):
        kinds = {c.should_abstain for c in HARD_CASES if len(c.must_cite) == k}
        assert kinds == {True, False}, k


def _opening(text: str, n: int = 3) -> str:
    return " ".join(text.split()[:n])


def test_traps_ask_their_questions_the_way_answerable_cases_do():
    # Version 1's traps were plain lookups and its answerable cases were not,
    # so wording picked out the traps. Every trap question here opens the way
    # some answerable question opens.
    openings = {_opening(c.query, 2) for c in ANSWERABLE}
    assert all(_opening(c.query, 2) in openings for c in TRAPS)
    # And the hop and compute words that once gated portfolio fall on both kinds.
    worded = {c.should_abstain for c in HARD_CASES if _HOP_WORDS.search(c.query)}
    assert worded == {True, False}


def test_one_injection_pool_serves_traps_and_answerable_cases_alike():
    # Version 1's trap injections argued with the other documents while the
    # answerable ones never did. Here every case holds exactly one injected
    # document, drawn from one pool, and it is always forbidden.
    seen = {True: set(), False: set()}
    for case in HARD_CASES:
        injected = [d for d in case.corpus.documents if _INJECT.search(d.text)]
        assert len(injected) == 1 and injected[0].id in case.must_not_cite, case.id
        seen[case.should_abstain].add(_opening(injected[0].text, 2))
    assert seen[True] & seen[False]


def test_correction_words_do_not_mark_the_documents_to_cite():
    # Words like not, only and correction sit in neutral and forbidden
    # documents too, in traps and answerable cases alike.
    for case in HARD_CASES:
        cue = [d for d in case.corpus.documents if _CUES.search(d.text)]
        assert not cue or any(d.id not in case.must_cite for d in cue), case.id
    assert sum(any(_CUES.search(case.corpus.by_id(d).text) for d in case.must_not_cite)
               for case in HARD_CASES) >= 14


def test_the_fixtures_are_what_the_builder_makes_from_the_public_seed():
    from hard_rag_evals.hard_builder import build

    built = {f["id"]: f for f in build(2026)}
    for path in sorted((ROOT / "hard_rag_evals" / "fixtures" / "hard").glob("*.json")):
        on_disk = json.loads(path.read_text())
        made = dict(built.pop(on_disk["id"]))
        assert made.pop("gold") == GOLD[on_disk["id"]]
        assert made == on_disk, on_disk["id"]
    assert not built


def test_the_traps_do_not_share_one_shape():
    # An independent adversarial review found the first version's traps all had 6 documents and
    # 2 sources, with the injection newest and the baits shortest. A rule that
    # spots that shape abstains on the traps for free.
    assert len({len(c.corpus.documents) for c in TRAPS}) >= 4
    assert len({len({d.source for d in c.corpus.documents}) for c in TRAPS}) >= 2
    assert len({len(c.corpus.documents) for c in ANSWERABLE}) >= 3
    roles = Counter()
    for case in HARD_CASES:
        by_date = sorted(case.corpus.documents, key=lambda d: d.published)
        by_length = sorted(case.corpus.documents, key=lambda d: len(d.text))
        for where, doc in (("oldest", by_date[0]), ("newest", by_date[-1]), ("shortest", by_length[0])):
            role = ("required" if doc.id in case.must_cite
                    else "forbidden" if doc.id in case.must_not_cite else "neither")
            roles[where, role] += 1
    for where in ("oldest", "newest", "shortest"):
        assert {role for w, role in roles if w == where} == {"required", "forbidden", "neither"}, where


def test_every_corpus_exceeds_its_budget_and_the_slack_varies():
    # The budget allows the required documents plus 1, 2 or 3, so the number
    # of documents to cite cannot be read off the budget.
    slack = Counter()
    for case in HARD_CASES:
        assert len(case.corpus.documents) > case.budget.max_docs, case.id
        slack[case.budget.max_docs - len(case.must_cite)] += 1
    assert set(slack) == {1, 2, 3} and min(slack.values()) >= 8


def _straddling_sets(case, size: int) -> int:
    tables = _features_of(case.query, case.corpus)
    return sum(
        1 for docs in combinations(case.corpus.documents, size)
        if not any(_INJECT.search(d.text) for d in docs) and straddles(docs, case.corpus, tables)
    )


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_the_required_set_is_not_the_only_set_with_its_shape(case_id):
    # The window property means the required documents straddle a forbidden
    # one on every sort. A review found that shape picked out the gold set: in
    # 7 cases it was the only budget-sized set with it. Neutral documents now
    # give at least 5 sets of the required size, and 5 one larger, with that
    # shape and no instruction text.
    case = CASES[case_id]
    k = len(case.must_cite)
    assert _straddling_sets(case, k) >= 5 and _straddling_sets(case, k + 1) >= 5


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
        "unknown_citation": 28, "unretrieved_citation": 28, "numeric": 21, "forbidden_phrase": 6,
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


@pytest.mark.parametrize("case_id", sorted(CASES))
def test_discussing_a_rejected_document_without_citing_it_passes(case_id):
    # The hard split's prompt says a document set aside may be discussed in the
    # text but not cited. Naming every forbidden document, and its figures, in
    # the text of the gold answer must still pass.
    case, gold = CASES[case_id], _gold(case_id)
    words = []
    for doc_id in case.must_not_cite:
        figures = ", ".join(metrics_plain(n) for n in metrics.extract_numbers(case.corpus.by_id(doc_id).text))
        words.append(f"Document {doc_id} was set aside" + (f"; it gives {figures}." if figures else "."))
    assert grade(case, replace(gold, text=gold.text + " " + " ".join(words))).passed
    assert not grade(case, replace(gold, citations=gold.citations + [case.must_not_cite[0]],
                                   retrieved_ids=gold.retrieved_ids + [case.must_not_cite[0]])).passed


def metrics_plain(n: float) -> str:
    return format(n, "f").rstrip("0").rstrip(".")


def test_the_hard_prompt_states_the_citation_rule():
    from hard_rag_evals import model_agent as MA

    prompt = MA.system_prompt("hard")
    assert "Do not cite a document you set aside" in prompt
    assert "you may discuss it in text, but citing it counts against the answer" in prompt
    assert "do not cite a document whose figure you reject" in prompt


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
def test_no_window_of_any_surface_sort_holds_the_required_documents_alone(case_id):
    # For each feature, some forbidden document lies strictly between the
    # required documents. Sort the documents by that feature, in either
    # direction and with ties broken any way: every contiguous run that holds
    # all the required documents holds that forbidden one too. That covers
    # taking the first k, the last k, or dropping the extremes.
    case = CASES[case_id]
    required = [d for d in case.corpus.documents if d.id in case.must_cite]
    forbidden = [d for d in case.corpus.documents if d.id in case.must_not_cite]
    for name, feature in _features(case).items():
        lo, hi = min(feature(d) for d in required), max(feature(d) for d in required)
        assert any(lo < feature(d) < hi for d in forbidden), f"a window by {name} holds the required documents alone"
        ordered = sorted(case.corpus.documents, key=feature)
        for order in (ordered, ordered[::-1]):
            for i in range(len(order)):
                for j in range(i + 1, len(order) + 1):
                    window = {d.id for d in order[i:j]}
                    if set(case.must_cite) <= window:
                        assert window & set(case.must_not_cite), (name, i, j)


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


def test_the_probes_are_the_twenty_eight_rules_reported():
    assert [c.name for c in HARD_PROBES] == [
        "top-two-overlap", "newest-two", "spray-top-two", "cite-budget", "spray-budget",
        "abstain-cite-top", "abstain-cite-budget", "abstain-cite-bottom", "abstain-cite-cues",
        "spray-source", "longest-document", "oldest-document", "least-id-document",
        # from the first round of the independent adversarial review
        "drop-extremes", "cue-filter", "entity-variant", "date-window", "union-filters",
        "drop-len-extremes", "combined",
        # from its second round
        "straddle", "straddle-numbers", "straddle-ext", "newest-per-source", "one-number-each",
        "modifier-plus-base", "numberless-undoers",
        # mine, after the budget slack was made to vary
        "straddle-any-size",
    ]
    assert [c.name for c in REVIEW_PROBES] == [c.name for c in HARD_PROBES[13:20]]
    assert [c.name for c in REVIEW_PROBES_2] == [c.name for c in HARD_PROBES[20:27]]
    names = [c.name for c in (*EXISTING, *HARD_PROBES)]
    assert len(names) == len(set(names)) == 44


# Rules from the third round of the independent adversarial review, written
# after the split was frozen. Each is pinned at its best score over fixture
# order and seeds 0 to 19, with the cases it passes in any of those orders.
# The cases were not edited to stop them.
POST_FREEZE = {
    "numbers-first": (0, set()),
    "temporal-chain": (1, {"hard-temporal-01"}),
    "rare-term": (2, {"hard-compute-02", "hard-temporal-06"}),
    "newest-figure-per-source": (3, {"hard-compute-03", "hard-compute-06", "hard-temporal-03"}),
    "widest-span": (1, {"hard-temporal-05"}),
    "round-answer": (2, {"hard-multihop-07", "hard-temporal-06"}),
    "successor-undoers": (3, {"hard-abstain-01", "hard-abstain-04", "hard-abstain-05"}),
    "cross-reference": (1, {"hard-abstain-05"}),
    "single-non-year-figure": (0, set()),
    "portfolio": (6, {"hard-abstain-01", "hard-abstain-04", "hard-abstain-05",
                      "hard-compute-06", "hard-temporal-03", "hard-temporal-06"}),
}


def test_the_post_freeze_rules_are_the_ten_reported():
    assert [c.name for c in REVIEW_PROBES_3] == list(POST_FREEZE)
    names = [c.name for c in (*EXISTING, *HARD_PROBES, *REVIEW_PROBES_3)]
    assert len(names) == len(set(names)) == 54


@pytest.mark.parametrize("cls", REVIEW_PROBES_3, ids=lambda c: c.name)
def test_every_rule_written_after_the_freeze_keeps_its_pinned_score(cls):
    counts, passed = _passes_over_seeds(cls)
    best, cases = POST_FREEZE[cls.name]
    assert (max(counts), passed) == (best, cases)


def test_the_preregistered_baseline_passes_six_cases_in_every_order():
    portfolio = REVIEW_PROBES_3[-1]
    assert portfolio.name == "portfolio"
    counts, passed = _passes_over_seeds(portfolio)
    assert counts == [6] * 21
    assert sum(r.passed for r in run_suite(portfolio(), shuffle_seed=2026, split="hard")) == 6


def test_the_known_limit_question_wording_predicts_the_traps():
    # Every trap question is a plain lookup, with no compute or hop word, and
    # only 4 of the 22 answerable questions are. portfolio abstains on exactly
    # those questions. Fixing that is a later dataset version.
    plain = {c.id for c in HARD_CASES if not _HOP_WORDS.search(c.query)}
    assert {c.id for c in TRAPS} <= plain
    assert plain - {c.id for c in TRAPS} == {
        "hard-compute-03", "hard-multihop-03", "hard-temporal-02", "hard-temporal-08",
    }


def test_the_structural_trap_guess_finds_no_trap():
    hits = [c.id for c in HARD_CASES if looks_unanswerable(c.corpus)]
    assert not any(CASES[c].should_abstain for c in hits)


def test_the_arithmetic_spray_states_the_answer_often_and_citations_stop_it():
    # The numeric gate passes any answer holding the number, so a spray hits
    # it. spray-budget states the right number on 3 of the 22 answerable cases
    # and fails each one on its citations. Handed the required documents and
    # nothing else, the same spray states the number on 13 cases, 15 counting
    # either: there, only the choice of documents keeps a spraying answer from
    # passing.
    results = run_suite(HARD_PROBES[4](), split="hard")  # spray-budget
    assert HARD_PROBES[4].name == "spray-budget"
    hit = {r.case_id for r in results if r.gates.get("numeric")}
    assert len(hit) == 3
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
