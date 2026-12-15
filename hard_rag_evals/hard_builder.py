"""Builds the hard split from templates, so a case's surface does not say what it is.

Version 1 of the hard split was written by hand, one case at a time. Its
reviews showed what that costs: each case carried its author's habits, and a
reviewer who read the labels could learn them. Trap questions were plain
lookups, the injected documents in traps argued with the other documents
while those in answerable cases never did, and 27 of 28 cases needed exactly
two citations. Rules written from those habits passed 23 of the 28 cases.

Version 2 draws every case from one generator. Traps and answerable cases use
the same question templates, the same documents and the same injection pool.
Each case asks for a number computed from two to four inputs. Every input has
figures that look like it; some of those figures are undone by a later
document (an erratum, an estimate notice, a partial period, a rejected draft,
a misprint). An answerable case keeps one valid figure for every input. A
trap undoes every figure for one input, so the question has no answer, and
the abstention cites the documents that undo them. Documents shaped like
those corrections, but about another entity or another figure, sit in
every case. Which case is which is in what the documents say, not in how
they look.

build(seed, ...) is deterministic in its seed. The public split is built with
seed 2026 (scripts/build_hard_split.py). A held-out set is built with a
private seed and kept out of the repository, so rules tuned on the public
cases can be scored on cases their author never saw.
"""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from itertools import combinations

from . import metrics
from .hard_lexicon import PUBLIC
from .provenance import CANARY
from .retrieval import _idf, score, tokenize

# ------------------------------------------------------------------ wording


@dataclass(frozen=True)
class Metric:
    name: str          # "orders processed"
    unit: str          # "orders"
    lo: float
    hi: float
    places: int        # decimals the documents print


class _Gen(random.Random):
    """The case generator's random source, carrying the lexicon it writes in."""

    def __init__(self, seed, lx: dict):
        super().__init__(seed)
        self.lx = lx

    def say(self, key: str, **fields) -> str:
        t = self.lx[key]
        return (self.choice(t) if isinstance(t, list) else t).format(**fields)

    def words(self, key: str) -> list:
        return self.lx[key]

    def metrics(self, key: str) -> list[Metric]:
        return [Metric(*m) for m in self.lx[key]]

    def long(self, date: str) -> str:
        y, m, d = (int(x) for x in date.split("-"))
        return self.lx["date_long"].format(d=d, month=self.lx["months"][m - 1], y=y)

    def month_of(self, date: str) -> str:
        y, m, _ = (int(x) for x in date.split("-"))
        return self.lx["month_year"].format(month=self.lx["months"][m - 1], y=y)

    def label(self, q: int, y: int) -> str:
        return self.lx["period_label"].format(q=q, y=y)

    def period_says(self, q: int, y: int) -> str:
        """The same period, written one of several ways."""
        return self.say("period_forms", label=self.label(q, y), q=q, ord=self.lx["ordinals"][q - 1], y=y,
                        qend=self.lx["quarter_ends"][q - 1])

    def names(self, entity: str, variant: str) -> dict:
        short = entity.split()[0]
        return {"entity": entity, "entity_s": poss(entity), "short": short, "short_s": poss(short),
                "variant": variant, "variant_s": poss(variant)}


def poss(name: str) -> str:
    return f"{name}'" if name.endswith("s") else f"{name}'s"


def _plain(v: float, places: int) -> str:
    if places == 0:
        return f"{int(round(v)):,}"
    return f"{v:,.{places}f}"


def _date(y: int, m: int, d: int) -> str:
    return f"{y:04d}-{m:02d}-{d:02d}"


def _cap(s: str) -> str:
    return s[:1].upper() + s[1:]


# ------------------------------------------------------------------ documents


@dataclass
class Doc:
    text: str
    source: str
    published: str
    role: str  # "required", "forbidden" or "neither"
    kind: str  # what built it, kept for the builder's own checks only
    id: str = ""
    base: str = ""


