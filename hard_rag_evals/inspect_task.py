"""The suite as an Inspect task: any model Inspect can call, graded by runner.grade.

    pip install 'hard-rag-evals[inspect] @ git+https://github.com/pdj555/hard-rag-evals'
    inspect eval hard_rag_evals/hard_rag --model anthropic/claude-opus-5-5
    inspect eval hard_rag_evals/hard_rag -T split=hard --model openai/gpt-5

Each sample is what scripts/model_run.py sends: the split's system prompt, then
the public view of one case, documents shuffled with the published seed and
named by opaque ids. The model answers with one submit_answer call, which is
recorded, not run. The scorer is the package's grader, so a pass here is a pass
in `hard-rag-evals grade`. Needs the `inspect` extra; nothing else imports it.
"""

from inspect_ai import Task, task
from inspect_ai.dataset import Sample
from inspect_ai.model import ChatMessageSystem, ChatMessageUser, GenerateConfig
from inspect_ai.scorer import CORRECT, INCORRECT, Score, Target, accuracy, scorer, stderr
from inspect_ai.solver import TaskState, generate, use_tools
from inspect_ai.tool import tool

from . import model_agent as MA
from . import report as R
from . import splits as S
from .provenance import CANARY, GRADER_VERSION
from .runner import DEFAULT_SHUFFLE_SEED, grade, present
from .types import Answer


@tool(name=MA.TOOL_NAME)
def submit_answer():
    async def execute(text: str, citations: list[str], abstained: bool, retrieved_ids: list[str]) -> str:
        """Submit the answer to the question. Call it exactly once.

        Args:
            text: The answer, in complete sentences.
            citations: Ids of the documents the answer rests on.
            abstained: True only when the documents hold no answer.
            retrieved_ids: Ids of the documents relied on, every cited one included, within the budget.
        """
        return "recorded"

    return execute


def submitted(state: TaskState) -> Answer | None:
    """The first submit_answer call of the final reply, or None."""
    message = state.output.message if state.output else None
    for call in (message.tool_calls or []) if message else []:
        if call.function != MA.TOOL_NAME:
            continue
        args = call.arguments
        lists = (args.get("citations"), args.get("retrieved_ids"))
        if not isinstance(args.get("text"), str) or not all(
            isinstance(v, list) and all(isinstance(i, str) for i in v) for v in lists
        ):
            return None
        return Answer(
            text=args["text"],
            citations=list(lists[0]),
            retrieved_ids=list(lists[1]),
            abstained=args.get("abstained") is True,
        )
    return None


@scorer(metrics=[accuracy(), stderr()])
def grader():
    cases = {R.public_id(c.id): c for c in S.every_case()}

    async def score(state: TaskState, target: Target) -> Score:
        answer = submitted(state)
        if answer is None:
            return Score(value=INCORRECT, explanation=f"no valid {MA.TOOL_NAME} call")
        result = grade(cases[str(state.sample_id)], answer)
        return Score(
            value=CORRECT if result.passed else INCORRECT,
            answer=answer.text,
            explanation="; ".join(result.notes),
            metadata={"gates": result.gates, "scores": result.scores},
        )

    return score


@task
def hard_rag(split: str = S.DEFAULT_SPLIT, shuffle_seed: int = DEFAULT_SHUFFLE_SEED) -> Task:
    prompt = MA.system_prompt(split)
    samples = [
        Sample(
            id=R.public_id(case.id),
            input=[
                ChatMessageSystem(content=prompt),
                ChatMessageUser(content=MA.render_case(R.public_case(present(case, shuffle_seed)))),
            ],
        )
        for case in R.public_order(S.cases(split))
    ]
    return Task(
        dataset=samples,
        solver=[use_tools(submit_answer()), generate(tool_calls="none")],
        scorer=grader(),
        config=GenerateConfig(
            max_tokens=MA.SETTINGS["max_tokens"], effort=MA.SETTINGS["effort"], parallel_tool_calls=False
        ),
        metadata={
            "split": split,
            "shuffle_seed": shuffle_seed,
            "grader_version": GRADER_VERSION,
            "dataset_version": S.dataset_version(split),
            "canary": CANARY,
        },
    )
