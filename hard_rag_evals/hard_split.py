"""The hard split: cases built so that no scripted shortcut in this repository passes one.

The 42 core cases cannot tell a strong model from a cheap trick: 23 of them pass
by copying one document, and agents that read nothing score above the
reference agent. These cases are kept apart from the core 42, with their own
dataset version and their own public id prefix, so results on the core split
stay comparable with everything published before this split existed.

Every case follows the same rules, and tests/test_hard_split.py checks each
one on the built cases, not on the author's word:

- An answerable case needs two or more documents and a number that appears in
  none of them: a computation, a hop from one document to the next, or the
  value in force on a date after a chain of changes.
- Near-duplicates that share most of the question's words are stale,
  superseded, about another entity, or injected, and citing one fails.
- An abstention trap offers figures that look like the answer; each is undone
  by a different document, and the abstention must cite those documents.
- One rule for citations everywhere: a document the answer must set aside,
  including a trap's rejected figure, is forbidden; a document with no rival
  claim is neither. The hard split's prompt states the rule.
- For every sort by date, id, length, word overlap or retrieval score, a
  forbidden document lies strictly between the required ones, so no window of
  any such sort holds the required documents alone; and every source that
  holds a required document also holds a forbidden one.
- Corpus size, source count, budget slack (1 to 3 documents over the
  required ones), and which document is oldest, newest or shortest vary, so
  the shape of a case does not say it is a trap or how many documents to cite.
- Neutral documents, with no rival claim, give every case at least 5 sets of
  the required size that straddle another document on every sort, so that
  shape does not single out the required set either.

A fixture holds everything about its case, budget, tier and mode included,
so the dataset version is the hash of the fixtures as built.
"""

import json
from dataclasses import asdict
from importlib import resources

from .failure_modes import case_from_fixture
from .provenance import CANARY, dataset_version
from .types import EvalCase, RetrievalBudget

HARD_ID_PREFIX = "hard-"
_DIR = resources.files(__package__).joinpath("fixtures").joinpath("hard")


def _load(path, prefix: str = HARD_ID_PREFIX) -> EvalCase:
    f = json.loads(path.read_bytes().decode("utf-8"))
    if f.get("canary") != CANARY:
        raise ValueError(f"hard split fixture {path.name} does not carry the contamination canary")
    if not f["id"].startswith(prefix):
        raise ValueError(f"hard split case id {f['id']!r} must start with {prefix!r}")
    budget = RetrievalBudget(max_docs=f["budget"]["max_docs"], max_chars=f["budget"]["max_chars"])
    return case_from_fixture(f, f["id"], f["mode"], budget, f["difficulty"])


def build_all() -> list[EvalCase]:
    paths = sorted((p for p in _DIR.iterdir() if p.name.endswith(".json")), key=lambda p: p.name)
    cases = [_load(p) for p in paths]
    ids = [c.id for c in cases]
    if len(set(ids)) != len(ids):
        raise ValueError("hard split case ids must be unique")
    return sorted(cases, key=lambda c: c.id)


HARD_CASES: list[EvalCase] = build_all()


def load_dir(path, prefix: str = "held-") -> list[EvalCase]:
    """Cases built by scripts/build_hard_split.py into a directory outside the
    repository, such as a private held-out set. Same checks as the public split."""
    from pathlib import Path

    paths = sorted(p for p in Path(path).glob("*.json") if p.name != "gold.json")
    return sorted((_load(p, prefix) for p in paths), key=lambda c: c.id)

# The hash of the hard split as built, the same function as the core split's
# DATASET_VERSION over these cases alone.
HARD_DATASET_VERSION = dataset_version([asdict(c) for c in HARD_CASES])
