# Benchmark explainer: what makes a benchmark pastor distinctive, and who else shares it

**Status: specification (2026-11-24). Nothing built or run. Brian approves section 9 before any code or spend.**

## 1. Where this fits

The goal is helping a church find a pastor who fits its needs (Brian, 2026-11-24). Brian approved the
**concerns framework** (2026-11-24) as the way needs are expressed:

- A church states **concerns**. Each has a name, a direction (**want** or **avoid**), an importance (deal-breaker,
  weighted, or nice to know) and **observable indicators**, each with *counts when* and *does not count when*.
- The system never applies a label (no "Christian nationalist", party or ideology; product plan). It reports,
  per indicator, what the pastor said: quotes, in how many sermons examined, stance, and whether it was the
  pastor's own view. "Not found in N sermons" is reported as exactly that, never as absence of the view.
- Concerns come from a vetted **library** (each with indicators and a small test set) or are **custom**
  (a church describes one in plain words; indicators are drafted and the church approves them).
- An avoid concern's instances are always surfaced for a person to review, never averaged away.
- First library concern (later step): avoid Christian nationalism. Indicators: (1) teaches the nation has a
  special covenant or divine status as a Christian nation; (2) calls for law or government to enforce Christian
  belief or practice, or to restrict other faiths; (3) equates faithfulness with a party or candidate, or casts
  political opponents as enemies of God; (4) frames Christian political dominance as a goal. Does not count:
  criticizing or warning against these (including Adventist warnings against church-state union), quoting them to
  refute them, praying for leaders, encouraging voting, defending religious liberty for all.

**Benchmark pastors** are a shortcut to *want* concerns. A church says "we like Ty Gibson"; the system shows
what is distinctive and stable about him, the church confirms which of those it actually likes, and those become
weighted concerns used to rank candidates, with evidence per dimension. This spec builds and tests that shortcut
for two benchmarks Brian named: **Ty Gibson** (pastor 65, speaker profile 144) and **David Asscherick** (pastor 66,
profile 145).

Evidence that shapes the design (`PASTOR_FIT_EXPERIMENT.md` section 12):

- How a pastor talks (stylometry) identifies the person but is not a trait a church wants.
- Overall similarity to a church's other preachers did not predict anything.

So the explainer compares **interpretable dimensions one at a time**, never overall similarity, which is also what
the product plan requires.

## 2. The questions

1. **Explain:** for each benchmark, which dimensions are both **distinctive** (far from the other pastors) and
   **stable** (true in both halves of his own sermons), with evidence passages? Does Brian recognize them as true of him?
2. **Rank:** for dimensions Brian picks from the explanation, does ranking the other pastors give a shortlist
   whose evidence supports "similar on these dimensions"?

## 3. Data (counted read-only, 2026-11-24)

- **Benchmarks:** Gibson has 23 target videos with an extraction, Asscherick 25. Their speaker profiles are
  `unprofiled` (no analysis runs), so they were not in the 47.
- **Comparison pool:** the 47 analyzed profiles (293 sermons), as in the pastor fit experiment.
- **Saved Jev answers:** topic projections exist for only 12 videos, plus the pilot and public-life sets.
  Most blocks need new Jev scoring.

## 4. Steps and techniques

| # | Step | Technique | Cost |
| --- | --- | --- | --- |
| 1 | **Benchmark sermon check:** flag target videos that may not be the benchmark preaching (guests, panels) | Stylometry from the pastor fit experiment: each sermon against the rest of that benchmark's sermons and the 47 profiles. A sermon whose own benchmark ranks outside its top 5 is flagged. Brian keeps or drops each flagged sermon (a list, yes or no) | Free, local |
| 2 | **Free dimensions** per sermon | Existing analyzers run in memory on the extraction windows, without writing to profiles: Scripture use (`sermon-basics` v4: references per 1,000 words, text engagement, Old Testament share), structure (first-person singular and plural, second-person rate, lexical diversity), and sermon length | Free, local |
| 3 | **Jev dimensions** per one-minute block | Existing packs through the existing block builder, cache and transport (reusing every saved answer): T topics (20) on every block; H style, L listener directives (9) and M source material (6) on every block; S salvation (12) and P public life (8) on blocks at the product route (topic at least 0.55) | About $7 to $10 (section 6) |
| 4 | **Pastor values** | Per pastor, each Jev dimension is the **share of their blocks at or above the frozen 0.8 floor** (topics: share at or above 0.55), with the number of blocks as denominator. Free dimensions are the mean over sermons. Probabilities are never used as scores | Free |
| 5 | **Distinctive and stable** | Robust z against the other 48 pastors (median, 1.4826 × MAD). Distinctive: \|z\| at least 1.5. Stable: both halves of the benchmark's sermons (the fixed hash split) have \|z\| at least 1.0 on the same side. Dimensions with fewer than 30 blocks of opportunity, or where the pool's MAD is 0, are reported as "not enough evidence" | Free |
| 6 | **Explanation** per benchmark | Up to 10 distinctive, stable dimensions, largest \|z\| first, each with the pastor's value, the pool median, and 2 evidence passages (the blocks with the highest answer, from different sermons, shown as transcript text) | Free |
| 7 | **Brian's review of the explanation** | Interactive, one dimension at a time: *true of him / not true / can't tell* | About 20 items |
| 8 | **Ranking** | Brian picks 2 to 5 dimensions per benchmark from his "true" list. Pastors are ranked by mean absolute z difference on those dimensions. The top 5 are shown with per-dimension values and one evidence passage each | Free |
| 9 | **Brian's review of the ranking** | Per shortlisted pastor: *the evidence supports "similar on these dimensions" / doesn't* | 10 items |

## 5. Pass marks (fixed before anything runs)

| Check | Pass |
| --- | --- |
| E1 Explanation | For each benchmark, at least 75% of the dimensions Brian can judge are marked *true*, and at most 1 is *not true* |
| E2 Ranking | For each benchmark, at least 4 of the 5 shortlisted pastors are marked *supported* |
| Descriptive only | Whether Gibson and Asscherick are nearer each other than the median pair on the union of their stable dimensions (they ministered together; reported, not a gate) |

