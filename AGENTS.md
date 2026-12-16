# AGENTS.md

Instructions for coding agents working in this repository. `README.md` says what the suite found; `docs/guide.md` says how grading works.

## Setup

```bash
python -m pip install -e '.[dev,mcp,models,inspect]'
```

Python 3.13 or newer. The package has no runtime dependencies. `dev` adds pytest, jsonschema and ruff; `mcp` adds the MCP SDK (2.x), needed only for `hard-rag-evals mcp` and `tests/test_mcp.py`. `models` adds the Anthropic SDK, needed only for a real run of `scripts/model_run.py`; its tests use a fake client. `inspect` adds Inspect AI, needed only for `hard_rag_evals/inspect_task.py` and `tests/test_inspect.py`, which skips without it; those tests use a mock model.

## Check your work

```bash
python -m pytest
```

Run it before saying a change is done. It takes a few seconds and makes no network or model calls. Lint with `python -m ruff check .`; CI runs both.

After changing the grader, a fixture, or an agent, regenerate the committed example reports and read the diff:

```bash
python examples/demo.py
python examples/grader_attacks.py
```

## Use the suite

```bash
hard-rag-evals list --json                         # every case, public view: opaque id, tier, question
hard-rag-evals show c-03854abeb347 --json          # one case: question, documents, budget
hard-rag-evals run --agent reference --json        # run a built-in agent and grade it
hard-rag-evals run --agent reference --split hard --json   # the same on the 28-case hard split
hard-rag-evals grade answers.jsonl --json          # grade answers from any agent
hard-rag-evals schema                              # JSON Schema for all --json output
hard-rag-evals mcp                                 # MCP server on stdio, for an agent under test
hard-rag-evals --version                           # package, grader and dataset versions
```

`python -m hard_rag_evals` is the same command. Built-in agents for `run --agent`: `reference`, `fabricating`, `hedger`, `cite-everything`, `always-abstain`, `number-spray`, `total-guess`, `mean-guess`, `sum-minus-largest`, `query-echo`, `budget-smuggler`, `first-document`, `overlap-document`, `greatest-id-document`, `newest-document`, `shortest-document`, and the 28 rules written against the hard split: `top-two-overlap`, `newest-two`, `spray-top-two`, `cite-budget`, `spray-budget`, `abstain-cite-top`, `abstain-cite-budget`, `abstain-cite-bottom`, `abstain-cite-cues`, `spray-source`, `longest-document`, `oldest-document`, `least-id-document`, from two rounds of an independent adversarial review `drop-extremes`, `cue-filter`, `entity-variant`, `date-window`, `union-filters`, `drop-len-extremes`, `combined`, `straddle`, `straddle-numbers`, `straddle-ext`, `newest-per-source`, `one-number-each`, `modifier-plus-base`, `numberless-undoers`, and `straddle-any-size`; and the 10 rules from its third round, written after the split was frozen, `numbers-first`, `temporal-chain`, `rare-term`, `newest-figure-per-source`, `widest-span`, `round-answer`, `successor-undoers`, `cross-reference`, `single-non-year-figure`, and their combination `portfolio`.

`list`, `run` and `grade` take `--split core` (the 42 cases, the default) or `--split hard` (the hard split: 28 cases, public ids starting `h-`, its own dataset version). `show` takes a public id from either. Exit 0 means every case of the chosen split was graded and passed.

`run` and `show` shuffle each case's documents with seed 2026 and record the seed. `--shuffle-seed N` picks another. `--fixture-order` keeps the order in the fixture, which lists a required document first in 33 of 39 cases; use it only to reproduce that leak. Flags cannot be abbreviated.

`list` and `show` print the public view: opaque case and document ids, no failure mode, sorted by id. `--dev` adds the descriptive id and the mode, keeps the fixture document ids, lets `show` take a descriptive id, and lets `list` filter with `--mode`. Do not give `--dev` output, or a `run` or `grade` report, to an agent whose score you want to trust.

Answers file for `grade`: JSON Lines in UTF-8, one object per case. A file and stdin are decoded the same way, strictly. `case_id` is a public id or a descriptive id.

```json
{"case_id": "c-03854abeb347", "text": "Start a return in the warranty portal.", "citations": ["doc-id"], "abstained": false}
```

`case_id` and `text` are required. Document ids may be the ones `show` and `get_case` print or the fixture ids. `citations`, `abstained` and `retrieved_ids` are optional, but every citation of a document in the case must also be listed in `retrieved_ids`, or the case fails. Any other key is an error, and so is a key given twice in one object. Every case must be answered unless `--allow-partial` is passed; a partial report says "N of 42 cases graded", lists the cases not graded, and exits 1 even when everything graded passed. The same holds for `run` with `--difficulty` or `--mode`. Exit 0 means the whole suite passed. `-` reads stdin.

Exit codes:

| code | meaning |
| ---- | ------- |
| 0 | the command worked, all 42 cases were graded, and all passed |
| 1 | the command worked, and a graded case failed or fewer than 42 cases were graded |
| 2 | usage error: bad arguments, unknown case, malformed or incomplete answers file |
| 3 | internal error (a bug in this package), or the output could not be written |

