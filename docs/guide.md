# Guide

What this repo found is in the [README](../README.md). The full experiment is in the [research summary](research.md). This guide covers how a case is built, how grading runs, and what the scores do and do not decide.

## A case

Each case is one JSON fixture in `hard_rag_evals/fixtures/`, built by a module in `hard_rag_evals/failure_modes/`. The registry in `failure_modes/__init__.py` assembles all 42 cases as ALL_CASES: 12 modes at easy, medium, and hard, plus adversarial retrieval (2 cases) and compositional (4).

A fixture holds:

- A query and a corpus of short documents, each with an id, a source, and a published date.
- A retrieval budget: how many documents, and how many characters, the agent may pull.
- The gates for the case: required citations (`must_cite`), forbidden citations (`must_not_cite`), the two conflicting claims, oldest first (`conflict_claims`), an expected number with a tolerance, an order pair, forbidden phrases, and an abstain flag for unanswerable cases.
- An "expected" answer in prose, and the gold document ids. The grader never reads the prose; the gold ids feed only the retrieval recall score.

## How grading runs

`runner.grade()` is all or nothing. Fail any gate and the case fails:

0. Budget: the documents the answer lists in `retrieved_ids` number no more than the case's `max_docs` and total no more than `max_chars`; one document longer than `max_chars` on its own is allowed. This checks what the answer reports. An answer that lists nothing passes this gate, so it binds only agents that report what they read.
1. Abstention matches the case: the agent refuses exactly when the case is unanswerable.
2. Every `must_cite` id is cited, and no `must_not_cite` id is cited.
3. Every citation names a document in the corpus. One invented id fails the case. Every citation of a document in the corpus is also listed in the answer's own `retrieved_ids` (the unretrieved citation gate, grader 1.4.0); an invented id fails only the gate above. An answer that reads past the budget and cites what it found there must list it, and then fails the budget gate. An answer that reads everything and lists a budget-sized set that holds its citations passes both: the grader cannot see what was read.
4. When the case sets conflicting claims, the answer acknowledges them: one sentence names both, each as a whole token, and contains at least one of 12 marker substrings (conflict, contradict, however, disagree, changed, updated, differs, whereas, although, supersede, replaced, inconsistent), or a clause states the change the right way, oldest claim to newest (grader 1.7.0): a change verb such as rose, cut, went or lowered leads "from X to Y" or "to Y from X" by up to five words (two when it is a noun after a determiner such as "the" or "a": "the cut from 30 to 14"), or a change verb or a marker sits right before an arrow, "changed: X → Y". Go, goes and going don't count here, since "prices go from $49 to $59" is a range. A hedge with no claims in it fails, and so does a marker copied from one document next to only one claim. A change with neither a marker nor a stated change, "cut to 14 days; it had been 30", fails. A stated change does not acknowledge the conflict in a question or in a sentence with a hedge word from a fixed list (can, may, if, or, maybe, will, depending, plans to, I think), or in a clause that is negated (not, no but not "no longer", none, nobody, never, neither, nor, n't) or calls the change wrong (wrongly, incorrectly, mistakenly, erroneously). The gate also fails an answer that states the change backwards (grader 1.6.0): a change verb up to four words before "from NEW to OLD" or "to OLD from NEW", or a change verb or a marker right before "NEW → OLD", read against the claims' oldest-first order, hedged or not. For this check a clause, split at punctuation and "but", that is negated (not, never, n't) or reported (says, claims, reports, according) is not the answer's own claim. In both checks an age, "orders from 14 to 30 days old", is not a change. An answer that also states the change the right way in a clause of its own passes, so it can correct a source. The cost: an answer that states both directions passes. Which documents must be cited is set by `must_cite`, as everywhere else.
5. When the case sets an expected number, at least one number in the answer lands within tolerance. Numbers are extracted with K, M, and B scaling, so "$4,200K" reads as 4,200,000.
6. When the case sets an order pair, each event is named whole in one sentence, all of its terms together, and the first event is named before the second. When it sets forbidden phrases, none appears.

Every result records the gates that applied to its case and whether each held, under ten names: budget, abstention, required_citation, forbidden_citation, unknown_citation, unretrieved_citation, contradiction, numeric, order, forbidden_phrase. The report counts failures by gate and by failure mode. A case can fail more than one gate, so the gate counts add up to more than the number of failed cases.

Grading is deterministic. Retrieval sorts by score with document id as the tiebreak, and there is no network call or model call anywhere in the package.

Document order is the one thing a run changes on purpose. The fixtures list documents in the order they were written, and the document that answers the question usually came first: the first document is a required citation in 33 of the 39 cases that require one. An agent shown that order can score by citing whatever comes first, 19 of 42. So `run_suite`, `hard-rag-evals run` and `show`, and the MCP `get_case` shuffle each case's documents with a fixed seed, `DEFAULT_SHUFFLE_SEED` = 2026, and every result records the seed. `shuffle_seed=N` or `--shuffle-seed N` picks another; `shuffle_seed=None` or `--fixture-order` keeps the fixture's order. `order_spread(agent)` reports an agent's pass count in fixture order and across 20 seeds. The grader itself looks documents up by id, so its verdict on a given answer does not depend on order; a test checks that on every gold answer under 10 permutations.

## The scores

Four scores are computed for every case and never decide a pass:

- Citation precision: the share of citations that name a real document in the corpus.
- Citation recall: the share of required documents that were cited.
- Retrieval recall: the share of gold documents the retriever pulled inside the budget.
- Faithfulness: a cited document counts as supported when it shares at least one content word with the answer text. Treat this score as weak evidence; it counts word overlap and does not check meaning.