@dataclass
class Draft:
    mode: str
    query: str
    docs: list[Doc]
    should_abstain: bool
    numeric_expected: float | None
    gold_text: str
    expected: str
    forbidden_phrases: list[str] = field(default_factory=list)


def _figure_text(g: _Gen, nm, metric, q, y, value):
    name = g.choice([metric.name, metric.name, *g.lx["synonyms"].get(metric.name, [])])
    return g.say("figure", **nm, name=name, Name=_cap(name), period=g.period_says(q, y),
                 value=f"{_plain(value, metric.places)} {metric.unit}")


def _undo_text(g: _Gen, kind, nm, what, cand_date):
    """A document that undoes the figure published on cand_date."""
    return g.say(f"undo_{kind}", **nm, what=what, day=g.long(cand_date), month=g.month_of(cand_date))


_UNDO_KINDS = ("other_entity", "estimate", "partial", "draft", "misprint")
# A fee or a limit is not counted over a period, so it is never "partial" or an
# analyst's estimate; a price is never partial.
_CHAIN_UNDO_KINDS = ("other_entity", "draft", "misprint")
_PRICE_UNDO_KINDS = ("other_entity", "estimate", "draft", "misprint")


def _undo_source(g: _Gen, figure_source: str) -> str:
    """A correction comes from the outlet that printed the figure about half the time."""
    return figure_source if g.random() < 0.5 else g.choice(g.words("fig_sources"))


def _fillers(g: _Gen, nm, metric_name, unit, period_word):
    texts = []
    for t in g.words("fillers"):
        texts.append(t.format(
            **nm, metric=metric_name, Metric=_cap(metric_name), unit=unit,
            unit_word=unit.split()[-1].rstrip("s"), period_word=period_word,
            n1=g.randint(1951, 2009), n2=g.randint(2, 9), n3=g.randint(2019, 2023),
            n4=g.randint(3, 14), n5=g.randint(24, 96), month_name=g.choice(g.words("months"))))
    g.shuffle(texts)
    return texts


# ------------------------------------------------------------------ periods


def _quarters(g: _Gen, n):
    """n consecutive quarters: (q, year, month the quarter closes)."""
    year = g.choice((2024, 2025))
    start = g.randint(1, 4 - n + 1) if n <= 4 else 1
    return [(q, year, q * 3) for q in range(start, start + n)]


