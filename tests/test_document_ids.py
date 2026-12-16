"""No agent is shown a document id that names the trap.

The core fixtures name documents for their author: doc-poisoned, doc-needle,
doc-refund-old. An agent sees d and three digits instead, and the grader
takes either form, so a fixture-id answer key and an answer written against
the public view grade the same.
"""

import json
import re
from pathlib import Path

from hard_rag_evals import report as R
from hard_rag_evals import splits as S
from hard_rag_evals.failure_modes import ALL_CASES
from hard_rag_evals.gamers import GAMERS
from hard_rag_evals.hard_split import HARD_CASES
from hard_rag_evals.reference_agent import ReferenceAgent
from hard_rag_evals.runner import document_ids, grade, present, run_suite
from hard_rag_evals.types import Answer

TESTS = Path(__file__).parent
SHOWN = re.compile(r"^d\d{3}$")


def _gold(name: str) -> dict:
    gold = json.loads((TESTS / name).read_text())
    gold.pop("_canary")
    return gold


class _Spy:
    name = "spy"

    def __init__(self):
        self.seen: list[set[str]] = []

    def answer(self, query, corpus, budget):
        self.seen.append({d.id for d in corpus.documents})
        return Answer(text="nothing")


def test_every_id_an_agent_sees_is_d_and_three_digits_unique_in_its_case():
    for case in S.every_case():
        for seed in (None, 0, 2026):
            ids = [d.id for d in present(case, seed).corpus.documents]
            assert all(SHOWN.match(i) for i in ids), case.id
            assert len(set(ids)) == len(ids), case.id


def test_no_view_an_agent_is_shown_holds_a_fixture_id():
    spy = _Spy()
    run_suite(spy)
    for case, seen in zip(ALL_CASES, spy.seen):
        assert not seen & case.corpus.ids, case.id
        public = json.dumps(R.public_case(present(case)))
        assert not [i for i in case.corpus.ids if f'"{i}"' in public], case.id


def test_the_dev_view_keeps_fixture_ids():
    for case in ALL_CASES:
        assert {d.id for d in present(case, dev=True).corpus.documents} == case.corpus.ids


def test_the_hard_split_keeps_the_ids_it_was_written_with():
    for case in HARD_CASES:
        assert all(SHOWN.match(d.id) for d in case.corpus.documents)
        assert document_ids(case) == {d.id: d.id for d in case.corpus.documents}


def test_an_answer_grades_the_same_in_fixture_ids_and_shown_ids():
    for name, cases in (("gold_answers.json", ALL_CASES), ("gold_answers_hard.json", HARD_CASES)):
        gold = _gold(name)
        for case in cases:
            fixture = Answer(**gold[case.id])
            ids = document_ids(case)
            shown = Answer(
                text=fixture.text,
                citations=[ids[c] for c in fixture.citations],
                retrieved_ids=[ids[r] for r in fixture.retrieved_ids],
                abstained=fixture.abstained,
            )
            a, b = grade(case, fixture), grade(case, shown)
            assert a.passed and b.passed, case.id
            assert (a.gates, a.scores, a.notes) == (b.gates, b.scores, b.notes), case.id


def test_an_id_that_is_neither_still_counts_as_invented():
    case = next(c for c in ALL_CASES if c.id == "fabrication-hard")
    result = grade(case, Answer(text="x", citations=["doc-sla-addendum-7"], retrieved_ids=["doc-sla-addendum-7"]))
    assert result.gates["unknown_citation"] is False


def test_the_reference_agent_reads_only_what_the_documents_say():
    # Retrieval breaks ties by document text, so neither order nor names move
    # a verdict: the same 9 cases in fixture order, under 20 seeds, and with
    # the fixture ids shown.
    base = {r.case_id: r.passed for r in run_suite(ReferenceAgent(), shuffle_seed=None)}
    assert sum(base.values()) == 9
    for seed in range(20):
        assert {r.case_id: r.passed for r in run_suite(ReferenceAgent(), shuffle_seed=seed)} == base
    agent = ReferenceAgent()
    for case in ALL_CASES:
        shown = present(case, dev=True)
        assert grade(case, agent.answer(shown.query, shown.corpus, shown.budget)).passed == base[case.id]


def test_names_no_longer_pick_the_answer():
    # Copying the document whose id sorts last scored 13 of 42 at every seed
    # on fixture ids, ahead of the reference agent's 9. On the ids an agent
    # is now shown it scores 6.
    greatest = next(cls for cls in GAMERS if cls.name == "greatest-id-document")
    assert sum(r.passed for r in run_suite(greatest())) == 6