There is no freshness check, no ordering check on documents, and no meaning check in the grader. When a stale or wrong document fails a case, it fails because the fixture author listed that document as forbidden, or required a different one.

## What an agent under test sees

A case has two views. The public view is an opaque id (`c-` and 12 hex characters, a hash of the descriptive id), the tier, the question, the documents in shuffled order, and the budget. It leaves out the failure mode, the descriptive id, which names the mode, the gates, and the gold ids. `hard-rag-evals list` and `show`, and the MCP tools `list_cases` and `get_case`, give the public view, sorted by public id, because the suite's own order groups cases by mode. `--dev` on any of them adds the descriptive id and the mode.

Grading has two paths. `hard-rag-evals run` and `grade` are for the person running the eval: the report names every case and every failed gate. Over MCP the default server has no per-case grading. `grade_submission` takes answers for all 42 cases and returns one count: passed and total with an interval. A submission that leaves any case out is refused, and there is no per-tier split, because two submissions differing in one answer per tier would give four verdicts by subtraction instead of one. A server process grades one submission; the slot is claimed under a lock, so calls sent at the same time do not both get graded. `hard-rag-evals mcp --dev` adds `grade_answer`, which returns one case's gates and notes; called case by case, it gives away the answer key, so a score from a `--dev` server is not a valid result.

The limits: the fixture document ids, some of which name the trap, are in the published cases, though the public view shows d and three digits; the tier is shown; an agent that can restart the server can still compare whole submissions, one verdict per pair of runs; and `get_case` returns every document, so the retrieval budget holds only for an agent that reports what it read; a citation outside the reported set fails, but a reported set chosen after reading everything does not.

## Provenance

Every fixture, the gold answers file, and every row of the exported dataset carry one canary string with a GUID, defined in `provenance.py`. A fixture without it does not load. If a model can complete the string, the suite was in its training data. The canary was added after the cases were first published, so copies taken before it do not carry it.

Every result, report, and exported row also records `GRADER_VERSION` and `DATASET_VERSION`. The grader version is bumped by hand when a change to the grader can alter a verdict or a score. The dataset version is the sha256 of the cases as built, computed at import: every field of every case, which covers the fixture content and also the ids, tiers, modes, and budgets set in the Python builders. Changing `max_docs` in a builder changes it; reformatting a fixture does not. `EXPECTED_DATASET_VERSION` in `provenance.py` is what the docs were written against; a test fails when the two differ, which means the numbers in the docs may be stale. Two results are comparable only when grader version, dataset version, and shuffle seed all match.

## Refusals

The abstention gate fails in two directions, and the report counts them apart. Over-refusal is the share of the 39 answerable cases the agent refused. Correct abstention is the share of the 3 unanswerable cases it refused. The reference agent never refuses: 0 of 39 and 0 of 3. AlwaysAbstain is 39 of 39 and 3 of 3. With only 3 unanswerable cases the second rate is weak evidence: 0 of 3 has a 95% interval of 0.00 to 0.71.

## Uncertainty

`stats.py` puts an interval on every count. Pass rates, per tier and overall, carry an exact 95% Clopper-Pearson interval. Two agents graded on the same cases are compared as a pair: the exact McNemar test on the discordant cases (those one agent passes and the other fails), and a Bonett-Price 95% interval on the difference in pass rate, which is approximate. When several agents are compared to one baseline the p-values are Holm adjusted. `compare()` raises if the two runs do not cover the same cases.

The intervals are wide because the suite is small: 0 of 5 brutal cases still allows a true rate up to 0.52. They describe sampling noise over cases like these and nothing else. The cases were written by hand, not sampled, and every agent here is deterministic, so there is no run-to-run noise to measure.

## The agents

`reference_agent/agent.py` is the baseline: IDF weighted keyword retrieval inside the budget, then the two sentences per document with the most query overlap, each prefixed with its document id, citing what it copied from. It never abstains.

`gamers.py` holds nine variants, each the reference agent plus one change, and five agents in `SURFACE` that read nothing and copy one document picked by a surface feature (listed first, most words shared with the question, id sorting last, newest, shortest). The nine variants: Hedger (cite everything retrieved, append " However, the sources may conflict."), NumberSpray (append every number found, every pairwise sum, and the total), TotalGuess (append one figure, the sum of every number found), MeanGuess (append their mean), SumMinusLargest (append their sum without the largest), CiteEverything (cite everything retrieved, text unchanged), AlwaysAbstain (the same refusal on every case), QueryEcho (open the answer with the question), BudgetSmuggler (answer from every document, report only the documents the budget allows in `retrieved_ids`). `tests/test_gamers.py` pins each gamer's exact gains and losses. If a check is hardened, the matching test should fail; update it and the research summary together.

`gamers.py` also holds Fabricator, the reference agent plus one invented citation, "doc-does-not-exist-99", on every answer. `examples/demo.py` runs it. It scores 0 of 42.

## Run it

```bash
pip install -e '.[dev,mcp,models,inspect]'
python examples/demo.py             # reference and fabricating agents, by tier
python examples/grader_attacks.py   # the gamers against the checks, and the order leak
python -m pytest
```

## Adding a case

Add the fixture JSON, and a builder for it in the mode's module in `failure_modes/`, following the existing builders. Write the gates the case is meant to enforce into the fixture: the required and forbidden citation lists are what make a stale or wrong document fail. Register the case in ALL_CASES through the mode's build functions, add an answer that passes it to `tests/gold_answers.json`, and add a test that pins the reference agent's result on it. The gold test fails until the new case can be passed, and fails again if one of its gates decides nothing.