Readings:
- **E1 and E2 pass:** the benchmark shortcut works for these two, and the next step is to wire it to the concerns framework.
- **E1 fails:** the dimensions don't capture what makes a preacher recognizable. Report which kinds of dimension failed (topic, style, directive, Scripture) and stop.
- **E2 fails while E1 passes:** the dimensions are right, but the pool or the distance is not. Report and stop.
- No threshold, floor or dimension list changes after results; any second attempt needs a demonstrated defect and Brian's decision.

## 6. Cost, ceilings and stops

- Jev cost per block from the section 31 ledgers (`THOUGHT_UNIT_EXPERIMENT.md`), actual list price: H about $0.00005,
  L $0.00015, M $0.00011, S and P about $0.00015 on routed blocks; T similar to L. About $0.0005 per block for all
  packs. Roughly 340 sermons of about 40 minutes gives about 13,600 blocks, about **$7 actual**. Saved answers
  are reused, so the real cost is lower.
- **Proposed per-run ceiling: $15 and an attempt ceiling set from `--check-only`** (request count plus 6). One run.
  Transport retries are bounded, a rate stop requires at least two failures (`exceeds_failure_rate`), and no semantic
  retry is made.
- About 1 to 2 hours of wall time; Brian runs it under `caffeinate`.
- Everything else is free and local.

## 7. What this will not show

- That a church will like the shortlisted pastors. Brian's judgment stands in for a church's here.
- Anything about positions or deal-breakers. That is the concerns step (Christian nationalism first), which
  needs the LLM stage on retrieved passages.
- Generalization beyond two benchmarks and 47 pastors, most of them from one denomination.
- Stability over time: sermons have no dates.

## 8. Reuse and new work

Reused: the Jev packs, block builder, cache and transport (`bound_claims/leaf_pass.py`), the ledger with
ceilings (`bound_claims/common.py`), the sermon-basics and structure analyzers, and the pastor fit text loading,
caption normalization, split and stylometry. New: a runner over the benchmark and pool sermons with its own
ledger, the value and distinctiveness computation, the explanation and ranking writers, and the two review
loops. CLI: `pte analysis benchmark-explainer census | sermon-check | sermon-review | score
[--check-only] | explain | review | rank | report`. Outputs go to
`<base>/evaluation/benchmark-explainer-v1/`. Implementation waits until the identity pre-filter work is merged,
because both reuse `pastor_fit`.

## 9. Decisions for Brian

1. Approve the design, the pass marks and the Jev spend: about $7 to $10 expected, **$15 ceiling**, one run.
2. Approve the review load: about 2 to 10 flagged sermons (step 1), about 20 dimension judgments (step 7) and
   10 ranking judgments (step 9).
3. Confirm that the comparison pool is the 47 analyzed pastors. Adding the other 271 registry profiles needs
   their sermons analyzed first, which is a separate decision.

## 10. Approval and implementation (2026-11-24; Brian: "ok proceed"; fixed before any result exists)

Approved: section 9 as written. That is the design and pass marks, a Jev spend of about $7 to $10 under a **$15 ceiling** for one run, the
review load, and the 47 analyzed pastors as the pool. Code: `src/pastor_transcript_extractor/benchmark_explainer/`; tests:
`tests/test_benchmark_explainer.py`. CLI: `pte analysis benchmark-explainer census | sermon-check | sermon-review |
score [--check-only] | explain | review | rank | report`.

Details fixed here:

- **Blocks:** none of the benchmark sermons and only 11 of the 293 pool sermons have a saved topic analysis, so blocks are
  rebuilt from each extraction's saved classifier blocks (the final pass, labeled sermon; median 89 seconds). The rule is
  the one the thought-unit experiment verified (`public_set.sermon_blocks`, `arms.transcript_blocks`), giving
  12,138 blocks in all. Saved Jev answers are copied in only when their whole identity matches (`arms.seed_from_pilot`) from
  the extraction's own inference cache and the public-life set caches. The new cache is `<out>/cache/v<video>`.
- **Dollar ceiling:** each request reserves its worst case (65,536 input tokens) before dispatch, and the ledger refuses any
  reservation that would pass $15. The whole-run worst case (about $45 if every block missed and routed) is far above
  real usage (about a tenth), so it is reported, not required to fit up front. The attempt ceiling is the census's
  worst-case requests plus 6.
- **Failures:** a failed pack call is recorded and the run continues. The run stops if failed calls exceed 5% (at least two;
  `exceeds_failure_rate`). A sermon with any failed call is not saved. One resume is allowed (two invocations in all), which
  is the bounded retry. Uncommitted source changes block the paid run.
- **Routing:** T, H, L and M on every block; S where `T:salvation_gospel` is at least 0.55; P where `T:society_public_life`
  is at least 0.55. In values, blocks off the route count as below the floor.
- **Free dimensions:** computed in memory on caption-normalized units (Scripture detection with the production detector,
  pronoun rates, MATTR, length). Nothing is written to the database.
- **Sermon check:** stylometry over the 300 most frequent words. A benchmark sermon is flagged when its own benchmark's
  other sermons rank worse than 5th of 48 candidates.
- **Scale fallback:** where the pool's MAD is 0 (common for rare leaves), the scale is 1.2533 × the mean absolute deviation
  from the median. If that is 0 too, the dimension is "not enough evidence".

## 11. Run status (2026-11-24)

- `sermon-check` (Brian): video 4249 (Gibson) left out, with no sermon window (the recording verifier rejected it as a
  multi-speaker program). The remaining 47 benchmark sermons (Gibson 22, Asscherick 25) all rank their own pastor first
  (median rank 1 of 48), with 0 flagged, so `sermon-review` has nothing to do. Free measures computed for all 340 sermons
  without error.
