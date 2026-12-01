"""The suite's two splits, kept apart: the 42 core cases and the hard split.

Each split has its own cases, dataset version and public id prefix. A result,
report or export names one split, and two results are comparable only within
one split, at the same grader version, dataset version and shuffle seed.
"""

from .failure_modes import ALL_CASES, DATASET_VERSION
from .hard_split import HARD_CASES, HARD_DATASET_VERSION
from .types import EvalCase

DEFAULT_SPLIT = "core"
SPLITS = ("core", "hard")

_CASES = {"core": ALL_CASES, "hard": HARD_CASES}
_VERSIONS = {"core": DATASET_VERSION, "hard": HARD_DATASET_VERSION}
_HARD_IDS = frozenset(c.id for c in HARD_CASES)

if _HARD_IDS & {c.id for c in ALL_CASES}:
    raise ValueError("a case id is in both splits")


def check(split: str) -> str:
    if split not in _CASES:
        raise ValueError(f"unknown split {split!r}; one of {SPLITS}")
    return split


def cases(split: str = DEFAULT_SPLIT) -> list[EvalCase]:
    return _CASES[check(split)]


def dataset_version(split: str = DEFAULT_SPLIT) -> str:
    return _VERSIONS[check(split)]


def split_of(case_id: str) -> str:
    return "hard" if case_id in _HARD_IDS else "core"


def every_case() -> list[EvalCase]:
    return ALL_CASES + HARD_CASES
