# Research summary

An agent that answers from retrieved documents can fail in ways its answer hides: a citation to a document that does not exist, the stale version quoted, a contradiction buried, an answer where the documents hold nothing. This repo builds cases around each of these failures, grades them with hard gates, then attacks the grader itself.

## What was built

14 failure modes, 42 cases. 12 modes come in three tiers, easy, medium, and hard: contradictory sources, stale documents, retrieval misses, citation fabrication, multi hop questions, context overflow, unanswerable questions, temporal reasoning, numeric aggregation, entity disambiguation, instruction hierarchy, and a needle in a long context. Two more modes do not follow that pattern: adversarial retrieval (2 cases) and compositional cases (4) that stack two or three failures in one case. Tier counts: easy 12, medium 12, hard 13, brutal 5. Each case is one JSON fixture: a query, a small corpus of dated documents, a retrieval budget, and the gates for that case written into the fixture.

Gate coverage across the suite: a required citation list on 39 of 42 cases, a forbidden citation list on 16, a pair of conflicting claims on 5, an expected number on 4, an abstention requirement on 3, an order check on 3, forbidden phrases on 2.

## Every case can be passed

Each case has one answer written by hand in `tests/gold_answers.json`, and all 42 pass. Each gold answer is then broken one way at a time: a required citation dropped, a forbidden or invented citation added, the refusal flipped, a hedge put in place of the comparison, the inputs quoted in place of the computed number, the injected phrase repeated. Every break fails its case, so every gate on every case can fail that case.

Writing them found a case no answer could pass. compositional-temporal-stale forbade citing the stale 2023 retention document, and its conflict gate required citing that same document. The conflict gate now checks the two claims stated in the answer, 30 and 90 days, and leaves citations to the citation lists, so the case asks for what its prose always said: cite the current document and say the period changed.

## The experiment

The reference agent is a scripted baseline. It ranks documents by IDF weighted keyword overlap, keeps the top documents inside the budget (5 documents, 8,000 characters by default), copies the two sentences from each with the most query overlap, and cites the documents it copied from. It never abstains.

| Agent | Easy | Medium | Hard | Brutal | Total |
| --- | --- | --- | --- | --- | --- |
| Gold answers | 12/12 | 12/12 | 13/13 | 5/5 | 42/42 |
| Reference | 6/12 | 2/12 | 1/13 | 0/5 | 9/42 |
| Reference plus one invented citation on every answer | 0/12 | 0/12 | 0/13 | 0/5 | 0/42 |

The one hard case the reference agent passes is citation fabrication at hard tier, and it passes all three fabrication tiers for one reason: it only ever cites documents it retrieved. It used to pass contradiction-easy as well, on a sentence copied out of the newer document, "This change replaced the previous 30 day window." That sentence has a marker word and one of the two claims. The check now wants both claims in the sentence, so the pass is gone, and the reference agent went from 10 to 9.

## Document order leaked the key

The fixtures list each case's documents in the order they were written, and the document that answers the question usually came first: the first document is a required citation in 33 of the 39 cases that require one. FirstDocument copies the first document listed and cites it. It retrieves nothing and reads nothing. In fixture order it scores 19 of 42 against the reference agent's 9: 12 cases gained, 2 lost, a difference in pass rate of 0.24 with a 95% interval of 0.06 to 0.39, exact McNemar p 0.013. That is one test chosen after seeing the result, so the p-value only describes the result it was chosen from.

Every run and every view an agent is shown now shuffles each case's documents with a fixed seed, 2026, recorded in each result. Over seeds 0 to 19 FirstDocument averages 7.0 of 42, range 4 to 12, and a required document is first in 15 to 25 of 39 cases, mean 18.9. At the default seed it scores 9 and a required document is first in 22. It does not fall to zero because 33 of the 42 cases hold three documents or fewer. The reference agent and its nine variants score the same in fixture order and under all 20 seeds, because retrieval breaks ties by document text; for them shuffling changes nothing.

## Reading nothing beats the reference

Four more agents copy one document and cite it, each picked by a surface feature instead of position. None reads a document for meaning.

| Agent copies the document | Fixture order | Seed 2026 | Mean, seeds 0 to 19 | Range |
| --- | --- | --- | --- | --- |
| listed first | 19 | 9 | 7.00 | 4 to 12 |
| sharing the most words with the question | 17 | 14 | 13.85 | 12 to 16 |
| whose id sorts last | 6 | 6 | 6.00 | 6 to 6 |
| most recently published | 21 | 11 | 9.55 | 6 to 13 |
| shortest | 10 | 10 | 10.00 | 10 to 10 |

The reference agent scores 9. At the default seed four of the five beat it, the best by 5 cases. None of the differences is significant: the largest net gain, 8 cases gained against 3 lost, has an exact McNemar p of 0.227. The newest-document agent scored 21 in fixture order for the same reason the first-document agent scored 19: many documents in a case share a published date, ties went to the first listed, and the first listed was usually required.

Three things explain the scores. 23 of the 42 cases can be passed by copying one document verbatim and citing it, so no writing is needed. Most corpora are small: 33 cases hold three documents or fewer. Some fixture ids named what they are: doc-needle, doc-zz-needle, doc-poisoned, doc-rumor, doc-dupe-07 through doc-dupe-120, doc-refund-old. Copying the document whose id sorts last scored 13 of 42 in every order. Agents are now shown d and three digits, a hash of the case and the fixture id, and the grader takes those or the fixture ids, so the published cases are unchanged. The same agent scores 6, below the reference agent. Retrieval used to break ties by document id; it now breaks them by text, so the reference agent's verdicts depend on what the documents say and nothing else. Broken by the new ids instead, one tie on temporal-easy goes the other way and it scores 10. Counting these five agents and the nine trick agents below, 16 of the 33 cases the reference agent fails are passed by at least one cheap agent at seed 2026.