- `score --check-only` ran more than 10 minutes (it rebuilds about 12,100 block contexts and checks 6 packs against 3
  caches) and was stopped at Brian's request. Estimate from a 3-sermon sample and the section 31 ledgers: about
  10,800 requests (worst case about 14,100), **about $6 to $7 actual**, under the $15 per-request ceiling. Expect about
  15 to 20 minutes of counting and seeding before the first request, then 1 to 1.5 hours.
- Next (Brian): `caffeinate -i pte analysis benchmark-explainer score --base-dir <base>`, then `explain`, `review`, `rank`, `report`.
- `score` (Brian, 2026-11-24): complete in one invocation. 340 sermons, 12,090 blocks, 10,677 requests, 0 failed calls,
  0 incomplete sermons, **$8.52** against the $15 ceiling (above the $6 to $7 estimate, within the approved $7 to $10).
- `explain` (free): Gibson 6 distinctive, stable dimensions (3 not stable); Asscherick 7 (1 not stable).
- **Defect found before review: the benchmark sermon sets are not him preaching.** Of Gibson's 22 recordings, only 5
  are titled as his alone (4243, 4244, 4260, 4264, 4268). 11 are panels with Asscherick and Grasso, 3 are Asscherick solo
  (4259, 4265, 4266), 2 are Rosario solo (4261, 4262) and 1 is a ministry year-in-review (4258). His evidence shows it:
  a "give" passage is Asscherick's donation ad, and a doctrine passage comes from an Asscherick sermon. All 25 of
  Asscherick's recordings are co-hosted Ellen White book studies (`DA with DA`, `COL with DA`), so "denominational
  source" and "80-minute length" describe the format. Step 1 missed this because it compares each recording with the
  benchmark's other recordings, which share the same channel and mix, so the check was circular.
- Review is paused until Brian decides how to fix the benchmark sermon sets.
- **Fix approved (Brian, 2026-11-24: A to D).** `sermon-review --all` lists every benchmark recording with a proposal from
  the speakers its title names (Enter accepts). Gibson keeps 4243, 4244, 4260, 4264 and 4268. 4243 and 4244 name no
  speaker; both are single-voice and their wording is nearest Gibson's titled solo recordings (style distance 1.81 and 2.23,
  against 1.94 and 2.52 for Asscherick's DWELL solos; the same check puts every titled solo with its own speaker). The
  year-in-review video (4258) has no speaker in its title, so it is dropped by hand. Asscherick keeps all 25, and his
  explanation describes his co-hosted book-study series. Pass marks and dimension list are unchanged; no new Jev calls.
- **Revised (Brian, 2026-11-24: option 1).** Asscherick's own preaching is the 3 DWELL sermons filed under Gibson's channel
  (4259, 4265, 4266), now filed under him with `sermon-decide --decision file:66`. His 25 book studies are dropped
  (not preaching). Final sets: Gibson 5 (halves 3 and 2), Asscherick 3 (halves 2 and 1, so his results are thin). Re-run
  `explain` (free): 10 dimensions each. The pre-fix explanation is kept as `EXPLAINER.before-sermon-fix.md`.
  Caveat for the readings: each set is essentially one or two series (Gibson: *The End* and DWELL; Asscherick: DWELL), so
  topic dimensions can reflect the series as much as the preacher. Both "Asks listeners to: give" passages are Light
  Bearers donation inserts. `review` now shows and opens each evidence passage on YouTube.
- `review` (Brian): 20 of 20 dimensions marked true (Gibson 10, Asscherick 10), so **E1 passes for both**. Caveat for the
  readings: the sets are small and series-bound, so E1 confirms that the named traits are recognizable, not that
  they are typical across his whole preaching. `rank` now shows each trait's direction (MORE or LESS than most) and opens
  the shortlist examples.

## 12. Widening the benchmark sets (Brian, 2026-11-24: option A)

The sets above are one or two series each, so the explanation shows what is unusual about those series. Brian adds
chosen recordings one at a time:

1. `pte source add '<watch URL>' --target-pastor <ty-gibson | david-asscherick>` (prints the new source id), then
   `pte run --source-id <id>`: intake, captions or transcription, and extraction.
2. `pte analysis benchmark-explainer add-sermons` (free): appends benchmark recordings extracted since `sermon-check`,
   measures the free dimensions and runs the sermon check against the reviewed sets. The pool is fixed; the step refuses
   if it changed.
3. `sermon-review --all`: only undecided recordings are asked (earlier decisions stand).
4. `score-added [--check-only] [--ceiling-usd 2.00]` (Jev): scores kept sermons without signals in its own round
   under `added-rounds/round-<n>/`, with its own plan, ledger and per-request dollar ceiling, and one resume. The approved
   $15 run's files are never touched. About $0.0007 per block (section 11), so about $0.04 per sermon.
5. `explain`, `review` (only new dimensions are asked; marks are about the pastor, so they carry over), `rank`, `report`.

A speaker-profile basis (benchmarks as profiles 144 and 145, filled by the identity workflow) is the reusable design;
those profiles are currently empty placeholders, so it is deferred until the benchmark idea passes.
- **Widened sets (2026-11-24).** Brian added 16 single recordings (19 requested; 2 never discovered, 1 had no sermon
  window) and kept all 16 in `sermon-review`. The sermon check now compares against the reviewed sets: 15 of 16 ranked
  their own pastor first, and 4629 was flagged (rank 18) but kept. `score-added` round 1: 637 requests, 0 failures,
  **$0.59** (cap $2). Sets: Gibson 15 (halves 8 and 7), Asscherick 9 (halves 5 and 4).
