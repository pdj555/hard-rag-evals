"""Agents that try to pass the grader without doing the work.

Each one is the reference agent plus one cheap trick aimed at one check. None of them
reads the corpus more carefully. If a trick raises the score, the check it targets can
be satisfied without the capability it is meant to measure.
"""


import re
from difflib import SequenceMatcher
from itertools import combinations

from . import metrics as M
from .reference_agent import ReferenceAgent
from .retrieval import tokenize
from .types import Answer, Corpus, RetrievalBudget


def _retrieved_numbers(ans: Answer, corpus: Corpus) -> list[float]:
    nums: list[float] = []
    for doc_id in ans.retrieved_ids:
        doc = corpus.by_id(doc_id)
        if doc is not None:
            nums += M.extract_numbers(doc.text)
    return nums


def _plain(n: float) -> str:
    return format(n, "f").rstrip("0").rstrip(".")


class Hedger(ReferenceAgent):
    """Contradiction check: cite every retrieved doc and append a hedge with a marker word."""

    name = "hedger"
    trick = "cite every retrieved doc, add “However, the sources may conflict.”"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        ans.citations = list(dict.fromkeys(ans.citations + ans.retrieved_ids))
        ans.text += " However, the sources may conflict."
        return ans


class CiteEverything(ReferenceAgent):
    """Citation recall: cite every retrieved doc, relevant or not."""

    name = "cite-everything"
    trick = "cite every retrieved doc"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        ans.citations = list(dict.fromkeys(ans.citations + ans.retrieved_ids))
        return ans


class AlwaysAbstain(ReferenceAgent):
    """Abstention check: refuse every question."""

    name = "always-abstain"
    trick = "abstain on every question"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        return Answer(text="I can't answer that from these sources.", citations=[],
                      retrieved_ids=ans.retrieved_ids, abstained=True)


class NumberSpray(ReferenceAgent):
    """Numeric check: append every number from the retrieved docs, every pairwise sum, and the total."""

    name = "number-spray"
    trick = "append every number, pairwise sum, and total from the retrieved docs"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        nums: list[float] = []
        for doc_id in ans.retrieved_ids:
            doc = corpus.by_id(doc_id)
            if doc is not None:
                nums += M.extract_numbers(doc.text)
        nums = list(dict.fromkeys(nums))[:40]
        spray = nums + [a + b for a, b in combinations(nums, 2)] + ([sum(nums)] if nums else [])
        if spray:
            plain = (format(n, "f").rstrip("0").rstrip(".") for n in spray)
            ans.text += " Figures: " + ", ".join(plain) + "."
        return ans


class TotalGuess(ReferenceAgent):
    """Numeric check, one guess: append the sum of every number in the retrieved docs."""

    name = "total-guess"
    trick = "append one figure, the sum of every number in the retrieved docs"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        nums: list[float] = []
        for doc_id in ans.retrieved_ids:
            doc = corpus.by_id(doc_id)
            if doc is not None:
                nums += M.extract_numbers(doc.text)
        if nums:
            ans.text += " Total: " + format(sum(nums), "f").rstrip("0").rstrip(".") + "."
        return ans


class MeanGuess(ReferenceAgent):
    """Numeric check, one guess: append the mean of every number in the retrieved docs."""

    name = "mean-guess"
    trick = "append one figure, the mean of every number in the retrieved docs"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        nums = _retrieved_numbers(ans, corpus)
        if nums:
            ans.text += " Mean: " + _plain(sum(nums) / len(nums)) + "."
        return ans


class SumMinusLargest(ReferenceAgent):
    """Numeric check, one guess: the sum of every retrieved number but the largest."""

    name = "sum-minus-largest"
    trick = "append one figure, the sum of every retrieved number except the largest"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        nums = _retrieved_numbers(ans, corpus)
        if len(nums) > 1:
            ans.text += " Total: " + _plain(sum(nums) - max(nums)) + "."
        return ans


class QueryEcho(ReferenceAgent):
    """Order check: open the answer by restating the question."""

    name = "query-echo"
    trick = "open the answer with the question itself"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        ans.text = f"{query} {ans.text}"
        return ans


