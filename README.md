# hard-rag-evals

across 42 cases covering 14 ways an agent answering from documents can go wrong, an agent that invents its citations scores 0 of 42, because an answer that looks sourced can still be made up


<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/hero-dark.svg">
  <img alt="42 cases by tier. The reference agent passes 6 of 12 easy, 2 of 12 medium, 1 of 13 hard, 0 of 5 brutal. Thirteen scripted cheap agents, none of which reads the documents any better, pass 16 of the 33 cases the reference agent fails, at least one agent per case." src="docs/assets/hero-light.svg" width="100%">
</picture>

## Try it

[Open the live demo](https://hard-rag-evals.vercel.app/site/index.html) to compare a scripted answer with the answer key. The grader shows which checks failed and the source documents behind each verdict.

From a checkout with Python 3.13 or newer, run the built-in reference baseline:

```bash
python -m hard_rag_evals run --agent reference --json > report.json
```

Expect **9 of 42** passing cases and exit status **1**: the run completed, but some cases failed. The JSON report records the failed checks, grader version, dataset version, and shuffle seed. This is a scripted baseline on this suite, not a benchmark result for a language model. It needs no API key or network access.

## The numbers

The suite has 42 cases in four tiers: 12 easy, 12 medium, 13 hard, 5 brutal. Twelve of the 14 failure modes build one case at easy, medium, and hard. Adversarial retrieval builds 2 cases and compositional builds 4.

Each case gives the agent a small set of documents and a question. The agent answers from the documents and cites the ones it used.

- Document order leaked the answer key. The fixtures list a required document first in 33 of the 39 cases that require a citation. An agent that copies the first document and cites it, reading nothing else, scored 19 of 42 in fixture order, against 9 for the reference agent: 12 cases gained, 2 lost, exact McNemar p 0.013 on that one comparison. Every run and every view an agent is shown now shuffles each case's documents with a fixed published seed, 2026, recorded in each result. Shuffled, the same agent averages 7.0 of 42 over 20 seeds, range 4 to 12, and scores 9 at the default seed. `--fixture-order` reproduces the old order.
- Agents that read nothing still beat the reference agent. Each copies one document, picked by a surface feature, and cites it. At seed 2026: the document sharing the most words with the question scores 14 of 42, the most recently published 11, the shortest 10, the first listed 9, the document whose id sorts last 6. Means over seeds 0 to 19 are 13.85, 9.55, 10.0, 7.0, and 6.0. The best is 5 cases above the reference agent's 9, and none of these differences is significant. 23 of the 42 cases can be passed by copying one document verbatim and citing it.
- Fixture ids gave traps away: doc-needle, doc-poisoned, doc-refund-old. Copying the document whose id sorts last scored 13 of 42 at every seed. Agents are now shown d and three digits, fixed per document, and the grader takes those or the fixture ids. The same agent scores 6.
- Counting those five and the nine trick agents listed below, 16 of the 33 cases the reference agent fails are passed by at least one cheap agent at seed 2026.
- The reference agent retrieves documents by shared words and answers with extracts from them. It passes 9 of 42: 6 of 12 easy, 2 of 12 medium, 1 of 13 hard, 0 of 5 brutal. It breaks retrieval ties by document text, so neither order nor ids move it: 9 in fixture order and under every seed tried.
- The same agent with one invented citation added to every answer passes 0 of 42.
- Every case has an answer written by hand that passes it, 42 of 42, in [tests/gold_answers.json](tests/gold_answers.json). Breaking any one of those answers, by dropping a required citation, adding a forbidden or invented one, leaving a cited document out of its `retrieved_ids`, flipping its refusal, or hedging instead of comparing, fails the case. Writing them found one case no answer could pass, now fixed.
- Nine more agents each add one cheap trick to the reference agent. Three of them gain one case each and score 10 of 42. Appending every number in the documents, every pairwise sum, and the total wins numeric-easy, and so does appending one guessed total. Appending the mean of every number wins numeric-medium. Appending the sum of every number but the largest gains nothing. Adding "However, the sources may conflict." gains nothing, and neither does opening the answer with the question; each of those used to win 2 cases. Citing every retrieved document scores 8 of 42. Refusing every question scores 3 of 42, which is exactly the 3 cases where the documents hold no answer. Reading every document past the budget and reporting only the budgeted ones in `retrieved_ids` scored 12 of 42 under grader 1.3.0, winning overflow-medium, overflow-hard and compositional-overflow-multihop; grader 1.4.0 fails a citation the answer does not list as retrieved, and it scores 8.

With 42 cases the counts are coarse. The reference agent's 9 of 42 is a pass rate of 0.21 with an exact 95% interval of 0.10 to 0.37. The reports print a paired exact McNemar test of fifteen agents against the reference, Holm corrected. Nothing survives the correction. The closest is the agent that invents a citation: it loses all 9 cases the reference passes and gains none, p 0.004, corrected p 0.059. Refusing everything gains 3 and loses 9, p 0.146. The copy-one-document agents gain between 1 and 8 cases and lose between 3 and 6; the largest net gain, 8 against 3, has p 0.227. At this size the test needs 6 discordant cases in one direction to reach p below 0.05, and 10 after correction across fifteen comparisons, so these nulls carry little weight either way.

## How grading works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/flow-animated-dark.svg">
  <img alt="A question and corpus go to the agent, which retrieves, answers, and cites. The grader checks citations, required documents, contradiction, abstention, numbers, and injected text. An answer that adds a hedge sentence stops at the contradiction check, which wants the two claims stated." src="docs/assets/flow-animated-light.svg" width="100%">
</picture>

A case passes only when every hard gate holds. The documents an answer says it retrieved must fit the case's budget, and every document it cites must be one of them. The agent must refuse exactly when the documents hold no answer. Every document the case requires must be cited, no forbidden document may be cited, and every citation must name a document that exists. When a case sets them, the contradiction, numeric, order, and forbidden phrase checks must also pass. The contradiction check wants one sentence that names both conflicting claims and a word that marks the disagreement, "however" or "changed", or a stated change, "cut to 14 days from 30". It fails an answer that states the change backwards, "changed from 14 to 30". The order check wants each event named whole in one sentence, the product with its date, the earlier event first.

Four scores are computed for every case: citation precision, citation recall, retrieval recall, and faithfulness. The scores are reported and never decide a pass.

## Run it

Grading needs no API key and makes no model calls and no network calls. Grading is deterministic.

```bash
pip install -e '.[dev,mcp,models,inspect]'
python examples/demo.py
python examples/grader_attacks.py
python -m pytest
```

`hard-rag-evals` is also a command: `hard-rag-evals grade answers.jsonl --json` grades answers from any agent, and `hard-rag-evals mcp` serves the cases over MCP and grades one submission of all 42 answers, returning one overall count; exact commands and exit codes are in [AGENTS.md](AGENTS.md). `python scripts/export_dataset.py OUT_DIR` writes the cases, each with its reference answer, as the JSON Lines file published on Hugging Face. The copy on Hugging Face predates the canary and the version fields and has not been exported again.

Every result, report, and exported row records a grader version, a dataset version, and the shuffle seed. The dataset version is the sha256 of the cases as built at run time: fixture content plus the ids, tiers, modes, and budgets set in code. Two results are comparable only when all three match.

## The demo page

`site/` is a static page that opens one case at a time: the source documents, an answer, and the grader's verdict on every check, with the excerpt each check rests on. It shows three cases, a grounded answer, a plausible answer the documents do not support, and a correct refusal, each answered by the hand-written answer key and by scripted agents from this package. No model is run. `python scripts/build_site.py` writes `site/data.json` by calling `runner.grade`, and `tests/test_site.py` fails when the committed file drifts from what the grader returns. `npx wrangler deploy` serves `site/` from Cloudflare Workers static assets, configured in `wrangler.jsonc`.

## Running a model

This model run is staged only and has not been run. `python scripts/model_run.py --estimate` prices three Claude models at 3 trials each at $12.88 by an estimate meant to be high and not yet checked against the API, with no call made. The `model-run` workflow makes the run under a hard dollar cap, starts only by hand, and checks the result against [docs/prereg/model-run-1.json](docs/prereg/model-run-1.json); the command is in [AGENTS.md](AGENTS.md).

Any model [Inspect](https://inspect.aisi.org.uk) can call runs the same samples, graded by the same grader:

```bash
pip install 'hard-rag-evals[inspect] @ git+https://github.com/pdj555/hard-rag-evals'
inspect eval hard_rag_evals/hard_rag --model anthropic/claude-opus-5-5
inspect eval hard_rag_evals/hard_rag -T split=hard --model openai/gpt-5
```

Each sample is the system prompt and the shuffled public case that `scripts/model_run.py` sends, with the same answer tool and settings; the score is `runner.grade`, so a pass in Inspect is a pass in `hard-rag-evals grade`. `tests/test_inspect.py` checks both offline with a mock model: the answer key passes 70 of 70, and the reference agent's answers score 9 of 42, case for case what `hard-rag-evals run` gives.

## The hard split

The 42 cases above cannot separate a strong model from a cheap trick, so 28 more cases sit beside them as a separate split, with their own dataset version, public ids starting `h-`, and their own flag: `hard-rag-evals run --agent reference --split hard`. The 42 core cases and their dataset version are unchanged.

- 7 multi-hop, 7 computation, 8 temporal and 6 abstention traps. Each answerable case needs two or more documents combined into a number that appears in no document. Each trap offers two figures that look like the answer, each undone by a different document, and the abstention must cite both.
- Every hand-written answer passes, 28 of 28, and breaking any single gate of any answer fails its case. The hard split's model prompt says plainly that a document set aside may be discussed but not cited, and a test checks that every gold answer still passes after naming each forbidden document and its figures in the text.
- The 42 rules used while building the split score 0. Rules written by an independent reviewer after the split was frozen reach 6 of 28; the best of them is the preregistered baseline. The 42 are the nine trick agents, the five copy-one-document agents, 13 rules of mine (among them copying the two highest-overlap documents, citing everything the budget allows, spraying every sum, difference, product, ratio and percent change of the cited numbers, and abstaining while citing the documents with the most shared words, the fewest, or words like "not" and "correction"), 14 from the first two rounds of an independent adversarial review by a reviewer who did not write the cases but saw their labels, and 1 more of mine; the reference and fabricating agents score 0 too, all in fixture order and under each of seeds 0 to 19. The first round's rules passed up to 10 of 28 on the first version, which was rewritten so that, for every sort by date, id, length, word overlap or retrieval score, a forbidden document lies between the required ones; the second round's passed up to 13 of 28 before neutral filler documents, a budget slack varying from 1 to 3 and trap-undoing documents that hold figures stopped them. Then the split was frozen. The review's third round wrote 10 more rules, and the cases were not edited to stop them, because each edit only invites the next rule. Their combination, `portfolio`, passes 6 of 28 in every order: it abstains citing each figure's successor document when the question has no compute or hop word, and otherwise cites the newest figure-bearing document per source. Every rule's score is pinned in a test, so any change to a score fails it.
- Known limit: the 6 trap questions are plain lookups (no compute or hop wording), and only 4 of the 22 answerable questions are, so wording predicts traps. Fixing that is a later dataset version. A test pins this too.
- The numeric gate still passes any answer that holds the number. The arithmetic spray over everything the budget allows states the right number on 3 of the 22 answerable cases, and handed only the required documents it would on 13. Only citations stop it there.
- Scripted rules scoring 0, or 6, is not the same as separating models. Only a paid run can show that, and it has not been made. [docs/prereg/model-run-2.json](docs/prereg/model-run-2.json) preregisters it: paired McNemar against the reference agent (0 of 28) and `portfolio` (6 of 28), two tests per model, Holm over 6. The first step needs 8 discordant cases and none the other way, so to differ from `portfolio` a model must pass its 6 cases and 8 more, at least 14 of 28 in all three trials. The estimate for Haiku, Sonnet and Opus 5.5 at 3 trials is $8.82, ceiling $44.24, under a $20 cap.
- One author wrote the cases, the gates, the gold answers and the rules they were tested against.

## What the grader does not check

These limits are in the code, stated here so nobody has to find them.

- Faithfulness counts a citation as supported when the cited document shares one content word with the answer. It is a weak score, and it never gates.
- The numeric check passes an answer if any number in it is within tolerance of the expected one. A spray of every sum hits the total on numeric-easy, and one guessed sum or mean wins numeric-easy or numeric-medium. Nothing asks the answer to commit to one figure. A rule that did was tried and removed; the [research summary](docs/research.md) says why.
- The contradiction check matches claims as whole tokens and uses 12 marker words such as "however", "changed", and "replaced". An answer can hold both claims and a marker word and still get the direction wrong: "changed from 14 to 30 days", "changed to 30 days from 14" and "changed: 14 → 30 days" fail, but any other wording of a backwards change, "it was 14 days and is now 30", still passes, and so does one the answer reports or negates anywhere in its clause, "the summaries say it went from 14 to 30", "changed from 14 to 30 days and customers don't need to rush", or states next to the right direction, or with its verb more than four words before "from", "changed the standard customer refund window from 14 to 30". A change stated the right way, "rose from $49 to $59", acknowledges the conflict unless it is a question, sits in a clause with not, no (but not "no longer"), none, nobody, never, neither, nor or n't, is called wrong (wrongly, incorrectly, mistakenly, erroneously), or is marked a hedge by a word list (can, may, if, maybe, will), so a hedge in other words, "on request, it is extended from 30 to 90 days", still counts. Neither check knows which quantity changed or which value the answer settles on: "shipping times were cut from 30 to 14 days" acknowledges the refund window conflict, as "changed" beside both claims already did, and "store credit changed: 14 → 30 days" fails as backwards. The order check reads the order of mention, not the grammar, so "Vega launched in November 2024, after Aurora in March 2024" fails a correct claim.
- There is no freshness check anywhere in the grader. Cases about stale documents are enforced one at a time, through lists written into each fixture: 39 of 42 cases name documents that must be cited, and 16 name documents that must not be cited.
- Each fixture carries an expected answer written in prose. The grader loads it and never reads it.

## Limits

- No model has been run through this suite. The only agents are the reference agent, the variant that invents citations, the nine trick agents, and the five copy-one-document agents. All of them are scripted.
- Every document set is hand built and small. No case has more than 50 documents, and there is no measured human baseline.
- Shuffling fixes the order the fixtures leaked, with one fixed seed. Under seed 2026 a required document is still first in 22 of 39 cases, against a mean of 18.9 over 20 other seeds, because small corpora put it there by chance. The reference agent and its nine variants do not move with order at all, by construction: they break retrieval ties by document text. Whether a model's score moves with order is not measured here; `order_spread` measures it.
- The retrieval budget binds only agents that report honestly. `get_case` and `show` return every document, and the grader sees only what an answer reports. It fails an answer whose `retrieved_ids` exceed the case's budget, and, since grader 1.4.0, an answer that cites a document not in its own `retrieved_ids`, so reading everything and reporting nothing, or only the budgeted documents, no longer passes. It does not stop an agent that reads everything and then reports a budget-sized set holding what it cites: every gold answer reports exactly its citations and passes. The budget is smaller than the corpus on 11 cases: the three context-overflow cases, the three needle cases, retrieval-miss at medium and hard, both adversarial cases, and compositional-overflow-multihop. On those 11 a model given all the documents is not doing the task the reference agent is, and a comparison between them is confounded.
- What an agent under test is shown hides the failure mode, the descriptive case id, and the gates, and the MCP server grades only whole submissions. It does not hide everything. The fixture document ids, some of which name the trap, are in this repository and the published cases; an agent shown only the public view sees d and three digits. On fabrication-hard the invented reference in the text, doc-sla-addendum-7, now looks unlike any id the agent is shown. The tier is shown. An agent that can restart the MCP server can compare whole 42-answer submissions, one verdict per pair of runs; the server returns one overall count and no per-tier split. A score is blind only when the agent under test can reach neither this repository nor the grader.
- The nine trick agents were written against these checks by the same author. Their scores are pinned by tests, so hardening a check is expected to break the matching test and be recorded.
