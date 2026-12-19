"""Verify a staged JSONL copy without publishing it or running models."""

import argparse
import hashlib
import json
from pathlib import Path

from keel import keyed_rows

from scripts.export_dataset import S, rows


def _unique_fields(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON field: {key}")
        obj[key] = value
    return obj


def _fingerprint(row):
    canonical = json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def verify(path: Path, split: str) -> tuple[bool, str]:
    expected = {row["id"]: {"content_sha256": _fingerprint(row)} for row in rows(split)}
    with path.open(encoding="utf-8") as handle:
        actual = []
        for number, line in enumerate(handle, start=1):
            row = json.loads(line, object_pairs_hook=_unique_fields)
            if not isinstance(row, dict):
                raise ValueError(f"line {number}: expected a JSON object")
            actual.append({"id": row.get("id"), "content_sha256": _fingerprint(row)})
    return keyed_rows(actual, expected)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("--split", required=True, choices=tuple(S.SPLITS))
    args = parser.parse_args()
    try:
        ok, detail = verify(args.export, args.split)
    except (OSError, ValueError, RecursionError) as exc:
        parser.exit(1, f"{args.split}: {exc}\n")
    print(f"{args.split}: {detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