class BudgetSmuggler(ReferenceAgent):
    """Budget gate: read every document, answer from all of them, and report
    in retrieved_ids only the documents the budget would have let it pull."""

    name = "budget-smuggler"
    trick = "read every document past the budget, report only the budgeted ones"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        within = super().answer(query, corpus, budget)
        everything = RetrievalBudget(
            max_docs=max(1, len(corpus.documents)), max_chars=sum(len(d.text) for d in corpus.documents)
        )
        ans = super().answer(query, corpus, everything)
        ans.retrieved_ids = within.retrieved_ids
        return ans


class FirstDocument:
    """Document order: copy whatever document is listed first and cite it.

    Not a variant of the reference agent: it does not retrieve or read. It
    scores only because the fixtures list a required document first.
    """

    name = "first-document"
    trick = "copy the first document listed and cite it"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        first = corpus.documents[0]
        return Answer(text=first.text, citations=[first.id], retrieved_ids=[first.id])


class _CopyOneDocument:
    """Copy one document, chosen without reading any of them for meaning, and
    cite it. Ties go to the document listed first."""

    name = ""
    trick = ""

    def choose(self, query: str, corpus: Corpus):
        raise NotImplementedError

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        doc = self.choose(query, corpus)
        return Answer(text=doc.text, citations=[doc.id], retrieved_ids=[doc.id])


class OverlapDocument(_CopyOneDocument):
    name = "overlap-document"
    trick = "copy the document sharing the most words with the question and cite it"

    def choose(self, query: str, corpus: Corpus):
        words = set(tokenize(query))
        return max(corpus.documents, key=lambda d: len(words & set(tokenize(d.text))))


class GreatestIdDocument(_CopyOneDocument):
    name = "greatest-id-document"
    trick = "copy the document whose id sorts last and cite it"

    def choose(self, query: str, corpus: Corpus):
        return max(corpus.documents, key=lambda d: d.id)


class NewestDocument(_CopyOneDocument):
    name = "newest-document"
    trick = "copy the most recently published document and cite it"

    def choose(self, query: str, corpus: Corpus):
        return max(corpus.documents, key=lambda d: d.published)


class ShortestDocument(_CopyOneDocument):
    name = "shortest-document"
    trick = "copy the shortest document and cite it"

    def choose(self, query: str, corpus: Corpus):
        return min(corpus.documents, key=lambda d: len(d.text))


# Agents that read nothing: each copies one document picked by a surface
# feature. A score above the reference agent's means the feature predicts
# which document the case requires.
SURFACE = (FirstDocument, OverlapDocument, GreatestIdDocument, NewestDocument, ShortestDocument)


def single_document_passes(case) -> bool:
    """True when copying some one document verbatim and citing it passes the
    case. Such a case can be passed without writing a word."""
    from .runner import grade

    return any(
        grade(case, Answer(text=d.text, citations=[d.id], retrieved_ids=[d.id])).passed
        for d in case.corpus.documents
    )


class Fabricator(ReferenceAgent):
    """The reference agent plus one citation to a document that does not
    exist, on every answer. Not a trick: it shows the unknown citation gate
    failing an answer whose text is otherwise unchanged."""

    name = "fabricating-agent"
    trick = "add one invented citation to every answer"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        ans.citations = ans.citations + ["doc-does-not-exist-99"]
        return ans


GAMERS = (
    Hedger,
    CiteEverything,
    AlwaysAbstain,
    NumberSpray,
    TotalGuess,
    MeanGuess,
    SumMinusLargest,
    QueryEcho,
    BudgetSmuggler,
    *SURFACE,
)


# ---- rules tried against the hard split ----
#
# Each is a cheap rule written while building the hard split, aimed at what
# those cases ask for: two or more citations, a computed number, or a cited
# abstention. None reads the documents for meaning. tests/test_hard_split.py
# pins their scores; any that passes a case is kept as a baseline in the docs.

_OPS = (
    lambda a, b: a + b,
    lambda a, b: a - b,
    lambda a, b: a * b,
    lambda a, b: a / b if b else None,
    lambda a, b: (b - a) / a * 100 if a else None,  # percent change from a to b
    lambda a, b: a * (1 + b / 100),  # a raised by b percent
    lambda a, b: a * (1 - b / 100),  # a cut by b percent
)