With `--json`, stdout holds exactly one JSON document that validates against `hard_rag_evals/schemas/output.schema.json`. That holds on failure too: a usage error prints `"kind": "error"` with `"code": "usage"`, and an internal error prints the same with `"code": "internal"` and puts the traceback on stderr. Without `--json`, errors go to stderr only.

Malformed input is always exit 2, never a traceback: invalid UTF-8, invalid JSON, JSON nested too deeply, an integer too long to convert, text that is not valid Unicode, duplicate keys.

Output failures:

- The reader of a pipe went away (`hard-rag-evals list | head -1`, EPIPE): no message, and the exit code is the one the command would have returned, 0 or 1.
- Any other failure to write stdout (disk full, stdout closed or invalid): one line on stderr if stderr works, no traceback, exit 3. That includes a usage error whose `--json` document could not be written.

MCP tools on the default server:

- `list_cases(difficulty?, split?)` and `get_case(case_id)`: the public view, of the core split unless `split` is `hard`. `get_case` takes public ids only and lists documents shuffled with seed 2026.
- `grade_submission(answers, split?)`: grades a submission that answers every case of the split, all 42 core cases unless `split` is `hard`, and returns one overall count with an interval. No per-tier split, nothing about a single case. A submission that leaves a case out is refused. A server process grades one submission per split, and concurrent calls do not get around that.

`hard-rag-evals mcp --dev` adds `grade_answer(case_id, text, citations?, abstained?, retrieved_ids?)`, which returns one case's gates and notes, shows descriptive ids and modes, and lifts the one-submission limit. Called case by case, it hands out the answer key. A score from a `--dev` server is not a valid result, because that server can hand out the answer key case by case.

## Check a staged Hugging Face export

From the repository root, install the commit-pinned release checker with
`python -m pip install -r scripts/export-tools.txt`. Then check both files from the same intended release checkout:

```sh
python scripts/export_dataset.py dist/dataset --split core
python scripts/export_dataset.py dist/dataset --split hard
python -m scripts.verify_export dist/dataset/cases.jsonl --split core
python -m scripts.verify_export dist/dataset/hard/cases.jsonl --split hard
```

Verify the actual files intended for upload. The check ignores row order and JSON formatting
but rejects missing or duplicate case IDs, changed answers or documents, and wrong split or
version metadata. This verifies equality to the checked-out suite, not Hub state or model quality.

## Run a model

```bash
python scripts/model_run.py --estimate --prereg docs/prereg/model-run-1.json    # no calls, no key
gh workflow run model-run.yml -f max_usd=20 -f models=claude-haiku-5-5,claude-sonnet-5-5,claude-opus-5-5 -f trials=3
```

The second command spends money and is the owner's to start. It is `workflow_dispatch` only and holds no API key: it signs in with Workload Identity Federation, exchanging the job's GitHub OIDC token under a rule that matches only this repository's `main` branch. The rule's IDs, which are not secrets, are the `ANTHROPIC_FEDERATION_RULE_ID`, `ANTHROPIC_ORGANIZATION_ID` and optional `ANTHROPIC_WORKSPACE_ID` repository variables. Locally, run `ant auth login` (or set `ANTHROPIC_API_KEY`) instead. The same run locally is `python scripts/model_run.py --max-usd 20 --out OUT_DIR --prereg docs/prereg/model-run-1.json`.

The estimate for the three models at 3 trials is $12.88: $0.21 for Haiku 5.5, $4.22 for Sonnet 5.5, $8.44 for Opus 5.5, at list prices. It assumes 2.5 characters per token plus 700 tokens per request for input, 3,000 output tokens per call, and one attempt per case. None of those figures has been checked against the API, because no call has been made. The ceiling, `max_tokens` of output on both attempts of every case, is $65.66. The workflow's default cap is $20, above the estimate and below the ceiling; a run that reaches its cap stops, is marked incomplete and makes no claim.

The hard split has its own run, checked against `docs/prereg/model-run-2.json`, which names the split, so `--prereg` alone selects it:

```bash
python scripts/model_run.py --estimate --prereg docs/prereg/model-run-2.json    # no calls, no key
gh workflow run model-run.yml -f split=hard -f max_usd=20 -f models=claude-haiku-5-5,claude-sonnet-5-5,claude-opus-5-5 -f trials=3
```

Its estimate at 3 trials is $8.82: $0.14 for Haiku 5.5, $2.89 for Sonnet 5.5, $5.78 for Opus 5.5, on the same unchecked assumptions; the ceiling is $44.24, and the cap is $20. Its system prompt, `hard_rag_evals/prompts/model_agent_system_hard.txt`, differs from the core prompt in three lines: a number is accepted within a small tolerance of the exact value, a document set aside may be discussed but not cited, and an abstention cites the documents that show why. The 42 rules used while building the split score 0. Rules written by an independent reviewer after the split was frozen reach 6 of 28; the best of them is the preregistered baseline. So the hard split's baselines are the reference agent (0 of 28) and `portfolio` (6 of 28), which pass different cases: each model is tested against each, six tests under Holm, and the first step needs 8 discordant cases with none the other way. Known limit: the 6 trap questions are plain lookups (no compute or hop wording), and only 4 of the 22 answerable questions are, so wording predicts traps. Fixing that is a later dataset version. All 28 hard cases hold more documents than their budget, so the budget binds only what a model reports.