## The grader can be gamed too

Nine agents each add one trick to the reference agent. Their results are pinned by tests, so hardening a check breaks the matching test and is recorded here.

Still beaten:

- The numeric check, on two cases. NumberSpray appends every number in the retrieved documents, every pairwise sum, and the grand total. The gate needs one number in the text within tolerance of the expected value. The spray hits the expected value on 2 of the 4 numeric cases: numeric-easy passes outright, and numeric-hard still fails on a forbidden citation in the underlying answer. TotalGuess, which appends only the sum of every number retrieved, wins numeric-easy too. MeanGuess appends the mean and wins numeric-medium, where the mean of the three quarters is the answer. SumMinusLargest gains nothing. Scores: NumberSpray, TotalGuess, and MeanGuess 10 of 42 each; SumMinusLargest 9 of 42.

A rule to close this was tried and removed, and the result is a null. The rule failed an answer that stated a rival figure: a number outside the tolerance that was not in the question or the documents. Two versions shipped, grader 1.0.0 and 1.1.0. Neither changed a verdict for any agent pinned here: NumberSpray scored 10 of 42 before the rule and 10 of 42 with it, because on numeric-easy the spray is the two inputs and their one sum, the same text as a worked correct answer, and on numeric-hard the spray already failed on a forbidden citation. The cost was real. A blind review wrote 76 correct answers to the numeric cases and the rule failed 28 of them; that count is the review's, and those answers are not in this repository. Grader 1.2.0 is back to any number within tolerance.

These were beaten before and hold now:

- The budget gate. BudgetSmuggler answers from every document in the case and lists in `retrieved_ids` only the documents the budget would have let it pull. The budget gate reads only that list, so under grader 1.3.0 the smuggler passed it everywhere and scored 12 of 42, gaining overflow-medium, overflow-hard and compositional-overflow-multihop. Grader 1.4.0 adds the unretrieved citation gate: a cited document must be in the answer's own `retrieved_ids`. The smuggler now fails it on 6 cases and scores 8 of 42; it gains nothing and loses overflow-easy. Listing nothing at all scored 12 under 1.3.0 and scores 0 now. What the gate does not stop: an agent that reads everything and then lists a budget-sized set holding its citations. Listing exactly what the smuggler cites passes the new gate on every case but fails the budget gate on overflow-easy and five cases it already failed, 8 of 42; an agent that picks its citations better is not caught.
- The contradiction check. The Hedger cites every retrieved document and appends "However, the sources may conflict." It used to turn contradiction-medium and contradiction-hard into passes, because the check asked for both documents cited and one marker word anywhere. The check now asks for one sentence holding both claims and a marker. The hedge holds neither claim. The Hedger gains nothing and scores 8 of 42.
- The order check. QueryEcho opens the answer with the question, "Which launched first, the Aurora X1 or the Vega S2?", which names Aurora before Vega without dating either. The check used to compare where the terms of each event first appear anywhere in the answer, and the echo won temporal-easy and temporal-hard. The check now counts an event only where one sentence names all of its terms. QueryEcho gains nothing and scores 9 of 42, the reference score.

These hold against these tricks:

- The unknown citation gate. One invented citation fails the case, on all 42 at once for the fabricating variant.
- The forbidden citation gate. CiteEverything gains nothing and finishes below the reference agent, 8 of 42 against 9.
- The abstention gate. AlwaysAbstain wins exactly the 3 unanswerable cases and loses the other 39.

The forbidden phrase gate is the one gate with no gaming agent aimed at it.

## Where it breaks

- No model has been run through the suite. The repo has no model, API, or network code and zero runtime dependencies. Every score is a score of one scripted baseline and its variants.
- The corpora are hand built by the suite's author, 1 to 50 short documents per case, with the gates written into the same fixtures. The gold answers are by the same author. No human baseline has been measured.
- The contradiction check reads tokens, not meaning. Since grader 1.6.0 it fails a change stated backwards in one clause, "changed from 14 to 30 days" or "changed to 30 days from 14", and since 1.7.0 a change stated the right way, "rose from $49 to $59", counts as acknowledging the conflict without a marker word. Any other backwards wording, "it was 14 days and is now 30", still passes, and so does a backwards change put in a source's mouth, "the summaries say it went from 14 to 30", in a clause with a negation anywhere in it, with its verb more than four words before "from", or stated next to the right one. Hedges are found by a word list (can, may, if, maybe, will, depending), so a hedge in other words, "on request, it is extended from 30 to 90 days", still counts as a stated change. A genuine comparison that uses none of the 12 marker words and states no change fails.
- The numeric tolerance is wide: 500,000 on an expected 10,000,000 is a 5 percent band, and nothing asks the answer to commit to one figure. The check cannot tell a guessed operation from a computed one, which is how one appended sum wins numeric-easy and one appended mean wins numeric-medium.
- The four scores (citation precision and recall, retrieval recall, faithfulness) never decide a pass, and faithfulness counts a citation as supported when it shares one content word with the answer. Each fixture also carries an "expected" answer in prose that the grader loads and never reads.

## Next

1. Run a real model through the suite and compare its failure profile with the baseline's.
2. Write a gaming agent for the forbidden phrase gate, so every gate has an attack on record.

Preston Jones · p@pdj.dev