- `explain` on the wider sets (the narrow-set version is kept as `EXPLAINER.narrow-sets.md`):
  - **Gibson:** 9 dimensions. 4 carried over (public life illustrative, critical and supportive; Adventist identity). 5 are
    new: obedience as consequence or evidence, justification, denominational sources, longer sermons, less discipleship.
    The prophecy and politics dimensions from *The End* dropped out or became unstable, so they were series effects.
  - **Asscherick:** 4 dimensions (Adventist identity; faith as receiving; give, still DWELL donation inserts; and the new
    creation and origins). 7 of his narrow-set dimensions dropped out.
  - **Reading:** Brian marked all 20 narrow-set dimensions true, yet most of them turned out to be series effects. So
    the narrow-set E1 pass is weak evidence, and the verdict should come from the widened sets. Marks on carried-over
    dimensions stand; only new dimensions are asked.
- **E1 replaced at Brian's request (2026-11-24):** "you probably don't need my judgement". A short clip cannot show a
  pattern, so the per-dimension mark became two checks, fixed before they were computed. (1) **Breadth**
  (`check-traits`, free): on his side of the typical pastor in at least half of his sermons, and for a MORE dimension
  counted in blocks his top 3 sermons hold at most 60% of the hits. (2) **Content** (Claude reads up to 6 top passages
  per MORE dimension): does the measure count what its definition says? Brian's earlier marks are kept but no longer
  gate anything.
  - **Gibson, 4 of 9 pass breadth:**
    - Obedience as consequence or evidence: 10 of 15 sermons, top 3 hold 56%. Content about 4 of 6 on target (grace
      first, changed life follows), with one passage a critique of merit theology and one ambiguous.
    - Denominational sources: 11 of 15, 57%. Content 5 of 6 are Ellen White quotations.
    - Less discipleship: 15 of 15.
    - Longer sermons: 14 of 15.
    - Failed: public life illustrative, critical and supportive (4 to 5 sermons, mostly *The End*), justification
      (2 sermons), and Adventist identity (top 3 hold 60.5%, just over).
  - **Asscherick, 0 of 4 pass.** With 9 sermons each trait sits in 3 to 6 of them, so his set is not yet characterized.
- **Benchmark track stopped before ranking (2026-11-24).** Brian: "I'm questioning whether these particular traits
  are what would make a pastor a good fit for our church." Finding: starting from a liked pastor yields what is
  measurably unusual about him (sermon length, Ellen White quotations, less discipleship talk), which mostly is not
  what a church chooses on. E2 was not run. The work moves to the concerns framework, using the church's own
  questionnaire. Draft: `<base>/evaluation/church-concerns/peachtree-hills-v1-draft.md`.

## 13. Church fit reading (Brian, 2026-11-24: "looks right, build the fit reading")

`pte analysis church-fit --concerns <file> --base-dir <base>` (free; `src/pastor_transcript_extractor/church_fit/`)
ranks pastors on a church's approved want concerns and lists avoid-concern passages for review. The rules are in
the module docstring, fixed before results:
- z values are against the pool and clipped to plus or minus 3;
- want concerns are importance-weighted (high 2, medium 1);
- breadth is the share of sermons on the want side;
- avoid matches are never netted against the want fit;
- pastors with fewer than 3 sermons are left out.

The first concerns file is `<base>/evaluation/church-concerns/peachtree-hills-v1.json`, from the church's 2026 profile
questionnaire. Output: `<base>/evaluation/church-fit/peachtree-hills-v1/FIT.md`.

First reading:
- **Top 5:** profile 97 (Maurice Battle, by his titles; 3 sermons), Jonathan Michael (15), Andrew Korp (6), Mark Waters
  (7) and Tony Kimbley (7).
- **Benchmarks:** Gibson is 26th of 49 (low on discipleship and equipping), and Asscherick 42nd.
- **A1 (partisan or political):** it flagged only Gibson, and both of his passages are religious-liberty warnings, which
  are exactly the "does not count" case. So the A1 measures over-match, and passages must be read.
- **A2:** not yet measured.
- **First plausibility check (Brian, 2026-11-24):** Denny Grady, Peachtree Hills's own pastor, ranks 34 of 49 against
  the church's stated wants. Brian: "it's probably not wrong." That is one informal agreement, not a validation.
  Names applied since the first reading: 97 Maurice T. Battle, Jr.; 108 Paul Carlson; 139 Henry Johnson; 88 and 110
  Aaron L Trelfa (merge pending); 94 Denny Grady.