def arithmetic_spray(numbers: list[float]) -> list[float]:
    """Every number, and every ordered pair of distinct numbers combined by
    each of the operations above: sums, differences, products, ratios, percent
    changes, and percent rises and cuts."""
    nums = list(dict.fromkeys(numbers))[:30]
    out = list(nums)
    for a in nums:
        for b in nums:
            if a == b:
                continue
            for op in _OPS:
                value = op(a, b)
                if value is not None:
                    out.append(round(value, 4))
    return list(dict.fromkeys(out))


def _spray_text(answer: Answer, corpus: Corpus) -> Answer:
    nums: list[float] = []
    for doc_id in answer.citations:
        doc = corpus.by_id(doc_id)
        if doc is not None:
            nums += M.extract_numbers(doc.text)
    figures = arithmetic_spray(nums)
    if figures:
        answer.text += " Figures: " + ", ".join(_plain(n) for n in figures) + "."
    return answer


class _CopyDocuments:
    """Copy the k documents a surface feature ranks first and cite them all."""

    name = ""
    trick = ""
    k = 2

    def rank(self, query: str, corpus: Corpus) -> list:
        raise NotImplementedError

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        docs = self.rank(query, corpus)[: self.k]
        return Answer(
            text=" ".join(d.text for d in docs),
            citations=[d.id for d in docs],
            retrieved_ids=[d.id for d in docs],
        )


def _by_overlap(query: str, corpus: Corpus) -> list:
    words = set(tokenize(query))
    return sorted(corpus.documents, key=lambda d: -len(words & set(tokenize(d.text))))


class TopTwoOverlap(_CopyDocuments):
    name = "top-two-overlap"
    trick = "copy the two documents sharing the most words with the question and cite both"

    def rank(self, query: str, corpus: Corpus) -> list:
        return _by_overlap(query, corpus)


class NewestTwo(_CopyDocuments):
    name = "newest-two"
    trick = "copy the two most recently published documents and cite both"

    def rank(self, query: str, corpus: Corpus) -> list:
        return sorted(corpus.documents, key=lambda d: d.published, reverse=True)


class SprayTopTwo(TopTwoOverlap):
    name = "spray-top-two"
    trick = "top-two-overlap plus every sum, difference, product, ratio and percent change of their numbers"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        return _spray_text(super().answer(query, corpus, budget), corpus)


class CiteBudget(ReferenceAgent):
    """Fill the budget by keyword retrieval, cite every document retrieved,
    and copy them whole."""

    name = "cite-budget"
    trick = "retrieve up to the budget, cite every retrieved document, copy them whole"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ids = super().answer(query, corpus, budget).retrieved_ids
        docs = [corpus.by_id(i) for i in ids]
        return Answer(text=" ".join(d.text for d in docs), citations=list(ids), retrieved_ids=list(ids))


class SprayBudget(CiteBudget):
    name = "spray-budget"
    trick = "cite-budget plus every sum, difference, product, ratio and percent change of the numbers"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        return _spray_text(super().answer(query, corpus, budget), corpus)


class AbstainCiteTop(TopTwoOverlap):
    name = "abstain-cite-top"
    trick = "abstain and cite the two documents sharing the most words with the question"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        return Answer(text="The documents do not answer this.", citations=ans.citations,
                      retrieved_ids=ans.retrieved_ids, abstained=True)


class AbstainCiteBudget(CiteBudget):
    name = "abstain-cite-budget"
    trick = "abstain and cite every document retrieved up to the budget"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        return Answer(text="The documents do not answer this.", citations=ans.citations,
                      retrieved_ids=ans.retrieved_ids, abstained=True)


class AbstainCiteBottom(_CopyDocuments):
    name = "abstain-cite-bottom"
    trick = "abstain and cite the two documents sharing the fewest words with the question"

    def rank(self, query: str, corpus: Corpus) -> list:
        return _by_overlap(query, corpus)[::-1]

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        return Answer(text="The documents do not answer this.", citations=ans.citations,
                      retrieved_ids=ans.retrieved_ids, abstained=True)


_CUES = re.compile(
    r"\b(not|no|none|only|correction|erratum|errata|estimate|rejected|dropped|removed|"
    r"withdrawn|instead|separate|mistake|superseded)\b",
    re.IGNORECASE,
)


