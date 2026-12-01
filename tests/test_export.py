"""The exported dataset is the suite: same cases, and every reference answer passes."""
import importlib.util
import json
from pathlib import Path

from hard_rag_evals import Answer
from hard_rag_evals.failure_modes import ALL_CASES
from hard_rag_evals.runner import grade

_spec = importlib.util.spec_from_file_location(
    "export_dataset", Path(__file__).parent.parent / "scripts" / "export_dataset.py"
)
export = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(export)


def test_export_has_every_case_with_a_passing_reference_answer():
    rows = export.rows()
    cases = {c.id: c for c in ALL_CASES}
    assert [r["id"] for r in rows] == [c.id for c in ALL_CASES]
    for row in rows:
        ref = row["reference_answer"]
        answer = Answer(
            text=ref["text"],
            citations=list(ref["citations"]),
            retrieved_ids=list(ref["retrieved_ids"]),
            abstained=ref["abstained"],
        )
        assert grade(cases[row["id"]], answer).passed, row["id"]
        assert {d["id"] for d in row["corpus"]["documents"]} == cases[row["id"]].corpus.ids


def test_the_hard_split_exports_to_its_own_path_with_its_own_version(tmp_path):
    from hard_rag_evals import HARD_DATASET_VERSION
    from hard_rag_evals.hard_split import HARD_CASES

    export.main(str(tmp_path), "hard")
    assert [p.name for p in tmp_path.iterdir()] == ["hard"]
    rows = [json.loads(line) for line in (tmp_path / "hard" / "cases.jsonl").read_text().splitlines()]
    cases = {c.id: c for c in HARD_CASES}
    assert [r["id"] for r in rows] == [c.id for c in HARD_CASES]
    for row in rows:
        assert row["split"] == "hard" and row["dataset_version"] == HARD_DATASET_VERSION
        ref = row["reference_answer"]
        answer = Answer(text=ref["text"], citations=list(ref["citations"]),
                        retrieved_ids=list(ref["retrieved_ids"]), abstained=ref["abstained"])
        assert grade(cases[row["id"]], answer).passed, row["id"]
    export.main(str(tmp_path))
    assert (tmp_path / "cases.jsonl").exists()
    core = [json.loads(line) for line in (tmp_path / "cases.jsonl").read_text().splitlines()]
    assert len(core) == 42 and {r["split"] for r in core} == {"core"}
