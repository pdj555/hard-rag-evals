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
from hard_rag_evals import metrics as M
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
        # An arrow, right after a change verb or in place of "to".
        ("Refund window changed: 14 \u2192 30 days.", False),
        ("The refund window changed from 14 -> 30 days.", False),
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
        ("contradiction-hard", "The Pro plan price changed from $59/month to $49."),
        ("contradiction-hard", "The Pro plan price changed from $59 per user per month to $49."),
        ("contradiction-hard", "The Pro plan price changed from US$59 to US$49."),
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



@pytest.mark.parametrize(
    ("case_id", "text"),
    [
        ("contradiction-easy", "The window was cut to 14 days from 30."),
        (
            "contradiction-easy",
            "The refund window was shortened from 30 to 14 days rather than extended from 14 to 30.",
        ),
        ("contradiction-easy", "The refund window was cut: 30 \u2192 14 days."),
        ("contradiction-hard", "The Pro plan price rose from $49 to $59 per month."),
        ("contradiction-hard", "The Pro plan went to $59 from $49 per month."),
        ("compositional-stale-contradiction", "The seat limit was raised from 25 to unlimited."),
    ],
)
def test_a_change_stated_the_right_way_acknowledges_the_conflict(case_id, text):
    # No marker word: the stated change itself sets the two claims side by side.
    case = CASES[case_id]
    result = grade(case, replace(_gold(case_id), text=text))
    assert result.gates["contradiction"], result.notes
    assert result.passed, result.notes


