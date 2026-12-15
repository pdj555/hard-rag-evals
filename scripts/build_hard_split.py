"""Build the hard split's fixtures and gold answers from hard_rag_evals/hard_builder.py.

    python scripts/build_hard_split.py                       # the public split, seed 2026
    python scripts/build_hard_split.py --random-seed --lexicon LEX.json --out DIR \
        --per-family 14 --traps 14                           # a held-out set

The public split is checked in. A held-out set is built with a seed and a
lexicon (hard_rag_evals/hard_lexicon.py) you keep private, and written outside
the repository, so rules tuned on the public cases are scored on cases whose
wording their author never saw. The seed is never printed.
"""

import argparse
import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hard_rag_evals.hard_builder import build  # noqa: E402
from hard_rag_evals.hard_lexicon import load  # noqa: E402
from hard_rag_evals.provenance import CANARY  # noqa: E402

PUBLIC_SEED = 2026


def write(fixtures, out: Path, gold_path: Path | None) -> None:
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("*.json"):
        old.unlink()
    gold = {"_canary": CANARY}
    for f in fixtures:
        g = f.pop("gold")
        gold[f["id"]] = g
        (out / (f["id"].replace("-", "_") + ".json")).write_text(
            json.dumps(f, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    target = gold_path or out / "gold.json"
    target.write_text(json.dumps(gold, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=None, help="default: the public seed; 'random' via --random-seed")
    ap.add_argument("--random-seed", action="store_true", help="draw a private seed and keep it in OUT/seed")
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--per-family", type=int, default=7)
    ap.add_argument("--traps", type=int, default=7)
    ap.add_argument("--lexicon", type=Path, default=None, help="a private lexicon (JSON) for a held-out set")
    a = ap.parse_args()
    if a.out is None:
        if a.seed not in (None, PUBLIC_SEED) or a.random_seed or a.lexicon:
            ap.error("a held-out set needs --out outside the repository")
        write(build(PUBLIC_SEED), ROOT / "hard_rag_evals" / "fixtures" / "hard",
              ROOT / "tests" / "gold_answers_hard.json")
        return 0
    if ROOT in a.out.resolve().parents:
        ap.error("a held-out set must not be written inside the repository")
    seed = a.seed
    if a.random_seed:
        seed = secrets.randbelow(2**62)
        a.out.mkdir(parents=True, exist_ok=True)
        (a.out / "seed").write_text(f"{seed}\n")
    lexicon = load(a.lexicon) if a.lexicon else None
    fixtures = build(seed, per_family=a.per_family, traps=a.traps, prefix="held", lexicon=lexicon)
    write(fixtures, a.out, None)
    print(f"wrote {len(fixtures)} cases to {a.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