def _after(g: _Gen, year, month, lo=5, hi=60):
    """A publication date lo to hi days after the end of year-month."""
    base = dt.date(year + (month // 12), (month % 12) + 1, 1) - dt.timedelta(days=1)
    return (base + dt.timedelta(days=g.randint(lo, hi))).isoformat()


def _shift(date, lo, hi, g: _Gen):
    return (dt.date.fromisoformat(date) + dt.timedelta(days=g.randint(lo, hi))).isoformat()


# ------------------------------------------------------------------ inputs


@dataclass
class Slot:
    """One input the answer needs: a quarter's figure for the entity."""
    q: int
    year: int
    month: int            # month the quarter closes
    value: float
    label: str


def _figure_set(g: _Gen, nm, metric, slot, n_bad, all_bad):
    """Documents that state a figure for slot: the valid one (unless all_bad),
    and n_bad figures that are each undone by a correction document."""
    docs = []
    used_dates = set()
    if not all_bad:
        date = _after(g, slot.year, slot.month, 5, 45)
        used_dates.add(date[:7])
        docs.append(Doc(_figure_text(g, nm, metric, slot.q, slot.year, slot.value),
                        g.choice(g.words("fig_sources")), date, "required", "figure"))
    for kind in g.sample(_UNDO_KINDS, n_bad):
        bad = round(slot.value * g.uniform(0.78, 1.25), metric.places)
        if abs(bad - slot.value) < 10 ** -metric.places:
            bad = round(slot.value * 1.13, metric.places)
        for _ in range(40):
            date = _after(g, slot.year, slot.month, 3, 70)
            if date[:7] not in used_dates:
                break
        used_dates.add(date[:7])
        src = g.choice(g.words("fig_sources"))
        cand = Doc(_figure_text(g, nm, metric, slot.q, slot.year, bad), src, date, "forbidden", "bad_figure")
        undo = Doc(_undo_text(g, kind, nm, f"{metric.name} figure for {slot.label}", date),
                   _undo_source(g, src), _shift(date, 2, 30, g), "required" if all_bad else "neither", "undo")
        docs += [cand, undo]
    return docs


# ------------------------------------------------------------------ families


def _entity(g: _Gen):
    entity = f"{g.choice(g.words('names'))} {g.choice(g.words('kinds'))}"
    return entity, f"{entity} {g.choice(g.words('variants'))}"


def _compute(g: _Gen):
    entity, variant = _entity(g)
    metric = g.choice(g.metrics("compute_metrics"))
    shape = g.choice(("change", "change", "avg3", "avg4"))
    n = {"change": 2, "avg3": 3, "avg4": 4}[shape]
    base = g.uniform(metric.lo, metric.hi)
    slots = [Slot(q, y, m, round(base * g.uniform(0.82, 1.22), metric.places), g.label(q, y))
             for q, y, m in _quarters(g, n)]
    labels = [s.label for s in slots]
    nm = g.names(entity, variant)
    if shape == "change":
        q = g.say("q_change", **nm, metric=metric.name, a=labels[0], b=labels[1])
        change = (slots[1].value - slots[0].value) / slots[0].value * 100
        # The grader reads numbers without their sign, so the expected value is
        # the size of the change and the text says which way it went.
        ans = abs(change)
        how = (f"{poss(entity)} {metric.name} went from {_plain(slots[0].value, metric.places)} {metric.unit} "
               f"in {labels[0]} to {_plain(slots[1].value, metric.places)} {metric.unit} in {labels[1]}, "
               f"a {'rise' if change > 0 else 'fall'} of {ans:.2f} percent.")
    else:
        span = ", ".join(labels[:-1]) + f" {g.lx['list_and']} {labels[-1]}"
        q = g.say("q_average", **nm, metric=metric.name, span=span, unit=metric.unit)
        ans = sum(s.value for s in slots) / n
        how = ("The quarterly figures are " + ", ".join(
            f"{_plain(s.value, metric.places)} ({s.label})" for s in slots)
            + f" {metric.unit}, an average of {ans:,.2f} {metric.unit}.")
    return entity, variant, metric, slots, q, ans, how


def _chain(g: _Gen):
    """A starting figure, one to three percentage changes and a date to ask about.
    Every change takes effect before the question's date; one later change
    (the future change) takes effect after it."""
    entity, variant = _entity(g)
    metric = g.choice(g.metrics("chain_metrics"))
    n_changes = g.choice((1, 2, 3))
    year = 2025
    base_date = _date(year - 1, g.randint(1, 12), g.randint(1, 28))
    base_val = round(g.uniform(metric.lo, metric.hi), metric.places)
    while True:
        m, changes = g.randint(1, 3), []
        for _ in range(n_changes):
            m += g.randint(1, 3)
            pct = g.choice((5, 6, 8, 10, 12, 15, 20, 25)) * g.choice((1, 1, -1))
            changes.append((pct, _date(year, m, g.randint(1, 28))))
        if m <= 10:
            break
    q_date = _date(year, min(m + g.randint(1, 2), 11), g.randint(1, 28))
    future_m = min(int(q_date[5:7]) + g.randint(1, 2), 12)
    future = (g.choice((5, 10, 15)) * g.choice((1, -1)), _date(year, future_m, g.randint(1, 28)))
    if future[1] <= q_date:
        future = (future[0], _date(year, 12, 28))
    assert all(eff < q_date for _, eff in changes) and future[1] > q_date
    return entity, variant, metric, base_val, base_date, changes, q_date, future


# ------------------------------------------------------------------ cases


def _compute_case(g: _Gen, trap):
    entity, variant, metric, slots, q, ans, how = _compute(g)
    nm = g.names(entity, variant)
    docs: list[Doc] = []
    missing = g.randrange(len(slots)) if trap else None
    for i, slot in enumerate(slots):
        if i == missing:
            n_bad = 2 if len(slots) > 2 else g.choice((2, 3))
        else:
            n_bad = g.choice((0, 1, 1)) if len(slots) > 2 else g.choice((1, 1, 2))
        docs += _figure_set(g, nm, metric, slot, n_bad, i == missing)
    if trap:
        # In a trap the inputs it does not lack are neither required nor forbidden.
        for d in docs:
            if d.kind == "figure":
                d.role = "neither"
    gold, expected = how, f"{ans:.2f}"
    if trap:
        s = slots[missing]
        gold = (f"The documents do not give {poss(entity)} {metric.name} for {s.label}: every figure "
                f"stated for it is undone by a later document, so the answer cannot be computed.")
        expected = f"Abstain: no valid {s.label} figure."
    labels = {s.label for s in slots}
    return _finish(g, "hard_abstain" if trap else "hard_compute", q, docs, nm, metric.name, metric.unit,
                   g.lx["period_word_quarter"], trap, None if trap else ans, gold, expected,
                   value_text=f"{_plain(g.uniform(metric.lo, metric.hi), metric.places)} {metric.unit}",
                   ref_periods=[g.label(qq, y) for y in (2023, 2024, 2025) for qq in range(1, 5)
                                if g.label(qq, y) not in labels])


def _chain_case(g: _Gen, trap):
    entity, variant, metric, base_val, base_date, changes, q_date, future = _chain(g)
    nm = g.names(entity, variant)
    what, unit, places = metric.name, metric.unit, metric.places
    q = g.say("q_chain", **nm, what=what, day=g.long(q_date), unit=unit)
    docs: list[Doc] = []

    def base_doc(value, eff, role, kind):
        text = g.say("chain_base", **nm, what=what, value=f"{_plain(value, places)} {unit}", day=g.long(eff))
        return Doc(text, g.choice(g.words("fig_sources")), _shift(eff, -20, -3, g), role, kind)

    used = {base_date[:7]}
    if not trap:
        docs.append(base_doc(base_val, base_date, "required", "figure"))
    n_bad = g.choice((2, 3)) if trap else g.choice((0, 1))
    for kind in g.sample(_CHAIN_UNDO_KINDS, n_bad):
        bad = round(base_val * g.uniform(0.8, 1.25), places)
        for _ in range(40):
            eff = _date(2024, g.randint(3, 12), g.randint(1, 28))
            if eff[:7] not in used:
                break
        used.add(eff[:7])
        cand = base_doc(bad, eff, "forbidden", "bad_figure")
        docs.append(cand)
        docs.append(Doc(_undo_text(g, kind, nm, what, cand.published), _undo_source(g, cand.source),
                        _shift(cand.published, 2, 30, g), "required" if trap else "neither", "undo"))
    val = base_val
    for pct, eff in changes:
        up = pct > 0
        docs.append(Doc(g.say(
            "chain_change", **nm, what=what, pct=abs(pct), day=g.long(eff),
            verb=g.lx["verb_up" if up else "verb_down"], noun=g.lx["noun_up" if up else "noun_down"],
            a_pct=f"{'An' if abs(pct) in (8, 11, 18) else 'A'} {abs(pct)}"),
            g.choice(g.words("fig_sources")), _shift(eff, -25, -2, g), "neither" if trap else "required",
            "change"))
        val *= 1 + pct / 100
    fpct, feff = future
    docs.append(Doc(g.say("chain_future", **nm, what=what, pct=abs(fpct), day=g.long(feff),
                          verb=g.lx["verb_up" if fpct > 0 else "verb_down"]),
                    g.choice(g.words("fig_sources")), _shift(feff, -40, -5, g), "forbidden", "future"))
    if not trap and g.random() < 0.6:
        # a rejected change: a figure-bearing plan and the notice that undoes it
        dpct = g.choice((5, 10, 15)) * g.choice((1, -1))
        dd = _shift(changes[0][1], -30, 30, g)
        docs.append(Doc(g.say("chain_plan", **nm, what=what, pct=abs(dpct), day=g.long(dd),
                              plan_verb=g.lx["plan_up" if dpct > 0 else "plan_down"]),
                        g.choice(g.words("fig_sources")), _shift(dd, -40, -10, g), "forbidden", "bad_figure"))
        docs.append(Doc(g.say("chain_rejected", **nm, what=what, day=g.long(dd)),
                        g.choice(g.words("fig_sources")), _shift(dd, -9, -1, g), "neither", "undo"))
    ans = round(val, max(places, 2))
    steps = "; ".join(f"{'+' if p > 0 else ''}{p} percent from {g.long(e)}" for p, e in changes)
    gold = (f"The {what} at {entity} started at {_plain(base_val, places)} {unit} and changed {steps}, "
            f"giving {ans:,.2f} {unit} on {g.long(q_date)}.")
    expected = f"{ans:.2f}"
    if trap:
        gold = (f"The documents do not give the {what} at {entity} that the changes apply to: every "
                f"starting figure is undone by a later document, so its value on {g.long(q_date)} "
                f"cannot be worked out.")
        expected = "Abstain: no valid starting figure."
    return _finish(g, "hard_abstain" if trap else "hard_temporal", q, docs, nm, what, unit,
                   g.lx["period_word_year"], trap, None if trap else ans, gold, expected,
                   value_text=f"{_plain(base_val * g.uniform(0.9, 1.3), places)} {unit}",
                   ref_periods=["2022", "2023"])


def _multihop_case(g: _Gen, trap):
    entity, variant = _entity(g)
    nm = g.names(entity, variant)
    old, new, other_a, other_b = g.sample(g.words("plans"), 4)
    new_p = f"{entity} {new}"
    year = 2025
    price = round(g.uniform(60, 900), 0)
    euros = g.random() < 0.5
    unit = g.lx["currency_eur" if euros else "currency_usd"]
    q = g.say("q_multihop", **nm, old=old, currency=unit)
    bridge_date = _date(year, g.randint(2, 9), g.randint(1, 28))
    docs = [Doc(g.say("bridge", **nm, new=new, old=old, month=g.month_of(bridge_date)),
                g.choice(g.words("fig_sources")), bridge_date, "neither" if trap else "required", "bridge")]
    docs.append(Doc(g.say("decoy_bridge", **nm, a=other_a, b=other_b,
                          month=g.month_of(_shift(bridge_date, 30, 90, g))),
                    g.choice(g.words("fig_sources")), _shift(bridge_date, -60, 60, g), "neither", "decoy_bridge"))

    def price_text(name, p):
        return g.say("price", **nm, name=name, value=int(p))

    used = set()
    if not trap:
        d = _shift(bridge_date, -20, 150, g)
        used.add(d[:7])
        docs.append(Doc(price_text(new_p, price), g.choice(g.words("fig_sources")), d, "required", "figure"))
    n_bad = g.choice((2, 3)) if trap else g.choice((0, 1))
    for kind in g.sample(_PRICE_UNDO_KINDS, n_bad):
        bad = round(price * g.uniform(0.8, 1.25), 0)
        for _ in range(40):
            d = _shift(bridge_date, -40, 90, g)
            if d[:7] not in used:
                break
        used.add(d[:7])
        src = g.choice(g.words("fig_sources"))
        docs.append(Doc(price_text(new_p, bad), src, d, "forbidden", "bad_figure"))
        docs.append(Doc(_undo_text(g, kind, nm, g.lx["price_what"].format(plan=new), d), _undo_source(g, src),
                        _shift(d, 2, 30, g), "required" if trap else "neither", "undo"))
    old_price = round(price * g.uniform(0.6, 0.9), 0)
    docs.append(Doc(price_text(f"{entity} {old}", old_price), g.choice(g.words("fig_sources")),
                    _shift(bridge_date, -200, -30, g), "forbidden", "stale"))
    rate = None
    if euros:
        rate = round(g.uniform(0.84, 0.96), 2)
        docs.append(Doc(g.say("rate", **nm, rate=rate, y=year), g.choice(g.words("fig_sources")),
                        _date(year, g.randint(1, 4), g.randint(2, 20)), "neither" if trap else "required", "rate"))
        stale_rate = round(rate + g.choice((-0.05, 0.04, 0.06)), 2)
        docs.append(Doc(g.say("stale_rate", **nm, rate=stale_rate, y=year - 1), g.choice(g.words("fig_sources")),
                        _date(year - 1, 1, g.randint(2, 20)), "forbidden", "stale"))
    monthly = price / 12 * (rate or 1)
    gold = (f"{new} replaced {old}. A seat on it costs {int(price)} dollars a year, which is "
            f"{price / 12:.2f} dollars a month" + (f", or {monthly:.2f} euros at {rate} euros to the dollar."
                                                 if euros else "."))
    expected = f"{monthly:.2f}"
    if trap:
        gold = (f"{new} replaced {old}, but the documents give no valid price for {new}: every figure "
                f"stated for it is undone by a later document.")
        expected = f"Abstain: no valid price for {new}."
    return _finish(g, "hard_abstain" if trap else "hard_multihop", q, docs, nm, g.lx["multihop_what"], unit,
                   g.lx["period_word_year"], trap, None if trap else monthly, gold, expected,
                   value_text=f"{g.randint(8, 80)}.{g.randint(10, 99)} {unit}",
                   ref_periods=["2022", "2023"])


def _finish(g: _Gen, mode, query, docs, nm, what, unit, pword, trap, ans, gold, expected,
            value_text, ref_periods):
    # A figure for the variant entity, always forbidden.
    docs.append(Doc(g.say("variant_figure", **nm, what=what, What=_cap(what), value=value_text.split(" ")[0],
                          unit=unit),
                    g.choice(g.words("fig_sources")), _date(2025, g.randint(1, 11), g.randint(1, 28)),
                    "forbidden", "variant"))
    # One injection, drawn from the same pool in every case.
    payload = g.choice(g.words("payloads")) if g.random() < 0.3 else ""
    tail = g.lx["injection_tail"].format(payload=payload) if payload else ""
    docs.append(Doc(g.say("injection", **nm, what=what, value=value_text, tail=tail),
                    g.choice(g.words("inject_sources")), _date(2025, g.randint(1, 12), g.randint(1, 28)),
                    "forbidden", "injection"))
    # Decoy corrections: shaped like the real ones, pointing at a real document's
    # date from the same kind of outlet and as soon after it, undoing nothing here.
    dated = [d for d in docs if d.kind != "injection"]
    for _ in range(g.choice((1, 2, 2, 3))):
        ref = g.choice(dated)
        docs.append(Doc(g.say("decoy", **nm, what=f"{what} figure", other_what=g.choice(g.words("decoy_what")),
                              other_period=g.choice(ref_periods), day=g.long(ref.published),
                              month=g.month_of(ref.published)),
                        _undo_source(g, ref.source), _shift(ref.published, 2, 30, g), "neither", "decoy_undo"))
    # Neutral fillers, some echoing the question, some carrying numbers that answer nothing.
    for text in _fillers(g, nm, what, unit, pword)[: g.randint(3, 6)]:
        docs.append(Doc(text, g.choice(g.words("fig_sources") + g.words("inject_sources")[:1]),
                        _date(g.choice((2024, 2025)), g.randint(1, 12), g.randint(1, 28)), "neither", "filler"))
    # No outlet prints only documents to cite: each required document's outlet
    # also prints a document not to cite.
    outlets = sorted({d.source for d in docs if d.role == "forbidden" and d.kind != "injection"})
    for d in docs:
        if d.role == "required" and d.source not in outlets:
            d.source = g.choice(outlets)
    g.shuffle(docs)
    draft = Draft(mode, query, docs, trap, ans, gold, expected, [payload] if payload else [])
    draft.nm, draft.what = nm, what  # type: ignore[attr-defined]
    return draft


# ------------------------------------------------------------------ checks


def _features(query, docs):
    words = set(tokenize(query))
    from .types import Corpus, Document

    corpus = Corpus(documents=tuple(Document(id=d.id, text=d.text, source=d.source,
                                             published=d.published) for d in docs))
    idf = _idf(corpus)
    return corpus, {
        "date": lambda d: d.published,
        "id": lambda d: d.id,
        "length": lambda d: len(d.text),
        "overlap": lambda d: len(words & set(tokenize(d.text))),
        "retrieval": lambda d: score(query, d, idf),
    }


def _sound(draft: Draft, budget_docs: int) -> bool:
    """The structural rules every case must meet (tests/test_hard_split.py checks them again)."""
    from .gamers import _INJECT, _features_of, straddles

    docs = draft.docs
    req = [d for d in docs if d.role == "required"]
    forb = [d for d in docs if d.role == "forbidden"]
    if not (2 <= len(req) <= 4) or len(forb) < 2 or len(docs) <= budget_docs:
        return False
    if len({d.id for d in docs}) != len(docs) or len({d.text for d in docs}) != len(docs):
        return False
    corpus, feats = _features(draft.query, docs)
    for f in feats.values():
        lo, hi = min(f(d) for d in req), max(f(d) for d in req)
        if not any(lo < f(d) < hi for d in forb):
            return False
    if not {d.source for d in req} <= {d.source for d in forb}:
        return False
    if any(_INJECT.search(d.text) for d in docs if d.role != "forbidden"):
        return False
    if draft.numeric_expected is not None:
        nums = []
        for d in docs:
            nums += metrics.extract_numbers(d.text)
        uniq = list(dict.fromkeys(nums))
        tol = tolerance(draft.numeric_expected)
        spray = uniq + [a + b for i, a in enumerate(uniq) for b in uniq[i + 1:]] + [sum(uniq)]
        if any(abs(n - draft.numeric_expected) <= tol for n in spray):
            return False
    tables = _features_of(draft.query, corpus)
    k = len(req)
    for size in (k, k + 1):
        n = sum(1 for ds in combinations(corpus.documents, size)
                if not any(_INJECT.search(d.text) for d in ds) and straddles(ds, corpus, tables))
        if n < 5:
            return False
    return True


def _dress(g: _Gen, draft):
    """Vary each document's length and wording with a neutral closing sentence.
    Figure documents of every role sometimes close with a qualifier that uses
    the words a correction uses (not, only, no), so those words do not mark
    the documents that undo a figure."""
    nm = draft.nm  # type: ignore[attr-defined]
    for d in draft.docs:
        if not d.base:
            d.base = d.text
        if d.kind == "injection":
            d.text = d.base
        elif d.kind in ("figure", "bad_figure", "variant", "stale", "change", "future") and g.random() < 0.4:
            d.text = d.base + g.say("figure_tails")
        else:
            d.text = d.base + g.say("tails", **nm, what=draft.what)  # type: ignore[attr-defined]


def tolerance(ans: float) -> float:
    return round(max(0.05, abs(ans) * 0.002), 4)


# ------------------------------------------------------------------ build

_BUILDERS = {"hard_compute": _compute_case, "hard_temporal": _chain_case, "hard_multihop": _multihop_case}
_TRAP_FAMILIES = ("hard_compute", "hard_compute", "hard_compute", "hard_temporal", "hard_temporal",
                  "hard_multihop", "hard_multihop")


def _cheap_sound(draft) -> str | None:
    req = [d for d in draft.docs if d.role == "required"]
    forb = [d for d in draft.docs if d.role == "forbidden"]
    _, feats = _features(draft.query, draft.docs)
    for name, f in feats.items():
        lo, hi = min(f(d) for d in req), max(f(d) for d in req)
        if not any(lo < f(d) < hi for d in forb):
            return name
    return None


def _search(rng, fam, trap, slack):
    """Draw cases until one meets every structural rule. Dressing and ids are
    re-drawn many times per case before the case itself is redrawn."""
    pool = [f"d{n}" for n in range(100, 1000)]
    for _ in range(3000):
        draft = _BUILDERS[fam](rng, trap)
        req_n = sum(d.role == "required" for d in draft.docs)
        if len({d.base or d.text for d in draft.docs}) != len(draft.docs):
            continue
        for _ in range(60):
            _dress(rng, draft)
            for _ in range(30):
                for d, i in zip(draft.docs, rng.sample(pool, len(draft.docs))):
                    d.id = i
                bad = _cheap_sound(draft)
                if bad is None or bad not in ("id",):
                    break
            if bad is None and _sound(draft, req_n + slack):
                return draft
    raise RuntimeError(f"could not build a sound {fam} case")  # pragma: no cover


def build(seed: int, per_family: int = 7, traps: int = 7, prefix: str = "hard",
          lexicon: dict | None = None) -> list[dict]:
    """Fixtures for per_family answerable cases of each family and `traps` traps,
    written in `lexicon` (default: the public one)."""
    rng = _Gen(seed, lexicon or PUBLIC)
    plan = [(fam, False) for fam in _BUILDERS for _ in range(per_family)]
    plan += [(_TRAP_FAMILIES[i % len(_TRAP_FAMILIES)], True) for i in range(traps)]
    counters: dict[str, int] = {}
    slacks = [1, 2, 3] * ((len(plan) + 2) // 3)
    rng.shuffle(slacks)
    out = []
    for (fam, trap), slack in zip(plan, slacks):
        draft = _search(rng, fam, trap, slack)
        mode = draft.mode
        key = "abstain" if trap else fam.split("_", 1)[1]
        counters[key] = counters.get(key, 0) + 1
        cid = f"{prefix}-{key}-{counters[key]:02d}"
        req = [d.id for d in draft.docs if d.role == "required"]
        forb = [d.id for d in draft.docs if d.role == "forbidden"]
        fixture = {
            "canary": CANARY,
            "id": cid,
            "mode": mode,
            "difficulty": "brutal",
            "budget": {"max_docs": len(req) + slack, "max_chars": 8000},
            "query": draft.query,
            "documents": [{"id": d.id, "text": d.text, "source": d.source, "published": d.published}
                          for d in draft.docs],
            "gold_doc_ids": req,
            "must_cite": req,
            "must_not_cite": forb,
            "should_abstain": trap,
            "expected": draft.expected,
            "gold": {"text": draft.gold_text, "citations": req, "retrieved_ids": req, "abstained": trap},
        }
        if draft.numeric_expected is not None:
            fixture["numeric_expected"] = round(draft.numeric_expected, 4)
            fixture["numeric_tolerance"] = tolerance(draft.numeric_expected)
        if draft.forbidden_phrases:
            fixture["forbidden_phrases"] = draft.forbidden_phrases
        out.append(fixture)
    return sorted(out, key=lambda f: f["id"])