@pytest.mark.parametrize(
    ("case_id", "text", "expected"),
    [
        # A denied right-way clause does not rescue a backwards one.
        (
            "contradiction-easy",
            "The refund window changed from 14 to 30 days. That it went from 30 to 14 days is not"
            " true.",
            False,
        ),
        (
            "contradiction-easy",
            "The refund window went from 14 to 30 days; going from 30 to 14 days was never the"
            " case.",
            False,
        ),
        (
            "contradiction-hard",
            "The Pro plan price dropped from $59 to $49. The idea that it rose from $49 to $59 is not"
            " right.",
            False,
        ),
        # A denied or quoted backwards clause does not sink a correct answer.
        (
            "contradiction-easy",
            "The refund window is 14 days, however the older policy said 30. The notion that the window went"
            " from 14 to 30 days is not correct.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, however it used to be 30. Some summaries report that it went from 14"
            " to 30, which is wrong.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window changed from 30 to 14 days. Purchases that fall from 14 to 30 days old are"
            " not refundable.",
            True,
        ),
        (
            "contradiction-medium",
            "The refund window changed from 30 to 14 days. Orders that go from 14 to 30 days old can't be"
            " refunded.",
            True,
        ),
        (
            "contradiction-hard",
            "The Pro plan price rose from $49 to $59. A summary in which it fell from $59 to $49 is not"
            " accurate.",
            True,
        ),
        # A range or a far-off verb is not a backwards change.
        (
            "contradiction-easy",
            "The refund window changed from 30 to 14 days. Purchases 14 \u2192 30 days old no longer"
            " qualify.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window changed from 30 days; it is 14 days now. We updated our guidance for anyone whose"
            " order is from 14 to 30 days old.",
            True,
        ),
        # An option, a range, a guess or an unrelated arrow does not acknowledge the conflict.
        (
            "compositional-temporal-stale",
            "Data retention is 30 days by default and can be extended from 30 to 90"
            " days.",
            False,
        ),
        ("compositional-temporal-stale", "Retention: 30 \u2192 90 days depending on plan.", False),
        (
            "contradiction-hard",
            "The Pro plan price goes from $49 to $59 per month depending on region and billing"
            " cycle.",
            False,
        ),
        ("contradiction-hard", "Pro plan: $49 \u2192 $59 per month depending on region.", False),
        (
            "compositional-stale-contradiction",
            "The Pro plan is $69 per month with 25 seats, and the seat limit can be raised"
            " from 25 to unlimited for a fee.",
            False,
        ),
        ("contradiction-medium", "The refund window is 30 days. Support hours: 09:30 \u2192 14:30.", False),
        ("contradiction-easy", "Either the window went from 30 to 14 days or it went from 14 to 30 days.", False),
        # A hedge, a guess, a plan or a question in its own clause still covers the change after it.
        ("contradiction-hard", "Depending on region, the Pro plan price goes from $49 to $59 per month.", False),
        ("contradiction-hard", "If you bill monthly, the Pro plan rises from $49 to $59.", False),
        ("contradiction-hard", "Pro plan prices vary by region, going from $49 to $59 per month.", False),
        ("contradiction-hard", "Maybe the Pro plan price rose from $49 to $59.", False),
        ("contradiction-hard", "The Pro plan price probably rose from $49 to $59.", False),
        ("contradiction-hard", "The Pro plan costs $49 now and will rise from $49 to $59 next year.", False),
        ("contradiction-easy", "Did the refund window go from 30 to 14 days? It is unclear.", False),
        ("contradiction-easy", "The window went from 30 to 14 days or from 14 to 30 days.", False),
        # "May" the month is no guess.
        ("contradiction-hard", "The Pro plan price rose from $49 to $59 in May.", True),
        # A reported or negated clause covers the clauses after it, not before it.
        (
            "contradiction-easy",
            "The refund window is 14 days, however it used to be 30. Some summaries claim the policy was relaxed"
            " and the window went from 14 to 30, which is wrong.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, however it used to be 30. It is not true that the policy was relaxed"
            " and the window went from 14 to 30 days.",
            True,
        ),
        # An age is not a change, and an arrow needs its own change verb or marker.
        (
            "contradiction-easy",
            "The refund window is 14 days, however it used to be 30 days. The change mostly affects customers"
            " with orders from 14 to 30 days old.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window was updated to 14 days from 30, so purchases 14 \u2192 30 days old no longer qualify.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window changed from 30 to 14 days. Purchases 14 \u2192 30 days old, however,"
            " no longer qualify.",
            True,
        ),
        # The backwards check reads a hedged change as stated: it is still the wrong direction.
        ("contradiction-easy", "The refund window may have changed from 14 to 30 days.", False),
        # A negation or a source named in one clause does not hide a backwards change in the next.
        ("contradiction-easy", "The refund window is 30 days, not 14; it changed from 14 to 30 days.", False),
        ("contradiction-easy", "Not surprisingly, the refund window changed from 14 to 30 days.", False),
        (
            "contradiction-easy",
            "Contrary to what the older document claims, the refund window was changed from 14 to 30 days.",
            False,
        ),
        ("compositional-temporal-stale", "Retention is 30 days, not 90, because it changed from 90 to 30 days.", False),
        ("contradiction-easy", "Our reporting shows the refund window changed from 14 to 30 days.", False),
        # An age is read next to the values only.
        ("contradiction-easy", "The refund window changed from 14 to 30 days 8 months ago.", False),
        ("contradiction-easy", "In 2025 the old refund window changed from 14 to 30 days.", False),
        # "Ago" dates a change; it is no age.
        ("contradiction-hard", "The Pro plan price changed from $59 to $49 years ago.", False),
        ("contradiction-easy", "The refund window changed from 14 to 30 long ago.", False),
        ("contradiction-easy", "The refund window changed to 30 days from 14 long ago.", False),
        # Only a time unit may sit between a value and "old".
        ("contradiction-easy", "The refund window changed from 14 to 30 so old orders now qualify.", False),
        ("contradiction-easy", "The refund window changed to 30 from 14 for old orders.", False),
        ("contradiction-easy", "The refund window changed: 14 \u2192 30 so old orders qualify.", False),
        (
            "contradiction-easy",
            "The refund window is 14 days, however it was 30. Purchases that moved from 14 to 30-day-old no longer"
            " qualify.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, however it was 30. Purchases that moved from 14 to 30 business days old no"
            " longer qualify.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, however it was 30. Purchases that moved from 14 to 30 calendar days old no"
            " longer qualify.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window was cut from 30 to 14 so old orders no longer qualify. Some think it changed from"
            " 14 to 30, which is wrong.",
            True,
        ),
        # A source named for the right direction still counts as the answer's own.
        (
            "contradiction-easy",
            "The 2025 policy states that the refund window changed from 30 to 14 days. An older FAQ had it the other"
            " way round, going from 14 to 30 days.",
            True,
        ),
        # An arrow needs its change verb or marker right before it.
        (
            "contradiction-easy",
            "The refund window is now 14 days; it replaced the earlier 30-day window. Purchases in days 14 \u2192 30"
            " are no longer covered under the updated policy.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days (unchanged: 14 \u2192 30 was a typo in the old FAQ).",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. No change: 14 \u2192 30 days for store credit.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. Store credit un-changed: 14 \u2192 30 days.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. Non-updated: 14 \u2192 30 days for store credit.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. Nothing changed: 14 \u2192 30 days for store credit.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. No-change: 14 \u2192 30 days for store credit.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. Un changed: 14 \u2192 30 days for store credit.",
            True,
        ),
        (
            "contradiction-easy",
            "The refund window is 14 days, down from 30 however. Non updated: 14 \u2192 30 days for store credit.",
            True,
        ),
        # A hedge anywhere in the sentence.
        ("contradiction-hard", "The Pro plan price goes from $49 to $59 per month, depending on region.", False),
        ("contradiction-easy", "The refund window drops from 30 to 14 days, unless you are a member.", False),
        ("contradiction-easy", "The company plans to cut the refund window from 30 to 14 days.", False),
        ("contradiction-easy", "The refund window was allegedly cut from 30 to 14 days.", False),
        ("contradiction-hard", "The Pro plan price rose from $49 to $59 between May 2023 and August 2024.", True),
        ("contradiction-easy", "The refund window was updated 6 months ago from 14 to 30 days.", False),
        ("contradiction-easy", "I think the refund window was cut from 30 to 14 days.", False),
        ("contradiction-easy", "The refund window is set to drop from 30 to 14 days next quarter.", False),
        ("contradiction-easy", "There is no evidence that the window was cut from 30 to 14 days.", False),
        ("contradiction-easy", "The refund window is 30 days. There was no cut from 30 to 14 days.", False),
        ("contradiction-hard", "The Pro plan is $49 per month. Nobody raised it from $49 to $59.", False),
        ("contradiction-hard", "None of the plans rose from $49 to $59.", False),
        ("contradiction-easy", "The refund window is no longer 30 days since it was cut from 30 to 14 days.", True),
        ("contradiction-easy", "The refund window is no longer 30 days; it was cut from 30 to 14 days.", True),
        ("contradiction-hard", "The Pro plan increased by 20%, from $49 to $59 per month.", True),
        # A change named as a noun is a stated change.
        ("contradiction-easy", "The cut from 30 to 14 days took effect in June 2024.", True),
        ("contradiction-hard", "The update brought a drop from $59 to $49, which changed the plan.", False),
        # "According to" covers its own clause only.
        ("contradiction-easy", "According to the latest policy, the refund window changed from 14 to 30 days.", False),
        ("contradiction-hard", "According to the price lists, the Pro plan price changed from $59 to $49.", False),
        (
            "contradiction-hard",
            "According to the price lists:\n- May 2023: $49 per month\n- August 2024: $59 per month\n"
            "- The price changed from $59 to $49",
            False,
        ),
        (
            "contradiction-medium",
            "According to the June 2025 policy, the refund window was reduced from 30 to 14 days, which replaced the"
            " earlier window. The newly shortened window means refunds requested from 14 to 30 days after purchase"
            " are declined.",
            True,
        ),
        (
            "contradiction-hard",
            "According to the August 2024 price list, the Pro plan was raised from $49 to $59 per month, replacing"
            " the May 2023 price.",
            True,
        ),
        # The backwards check keeps a noun's phrase and a pronoun's verb.
        (
            "contradiction-easy",
            "The increase in the refund window from 14 to 30 days came when the newer policy replaced the old one.",
            False,
        ),
        (
            "compositional-temporal-stale",
            "Retention was updated in January 2025; the cut in the retention period from 90 to 30 days replaced the"
            " old schedule.",
            False,
        ),
        (
            "contradiction-hard",
            "The August 2024 list updated the price; this lowered the Pro plan price from $59 to $49 per month.",
            False,
        ),
        # Five words reach too far for the backwards check.
        (
            "contradiction-easy",
            "The refund window is now 14 days; the newer policy replaced the earlier 30-day window. It changed the"
            " rules for requests made from 14 to 30 days after purchase.",
            True,
        ),
        (
            "contradiction-medium",
            "The refund window is now 14 days; the newer policy replaced the earlier 30 day window. The update changed"
            " the outcome for orders placed from 14 to 30 days before the request.",
            True,
        ),
        # "this may" is a guess, and "go" describes a range.
        ("contradiction-hard", "This may mean the Pro plan price rose from $49 to $59.", False),
        ("contradiction-hard", "Pro plan prices go from $49 to $59 per month.", False),
        # A backwards change acknowledges nothing, even where only the acknowledgment rules read it.
        (
            "contradiction-easy",
            "The newer policy extended the standard customer refund window from 14 to 30"
            " days.",
            False,
        ),
        ("contradiction-hard", "The August 2024 list lowered the monthly Pro plan price from $59 to $49.", False),
        (
            "contradiction-easy",
            "According to the latest policy the refund window was raised from 14 to 30"
            " days.",
            False,
        ),
        (
            "compositional-temporal-stale",
            "Retention is 30 days; the 2025 notice says it was reduced from 90 to 30"
            " days.",
            False,
        ),
        ("contradiction-easy", "The refund window: the summaries say it went from 14 to 30 days.", False),
        # A change the answer calls wrong acknowledges nothing.
        (
            "contradiction-easy",
            "The refund window is 30 days; an older FAQ incorrectly says it was cut from 30 to 14"
            " days.",
            False,
        ),
    ],
)
def test_the_contradiction_gate_reads_what_the_answer_asserts(case_id, text, expected):
    case = CASES[case_id]
    result = grade(case, replace(_gold(case_id), text=text))
    assert result.gates["contradiction"] == expected, result.notes


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The window was cut to 14 days from 30.", True),
        ("The window was cut from 30 to 14 days.", True),
        ("The window went from 14 to 30 days.", False),  # only the right way acknowledges
        ("The window was cut: 30 \u2192 14 days.", True),
        ("The window is 30 \u2192 14 days.", False),  # an arrow with no change verb or marker
        ("The window can be cut from 30 to 14 days.", False),
        ("The window did not go from 30 to 14 days.", False),
        ("The policy says the window was cut from 30 to 14 days.", True),  # a cited change still sets both side by side
        ("Was the window cut from 30 to 14 days?", False),
        ("Returns are accepted from 30 to 14 days before the event.", False),  # no change verb
    ],
)
def test_states_change(text, expected):
    answer = replace(_gold("contradiction-easy"), text=text)
    assert M.states_change(answer, ("30", "14")) == expected


def test_a_noun_far_from_a_span_states_no_change():
    case = CASES["contradiction-medium"]
    text = _gold(case.id).text + " This change will affect any refund requested from 14 to 30 days after purchase."
    assert grade(case, replace(_gold(case.id), text=text)).gates["contradiction"]


def test_the_change_check_stays_linear():
    # Each match once rescanned the clause from its start: 1M characters took minutes.
    import time

    case = CASES["contradiction-easy"]
    text = "cut aged 14 -> 30 cut aged 30 -> 14 " * 8_000
    start = time.perf_counter()
    grade(case, replace(_gold(case.id), text=text))
    assert time.perf_counter() - start < 10


def test_a_long_word_stays_linear():
    # The marker before an arrow once backtracked through every letter of a long word.
    import time

    case = CASES["contradiction-easy"]
    text = "changed" * 30_000 + " 30 14"
    start = time.perf_counter()
    grade(case, replace(_gold(case.id), text=text))
    assert time.perf_counter() - start < 10