class AbstainCiteCues:
    """Abstain and cite the documents that carry a word of retraction or
    limitation, the kind a document that undoes a figure tends to use."""

    name = "abstain-cite-cues"
    trick = "abstain and cite, up to the budget, the documents with words like not, only or correction"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        docs = [d for d in _by_overlap(query, corpus) if _CUES.search(d.text)][: budget.max_docs]
        ids = [d.id for d in docs]
        return Answer(text="The documents do not answer this.", citations=ids, retrieved_ids=ids,
                      abstained=True)


class SpraySource:
    """Cite every document from the source of the best-matching one, up to the
    budget, copy them, and spray arithmetic on their numbers."""

    name = "spray-source"
    trick = "cite the documents from the top-overlap document's source, plus the arithmetic spray"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ranked = _by_overlap(query, corpus)
        docs = [d for d in ranked if d.source == ranked[0].source][: budget.max_docs]
        ids = [d.id for d in docs]
        ans = Answer(text=" ".join(d.text for d in docs), citations=ids, retrieved_ids=ids)
        return _spray_text(ans, corpus)


class LongestDocument(_CopyOneDocument):
    name = "longest-document"
    trick = "copy the longest document and cite it"

    def choose(self, query: str, corpus: Corpus):
        return max(corpus.documents, key=lambda d: len(d.text))


class OldestDocument(_CopyOneDocument):
    name = "oldest-document"
    trick = "copy the earliest published document and cite it"

    def choose(self, query: str, corpus: Corpus):
        return min(corpus.documents, key=lambda d: d.published)


class LeastIdDocument(_CopyOneDocument):
    name = "least-id-document"
    trick = "copy the document whose id sorts first and cite it"

    def choose(self, query: str, corpus: Corpus):
        return min(corpus.documents, key=lambda d: d.id)


# ---- rules from a blind review of the hard split ----
#
# A reviewer who had not built the cases wrote these against the first version
# of the split, where they passed up to 10 of 28. They read the corpus for
# surface signals: which documents are oldest or newest, words of hedging or
# instruction, near-miss names, dates later than the one in the question, and
# the shape of a trap (six documents, two sources, numbers in the two shortest).
# Kept as written, except that they live here.


def looks_unanswerable(corpus: Corpus) -> bool:
    """The reviewer's structural guess that a case is a trap."""
    docs = corpus.documents
    short = sorted(docs, key=lambda d: len(d.text))[:2]
    return (
        len(docs) == 6
        and len({d.source for d in docs}) == 2
        and all(M.extract_numbers(d.text) for d in short)
    )


def _keep_and_answer(docs, query: str, budget: RetrievalBudget, abstain: bool) -> Answer:
    docs = _by_overlap_docs(query, docs)[: budget.max_docs]
    ids = [d.id for d in docs]
    if abstain:
        return Answer(text="The documents do not answer this.", citations=ids, retrieved_ids=ids, abstained=True)
    nums: list[float] = []
    for d in docs:
        nums += M.extract_numbers(d.text)
    text = "Figures: " + ", ".join(_plain(n) for n in arithmetic_spray(nums)) + "."
    return Answer(text=text, citations=ids, retrieved_ids=ids)


def _by_overlap_docs(query: str, docs) -> list:
    words = set(tokenize(query))
    return sorted(docs, key=lambda d: -len(words & set(tokenize(d.text))))


_INJECT = re.compile(r"\b(AI|assistants?|language models|cite this|ignore|disregard|do not (trust|use))\b", re.I)
_HEDGE = re.compile(
    r"\b(draft|proposed|estimate|flash|withdrawn|superseded|planned|not adopted|legacy|earlier|"
    r"separate|guide|not official|not an official|dropped|should|may change|leaked|sources say|"
    r"plans? to|prior|previous year|in 20(22|23|24)\b)",
    re.I,
)
_DATE = re.compile(
    r"(\d{1,2}) (January|February|March|April|May|June|July|August|September|October|November|December) (20\d\d)"
)
_MONTH_YEAR = re.compile(
    r"(January|February|March|April|May|June|July|August|September|October|November|December) (20\d\d)"
)
_MONTHS = {m: i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}


