# Current agent handoff

**2026-11-26 (late): missing pastors traced to the identity backlog; re-matching running.** Vyhmeister benchmark
shortcut reverted (`5e20bee`; Brian wants the pipeline to profile him). Of 2,479 transcribed recordings, 806 are in
the pool. Coordination report (`<base>/logs/identity-coordination/identity-coordination-v2-817b6c79….json`): 930
accepted sermons need matching (917 stale: last matched with association v8; v9 2026-10-23 changed name sources, v10
2026-11-01 alias/fuzzy names; voice comparison unchanged; v8 outcomes: 616 insufficient evidence, 174 no match, 99
proposed, 28 ambiguous); 229 blocked (206 archived media: `/Volumes/home/SermonExtractorAudio` not mounted, no cached
clips); 301 wait on content review; 356 rejected (mostly gemma); 156 attributed but profile not pooled (23 unnamed
analyzed profiles, e.g. 278 = Apison/Vyhmeister, Hallam, Baciu, Finley). The shadow-only coordinator never attaches
matches; attachments need review or an approved assignment policy. All 930 have cached voice clips in
`<base>/evaluation/speaker-pairs/cache` (28 GB), so matching runs without the archive. Brian is running
`caffeinate -i pte identity dispatch-associations --limit 1000 --jobs 2`. Next: `association-work-status`, then
review/attach proposals (or decide on an assignment policy), name unnamed profiles (`analyze-profile-metadata`),
`pte analysis backfill`, `add-pool`, then check-only Jev refresh/scoring estimate (likely $25-50 for several hundred
new sermons). Vyhmeister's 70 named 2022-23 videos were intentionally never downloaded.
- **Machine assignments now count for profile analysis (`b3ca122`, Brian: "build the machine assignment change").**
  `resolve_profile_sermon_scope` = reviewed members + active machine assignments; reviewed attach elsewhere or detach
  here wins; revoked drops out at the next backfill. Exemplars, exports, review unchanged. No current profile changes
  (0 active; the 90 confirmed already have reviewed attachments). Track record before this: 90 confirmed, 0
  contradicted, 156 revoked as stale. Name conflicts are rare (1 of 2,675 latest results, a misspelling now routed to
  variant approval); the binding limit is the 2-exemplar voice bar (1,728 insufficient evidence). **Still to do:**
  after the run, check the human-on-loop policy pins (association policy sha, model fingerprint) against the v10
  results; activate with `pte identity run --all --apply-automatic`; spot-check a random 20 activated assignments
  (stop at >=2 wrong; investigate 1) before backfill and add-pool.

