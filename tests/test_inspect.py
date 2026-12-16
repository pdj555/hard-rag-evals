"""The Inspect task asks what model_run.py asks and grades with runner.grade.

Offline: a mock model answers each sample from the text Inspect sends it, so
these runs prove the samples, the tool schema and the scorer, not a model.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("inspect_ai")

from inspect_ai import eval as inspect_eval
from inspect_ai.model import ModelOutput, ModelUsage, get_model

from hard_rag_evals import model_agent as MA
from hard_rag_evals import report as R
from hard_rag_evals import splits as S
from hard_rag_evals.inspect_task import hard_rag
from hard_rag_evals.provenance import GRADER_VERSION
from hard_rag_evals.reference_agent import ReferenceAgent
from hard_rag_evals.runner import document_ids, present, run_suite

TESTS = Path(__file__).parent
CASES = {R.public_id(c.id): c for c in S.every_case()}
GOLD = {
    **json.loads((TESTS / "gold_answers.json").read_text()),
    **json.loads((TESTS / "gold_answers_hard.json").read_text()),
}


def _case_of(messages):
    return CASES[re.match(r"Case ([ch]-[0-9a-f]{12}) ", messages[-1].text).group(1)]


def _gold(messages, tools, tool_choice, config):
    case = _case_of(messages)
    shown = document_ids(case)
    gold = GOLD[case.id]
    args = {
        "text": gold["text"],
        "citations": [shown[i] for i in gold["citations"]],
        "abstained": gold["abstained"],
        "retrieved_ids": [shown[i] for i in gold["retrieved_ids"]],
    }
    return ModelOutput.for_tool_call("mockllm/model", MA.TOOL_NAME, args)


def _reference(messages, tools, tool_choice, config):
    view = present(_case_of(messages))
    answer = ReferenceAgent().answer(view.query, view.corpus, view.budget)
    args = {
        "text": answer.text,
        "citations": answer.citations,
        "abstained": answer.abstained,
        "retrieved_ids": answer.retrieved_ids,
    }
    return ModelOutput.for_tool_call("mockllm/model", MA.TOOL_NAME, args)


def _mock(outputs):
    """A mock model. Usage is set so Inspect does not fetch a tokenizer to estimate it."""

    def generate(*args):
        output = outputs(*args)
        output.usage = ModelUsage(input_tokens=1, output_tokens=1, total_tokens=2)
        return output

    return get_model("mockllm/model", custom_outputs=generate)


def _run(tmp_path, outputs, **task_args):
    [log] = inspect_eval(hard_rag(**task_args), model=_mock(outputs), log_dir=str(tmp_path), display="none")
    assert log.status == "success", log.error
    return log


def _passed(log) -> dict[str, bool]:
    return {str(s.id): s.scores["grader"].value == "C" for s in log.samples}


@pytest.mark.parametrize("split", ["core", "hard"])
def test_gold_answers_pass_every_sample(tmp_path, split):
    log = _run(tmp_path, _gold, split=split)
    assert len(log.samples) == len(S.cases(split))
    assert all(_passed(log).values())
    assert log.results.scores[0].metrics["accuracy"].value == 1.0


def test_the_reference_agent_scores_what_run_suite_scores(tmp_path):
    log = _run(tmp_path, _reference)
    expected = {R.public_id(r.case_id): r.passed for r in run_suite(ReferenceAgent())}
    assert _passed(log) == expected
    assert sum(expected.values()) == 9


def test_a_reply_without_the_tool_call_fails(tmp_path):
    log = _run(tmp_path, lambda *a: ModelOutput.from_content("mockllm/model", "The answer is 14 days."))
    assert not any(_passed(log).values())
    assert log.samples[0].scores["grader"].explanation == f"no valid {MA.TOOL_NAME} call"


def test_malformed_arguments_fail(tmp_path):
    bad = {"text": "x", "citations": "d101", "abstained": False, "retrieved_ids": []}
    log = _run(tmp_path, lambda *a: ModelOutput.for_tool_call("mockllm/model", MA.TOOL_NAME, bad))
    assert not any(_passed(log).values())


def test_samples_are_what_model_run_sends(tmp_path):
    seen = []

    def spy(messages, tools, tool_choice, config):
        seen.append((messages, tools, config))
        return ModelOutput.from_content("mockllm/model", "")

    _run(tmp_path, spy, split="hard")
    for messages, tools, config in seen:
        case = _case_of(messages)
        assert messages[0].text == MA.system_prompt("hard")
        assert messages[1].text == MA.render_case(R.public_case(present(case)))
        assert config.max_tokens == MA.SETTINGS["max_tokens"]
        assert config.effort == MA.SETTINGS["effort"]
        assert config.parallel_tool_calls is False
        [tool] = tools
        schema = MA.ANSWER_TOOL["input_schema"]
        assert tool.name == MA.TOOL_NAME
        assert tool.description == MA.ANSWER_TOOL["description"]
        assert sorted(tool.parameters.required) == sorted(schema["required"])
        for name, prop in schema["properties"].items():
            assert tool.parameters.properties[name].description == prop["description"], name


def test_no_sample_names_a_case_or_a_document():
    task = hard_rag()
    for sample in task.dataset:
        case = CASES[sample.id]
        text = json.dumps([m.text for m in sample.input])
        assert case.id not in text
        assert not [i for i in case.corpus.ids if f"\\\"{i}\\\"" in text], case.id


def test_the_task_is_registered_for_the_inspect_cli(tmp_path):
    # Run from outside the checkout, as a user would: a source tree on sys.path
    # makes Inspect register the task without its package prefix.
    code = """
import sys
from inspect_ai import eval
from inspect_ai.model import ModelOutput, ModelUsage, get_model

def reply(*args):
    output = ModelOutput.from_content("mockllm/model", "")
    output.usage = ModelUsage(input_tokens=1, output_tokens=1, total_tokens=2)
    return output

[log] = eval("hard_rag_evals/hard_rag", model=get_model("mockllm/model", custom_outputs=reply),
             limit=2, log_dir=sys.argv[1], display="none")
assert log.status == "success" and len(log.samples) == 2, log.error
print(log.eval.metadata["grader_version"])
"""
    run = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=tmp_path, capture_output=True, text=True)
    assert run.returncode == 0, run.stderr[-2000:]
    assert run.stdout.strip() == GRADER_VERSION
