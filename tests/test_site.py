"""The demo site shows only what the grader says.

site/data.json is written by scripts/build_site.py from runner.grade. These
tests fail when the committed file no longer matches what the grader returns,
so a grader or fixture change cannot leave a stale verdict on the page.
"""

import importlib.util
import json
from pathlib import Path

from hard_rag_evals import splits as S
from hard_rag_evals.provenance import CANARY, GRADER_VERSION

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"


def _build_module():
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "scripts" / "build_site.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_committed_data_matches_the_grader():
    # Step durations are measured at build time and differ between builds.
    build = _build_module()
    committed = build.without_timings(json.loads((SITE / "data.json").read_text()))
    assert committed == build.without_timings(build.build()), "run python scripts/build_site.py"


def test_every_trace_ends_in_the_verdict_it_shows():
    for c in json.loads((SITE / "data.json").read_text())["cases"]:
        for run in c["runs"]:
            gates = {st["gate"]: st["held"] for st in run["trace"] if st["kind"] == "gate"}
            assert gates == run["gates"]
            kinds = [st["kind"] for st in run["trace"]]
            assert kinds.index("answer") < kinds.index("grade.start")


def test_data_carries_versions_and_canary():
    data = json.loads((SITE / "data.json").read_text())
    assert data["canary"] == CANARY
    assert data["grader_version"] == GRADER_VERSION
    assert data["dataset_versions"] == {s: S.dataset_version(s) for s in ("core", "hard")}


def test_the_three_cases_show_what_they_claim():
    cases = {c["key"]: c for c in json.loads((SITE / "data.json").read_text())["cases"]}
    first = {k: c["runs"][0] for k, c in cases.items()}
    assert first["grounded"]["passed"]
    assert not first["unsupported"]["passed"]
    assert first["abstention"]["passed"] and first["abstention"]["abstained"]
    assert cases["abstention"]["should_abstain"]
    # Every answer key shown passes, and every other run is graded, not asserted.
    for c in cases.values():
        for run in c["runs"]:
            assert run["passed"] == all(run["gates"].values())
            assert set(run["evidence"]) == set(run["gates"])
            if run["key"] == "gold":
                assert run["passed"]


def test_evidence_names_only_documents_in_the_case():
    for c in json.loads((SITE / "data.json").read_text())["cases"]:
        ids = {d["id"] for d in c["documents"]}
        for run in c["runs"]:
            for ev in run["evidence"].values():
                assert {x["id"] for x in ev["docs"]} <= ids


def test_browser_package_matches_the_repository():
    assert (SITE / "py" / "hard_rag_evals.zip").read_bytes() == _build_module().package_zip(), (
        "run python scripts/build_site.py"
    )
