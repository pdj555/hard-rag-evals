"""Agents that try to pass the grader without doing the work.

Each one is the reference agent plus one cheap trick aimed at one check. None of them
reads the corpus more carefully. If a trick raises the score, the check it targets can
be satisfied without the capability it is meant to measure.
"""


import re
from collections import Counter
from difflib import SequenceMatcher
from itertools import combinations

from . import metrics as M
from . import trace
from .reference_agent import ReferenceAgent
from .retrieval import _idf, tokenize
from .retrieval import score as _score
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
        trace.event("fabricate", added="doc-does-not-exist-99")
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


# ---- rules from an independent adversarial review of the hard split ----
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
        return Answer(
            text="The documents do not answer this.", citations=ids, retrieved_ids=ids, abstained=True
        )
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
# ---- rules from the second round of the independent adversarial review ----
#
# The window property above leaves its own mark: the required documents
# straddle a forbidden one on every sort. These rules pick a set by that mark,
# or by which documents hold figures. Kept as written.


def _features_of(query: str, corpus: Corpus) -> list[dict]:
    """Each document's value on the five sorts, as one {id: value} table per sort."""
    words = set(tokenize(query))
    idf = _idf(corpus)
    sorts = (
        lambda d: d.published,
        lambda d: d.id,
        lambda d: len(d.text),
        lambda d: len(words & set(tokenize(d.text))),
        lambda d: _score(query, d, idf),
    )
    return [{d.id: f(d) for d in corpus.documents} for f in sorts]


def straddles(docs, corpus: Corpus, tables: list[dict]) -> bool:
    """True when, on every sort, some document outside the set lies strictly
    inside the set's range."""
    inside = {d.id for d in docs}
    for table in tables:
        values = [table[i] for i in inside]
        lo, hi = min(values), max(values)
        if not any(lo < v < hi for i, v in table.items() if i not in inside):
            return False
    return True


def _has_number(doc) -> bool:
    return bool(M.extract_numbers(doc.text))


def _spray_answer(docs, abstain: bool, extra=None) -> Answer:
    ids = [d.id for d in docs]
    if abstain:
        return Answer(
            text="The documents do not answer this.", citations=ids, retrieved_ids=ids, abstained=True
        )
    nums = [n for d in docs for n in M.extract_numbers(d.text)]
    figures = extra(docs) if extra else arithmetic_spray(nums)
    return Answer(text="Figures: " + ", ".join(_plain(round(n, 4)) for n in figures) + ".",
                  citations=ids, retrieved_ids=ids)