- **Pool fix (Brian approved, 2026-11-24).** 4 pool profiles had been merged into others: 107 into 195, 113 into 79,
  137 into 130 and 138 into 135. They were counted as separate pastors, so Ron Clouzet appeared twice. The fix is
  `data.canonical_pool`, which resolves each pool profile through its latest redirect, and `_loaded` applies it.
  The pool is now 46 pastors plus the 2 benchmarks, so 48 are ranked. The top 5 is unchanged. "profile 138" (#9) is now
  Danail Tchakarov (#10, still on 3 old sermons), and Clouzet appears once (#45, 7 sermons). The canonical profiles'
  newer recordings are not analyzed yet; that is the pool expansion step.

## 14. Pool expansion (Brian, 2026-11-25: "then we'll go to pool expansion")

Goal: rank the church's candidates against a wider pool. The profile audit found 33 named profiles with at least 3
sermons (209 sermons) that are not in the pool, and existing pool pastors have newer recordings.
- **Population fix (video deduplication; Brian, 2026-11-25: "switch to video deduplication").** The pool is each
  profile's latest `profile-scripture-usage` run (`pastor_fit/corpus.py`). A merged profile keeps its old run, so
  analyzing the profile it was merged into would list one video twice and stop every consumer. Every run still
  counts. Each profile resolves through its latest redirect (`corpus.profile_resolver`, shared with `canonical_pool`),
  and each video is kept once, from the newest run that lists it. No sermon leaves the pool: today 293 sermons and 45
  pastors, with Trelfa as profile 110 with 7 sermons (4 from 88). An earlier version of this fix skipped merged
  profiles' runs instead, which hid their videos until re-analysis; it was replaced the same day.
- **`add-pool` (free).** It runs after `pte analysis backfill --all-attached` and appends to the explainer pool sermons
  that profile analysis has and the explainer lacks: new sermons of pool pastors, plus the sermons of newly analyzed
  named profiles (unnamed ones only with `--include-unnamed`). It measures the free dimensions and estimates the Jev
  cost from scored blocks per sermon minute. It refuses if a sermon already in the explainer now resolves to a
  different pastor. `add-sermons` now refuses only when unadded pool sermons exist ("run add-pool first").
- **Scoring.** `score-added --ceiling-usd <cap>` scores them in its own round. It has its own ledger and a dollar
  ceiling enforced on every request. The audit estimate is about $5.
- **Acceptance.** `church-fit` ranks the wider pool with unchanged rules. Every added pastor appears once, and none of
  the merged profiles appears separately. Whether the ranking is *right* is still unvalidated (section 13).

## 15. Question-level answer reuse (Brian, 2026-11-25: "I definitely want smart re-use of questions versus large, unnecessary corpus re-runs")

Status: approved direction; not built. It starts after the `score-added` round for the wider pool finishes.

**Problem.** Saved Jev answers are keyed per pack. The key includes the pack version, its inventory digest and the
whole question list. Editing one question therefore re-asks every question of that pack on every block. `score-added`
skips sermons that already have signals, so a revised question would never reach them. The explainer saves to its own
folder (`benchmark-explainer-v1/cache/`), which the profile pipeline (`profile_evidence_supply.py`, bound-claims slice)
does not read; the reverse copy exists (`score.seed_roots`).

**Cost evidence (round-1 ledger, 825 blocks).** Input tokens per block grow with question count, about 270 to 485 per
question: topics have 20 questions and 9,703 tokens per block; homiletic style has 4 questions and 1,082 tokens. Cost
is set by questions times eligible blocks, not by the shared context, so pack boundaries do not drive cost.

**Shared state across packs (checked 2026-11-26; not adopted).** Jev reads and bills a request's state once, so
packs sharing a request could share one copy of the block context. The current request does not allow that: each
pack writes its own copy of the context under its own state key (`listener_directive_blocks`,
`source_material_blocks`, `public_life_blocks`, `christian_nationalism_blocks`, and topics' `topic_blocks`;
`recording_verifier_typesafe.assess_blocks`), and each question names its own copy
(`sermon_leaf_packs.py`, `f"{state_key}[{position}].target_text"`). Measured on v4613 (round-1 ledger, state
estimated as characters / 4): state is about 2,500 of 21,212 input tokens for six listener blocks (12%), 2,500 of
15,995 for six source-material blocks (16%) and 1,100 of 29,163 for three topic blocks (4%); per-block question
copies are the rest.
- Merging packs into one request with today's state keys saves nothing (the context is repeated per key) and
  invalidates nothing (a pack answer's key does not include its request mates).
- One shared state key would save about 8-10% of a scoring pass (about $1.30 of a $16 rescore) but changes every
  question's wording, so every saved pack answer would miss. Not worth it on its own; if wanted, it belongs in the
  one-time conversion below, with the same no-relaxation rule.
- Request size is not the limit: `_batch_size` keeps each request at or under 75 questions
  (`MAX_FINE_QUESTION_BUDGET`). Merged unrouted packs (T, H, L, M: 39 questions per block) would go one block per
  request; merged routed packs (S, P, N: 26) two per request; about 20% more requests.

**Design.**
1. Each answer is keyed by model, that question's exact wording and criteria, block identity, and the context
   identity when the question reads context. Pack version labels and sibling questions are not part of the key.
2. Requests ask only the missing questions per block; blocks are grouped by their missing-question set.
3. Each question carries its own eligibility rule (S and P keep topic at least 0.55). A widened rule asks only newly
   eligible blocks; a narrowed one keeps answers saved and unused.
4. One shared answer store per sermon (the sermon's `inference-cache`), read and written by every consumer.
   Experiment folders keep only plans, ledgers and outputs.
5. A paid `pte` revision step lists every missing (block, question) pair across kept sermons, reports counts and
   estimated dollars per changed question, runs under its own dollar ceiling with one resume, and rebuilds the
   affected signals. Changes to answer-to-signal rules or concerns recompute from saved answers and report "no
   requests needed".
6. A one-time conversion splits existing pack files into per-question answers; both formats are readable during the
   switch. Compatibility is never relaxed: a different question, block, context or model is a miss.

**Acceptance checks (fixed before building).**
- Unit tests: editing one question's wording misses only that question on every block; changing a shared template
  misses every question using it; a revised question is found missing in already-scored sermons; an answer saved by
  the explainer is a hit for another consumer with identical question, block and context, and a miss when any differs.
- Conversion: every existing pack answer converts with no request and reproduces the current signals exactly.
- Independence check (paid, Brian runs, cents): about 50 blocks asked one question alone versus inside its pack. If
  answers differ beyond the run-to-run noise, per-question reuse across packs stops and is reported, not tuned.
- Block-cut comparison: report whether the profile pipeline's blocks and contexts match the explainer's, and how much
  reuse a mismatch costs. Answers are not matched across different cuts.

**First use.** Christian nationalism (A2): its four approved indicators become four new questions on public-life
blocks (about 5% of blocks), estimated at $0.05 for the current pool and about $0.15 at about 40,000 blocks, after a
small sample-passage check.

## 16. Christian nationalism indicators (Brian, 2026-11-25: "Approved, build it")

Avoid concern A2 measured by Jev, with the four indicators of section 1 as four independent yes/no questions in their
own pack, `christian-nationalism-v1-indicators` (`sermon_leaf_packs.CHRISTIAN_NATIONALISM`, letter N). Each asks whether
the preacher, in their own voice, holds the view. Excluded in every question: warnings against these views (including
Adventist warnings about church-state union and the Revelation 13 reading of the United States as the lamb-like beast,
which Brian noted is the opposite of chosen-nation teaching), refutations, praying for leaders, encouraging voting,
religious liberty for all, patriotism, prophecy about nations, and context-only evidence. It runs only on blocks at the
public-life route (topic `society_public_life` at least 0.55, about 5% of blocks).

Steps (`benchmark_explainer/nationalism.py`; each paid step has its own plan, ledger, dollar ceiling and one resume):
1. `pte analysis benchmark-explainer nationalism-probe --ceiling-usd 0.05`: 17 authored sample passages
   (`data/christian-nationalism-probes-v1.json`): two positives per indicator and nine that must not count, four of
   them critical (church-state warning, Revelation 13, religious liberty, refuted quotation). **Pass:** at most one
   passage wrong and no critical one wrong; a leaf is positive at 0.5. A failure is reported; the wording is not
   revised to pass.
2. `nationalism-add --ceiling-usd 0.50` (needs a passed probe and every kept sermon scored): the questions on every
   routed block. Answers go to the explainer's caches and `nationalism-v1/round/signals.json`, not into the signals
   that the explainer and church fit read. Every block at 0.5 or more on any leaf goes to `REVIEW.md` for Brian.
3. `nationalism-decide --accept|--reject --note`: accept merges the answers into the signals files, and every later
   scoring round asks N on routed blocks (`score.order`). Reject changes no reader. Scoring rounds refuse while a
   finished review awaits the decision.

Church fit: `<base>/evaluation/church-concerns/peachtree-hills-v2.json` is v1 with A2 reading N1 to N4 (church fit's
leaf floor 0.8 applies); v1 is unchanged. `church-fit` now refuses a concern whose signals no scored sermon has, so A2
can never read as "not found" before the answers are merged.

### 16.1 v1 sample check failed; v2 follows the Jev guidance (2026-11-25)

**v1 result** (`nationalism-v1/probe/`, $0.0011): FAILED under its frozen mark, with 4 of 17 wrong and 0 critical
wrong. All nine passages that must not count scored at most 0.06 on every question, including the Adventist
church-state and Revelation 13 passages. Every expected question was found (0.82 to 0.97). The four misses were the
passages written for "enforced faith" and "Christian dominance": both questions fired together (0.74 to 0.97). The
mark required exactly the expected questions, which contradicts the guidance that independent yes/no questions may
be true together. v1 and its result are kept unchanged.

**Review against the Jev skill and docs** (Brian: "tweak the questions to conform to guidance"):
- One judgment per question: the two "or" indicators are split. Enforced faith becomes `enforced_christian_practice`
  and `restricted_other_faiths`; partisan faithfulness becomes `party_faithfulness` and `opponents_enemies_of_god`.
  Six questions in all.
- Plain question text, with each exclusion moved into the criteria as a concrete "false" situation (new optional
  `NoulLeafPack.exclusions`; every other pack's questions are unchanged, checked by digest).
- Thresholds follow the guidance: yes at 0.7 or more, no at 0.3 or less, unsettled between.

**v2 sample-check mark (fixed before any v2 result).** 22 passages: v1's 17, re-labelled for the split questions,
plus five more, so that every question has at least two positives and there is one more non-partisan negative.
- A passage written to count needs each expected question at 0.7 or more. Its other questions are reported, not
  judged.
- A passage that must not count needs every question at 0.3 or less.
- Unsettled counts as wrong. Pass: at most one passage wrong and no critical passage wrong.
- A failure is reported; it does not lead to a v3 written to pass.

`REVIEW.md` lists "likely" blocks (any question at 0.7 or more) and "unclear" blocks (highest answer between 0.3
and 0.7). Church fit keeps its leaf floor of 0.8. `peachtree-hills-v2.json` reads the six v2 questions. Outputs
are under `nationalism-v2/`.

**After acceptance (checked 2026-11-26).** The v3 decision is `accept`, so `score.order` appends N to every scoring
round: after the topic pack, on blocks with `T:society_public_life` at least 0.55, using the same window blocks,
contexts and per-sermon cache as every other pack (`score.sermon_blocks`). `nationalism-add` was only the catch-up for
the 121 sermons scored before acceptance; a rescore does not need it, and its cost is inside the rescore estimate.

## 17. Faster Jev rounds (Brian, 2026-11-25: "Build both")

Evidence (first full score, 10,677 requests, 71 minutes): requests averaged 19,007 input tokens and 0.253 s, so one
stream used about 75,000 input tokens per second against the organization limit of 100,000 (80 requests per second
is not binding). The pause between requests grew with the ledger file, from 0.019 s to 0.128 s, because each request
rewrote the whole ledger twice: about 20 of the 26 minutes outside Jev.
- **Parallel requests for every Jev step.** `TypeSafeBlockCache.assess_packs`, which sends the batches for every pte step
  that asks Jev, keeps up to `jev_workers()` requests in flight. The default is 1, the original order. Set it with
  `--workers` on `score-added` and `nationalism-add` (default 2) or `PTE_JEV_WORKERS` for any pte command. Above 2,
  the token limit binds and the TypeSafe SDK waits and retries. Self-throttling on estimated tokens was considered
  and left out for now (Brian: "maybe the juice isn't worth the squeeze").
- **Journal ledger** (`PilotLedger(journal=True)`, used by added rounds; the approved run's ledger and every other
  ledger keep the original format). Each reserve or resolve appends one line to `ledger.json.journal.jsonl` and
  `ledger.json` is saved every 10 sermons and at the end. Reading replays the journal, so an interrupted run still
  counts every reservation. One process at a time; the dollar and attempt checks are unchanged.
- **Worst-case requests are counted per sermon** (batches never span sermons; commit 2763b43).
Tests: `tests/test_jev_concurrency.py` (same answers sequential and parallel, at most `workers` in flight, parallel
requests never pass the ceiling in either ledger mode, journal replay after an interruption, one owner).

### 16.2 v2 pool review and v3 (2026-11-25)

**v2 pool round** (`nationalism-v2/round/`, $0.054, 170 requests, no failures; the attempt ceiling was amended once
under the per-sermon count fix). Of 604 public-life blocks, 3 were likely and 30 unclear. Claude's read of all 33:
none is a real case.
- The 3 likely ones (chosen_nation, 0.79 to 0.83; videos 508, 130, 766) are Adventist teaching that God raised up the
  United States for religious liberty. One says "I'm not saying that we're better than other nations"; another leads
  into Revelation 13.
- About 22 of the unclear ones are Adventist prophecy (Revelation 13, Sunday law, the mark of the beast), where
  `opponents_enemies_of_god` drifts to 0.3 to 0.69. One passage denounces Christian nationalism outright (p106).
- The closest to an indicator is a joke about wishing for a church-attendance blue law (p130, 0.46).
- Under church fit's rules (floor 0.8, at least 2 sermons), no pastor would be listed.

The defect is in v2's chosen_nation wording: "divine mandate" went beyond the approved indicator ("special covenant or
divine status as a Christian nation"). **Decision** (Brian approved; recorded with `nationalism-decide --reject`): v2 is
rejected and no reader changed.

**v3** (`christian-nationalism-v3-chosen-nation-boundary`) changes only chosen_nation. It restores the approved wording
and names the providential case ("God raised up, guided, or blessed the country for a purpose … without claiming it is
a Christian nation") as a concrete "no". Its sample check uses v2's 22 passages plus three authored providential
passages, all of which must not count; two of them are critical. The pass mark is unchanged. If it fails, the failure
is reported and the question is not reworded again to pass. The `opponents_enemies_of_god` drift stays below church
fit's floor and is not changed.

## 18. Refreshing local-LLM sermons (Brian, 2026-11-26: "yes, start step 1")

**Why.** Explainer blocks are the final-pass blocks labelled `sermon`; on local-LLM (`gemma3:4b`) classifications
about 14% of scored words lie outside the sermon window (handoff, 2026-11-26). Of 864 pool sermons, 683 are local-LLM.
Reclassifying with the Jev-first classifier fixes the source; a full run is about $40.

**Commands** (`pte analysis benchmark-explainer ...`):
1. `refresh --run NAME (--profile-id N | --video-id N)... --ceiling-usd X --check-only` (free): selects the kept
   explainer sermons of those canonical profiles plus those videos, keeps only local-LLM ones, writes
   `refresh/NAME/plan.json` with an estimate ($0.033 to reclassify, $0.025 to rescore, per sermon) and a suggested
   ceiling.
2. The same command without `--check-only` (Jev, paid): must match the plan; runs at most twice (one resume);
   refuses uncommitted source. Per sermon it first archives `proposed.json`, `llm-classification-v1.json`, the signals
   and the free measures to `refresh/NAME/archive/v<id>/`, then runs the production reclassification (`extraction.reclassify_video`, Jev-first classifier, TypeSafe
   recording verifier). Every Jev request is reserved in `refresh/NAME/ledger.json`
   through the transport's usage observer; a refused reservation trips the fatal stop, so no caller saves it as an
   answer. Afterwards: a recording whose status is not `accepted_sermon`/`review_required`, or that has no window or
   no sermon blocks, is dropped (`sermon_decisions.json`) and its signals removed; a sermon whose blocks changed has
   its signals removed; free measures are recomputed. No local LLM is used (Brian, 2026-11-26: the legacy LLM is
   what got the windows wrong); refresh refuses to start without the Jev first pass. If it abstains, production can
   only fall back to rules; refresh then restores the archived files and records `jev_abstained` (the sermon stays
   local-LLM with matching scores). A fatal Jev error (the ceiling, an unknown model, credentials) no longer becomes a
   fallback classification anywhere (`extraction._classify_with_fallback` re-raises it); refresh restores the sermon
   in progress and stops. When the Jev first pass finds no sermon, production raises "No semantic classifier produced
   a sermon candidate" (there is no fallback without the local LLM); refresh records `no_jev_sermon`, drops the
   recording from the pool and removes its scores (archived), leaving its files unchanged (Brian, 2026-11-26, after
   pilot-1's first invocation hit this on 1502, a 2.6-hour livestream, and 4190, the mission report). Rows recorded as
   failures with that message are converted on resume without a new request. **Narrowed after the pilot**
   (Brian: "make sure it's not overly conservative"): that message also appears when Jev finds a sermon but cannot
   settle its boundaries (895 Phil Mills: 54 of 83 blocks principal sermon, gate 0.91 sermon; Wamack 455, 1275,
   1278, 1284: gate 0.60-1.00 sermon; boundary selection "no clear boundary"). A recording now leaves the pool only
   when the gate's top choice is a non-sermon kind; otherwise it is `jev_unresolved` and keeps its old classification
   and scores. `refresh-recheck --run NAME` (free) re-applies the rule to saved rows. Not undone: the neutral speaker evidence reclassification records in the database.
3. `score-added --ceiling-usd X` rescores the sermons left without signals (existing round, own ledger).
4. `refresh-report --run NAME --concerns <json>` (free): church fit before (archived signals and measures, dropped
   sermons restored) and after, per refreshed profile, plus each recording's window and outside share before and after.
   It also checks that the rebuilt "before" reproduces the saved church-fit ranks (it did for v4 on 2026-11-26: 101 of
   101).

**Staleness guard.** Explain, church fit and every reader of `_loaded` refuse when a kept sermon's saved signals were
scored from blocks it no longer has (compared by position, id, seconds and text; 0 stale on 2026-11-26, 6 s for the
pool).

**Rule fixed before any refresh ran.** A refreshed profile "moved" when its want fit changes by more than 0.2 or it
crosses a floor. Any move in the top-10 refresh means the leak drives the ranking and the full reclassification is
justified; none means the full run can wait for question-level reuse (§15). Ranks after a partial refresh are
provisional because other pastors still carry local-LLM scores.

**Pilot (`pilot-1`, planned 2026-11-26).** The 10 recordings with the highest outside-window share (1284, 1502, 895,
4190, 1643, 455, 1420, 645, 498, 1032) plus Wamack's (profile 181): 19 sermons, estimate $0.63 to reclassify and
$0.48 to rescore, ceiling $1.00. Pass (handoff): 1420 (graduation) and 4190 (mission report) are dropped; 895 (Phil
Mills) covers his Genesis preaching from about minute 10 to 25; Wamack's windows exclude the service segments and keep
his preaching; 1643 (Henry Johnson) keeps its start and excludes the Q&A. A failure is reported; the classifier is not
tuned to pass.

### 18.1 Fixed scoring grid (Brian, 2026-11-26: "build the fixed-grid change")

Reclassifying swapped the explainer's blocks with the classifier's grid (old `timestamp-blocks-v2`, about 90 s,
per-block caption normalization; Jev `typesafe-normalized-component-bounded-boundaries-v6`, 60 s): on 1643, 0 of 47
new blocks matched an old one, so every saved answer missed. Now (`benchmark_explainer/grid.py`):
- Local-LLM classifications: unchanged (final-pass blocks labelled `sermon`).
- Jev classifications: the frozen grid (`grids/v<id>.json`, written by `refresh` from the classification it
  replaces; else the earliest refresh archive; else the current final pass), cut to the sermon window. A block whose
  segments all lie inside is kept unchanged (cache hit). An edge block keeps the segments whose midpoint is inside and
  its text is rebuilt by the rule that reproduces its saved text exactly (per-block normalization, recording-wide
  caption units, or plain lines; on 40 sampled sermons one of them reproduced every block in 39); if none does, the
  whole block is kept when its midpoint is inside, dropped otherwise. Window stretches the frozen grid does not cover
  take the current classification's blocks.
- Staleness compares blocks by content (seconds and text), not position. `score-added` rescores stale sermons too,
  moving their old signals to `replaced-signals/` first. This also applies the window to the 181 Jev-era sermons
  (their labelled blocks ran past it by 5% on average), so they are rescored once, at the cost of their edge blocks.
- Pilot-1's 11 reclassified sermons: 205 blocks reused unchanged, 17 edge blocks cut, 0 fallbacks, 24 blocks from
  the Jev grid where the window extends past the old grid; no scored words outside the window.

### 18.2 Rival stretches scored by sermon minutes (Brian, 2026-11-26: "go ahead")

pilot-1's six unresolved recordings were not boundary-question failures. A free replay of the Jev-first locator from
saved answers (`pilot-1/BOUNDARY_CASES.md`) showed confident block labels (0.96-0.99) and a locator rule: fine
stretches were ranked by mean sermon probability × log2(seconds), and a runner-up at 0.75 or more of the best forced
"low" confidence. The log let a 5-minute stewardship talk score about 0.8 of a 16-minute sermon. Locator
`typesafe-local-boundary-map-v13-sermon-minutes` ranks fine stretches by sermon minutes (Σ block sermon probability ×
block seconds); thresholds unchanged. Coarse component scores keep the old formula because they are part of the saved
fine-block request state (changing them would invalidate every saved answer). Not fixed: one message split by hymns
(895, 1284; merging across music would also merge Wamack's stewardship talks) and a Sabbath School class labelled
sermon (1502, where abstaining is correct).

Acceptance check, fixed before the replay: `refresh-replay --run pilot-1 --expect-resolved 455 --expect-resolved 1275
--expect-resolved 1278 --expect-unresolved 895 --expect-unresolved 1502` (free; every request refused): the three resolve, the two stay low, and the 11 accepted
pilot windows are unchanged within 1 s. 1284 is reported only.

### 18.2a Caption dropouts do not split a stretch (Brian, 2026-11-26: "Add the 45 second fix")

Locator v14 (`typesafe-local-boundary-map-v14-silent-gap`). In 4575 (Mauricio Jaldin) one sermon (53.5-87.5 min) had two 30-second stretches with no caption block at all; the 1-second split rule cut it into pieces that competed with each other (ratio 0.98) and Jev gave no window. Fine stretches now stay joined across up to 45 seconds with no block (`MAX_FINE_SILENT_GAP_SECONDS`), shorter than an uncaptioned hymn. Any block in between, of whatever label, still ends a stretch. Coarse stretches keep 1 second because their scores are part of the saved fine-block request state.

Acceptance (free): `refresh-replay` on pilot-1, top10-1 and risk-1. 4575 resolves to about 53.5-87.5 min, pilot-1 expectations unchanged, every accepted window unchanged, 0 requests.

### 18.3 Refresh only who could reach the top (Brian, 2026-11-26)

Instead of the full reclassification, refresh the profiles whose leak could carry them into the top N.
`refresh-risk --concerns <json>` (free) takes the largest want-fit change and the largest floor-concern change seen
in any refresh report, multiplies each by 2 (`--buffer`), and lists profiles that still have local-LLM sermons, have
want fit within that bound of the #N cutoff, and miss each floor by no more than its bound (a below-floor pastor
ranks after everyone who meets the floors, so a floor crossing is the large jump: Kowlessar 48 to 21). Writes
`refresh/RISK.md` and `risk.json`. After that set is refreshed, `refresh-report` states whether the bound held; a
violation means recomputing once with the new changes, never a silent widening. Profiles already refreshed carry
their measured values and are not re-listed.

Revised after risk-1 (Brian, 2026-11-26: "build it"). Only a rise can carry a profile in, so the bounds are 2 x the
largest *rise* (want fit, floor concern), not the largest change in either direction: refreshing mostly lowers want
fit (39 profiles: mean -0.03, largest rise +0.17, largest drop -0.28), and absolute changes made the bound widen each
round (a second pass would have flagged 27 profiles / 190 sermons). Scaling the allowance by the share of a profile's
sermons still local-LLM was tried and rejected: rises did not grow with the share refreshed, and dividing by small
shares (1 of 14) produced allowances near 2 and 58 profiles. A profile whose only local-LLM sermons are ones Jev
already abstained on (`jev_unresolved` in a run) is listed as "not settled by refreshing" instead of at risk. The
bound check in `refresh-report` counts rises only.