**2026-11-26 (night): pastor eligibility tracking built.** One JSON per church search,
`<base>/evaluation/eligibility/peachtree-hills.json` (church = concerns version without `-vN`); no entry = eligible.
Entries: `permanent` (Brian knows something that removes the pastor) or `until` a date (under 2 years at the current
church: started + 2 years; a partial date counts from the end of its month/year). `pte analysis eligibility prompt
--concerns <json> [--top 15]` writes `peachtree-hills-research-prompt.md` (top 15 eligible, with church channels from
our data) for Brian to give ChatGPT; it asks for a fixed table (key, current church, role, start date, precision,
confidence, URLs). `eligibility mark --pastor p57 (--permanent | --started YYYY-MM | --until DATE) --reason ...
[--current-church] [--source]`, `eligibility clear`, `eligibility list --concerns`. `pte analysis church-fit` leaves
ineligible pastors out of FIT.md's list (full-ranking rank kept, named separately with reason) and records them in
fit.json; the ranking itself and refresh-risk are unchanged. **Waiting on:** Brian's ChatGPT findings; then mark
entries (review each row's source first; "unknown" start dates are not marked without Brian's decision).
- **Findings applied (2026-11-26).** ChatGPT found no start date for any of the top 15. Sources checked (bulletin text
  extracted, staff pages fetched). Marked permanent (Brian approved): p272 Brantley and p111 Knight (local elders,
  Atlanta Metropolitan; pastor is Paige), p199 Lynch (Riverview A/V director; pastor is Monsalve p118), p266 Lois King
  (local elder; husband Donald King is pastor). Brian: the 2-year rule counts **time at the church**, not the role
  (Korp eligible: at Duluth since at least July 2024). Jaldin (#5) is an **intern pastor** at Calhoun: left
  eligible, start unknown. Tenure evidence otherwise: Battle at Dublin since at least Aug 2023; Lewellen at
  Collegedale since at least 2020 (administrative/associate pastor); Michael, Waters, Wamack, Paige, Hall, Tenold
  unknown (page dates are not appointment dates); Smith (#12) identity not verified. The eligible top 10 now runs to
  #13 (Korp); refresh-risk still uses the full ranking (cutoff Knight +0.76), so it does not yet reflect eligibility.
- **Vyhmeister (Brian asked where he lands):** not ranked: profile 5 is `unprofiled` (no voice-attributed
  recordings; backfill dry run skips him). Same shape as Gibson/Asscherick, so added to `BENCHMARK_PASTORS` as b5
  (`b4dc6ce`): 31 of 66 extracted Apison recordings have a sermon window (mostly 2022-2023; 2026 uploads are events).
  Handed: `add-sermons` (free) then `sermon-review` (flagged only). Next: refresh his local-LLM recordings by
  `--video-id` (~$1), `score-added`, `church-fit`. Current church and tenure unknown.

**2026-11-26 (late night, later): pilot-1 ran and FAILED its review; refresh-report read; top-10 refresh on hold.**
- **Runs.** Reclassify $0.547 (two invocations). Outcomes: 11 rescored (`stale`), 1420 graduation `dropped`, 4190
  mission report `no_jev_sermon` (dropped), 6 `jev_unresolved` (895, 455, 1275, 1278, 1284, 1502: gate says sermon but
  Jev's boundary step answered no_clear_boundary; old classification and scores kept, `96616da`). Fixed scoring grid
  built (`efa2e53`) before `score-added`.
- **Pilot review against the fixed criteria: FAIL.** Drops PASS (1420, 4190); 1643 PASS (keeps start, excludes Q&A);
  895 FAIL (no Jev window); Wamack partial (4 of 11 unresolved; 4079 starts late, 1276 ends early); 498 ends early.
  The failing component is Jev's boundary selection (no_clear_boundary on full services, mid-sermon cuts).
- **refresh-report** (`<base>/evaluation/benchmark-explainer-v1/refresh/pilot-1/REPORT.md`). 1 of 9 profiles moved:
  Jaime Kowlessar (3 sermons) crossed the W1 floor, rank 48 to 21, driven by v498, one of the early-ending windows.
  Wamack (top-10, rank 5 to 3) changed +0.15, under the 0.2 rule. The rebuilt "before" no longer reproduces the saved
  v4 ranks (the pool was rescored since). The report's verdict said "full reclassification is justified"; that
  overstated the §18 rule, which decides only on top-10 profiles. Fixed in `d1204e2`: a partial run now says it is not
  the decision test.
- **Failure cases prepared** (`<base>/evaluation/benchmark-explainer-v1/refresh/pilot-1/BOUNDARY_CASES.md`/`.json`;
  offline replay of the Jev-first locator from saved answers, 0 requests). Correction: the boundary question is not
  the cause. Jev's block labels are confident (0.96-0.99). The locator scores sermon-like stretches as mean
  probability × log2(seconds), so a 5-minute stewardship talk scores ~0.8 of a 16-minute sermon; a runner-up at ≥0.75
  forces "low" and production abstains. 455, 1275, 1278: right stretch selected, rejected by that rule (locator
  defect). 895, 1284: one message split by hymns (merging across music would also pull in Wamack's stewardship talks;
  not proposed). 1502: Sabbath School class labelled sermon (abstaining is correct). 498, 4079, 1276: 2-4.5 min edge
  label errors.
- **Next (proposed, not approved).** Score stretches by sermon minutes (Σ block probability × seconds); same
  thresholds. Free acceptance replay: 455/1275/1278 resolve to their selected stretch; 895, 1502 stay unresolved; the
  11 accepted pilot windows unchanged. Top-10 refresh stays on hold until then.
- **Done (2026-11-26):** locator v13 built (`ddf4c71`); `refresh-replay` PASS (455/1275/1278 resolve, 895/1502 stay
  low, 11 windows unchanged, 0 requests; 1284 now resolves to a 7-minute fragment, not re-applied). `pilot-1b`
  re-applied the three ($0.0001 reclassify, $0.0046 rescore): outside-window share 0% for all three; Wamack want fit
  +1.15 to +1.07 (rank 3 to 5, not a move), drops in W4/W5/W6/W3, W1/W2 slightly up. Proposed next: a free
  short-window (<15 min) review list in the refresh report, then the top-10 refresh (~$4.60), the decision test.
- **top10-1 (2026-11-26): no top-10 profile moved** (largest change Waters +0.17, Brantley +0.16; Tenold 8 to 15).
  By the fixed rule the full run can wait. Cost $2.38 reclassify (72 sermons) + $0.13 rescore (fixed grid reuse).
  Unresolved kept: 803 (Knight), 4575 (Jaldin). Short windows: 246 (Knight, a Vacation Bible School program, 8.7 min:
  likely not a sermon under the inclusion rule) and 1284. `refresh-risk` (built `6830f2c`, Brian's option): bounds
  0.34 want fit / 1.62 floor (the floor bound comes from Kowlessar W1 -0.78 to +0.03, 3 sermons); 18 profiles, 100
  local-LLM sermons, realistic ~$3.50. Handed to Brian as run `risk-1`.
- **risk-1 (2026-11-26):** 18 profiles; bound held (largest change Whitman -0.28, under 0.34). Moves outside the top
  10: Carney and Kowlessar below the W1 floor, Whitman, Spano, Jacobs down. Paige (p105) entered at #8. Fixed a
  `refresh-report` crash on a rejected recording's empty window (`6d49964`; 1022 Carney baptismal service). Brian
  dropped 246 (VBS) and 803 (leader-led discussion, not a sermon); kept 3956 (Hall). Knight then rose to #10 (+0.76);
  #10-#13 are within 0.12 (near-tie). Top 10 is fully refreshed except Jaldin's 4575.
- **Risk rule critique.** It bounds |change|, but only rises can carry a profile in; refreshing mostly lowers want
  fit (39 profiles: mean -0.03, largest rise +0.17, largest drop -0.28), and the bound can only widen each round
  (second pass would flag 27 profiles / 190 sermons). Rises only: 3 profiles / 4 sermons (Korp 46 and Jagitsch 351
  are unresolved and cannot be settled by refreshing; Shultz 2 sermons). Floor bound rests on one 3-sermon profile.
- **Locator v14 (`f51ea64`, Brian: "Add the 45 second fix").** Up to 45 s with no caption block does not split a fine
  stretch (4575: one sermon cut by two 30 s caption dropouts). Coarse pass unchanged. Replay: pilot-1 PASS; 4575
  resolves 53.5-87.5 min, 0 requests. Real v14 edge changes: 1134 start 38.0 to 30.6, 4009 end 106.9 to 115.1; 840,
  4009 would need new requests. **Known limitation, not investigated (Brian: leave as-is):** the replay does not
  reproduce some saved top10-1/risk-1 windows even under v13 (316, 318, 397, 1215, 484 identical under both; 318 saved
  a window, replay says low; 245 needs a request under v13). Do not use top10-1 or risk-1 as replay baselines for a
  future locator change until explained; pilot-1 remains valid. Future refreshes use v14 (pool mixes v13/v14 windows).
- **jaldin-1:** 4575 re-applied (53.5-87.5 min, 0% outside; Jaldin -0.01, stays #5). The top 10 is now fully
  refreshed. **refresh-risk revised (`33da6a4`, spec §18.3):** bounds from the largest rise (0.34 want fit, 1.62
  floor); share scaling tried and rejected. At risk: Shultz (p185, #44, W2 -0.21, 2 sermons, ~$0.12), handed to Brian
  as `risk-2`. Not settled by refreshing: Korp (#13, v46), Jagitsch (#43, v351). The simulation is deferred.
- **risk-2 done:** Shultz -0.10, still below W2, #44 to #50; bound held. Short window 1592 (13 min; was 13.6 before,
  likely a short sermon). **Refresh state:** ranks 1-16 fully on Jev windows (Korp #13 has only unresolved v46 left);
  first profile with old sermons is Shaw #17 (+0.40, 13). 32 of 101 profiles fully refreshed; 362 of 806 sermons on
  Jev, 444 still local-LLM; 4 unresolved (46, 351, 895, 1502). Cutoff #10 Knight +0.76; #16 Jacobs +0.48 is 0.28
  below it, more than the largest rise (+0.17). **For peachtree-hills-v4 the refresh question is settled.**
- **Open, not started:** near-tie at #10-#13 (Knight +0.76, Tenold +0.68, Smith +0.65, Korp +0.65); simulation /
  per-pastor bootstrap of rank ranges deferred (~6 min CPU for 2,000 runs, free). Remaining 444 sermons (~$26) matter
  only for ranks below ~#16 or another church's concerns. Replay mismatch on top10-1/risk-1 not investigated.

**2026-11-26 (late night): refresh built (spec §18); pilot planned, not run.** Commits `592e7d2` (transport usage
observer), `06454a7` (staleness guard), `e0fb989` (`refresh`), `15c00c9` (`refresh-report`), `fb59e83` (fatal Jev errors no longer become fallback
classifications in `pte reclassify` either; abstained sermons are restored). `pilot-1` plan written
(19 sermons, ceiling $1.00). Brian runs: refresh, `score-added`, `refresh-report`; then the assistant reads the windows
against the pilot pass criteria. Refresh uses no local LLM (Brian: the legacy LLM got the windows wrong); a Jev
abstention falls back only to rules, which refresh undoes (`jev_abstained`). Not yet run against live Jev.

**2026-11-26 (night): reclassification scoping — costs, gaps found in code, nothing run or built.**
- **Pool by classifier.** 864 explainer pool sermons: 683 local-LLM (`gemma3:4b`), 181 Jev. Full reclassify + rescore
  of the 683 is about $40 (reclassify about $0.033 each, rescore about $0.025 each; the nationalism pack is inside the
  rescore). The church-fit top 10 (v4) hold 79 legacy sermons of 88: about $4.60. Words outside the window among
  the top 25 range from 2% to 28% (Wamack 28%, Andy Nash #18 26%, Curt DeWitt #21 22%).
- **Gaps before any reclassify-and-rescore (not built).** `score-added` skips a sermon whose `signals/v{id}.json`
  exists, so a reclassified sermon keeps stale signals silently; `reclassify_video` overwrites `proposed.json` and the
  classification file in place (earlier readings lose their inputs unless copied first); nothing removes a
  gate-rejected sermon from the pool. Proposed entry point: `--profile-id` (canonical profile, all sources), check-only
  mode, before/after concern scores, rank marked provisional while the pool is mixed.
- **Jev request shape (spec §15, §16).** Nationalism already runs in the same scoring pass with the same blocks and
  contexts. Packs are separate requests and each repeats the context under its own state key; a shared key saves about
  8-10% but invalidates every saved pack answer. Keep the current shape.

**2026-11-26 (late): top-five dossiers built but on hold — scored blocks leak outside the sermon window on LLM-era
classifications; a Jev reclassification pilot is proposed.**
- **Dossier state.** Calibration (Henry Johnson): full-text summaries 17 of 17; write-up from summaries only (no
  numbers, so nothing measurement-related can leak); cross-sermon arcs and positions found the apologetics sequence;
  the secret-rapture stance is still missing because no summary mentions it. Internal measure notes are a second call
  sharing the system message and summaries (prompt-cache prefix); both calls now use the same reasoning effort and the
  notes call follows its write-up, with pastors concurrent (`5f8b75c`). One cache hit in five (Jonathan Michael,
  5,888 of 6,743 tokens); prefixes are 2,700-7,500 tokens. Top five built (`<base>/evaluation/dossier/
  peachtree-hills-v4/`, $1.56, 64 of 64 sermons, no failures); the four "measurement talk" flags were ordinary English.
  **Hold them**: Wamack's #2 and #7 summarize whole services (announcements, children's story, stewardship talk), and
  the write-up attributed a tithing stance and a communion position to him from those segments.
- **Root cause: the explainer's blocks bypass the pipeline's sermon window.** `public_set.sermon_blocks` takes every
  final-pass block labelled "sermon" and ignores `sermon_window`. 14.3% of scored words lie outside the window; 63 of
  106 pastors exceed 10%. Church fit, the explainer, all validations and the dossiers read those blocks; the free text
  measures (sermon length, Scripture density) already use the window, so the two kinds of measure read different
  stretches. By classifier: local-LLM `adaptive_llm_v7/v8` (632 sermons) mean 14% outside, 27 windows under 15
  minutes; Jev `typesafe_first_v9-v17` (180) mean 5%, median 0%, 2 short windows.
- **Sample check (10 worst recordings).** The window excludes service content correctly in about 6 of 10; it cuts
  real preaching in about 3 (Phil Mills v895 starts on a hymn and misses Genesis 10-25 min; Wamack v1284 is 7 minutes;
  Henry Johnson v1643 starts about 9 minutes late but correctly excludes his Q&A); 2 recordings are not sermons at all
  (v4190 a guest's mission report, v1420 a school graduation). Both were LLM-classified, so the recording gate never
  saw them (Brian: "graduation should have been dropped by the reclassifier gate").
- **Proposed next (not approved): a Jev reclassification pilot** of about 20 recordings (the 10 sampled plus
  Wamack's 11; about $0.70 of Jev) with `pte reclassify --video-id N`. Pass: the graduation and mission report are
  rejected by the gate; Phil Mills' window covers his Genesis preaching; Wamack's windows exclude the service segments
  and keep his preaching; Henry Johnson's keeps its start and excludes the Q&A. If it passes, the corpus run: about
  $21 to reclassify 632 LLM-era sermons (median 790k Jev input tokens, $0.033 each), about $16 to rescore their
  blocks, $1-2 for the nationalism pack, then backfill, `add-pool`, `score-added`, church fit, re-validation and new
  dossiers. A free interim alternative (filter scored blocks to the window at load) was weighed and set aside in favour
  of fixing the source; earlier readings stay recorded unchanged.

**2026-11-26: explainer finished (E1 pass, E2 fail); church fit is the lead track; its validation check is next.**
- **Jev rounds done.** Round 2 (490 sermons) hit a TypeSafe "400 Unknown model: jev-1.13.0" outage at 00:16Z
  (398 scored, 92 failed); the one resume finished it ($12.26 known, plus $0.91 held for rejected calls). Round 3
  scored the 11 merged Trelfa/Jenkins sermons ($0.22). Every active explainer sermon is scored.
- **One Jev interface** (`jev_transport`, commits `682bc24`, `fa015af`, `22eec49`). Active SDK callers forward
  requests unchanged through it; fatal errors (unknown model, auth, permission) stop the run at the first request and
  are never cached or saved as an answer. Exceptions, left unedited because frozen packets fingerprint their source:
  G1/G2 feasibility reviews and the raw-HTTP senders `evidence_requests.py`, `typesafe_selection_execution.py`,
  `evidence_supply_revision.py`. `tests/test_jev_transport.py` fails on any other direct caller. Before editing any
  file, check for fingerprints (path literals like `ROOT/'src/...'`, `file_hash(X.__file__)`, `implementation_files`).
- **Explainer result** (`<base>/evaluation/benchmark-explainer-v1/REPORT.md`). E1 PASS (Gibson 10/0/0, Asscherick
  6/0/0); E2 FAIL (2 of 5 supported each; needs 4). At Brian's request the assistant made 6 trait marks, the ranking
  picks and all shortlist judgments; the report's "Who judged" section and `explain_review_provenance.json` record
  this. Defect found: distance ranking admits pastors at ~0 or the opposite side on a chosen trait (Lopez 0.0
  Adventist identity, Gibson 0.3 creation, Dempsey). An E2 v2 (each chosen trait on the benchmark's side of the pool
  median) was proposed, not approved.
- **Church fit, re-read on the widened pool** (101 pastors; `<base>/evaluation/church-fit/peachtree-hills-v2/FIT.md`).
  Earlier top 5 mostly held (Battle 1→2, Jonathan Michael 2→3, Waters 4→4, Kimbley 5→8; Korp 3→17). Explainer-matched
  pastors sit mid-pack (Ezell 45, Marawanyika 54, Bradshaw 63; Gibson 55, Asscherick 93): the benchmarks are not a
  proxy for Peachtree's needs. Thin samples lead (Jaldin #1 and Battle #2 have 4 sermons). A2 covers only the 121
  original sermons; the ~500 added sermons are not scored for it (small paid `nationalism-add`, about $1).
- **Church-fit validation check: PASS, narrowly (4 of 5)** (`<base>/evaluation/church-fit-validation-v1/RESULT.md`;
  plan frozen first; assistant-judged at Brian's request). Matches: Jonathan Michael and Mark Waters (strong), Joseph
  Wamack and Lee Whitman (moderate). Not: Tony Kimbley, below typical on Christ-centered preaching (the first high
  want) and lifted by evangelism. Findings: want fit averages concerns, so a pastor below typical on a high want can
  rank top 10 (the same compensation defect as explainer E2); "Full Service" recordings let announcements into the
  sermon window (Wamack); none of the five has A2 coverage. Proposed next: a floor rule (each high-importance want at
  least typical) shared by church fit and explainer E2, checked by re-judging; not approved yet.
- **Why Andrew Korp fell from #3 to #17.** He went from 6 to 11 recordings, and 6 of the 11 are now nights of one
  evening evangelistic series ("Echoes of Love"; four share the copied title "Night 3" but are different recordings,
  under 30% shared wording). Series nights proclaim rather than ask listeners to witness or serve: W4 +1.7 to -0.1,
  W5 +1.6 to +0.7. The pool doubling moved "typical" too. His new A1 flag is a false positive ("Please go vote… but
  don't put your hope in it"). Counting a series as one unit was raised; Brian is skeptical it is worth another moving
  part, so it is not proposed. The floor rule would also exclude Korp (W3 -0.36 below typical).
- **Concerns v3 and the floor (built, `a708ebd`).** `peachtree-hills-v3.json` (Brian approved): floor on W1 and W2 (at
  least typical, or ranked after everyone who meets them); W3 renamed "Practical, concrete preaching" and lowered to
  medium (the discipleship topic is in about 38% of a typical pastor's blocks; the equipping skill moved to
  `interview_only`); W5 Service raised to high (questionnaire Q11, Q21-Q23, Q28, Q29 and the pastor summary), not a
  floor. Reading: `<base>/evaluation/church-fit/peachtree-hills-v3/FIT.md`; 37 of 101 meet both floors; Korp back to
  #12, Kimbley #39, Asscherick below both floors. Validation v2 (`church-fit-validation-v2/RESULT.md`): PASS 4 of 5
  again — Michael, Waters, Dustin Hall, Wamack match; Ronald Isreal does not (his rank rests on service in 3 of 12
  sermons). Finding: concern scores weigh the pool share, not breadth, so a concern concentrated in a few sermons can
  carry a pastor once its weight rises.
- **Breadth in the concern score (built, `459e466`; concerns `peachtree-hills-v4.json`, Brian: "use breadth in the
  concern score").** With `"concern_score": "share_and_breadth"`, a want concern's score is the mean of the share
  score and the robust z of breadth (share of his sermons on the want side) against the pool; older files unchanged.
  Reading `church-fit/peachtree-hills-v4/FIT.md`: 32 of 101 meet both floors; Isreal 9→22, Jonathan Michael #2,
  Whitman below the W1 floor (1 of 7 sermons) →36. **Validation v3: PASS 5 of 5** (`church-fit-validation-v3/RESULT.md`):
  Michael, Wamack, Waters, Dustin Hall, and David Tenold (new, moderate: meets the high wants, but his distinctive
  emphasis is prophecy, 21% of blocks — whether that suits Peachtree is Brian's call). Thin samples still lead overall
  (Battle, Jaldin, Brantley: 4 sermons each). v4 is the current reading.
- **Reviewer dossier (built; calibration run pending).** Modelled on Brian's ChatGPT file
  `~/Downloads/Henry Johnson — Sermon Summaries & Preaching Profile.md`. Built in order: `deepinfra_transport`
  (`5ae8c34`; one DeepInfra interface for new code, same contract as `jev_transport`; the frozen senders
  `deepinfra_requests.py` and `deepinfra_streaming.py` stay as named exceptions), `dossier/sermon_input.py` (`d0a3cdf`;
  block outline from saved topics/leaves plus text only for salvation/ask/public-life blocks, each topic's strongest
  block and the ends: 35% of Henry Johnson's words), and `pte analysis dossier` (`01f87d5`). Model DeepSeek V4 Pro:
  summaries reasoning low with a 32k output cap, profile reasoning high with 64k (Brian: thinking consumes output;
  8k is not enough); a capped response is a costed failure, never retried larger. Calibration acceptance (fixed
  first): at least 15 of 17 Henry Johnson sermons state the reference's main point or a transcript passage justifies
  the difference; no profile claim without a cited sermon. Note: church fit puts Henry Johnson below the W2 floor
  (#62) while the reference calls him "strongly grace-oriented" — the calibration should explain that.
  Calibration: `pte analysis dossier --base-dir <base> --concerns <base>/evaluation/church-concerns/peachtree-hills-v4.json
  --profile-id 139 --compare "<Downloads>/Henry Johnson — Sermon Summaries & Preaching Profile.md" --ceiling-usd 2.00`
  (about $0.95). Then, only if it passes: the same without `--profile-id/--compare` and `--ceiling-usd 6.00` for the
  top 5 (about $3.64).
- **Calibration results** (`<base>/evaluation/dossier/calibration-p139/CALIBRATION_RESULT.md`). Selected-text input:
  PASS 16 of 17 ($0.32); the miss (Matthew 21) came from the selection dropping the entry exposition. Brian asked
  whether Jev helps the summary at all; the selection saved only about $0.01 per sermon, so the input became the full
  text with each block's saved labels as its header (`full-text-v2`, `a3aa5a0`): PASS 17 of 17 ($0.51). Profiles are
  comparable (single-run variation). DeepInfra concurrency mirrors Jev (`996e63a`: `PTE_DEEPINFRA_WORKERS`,
  `--workers`, default 8, at most 200 per model); progress shows spent vs held (`2029af2`). Next: the top five,
  about $2 at the calibration's rate.
- **Sermon rule and recording-format audit.** Brian's rule: one principal speaker preaching; seminars in.
  `pte reclassify --gate-only` (report-only, question `recording-program-format-v1`, two Nouls) passed its frozen
  check set 20/20, 0/5, 0/26 and audited 2,125 accepted recordings ($0.06): 114 out, 570 review. Transcript reading
  showed "Lessons from Daniel" (981, 984) are sermons, and single-speaker studies (1270, 1272, Finley's Weekly Bible
  Study) are monologues with appeals; Sabbath School classes are interactive (caption `>>` speaker changes 13-53 per
  1,000 words vs 0-9). Open for Brian: refine the rule to "several people take turns = out" (Finley's studies would
  come back in). Production gate unchanged; adopting the questions would reclassify only the 114.
- **Explainer drops this session** (`sermon-decide`, which now also drops pool sermons): 598 funeral; 4197, 4205
  Bible Answers Live; 560 Sabbath School; all 9 Skaggs (p140) recordings (discussion classes). `add-pool` now skips
  recordings the classifier rejected as no sermon. Upstream gap: sermon analysis still admits `rejected_no_sermon`
  extractions with a stale rule-based window (p80 profile includes the funeral).
- **Profiles.** Merged 243→140 (Skaggs), 254→110 (Trelfa), 246→133 (Jenkins). `review-speaker-pair` now uses an older
  observation's verified clips when the newest needs the unmounted archive (`9a9dc2a`). Naming proposals for the 20
  remaining unnamed profiles: `<base>/evaluation/unnamed-profiles-v1/PROPOSALS.md` (4 merge reviews, 4 strong names,
  7 channel-pastor guesses, 5 skips); the metadata-name step never ran on new profiles (run
  `pte identity analyze-profile-metadata --all`, small paid). p204 duplicates p102 (Bruce Hehn).
- **Pre-existing unrelated test failures:** `test_sermon_source_material_review` (import),
  `test_speaker_profile_promotion` consolidation case, `test_leaf_evidence` stage-three cap.

**2026-11-25 (later): wider-pool Jev round handed to Brian; question-level reuse approved.**
- Brian runs `add-pool`, then `score-added --ceiling-usd 17.00` (about $11 for 491 sermons). Little reuse is
  expected: 589 of the 627 waiting sermons have no Jev answers anywhere (production only ran Gemma window passes), and
  no other unused answer store exists. Then `church-fit`.
- Christian nationalism (A2) built (section 16): Brian runs `nationalism-probe`, then after `score-added`,
  `nationalism-add`, reads `REVIEW.md` and runs `nationalism-decide`. Concerns `peachtree-hills-v2.json` reads it.
- Faster rounds (section 17): parallel Jev requests in the shared block cache (`--workers 2` or `PTE_JEV_WORKERS`)
  and a journal ledger for added rounds.
- Next build: question-level answer reuse and one shared per-sermon answer store
  ([BENCHMARK_EXPLAINER.md](BENCHMARK_EXPLAINER.md) section 15, with its acceptance checks). Christian nationalism
  (A2) was built as its own pack instead, so it does not wait on this.
- **Future enhancement (Brian: "video deduplication should occur at ingestion"; not to be fixed downstream in the
  explainer or church fit).** The same sermon can be ingested as separate videos, and every consumer then counts it
  more than once. Rolling-caption normalization is in use and works; this is a different, cross-video problem. A
  wording-overlap check on 2026-11-25 found pairs at 90-100%: p210 videos 944, 945 and 946; p241 2302 and 2303; p78
  606 and 617; p121 1530 and 1532; p77 371 and 601 (already scored). p56 210 and 211 overlap 63% and need review.
  Reuse the existing equivalence policy in `sermon_salvation_exact_cohort.py` (shared source-audio hash means the same
  recording; same title plus transcript containment means the same sermon likely; one representative per group),
  which today is hard-coded to profiles 117, 80 and 130. Unclear overlaps go to Brian for review.

**2026-11-25: merges done; pool expansion built, Brian's runs pending.** Read
[BENCHMARK_EXPLAINER.md](BENCHMARK_EXPLAINER.md) section 14.
- Merges 158→156 and 88→110 are done without the archive drive. The evaluation migration had left old repo paths in
  2,280 canonical-clip manifests; clips are now found at the migrated location and still hash-checked (`15087e9`).
- The text pre-filter failed v1 (84.8% in top 5 against a 95% bar). v2 ranks only the cross-source voice pool, in
  production and in the check (`fa7329e`). Brian re-runs `pte identity text-prefilter-check`; it stays off unless v2 passes.
- Pool expansion (`8cb0c79`, then video deduplication): every profile run counts, profiles resolve through their merges
  and each video is kept once, from its newest run. The new step is `benchmark-explainer add-pool`.
  Brian's sequence: `backfill --all-attached --dry-run`, `backfill --all-attached`, `add-pool`, then
  `score-added --ceiling-usd <cap>` (paid, about $5), then `church-fit`.
- Still open: 30 exact names for unnamed profiles (profile audit), shadow association of the 13 new benchmark
  videos, and measuring A2.

**2026-11-24 (evening): church fit reading built; benchmark track stopped.** Read
[BENCHMARK_EXPLAINER.md](BENCHMARK_EXPLAINER.md) sections 11 to 13 first.

Where things stand:
- **Benchmark explainer (stopped before ranking).**
  - Jev score: $8.52, plus an added round of $0.59.
  - The sets were corrected and widened. Gibson has 15 solo sermons and Asscherick 9 (the "with DA" book studies were
    dropped). This used `sermon-review --all`, `sermon-decide`, `add-sermons` and `score-added`.
  - A breadth check (`check-traits`) replaced Brian's per-trait marks. The narrow-set traits turned out to be series
    effects.
  - Brian: these traits are not what makes a pastor fit his church. So E2 was not run.
- **Church fit (current track).**
  - Concerns come from Peachtree Hills's 2026 conference questionnaire, which ranks preaching 1st and equipping 2nd:
    wants W1 to W7, avoid A1 (partisan or political) and avoid A2 (Christian nationalism, not yet measured).
  - The concerns file is `<base>/evaluation/church-concerns/peachtree-hills-v1.json`. The command is
    `pte analysis church-fit --concerns <file> --base-dir <base>` (free). Output: `<base>/evaluation/church-fit/peachtree-hills-v1/FIT.md`.
  - The pool resolves merged profiles (`data.canonical_pool`): 46 pool pastors plus the 2 benchmarks, all named.
  - Top: Maurice T. Battle, Jr. (3 sermons), Jonathan Michael (15), Andrew Korp, Mark Waters, Tony Kimbley.
  - The one plausibility check: Denny Grady (Peachtree Hills's pastor) ranks 34; Brian: "probably not wrong."
  - A1 over-matches Gibson's religious-liberty warnings, so avoid concerns need passage reading.
- **Profiles.**
  - Named this session: 97 Maurice T. Battle, Jr.; 108 Paul Carlson; 139 Henry Johnson; 88 and 110 Aaron L Trelfa
    (same person, merge pending); 94 Denny Grady.
  - Brian named 78 Ronald Isreal, 102 Bruce Hehn, 77 Wesley Tuya, 112 Damian Francis, 133 Myron Jenkins and
    140 Jeffrey Skaggs.
  - 193 and 293 (Rodney Herra and Rodney Herra Jr.) are recorded as different speakers.
  - Benchmark profiles: Gibson is 177 (144 redirects to it); Asscherick is 156 (145 redirects to it).
- **Blocked on the archive drive** (`/Volumes/home/SermonExtractorAudio`; the local `normalized.wav` files are
  symlinks). The merges 158→156 and 88→110, then shadow association and confirmation for the 13 new benchmark videos.
  Exact commands: `<base>/evaluation/identity-pending-commands.md`.
- **Open decisions for Brian.** All the counts come from the read-only audit at
  `<base>/evaluation/profile-audit/profile-audit-2026-11-24.md`.
  1. Apply its 30 exact names for unnamed profiles (free).
  2. Pool expansion: 33 named, ready profiles (209 sermons). `pte analysis backfill --all-attached` is free, and the
     backfill must not put a video in two pool profiles. It also needs a new explainer step that adds pool pastors and
     scores them, at about $5 of Jev.
  3. Measure A2 by reading passages.
- **Environment.** `yt-dlp` was upgraded to 2026.11.23 (older versions got 403s). `pte` remembers the last
  `--base-dir`, and a test run once left it at a temp folder. Always pass `--base-dir /Users/briancummings/Documents/PastorSearchData`.

**2026-11-24 — direction: church-to-pastor matching.** The end goal is helping a church find a pastor who fits its
needs; profiles are a means. Read, in order:
1. [PASTOR_FIT_EXPERIMENT.md](PASTOR_FIT_EXPERIMENT.md) sections 12 and 13. Stylometry tells preachers apart, and the
   opt-in `pte identity` text pre-filter is built, with Brian's free check pending. Similarity to a church's other
   preachers is not a fit signal.
2. [BENCHMARK_EXPLAINER.md](BENCHMARK_EXPLAINER.md). The approved concerns framework (want or avoid concerns, observable
   indicators, no labels; Christian nationalism is the first avoid concern) and the benchmark explainer for Ty Gibson and
   David Asscherick. Built; sermon check done; the paid Jev `score` run is next (Brian runs it, $15 ceiling).
The bound-claim pilot and the thought-unit experiment are closed (see their docs). The entries below are history.

---
**2026-11-15 — bound-claim pilot approved; implement it next.**
Read [BOUND_CLAIM_PILOT.md](BOUND_CLAIM_PILOT.md) in full. Implement §9 in the
order of §5 with the tests in §10, committing per step. Do not run any paid
command; hand Brian the exact commands from §11. The product plan now states the
full analytical scope, including public life and political views. The prior
entries below are historical evidence, not next actions.

---

**2026-11-04 — reader-claim admission v1 stopped; product goal remains unmet.**
The new objective attachment authorized a versioned method replacement and fresh
$3/30-attempt allowance. [Method and frozen acceptance](READER_CLAIM_ADMISSION.md)
explain the protection supplied by each retained/replaced check. Initial revision
reuses exact historical correctness and replaces generic presence with a
source-grounded human action/actor/speech-role relation, both at .90.

- A3 and B1 action grounding each returned .95, paired with reused correctness .91
  and .90. No authored replacement descriptions or new correctness answers.
- Worldly-yielding action grounding returned .82, failing its frozen positive
  expectation; original .82 correctness remains withheld. Raw/normalized answers,
  source/candidate state, item path and exact request reconstruct. No demonstrated
  extraction, context, transport or decision defect explains the failure.
- Paid execution stopped immediately. Background and three authored negative
  controls, final validation, ordinary assembly/support and new document delivery
  were not executed. Do not call the two upstream passes product success.
- Additional v281b89–91 and v3973b63–65 coordinates/artifact hashes were frozen before
  the first paid call, with historical exposure disclosed. No new validation
  judgments were generated/opened and no implementation lock was issued.
- A3's historical delivered result remains intact: 23 preserved JSON/Markdown
  artifact hashes verified. Twenty focused tests passed; separate source review
  and acceptance audit are saved. No helpers or semantic retries; one revision.
- New usage: **3 physical paid attempts / $0.000703752 known list-price usage**;
  $0.008257536 full conservative reservations retained, zero missing usage, invoice
  unknown. Unused $2.991742464/27 attempts is not authority to continue after stop.
- Canonical application-base packet:
  `evaluation/reader-claim-admission-v1/plan.json`; one durable `ledger.json`.
  `ACCEPTANCE.md` and `.json` contain failed criteria, source links, receipt traces,
  source review and recommendation. `REPORT.md`/`.json` replay mechanical results.
- Next proposal: one provider-free independent review of the prepared failed
  worldly-yielding source/question/answer, solely to identify a demonstrated
  contract defect with falsifiable repair or confirm method rejection. No new
  provider variant, candidate selection, threshold/model change or release.

Provider-free inspection:

```bash
pte analysis profile-support section-admission-report --plan /Users/briancummings/Documents/PastorSearchData/evaluation/reader-claim-admission-v1/plan.json
```

Implementation commits: `f14120b`, `b298b5a`. Aggregate assistant usage became
unavailable at final verification; exact cross-goal accounting is not claimed.
Verification and handoff followed the hard stop. The older run below remains
historical evidence; its unused allowance is not combined with this one.

---

**2026-11-01 — response-and-conditions bounded run failed acceptance.** Read [product plan](PASTOR_PROFILE_PRODUCT_PLAN.md), [implementation plan](PASTOR_PROFILE_IMPLEMENTATION_PLAN.md), [status](PROFILE_STATUS.json) and AGENTS.md.

Brian wants useful automatic source-grounded analysis plus eventual dimensional comparisons. The current goal is **not achieved**. Preserve historical V8/P1 examples and the older six-clause discussion section; neither establishes general automatic analysis.

- Two evidence-driven semantic revisions ran through the existing shared producer. Final development: 0/10 response proposals qualified. Four unchanged requests/observations/verifier answers were reused exactly, including uncertainty.
- Implementation was locked before the four frozen confirmation outputs. Confirmation: 0/3 response proposals qualified; one incomplete earthquake window appropriately abstained. No tuning followed. All-withheld is measurement failure.
- Actual `pte` source/dimension/assembly/support/document handoffs ran. One local growth-timing discussion clause released after fixing a real multi-block citation-inventory bug; no specific response clause released. This does not meet the two-finding requirement. Original invalid citations and charged attempts remain unchanged.
- 59 focused tests passed. No new recordings, broad jobs, production admission, threshold/model changes or benchmark score.
- New conservative charge: **$0.134451216 of $5**, 38 recorded paid attempts, zero unresolved new usage attempts. Invoice unknown; $4.865548784 unused. Unused credit is not authority for agreement-seeking variants.
- Confirmation remains the original v281b89–91, v3973b63–65, v4589b33–35, v3973b53–55. A 91-manifest metadata audit found prior block-33 exposure in v4589b33–35. Others are not proven unseen. None is called untouched.
- Generated delivery: `/Users/briancummings/Documents/PastorSearchData/evaluation/response-conditions-dimension-v1/DELIVERY_318.md` and `.json`. They link phase assessments, prose, null-valued dimension record, full evidence trace, costs, requirement audit and exact provider-free inspection commands.
- Next concrete proposal: offline audit of the saved verifier questions/state using prepared clear-response, absence and context cases, preserving all original answers and .90 gates. A changed verification meaning/state or another provider experiment requires a specific new frozen decision. Do not launch another prompt/model/schema succession, reopen discovery or hand-author profile prose to fill the gap.
- Assistant aggregate accounting is not fully reconciled across a goal-meter reset and helpers. Meter snapshots and helper estimates are disclosed in the delivery; do not claim exact aggregate remaining credit.

Regenerate/search the configured-base CLI catalog before option lookup. `pte analysis profile-support section-report --plan ... --json` inspects each final assessment without providers. `pte analysis structure-readiness --segment-plan --json` verifies the current document registry. Generated artifacts remain under the configured base; Git retains obsolete planning history.