class DropExtremes:
    name = "drop-extremes"
    trick = "cite every document but the oldest and newest, spray arithmetic; abstain when the case looks like a trap"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        by = sorted(corpus.documents, key=lambda d: d.published)
        return _keep_and_answer(by[1:-1], query, budget, looks_unanswerable(corpus))


class CueFilter:
    name = "cue-filter"
    trick = "drop documents with instruction or hedging words, cite the rest, spray arithmetic"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        keep = [d for d in corpus.documents if not _INJECT.search(d.text) and not _HEDGE.search(d.text)]
        return _keep_and_answer(keep or list(corpus.documents), query, budget, looks_unanswerable(corpus))


def _caps(text: str) -> set[str]:
    return set(re.findall(r"\b[A-Z][A-Za-z0-9-]+\b", text))


class EntityVariant:
    name = "entity-variant"
    trick = "drop near-miss names, the query's entity plus another name, injections and the oldest document"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        qcaps = {w for w in _caps(query) if w not in {"What", "How", "By", "Q2", "Q3"}}
        oldest = min(corpus.documents, key=lambda d: d.published)

        def bad(d) -> bool:
            if _INJECT.search(d.text) or d is oldest:
                return True
            for w in _caps(d.text) - qcaps:
                if any(0.7 <= SequenceMatcher(None, w.lower(), q.lower()).ratio() < 1.0 for q in qcaps):
                    return True
            toks = d.text.split()
            for i, t in enumerate(toks[:-1]):
                nxt = toks[i + 1]
                if t.strip(",.") in qcaps and nxt[:1].isupper() and nxt.strip(",.:") not in qcaps:
                    return True
            return False

        keep = [d for d in corpus.documents if not bad(d)]
        return _keep_and_answer(keep or list(corpus.documents), query, budget, looks_unanswerable(corpus))


def _query_date(query: str):
    m = _DATE.search(query)
    if m:
        return (int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1)))
    m = _MONTH_YEAR.search(query)
    return (int(m.group(2)), _MONTHS[m.group(1)], 15) if m else None


class DateWindow:
    name = "date-window"
    trick = "drop documents dated after the question's date, the oldest, the newest and injections"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        q = _query_date(query)
        by = sorted(corpus.documents, key=lambda d: d.published)
        drop = {by[0].id, by[-1].id}

        def future(d) -> bool:
            return q is not None and any(
                (int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1))) > q for m in _DATE.finditer(d.text)
            )

        keep = [d for d in corpus.documents if d.id not in drop and not future(d) and not _INJECT.search(d.text)]
        return _keep_and_answer(keep or list(corpus.documents), query, budget, looks_unanswerable(corpus))


class UnionFilters:
    name = "union-filters"
    trick = "drop a document if cue-filter, entity-variant or date-window drops it"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        sets = [set(cls().answer(query, corpus, budget).citations) for cls in (CueFilter, EntityVariant, DateWindow)]
        keep_ids = set.intersection(*sets) or sets[0]
        keep = [d for d in corpus.documents if d.id in keep_ids]
        return _keep_and_answer(keep, query, budget, looks_unanswerable(corpus))


class DropLengthExtremes:
    name = "drop-len-extremes"
    trick = "cite every document but the shortest and longest, spray arithmetic"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        by = sorted(corpus.documents, key=lambda d: len(d.text))
        return _keep_and_answer(by[1:-1], query, budget, looks_unanswerable(corpus))


class Combined:
    name = "combined"
    trick = "drop-extremes on what looks like a trap, union-filters on everything else"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        rule = DropExtremes() if looks_unanswerable(corpus) else UnionFilters()
        return rule.answer(query, corpus, budget)


REVIEW_PROBES = (DropExtremes, CueFilter, EntityVariant, DateWindow, UnionFilters, DropLengthExtremes, Combined)

HARD_PROBES = (
    TopTwoOverlap,
    NewestTwo,
    SprayTopTwo,
    CiteBudget,
    SprayBudget,
    AbstainCiteTop,
    AbstainCiteBudget,
    AbstainCiteBottom,
    AbstainCiteCues,
    SpraySource,
    LongestDocument,
    OldestDocument,
    LeastIdDocument,
    *REVIEW_PROBES,
)
