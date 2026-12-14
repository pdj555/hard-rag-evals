"""Release copy verification on the two real public benchmark splits."""

import json

import pytest

from scripts.export_dataset import rows


@pytest.fixture
def verify():
    pytest.importorskip("keel")
    from scripts.verify_export import verify

    return verify


@pytest.mark.parametrize("split", ["core", "hard"])
def test_checks_actual_export_rows_by_id(tmp_path, split, verify):
    path = tmp_path / "cases.jsonl"
    original = rows(split)

    def write(records):
        path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")

    write(reversed(original))
    assert verify(path, split)[0]
    swapped = [dict(row) for row in original]
    swapped[0]["reference_answer"], swapped[1]["reference_answer"] = (
        swapped[1]["reference_answer"], swapped[0]["reference_answer"],
    )
    write(swapped)
    assert verify(path, split) == (False, f"field content_sha256 differs for {original[0]['id']}")
    write([*original, original[0]])
    assert verify(path, split)[1].startswith("duplicate key")
    write(original[:-1])
    assert verify(path, split)[1].startswith("missing keys")
    write([{**original[0], "dataset_version": "wrong-version"}, *original[1:]])
    assert not verify(path, split)[0]
    path.write_text('{"id": "one", "id": "two"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate JSON field"):
        verify(path, split)