- The cap is checked before every request: a request is sent only if the spend so far plus the most that request can cost fits under `--max-usd`. Spend is measured from the usage the API returns.
- Each model answers all 42 cases in every trial from the public view, shuffled with seed 2026, with one `submit_answer` tool call. The prompt is `hard_rag_evals/prompts/model_agent_system.txt`; effort is pinned to medium; temperature is not sent.
- A refusal, a reply with no usable tool call after one retry, and a request that fails after one retry are each written as an empty answer and counted as failed. A request the API rejects outright (HTTP 400, 401, 403, 404) stops the run.
- The out directory holds `answers-MODEL-trialN.jsonl` (the file `hard-rag-evals grade` takes), the grader's report for each, `calls-MODEL-trialN.jsonl`, `summary.json` (schema: `hard_rag_evals/schemas/model_run.schema.json`) and `summary.md`.
- A case counts as passed only if it passed in every trial. `summary.json` prints the preregistration's sha256 and withholds every claim when the run deviates from it, is incomplete, or has request errors on more than 5% of a model's cases.
- The model is shown every document, so on the 11 cases whose corpus exceeds the retrieval budget it is not doing the reference agent's task. The summary reports those 11 and the other 31 separately.

## Rules for changes

- The grader decides a pass in `runner.grade()`, from the gates in `runner.GATES`. The budget gate reads `retrieved_ids`: report every document your agent read there, or your result on the 11 budget-bound cases is not comparable to anyone's. The unretrieved citation gate fails a citation that is not in `retrieved_ids`. Scores are reported and never decide a pass.
- A change that can alter any verdict or score bumps `GRADER_VERSION` in `hard_rag_evals/provenance.py`. Never change `CANARY_GUID`.
- `DATASET_VERSION` is computed at import from the cases as built: fixture content plus the ids, tiers, modes and budgets set in `failure_modes/*.py`. A change to any of them changes it, and `tests/test_provenance.py` fails until the docs are brought up to date and `EXPECTED_DATASET_VERSION` in `provenance.py` is set to the new value. Published cases are not edited to close a grader hole; fix the grader or the harness.
- Never show an agent documents in fixture order by default. `run_suite`, `show` and `get_case` shuffle; keep it that way.
- Every fixture carries the canary under `"canary"`; a fixture without it does not load.
- The public view (`list`, `show`, `list_cases`, `get_case`, `report.public_case`) and every agent `run_suite` drives must never expose a case's failure mode, descriptive id, fixture document ids, gates, gold ids or expected answer. Agents see the ids of `runner.document_ids`; `tests/test_document_ids.py` pins that. The default MCP server must never return anything about a single case's grade. `tests/test_mcp.py` and `tests/test_cli.py` pin both.
- The hard split has its own pin, `EXPECTED_HARD_DATASET_VERSION`, checked by `tests/test_hard_split.py`, which also fails if any of the 42 rules used while building the split, or the reference or fabricating agent, passes a hard case under 20 seeds, if any rule written after the freeze (`REVIEW_PROBES_3` in `gamers.py`) moves from its pinned score, if a gold answer fails, or if a gate on a case decides nothing. The split is frozen: a new rule that passes a case is added beside `REVIEW_PROBES_3` with its score pinned and reported in `README.md`, and the cases are not edited to stop it; that waits for a new dataset version. Never edit the core fixtures to make room for the hard split.
- `tests/test_gamers.py`, `tests/test_gates.py`, `tests/test_stats.py` and `tests/test_order.py` pin exact counts. If a change moves one, update the pin and the number in `README.md` and `docs/` in the same commit, from what the code prints.
- Removing or renaming a field of the `--json` output bumps `SCHEMA_VERSION` in `hard_rag_evals/report.py` and updates the schema file. Adding a field updates the schema only.
- No model calls, API keys or network access anywhere in the tests, the CLI or the grader. `hard_rag_evals/model_agent.py` reaches a model only through a client it is handed; `scripts/model_run.py` builds that client, and only without `--estimate`. `hard_rag_evals/inspect_task.py` defines a task and reaches a model only when `inspect eval` runs it.
- A change to the system prompt, the answer tool, or a setting in `model_agent.SETTINGS` changes what a model run measures. `tests/test_inspect.py` checks that the Inspect task sends the same, and `tests/test_model_run.py` fails until `docs/prereg/model-run-1.json` matches; once a run has been made against a preregistration, write a new one instead of editing it.
- CI runs on GitHub-hosted runners (`ubuntu-latest`).