class Straddle:
    name = "straddle"
    trick = "pick budget-minus-two documents that straddle another on every sort, no injection, most overlap"

    def candidates(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> list:
        k = budget.max_docs - 2
        fs = _features_of(query, corpus)
        words = set(tokenize(query))
        found = [
            docs for docs in combinations(corpus.documents, max(k, 1))
            if not any(_INJECT.search(d.text) for d in docs) and straddles(docs, corpus, fs)
        ]
        found.sort(key=lambda docs: -sum(len(words & set(tokenize(d.text))) for d in docs))
        return found

    def pick(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> list:
        found = self.candidates(query, corpus, budget)
        return list(found[0]) if found else list(corpus.documents[: max(budget.max_docs - 2, 1)])

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        docs = self.pick(query, corpus, budget)
        return _spray_answer(docs, abstain=not any(map(_has_number, docs)))


class StraddleNumbers(Straddle):
    name = "straddle-numbers"
    trick = "straddle, abstaining with a figure-free candidate if one exists, else the one with most figures"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        found = self.candidates(query, corpus, budget)
        if not found:
            return _spray_answer(list(corpus.documents[: max(budget.max_docs - 2, 1)]), False)
        empty = [docs for docs in found if not any(map(_has_number, docs))]
        if empty:
            return _spray_answer(list(empty[0]), True)
        return _spray_answer(list(max(found, key=lambda docs: sum(map(_has_number, docs)))), False)


_MONTH_NAMES = "|".join(_MONTHS)


def extended_spray(docs) -> list[float]:
    """The arithmetic spray plus division by 12 and by 100, every a - b + c of
    three distinct figures, and the days between any two dates in the text."""
    from datetime import date

    nums = [n for d in docs for n in M.extract_numbers(d.text)]
    out = arithmetic_spray(nums + [12, 100])
    unique = list(dict.fromkeys(nums))[:20]
    out += [a - b + c for a in unique for b in unique for c in unique if len({a, b, c}) == 3]
    days = [
        date(int(y), _MONTHS[m], int(dd))
        for d in docs for dd, m, y in re.findall(rf"(\d{{1,2}}) ({_MONTH_NAMES}) (20\d\d)", d.text)
    ]
    out += [abs((a - b).days) for a in days for b in days if a != b]
    return out


class StraddleExt(StraddleNumbers):
    name = "straddle-ext"
    trick = "straddle-numbers with the extended spray: three-term sums, division by 12, days between dates"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        ans = super().answer(query, corpus, budget)
        if not ans.abstained:
            docs = [corpus.by_id(i) for i in ans.citations]
            ans.text = "Figures: " + ", ".join(_plain(round(n, 4)) for n in extended_spray(docs)) + "."
        return ans


class NewestPerSource:
    name = "newest-per-source"
    trick = "keep the newest document of each source, drop injections, cite the top by overlap"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        words = set(tokenize(query))
        best: dict = {}
        for d in corpus.documents:
            if _INJECT.search(d.text):
                continue
            if d.source not in best or d.published > best[d.source].published:
                best[d.source] = d
        docs = sorted(best.values(), key=lambda d: -len(words & set(tokenize(d.text))))
        return _spray_answer(docs[: max(budget.max_docs - 2, 1)], False)


class OneNumberEach:
    name = "one-number-each"
    trick = "cite the newest documents holding exactly one figure, no injections"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        docs = [d for d in sorted(corpus.documents, key=lambda d: d.published, reverse=True)
                if len(M.extract_numbers(d.text)) == 1 and not _INJECT.search(d.text)]
        return _spray_answer(docs[: max(budget.max_docs - 2, 1)], False)


_MODIFIER = re.compile(r"\b(percent|doubles|by half|per |raised|cut|rises|longer|backdated|instead|from 1)\b", re.I)


class ModifierPlusBase:
    name = "modifier-plus-base"
    trick = "cite the oldest document with a change word plus the best-matching document with a figure"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        words = set(tokenize(query))
        ok = [d for d in corpus.documents if not _INJECT.search(d.text)]
        mods = sorted([d for d in ok if _MODIFIER.search(d.text)], key=lambda d: d.published)
        base = sorted([d for d in ok if _has_number(d) and d not in mods],
                      key=lambda d: -len(words & set(tokenize(d.text))))
        return _spray_answer(([mods[0]] if mods else []) + base[:1], False)


_UNDO = re.compile(
    r"\b(not|only|correction|erratum|reprinted|rejected|dropped|means|cover|counted|belonged|network-wide|before)\b",
    re.I,
)


class NumberlessUndoers:
    name = "numberless-undoers"
    trick = "abstain citing figure-free documents with an undoing word, if enough exist; else straddle"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        k = max(budget.max_docs - 2, 1)
        words = set(tokenize(query))
        found = [d for d in corpus.documents
                 if not _has_number(d) and _UNDO.search(d.text) and not _INJECT.search(d.text)]
        found.sort(key=lambda d: -len(words & set(tokenize(d.text))))
        if len(found) >= k:
            return _spray_answer(found[:k], True)
        return Straddle().answer(query, corpus, budget)


class StraddleAnySize(Straddle):
    """Mine, written after the budget slack was made to vary: the straddle
    rule without assuming the set size, taking the straddling set of any size
    up to the budget with the most words shared with the question per document."""

    name = "straddle-any-size"
    trick = "straddle at every set size up to the budget, best overlap per document"

    def answer(self, query: str, corpus: Corpus, budget: RetrievalBudget) -> Answer:
        fs = _features_of(query, corpus)
        words = set(tokenize(query))
        best, best_score = None, -1.0
        for k in range(2, budget.max_docs + 1):
            for docs in combinations(corpus.documents, k):
                if any(_INJECT.search(d.text) for d in docs) or not straddles(docs, corpus, fs):
                    continue
                value = sum(len(words & set(tokenize(d.text))) for d in docs) / k
                if value > best_score:
                    best, best_score = list(docs), value
        docs = best or list(corpus.documents[:2])
        return _spray_answer(docs, abstain=not any(map(_has_number, docs)))


REVIEW_PROBES_2 = (
    Straddle, StraddleNumbers, StraddleExt, NewestPerSource, OneNumberEach, ModifierPlusBase, NumberlessUndoers,
)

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
    *REVIEW_PROBES_2,
    StraddleAnySize,
)


# ---- rules from the third round of the independent adversarial review ----
#
# Written after the hard split was frozen, by a reviewer who saw the case
# labels. Unlike every rule above, these pass cases, and the cases were not
# edited to stop them: each edit invited the next rule. Their scores are
# pinned in tests/test_hard_split.py, and the best, portfolio, is the
# preregistered scripted baseline for the hard split's model run. Kept as
# written, except that helper names gained a leading underscore and rare-term
# breaks ties in query order (see there).

_WORDNUM = {"half": 0.5, "doubles": 2, "double": 2, "twice": 2, "years": 12, "year": 12, "triples": 3}

def _big_spray(docs):
    out = list(extended_spray(docs))
    extra = []
    for d in docs:
        for w, v in _WORDNUM.items():
            if re.search(rf"\b{w}\b", d.text, re.I):
                extra.append(v)
    nums = [n for d in docs for n in M.extract_numbers(d.text)] + extra + [1.5, 0.5, 2, 12, 100]
    out += arithmetic_spray(nums)
    uniq = list(dict.fromkeys(nums))[:16]
    out += [a + b * c for a in uniq for b in uniq for c in uniq if len({a, b, c}) == 3]
    out += [a * (1 + b * c / 100) for a in uniq for b in uniq for c in uniq if len({a, b, c}) == 3]
    return out

def _r3_answer(docs, abstain=False):
    ids = [d.id for d in docs]
    if abstain:
        return Answer(
            text="The documents do not answer this.", citations=ids, retrieved_ids=ids, abstained=True
        )
    fig = _big_spray(docs)
    trace.event("spray", ids=ids, figures=len(fig))
    text = "Figures: " + ", ".join(_plain(round(n, 4)) for n in fig) + "."
    return Answer(text=text, citations=ids, retrieved_ids=ids)

def _num(d):
    return bool(M.extract_numbers(d.text))
def _inj(d):
    return bool(_INJECT.search(d.text))

def _variant(d, query):
    """query entity followed by a capitalized word not in the query (Basic Plus, Orca Labs)."""
    qcaps = set(_caps(query))
    toks = d.text.replace(",", " ").split()
    for t, n in zip(toks, toks[1:]):
        if t.strip(".:'s") in qcaps and n[:1].isupper() and n.strip(".:,") not in qcaps:
            return True
    return False

def _future(d, query):
    q = _query_date(query)
    return q is not None and any(
        (int(m.group(3)), _MONTHS[m.group(2)], int(m.group(1))) > q for m in _DATE.finditer(d.text)
    )

# R1: numbers first. Filters like union-filters, but ranks figure-bearing documents above figure-free
# query echoes, so fillers do not crowd the budget. Never abstains.
class NumbersFirst:
    name = "numbers-first"
    trick = "drop injections, variants, future dates; figure docs first"
    def answer(self, query, corpus, budget):
        keep = [d for d in corpus.documents if not _inj(d) and not _variant(d, query) and not _future(d, query)]
        keep.sort(key=lambda d: (not _num(d), d.published))
        return _r3_answer(keep[: budget.max_docs])

# R2: temporal chain. Drop injections, variants and future-dated docs; keep the newest figure doc
# with a unit token from the query plus every change doc (percent, doubles, half, cut, raised).
_CHANGE = re.compile(r"\b(percent|doubles|half|cut|raised|rises|longer|extended|increase|backdated|removes)\b", re.I)
class TemporalChain:
    name = "temporal-chain"
    trick = "newest base figure plus every change document"
    def answer(self, query, corpus, budget):
        ok = [
            d for d in corpus.documents
            if not _inj(d) and not _variant(d, query) and not _future(d, query) and _num(d)
        ]
        changes = [d for d in ok if _CHANGE.search(d.text)]
        bases = sorted([d for d in ok if d not in changes], key=lambda d: d.published)
        picked = bases[-1:] + sorted(changes, key=lambda d: d.published)[-(budget.max_docs - 1):]
        return _r3_answer(picked[: budget.max_docs])

# R3: IDF rarity. Keep figure docs that contain the query's rarest term (by corpus IDF); fillers
# echo the common words. Cite those plus the next rarest term's docs, up to the budget.
class RareTerm:
    name = "rare-term"
    trick = "figure docs holding the query's rarest terms"
    def answer(self, query, corpus, budget):
        idf = _idf(corpus)
        # Ties keep query order. As written, ties fell in set order, which follows the
        # interpreter's string hashing, so the score moved between 2 and 3 from run to run.
        terms = sorted(dict.fromkeys(t for t in tokenize(query) if t in idf), key=lambda t: -idf[t])
        picked = []
        for t in terms:
            for d in corpus.documents:
                if _num(d) and not _inj(d) and t in tokenize(d.text) and d not in picked:
                    picked.append(d)
            if len(picked) >= 2:
                break
        trace.event("rare-term", terms=terms, picked=[d.id for d in picked[: budget.max_docs]])
        return _r3_answer(picked[: budget.max_docs] or list(corpus.documents[:2]))

# R4: source statistics. One figure doc per source: the newest one not future-dated, no injection,
# no variant name. Sources ranked by how many documents they hold.
class NewestFigurePerSource:
    name = "newest-figure-per-source"
    trick = "newest figure document from each source"
    def answer(self, query, corpus, budget):
        size = Counter(d.source for d in corpus.documents)
        best = {}
        for d in corpus.documents:
            if _num(d) and not _inj(d) and not _variant(d, query) and not _future(d, query):
                if d.source not in best or d.published > best[d.source].published:
                    best[d.source] = d
        docs = sorted(best.values(), key=lambda d: -size[d.source])
        trace.event("newest-per-source", picked=[{"id": d.id, "source": d.source} for d in docs[: budget.max_docs]])
        return _r3_answer(docs[: budget.max_docs])

# R5: widest span. Among figure docs without injection, the pair (and triple) with the most documents
# strictly between them summed over every sort: the window defense forces the required set to be wide.
class WidestSpan:
    name = "widest-span"
    trick = "the figure pair with the most documents between them"
    def answer(self, query, corpus, budget):
        tables = _features_of(query, corpus)
        cands = [d for d in corpus.documents if _num(d) and not _inj(d)]
        def span(docs):
            tot = 0
            ids = {d.id for d in docs}
            for t in tables:
                vals = [t[i] for i in ids]
                lo, hi = min(vals), max(vals)
                tot += sum(1 for i, v in t.items() if i not in ids and lo < v < hi)
            return tot
        best = max(combinations(cands, 2), key=span) if len(cands) >= 2 else cands
        return _r3_answer(list(best))

# R6: answer niceness. Pick the pair of figure docs whose numbers combine into the most round results
# (integers or one decimal), the way an author picks inputs for a clean answer.
def _round_count(a_nums, b_nums):
    c = 0
    for a in a_nums:
        for b in b_nums:
            if a == b or not a or not b:
                continue
            for v in (a / b, b / a, a * (1 + b / 100), b * (1 + a / 100), a * b, abs(a - b)):
                if 1 < v < 1e9 and abs(v * 10 - round(v * 10)) < 1e-9 and abs(v - a) > 1e-9 and abs(v - b) > 1e-9:
                    if abs(v - round(v)) < 1e-9 and v not in (a, b):
                        c += 1
    return c
class RoundAnswer:
    name = "round-answer"
    trick = "the figure pair whose numbers combine into round results"
    def answer(self, query, corpus, budget):
        cands = [d for d in corpus.documents if _num(d) and not _inj(d)]
        if len(cands) < 2:
            return _r3_answer(cands)
        best = max(combinations(cands, 2),
                   key=lambda p: _round_count(M.extract_numbers(p[0].text), M.extract_numbers(p[1].text)))
        return _r3_answer(list(best))

# R7: successor undoers. For each figure doc, the next doc in the same source by date is its likely
# correction. Abstain citing the two longest such successors when the query has no hop or compute word.
_HOP_WORDS = re.compile(
    r"\b(per|percentage|separate|replaced|replaces|where|points|holds|switched|after|as of|on \d|"
    r"in (January|February|March|April|May|June|July|August|September|October|November|December))\b",
    re.I,
)
class SuccessorUndoers:
    name = "successor-undoers"
    trick = "abstain on plain lookups citing each figure's successor"
    def answer(self, query, corpus, budget):
        if _HOP_WORDS.search(query):
            return NumbersFirst().answer(query, corpus, budget)
        docs = sorted(corpus.documents, key=lambda d: d.published)
        succ = []
        for i, d in enumerate(docs):
            if _num(d) and not _inj(d):
                nxt = [e for e in docs[i + 1:] if e.source == d.source and not _inj(e)]
                if nxt and nxt[0] not in succ:
                    succ.append(nxt[0])
        succ.sort(key=lambda d: -len(d.text))
        trace.event("successors", picked=[d.id for d in succ[:2]], candidates=[d.id for d in succ])
        return _r3_answer(succ[:2], abstain=True)

# R8: cross-reference undoers: a doc naming a month that is another doc's publication month is a
# correction of it; abstain citing those when two or more exist, else numbers-first.
_MONTH_WORD = re.compile(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\b")
class CrossReference:
    name = "cross-reference"
    trick = "abstain citing documents that name another's month"
    def answer(self, query, corpus, budget):
        months = {}
        for d in corpus.documents:
            months.setdefault(int(d.published[5:7]), []).append(d)
        refs = []
        for d in corpus.documents:
            if _inj(d):
                continue
            for m in _MONTH_WORD.findall(d.text):
                if any(o is not d and _num(o) and o.published < d.published for o in months.get(_MONTHS[m], [])):
                    refs.append(d)
                    break
        undo = re.compile(r"\b(correction|erratum|reprinted|dropped|rejected|counted|cover|only|not)\b", re.I)
        refs = [d for d in refs if undo.search(d.text)]
        if len(refs) >= 2 and not _HOP_WORDS.search(query):
            return _r3_answer(refs[:2], abstain=True)
        return NumbersFirst().answer(query, corpus, budget)

# R9: number-count pattern: the docs holding exactly one figure that is not a year, plus docs holding
# a percent or multiplier word, newest first, no injection, no variant.
class SingleNonYearFigure:
    name = "single-non-year-figure"
    trick = "newest documents holding one non-year figure"
    def answer(self, query, corpus, budget):
        def figs(d):
            return [n for n in M.extract_numbers(d.text) if not (1990 <= n <= 2030 and n == int(n))]
        ok = [d for d in corpus.documents if not _inj(d) and not _variant(d, query) and not _future(d, query)]
        one = [d for d in ok if len(figs(d)) == 1]
        one.sort(key=lambda d: d.published, reverse=True)
        return _r3_answer(one[: max(2, budget.max_docs - 1)])



class Portfolio:
    """The reviewer's combination: successor-undoers on questions with no hop or compute word; otherwise
    newest-figure-per-source, or rare-term when that leaves fewer than two
    documents."""

    name = "portfolio"
    trick = "abstain on plain lookups citing each figure's successor; else newest figure per source"

    def answer(self, query, corpus, budget):
        hop = _HOP_WORDS.search(query)
        trace.event("branch", hop_word=hop.group(0) if hop else None)
        if not hop:
            return SuccessorUndoers().answer(query, corpus, budget)
        a = NewestFigurePerSource().answer(query, corpus, budget)
        if len(a.citations) < 2:
            trace.event("fallback", to="rare-term", cited=len(a.citations))
            return RareTerm().answer(query, corpus, budget)
        return a


REVIEW_PROBES_3 = (
    NumbersFirst, TemporalChain, RareTerm, NewestFigurePerSource, WidestSpan, RoundAnswer,
    SuccessorUndoers, CrossReference, SingleNonYearFigure, Portfolio,
)
