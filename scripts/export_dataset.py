"""Write the suite as JSON Lines, one case per line, for the Hugging Face dataset.

Every field comes from the fixtures and the gold answers at the current commit,
so the published dataset can be rebuilt and diffed against the repo. The core
split goes to OUT_DIR/cases.jsonl with tests/gold_answers.json; the hard split
goes to OUT_DIR/hard/cases.jsonl with tests/gold_answers_hard.json, with its
own dataset version on every row.

Usage: python scripts/export_dataset.py OUT_DIR [--split core|hard]
"""

import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hard_rag_evals import splits as S  # noqa: E402
from hard_rag_evals.provenance import CANARY, GRADER_VERSION  # noqa: E402

GOLD_FILES = {"core": "gold_answers.json", "hard": "gold_answers_hard.json"}
OUT_PATHS = {"core": "cases.jsonl", "hard": "hard/cases.jsonl"}


def rows(split: str = S.DEFAULT_SPLIT) -> list[dict]:
    gold = json.loads((ROOT / "tests" / GOLD_FILES[split]).read_text())
    out = []
    for case in S.cases(split):
        row = asdict(case)
        row["corpus"] = {"documents": [asdict(d) for d in case.corpus.documents]}
        row["reference_answer"] = gold[case.id]
        # Every row carries the canary and the grader version on its own, so a
        # single line lifted out of the file can still be traced and filtered.
        if row["canary"] != CANARY:
            raise ValueError(f"case {case.id} does not carry the canary")
        row["grader_version"] = GRADER_VERSION
        row["dataset_version"] = S.dataset_version(split)
        row["split"] = split
        out.append(row)
    return out


def main(out_dir: str, split: str = S.DEFAULT_SPLIT) -> None:
    path = Path(out_dir) / OUT_PATHS[S.check(split)]
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows(split)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True
    ).stdout.strip()
    print(
        f"wrote {len(lines)} {split} cases to {path} from commit {commit or 'unknown'}, "
        f"grader version {GRADER_VERSION}, dataset version {S.dataset_version(split)}"
    )


if __name__ == "__main__":
    args = sys.argv[1:]
    split = S.DEFAULT_SPLIT
    if "--split" in args:
        at = args.index("--split")
        if at + 1 >= len(args) or args[at + 1] not in S.SPLITS:
            raise SystemExit(f"--split takes one of {', '.join(S.SPLITS)}")
        split = args[at + 1]
        del args[at : at + 2]
    main(args[0] if args else "dist/dataset", split)
