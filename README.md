# Pastor Transcript Extractor

Current product direction (2026-11-01): [useful automatic pastor analysis and mathematical dimensional comparison with benchmark pastors](docs/PASTOR_PROFILE_PRODUCT_PLAN.md), covering theological positions, public life and political views, preaching style, Scripture use, pastoral address and consistency (see the plan's full analytical scope). Automatic analysis is partially delivered; broader dimensional comparison remains a goal. Start with the [current handoff](docs/HANDOFF.md). Engineering roadmap: [current implementation plan](docs/PASTOR_PROFILE_IMPLEMENTATION_PLAN.md). Segment evidence comes first; illustrative quotations remain last. The exact-span nomination detour is closed; use the [current status registry](docs/review-proposals/README.md) rather than historical execution instructions.

Generated evaluation artifacts and full source-backed review evidence belong under
`<base-dir>/evaluation/`; authored fixtures, contracts, policies and implementation
documentation remain in the repository. Use `pte migrate-evaluation-storage
--audit-repository --untrack --verify` for a dry run before relocating and untracking
private artifacts. See
[`docs/EVALUATION_STORAGE_MIGRATION.md`](docs/EVALUATION_STORAGE_MIGRATION.md) for the
path inventory, compatibility behavior, dry-run, apply, and recovery commands.
Generated-storage retention is managed separately with the dry-run-first
`pte storage compact` workflow documented in
[`docs/STORAGE_MAINTENANCE.md`](docs/STORAGE_MAINTENANCE.md).

Reference panels and immutable Scripture-usage benchmark snapshots are documented in
[`docs/reference-benchmarking.md`](docs/reference-benchmarking.md).

Local-first Python CLI for extracting pastor-only sermon transcripts from YouTube videos, playlists, and channels.

## Current Status

This workspace now has the main pipeline scaffold in place:

- Python package structure
- CLI entrypoint
- app data directory initialization
- SQLite initialization
- source URL classification
- source persistence in SQLite
- pastor entity persistence
- publishing organization persistence and external provenance
- temporal pastor-to-organization affiliations
- explicit source/video target contexts independent of publisher ownership
- immutable per-video artifact namespaces
- pastor-aware artifact path helpers
- transcript segmentation and heuristic extraction
- optional local-LLM sermon-content classification with rule-based fallback
- pastor-scoped Markdown review generation
- caption fetching
- exclusion-aware incremental reruns
- versioned discovery metadata snapshots for future identity evidence
- shadow-mode identity evidence ledgers and assessments
- identity-neutral speaker observations, name claims, and curated profile registry contracts
- independent content/identity decision coordination without export gating
- `init`, `add`, `status`, `doctor`, `discover`, `fetch`, `transcribe`, `extract`, `review`, and `run` command implementation
- `pastor add` and `pastor list`

## V1 Goal

Given one or more YouTube sources, produce pastor-scoped Markdown review files that can be curated by excluding non-sermon videos and regenerating.

## Stack

- Python 3.11+
- Typer
- Rich
- SQLite
- Planned next dependencies: `yt-dlp`, `ffmpeg`, `whisper.cpp`

## Default Local Tooling

The scaffold defaults to:

- `whisper_cpp_bin`: `/Users/briancummings/code/whisper.cpp/build/bin/whisper-cli`
- `whisper_model_path`: `/Users/briancummings/code/whisper.cpp/models/ggml-medium.en.bin`
- `ffmpeg_bin`: `ffmpeg`
- `yt_dlp_bin`: `yt-dlp`

Installed in the project venv:

- `yt-dlp` with its default EJS challenge-solver dependencies

YouTube extraction also requires a supported JavaScript runtime. PTE detects
Deno, Node, or QuickJS automatically (in that order). Override the detected
runtime when needed with, for example:

```bash
export PTE_YT_DLP_JS_RUNTIMES="node:/opt/homebrew/bin/node"
```

Run `pte doctor` to verify both the runtime and EJS solver before processing
videos.

## Quick Start

```bash
cd /Users/briancummings/code/pastor-transcript-extractor
/opt/homebrew/bin/python3.11 -m venv .venv
./venv-shell
pip install -e .
pte pastor add sample-church "Sample Church"
pte init
pte add 'https://www.youtube.com/watch?v=abc123' --pastor sample-church
pte status
pte doctor
```

If you prefer to use `python3` directly, update your shell `PATH` so it resolves to Python 3.11 first.

If you already have `.venv` created and just want a shell with it activated, run:

```bash
./venv-shell
```

## App Data

By default the CLI stores local data under:

- `~/.pastor-transcript-extractor/app.db`
- `~/.pastor-transcript-extractor/artifacts`
- `~/.pastor-transcript-extractor/exports`
- `~/.pastor-transcript-extractor/logs`

You can override the data directory with `--base-dir`.

Generate the read-only per-source processing report from the configured app
database:

```bash
pte source-processing-report \
  --markdown source_processing_report.md \
  --json source_processing_report.json
```

To report from an explicit database instead, use `--database`:

```bash
pte source-processing-report \
  --database /Users/briancummings/Documents/PastorSearchData/app.db \
  --markdown source_processing_report.md \
  --json source_processing_report.json
```

## Workflows

- `pte run <url> --pastor <slug>` runs discovery, caption fetch, optional local
  transcription, adaptive extraction, isolated-sermon audio assurance, configured
  source archival, and pastor review export.
- `pte run --all` performs the same workflow for every processing-enabled
  source and writes one review per pastor. Sources disabled with
  `pte source disable` are excluded. `--all` selects sources; it does not mean
  every cataloged video or unlimited discovery. By default, each enabled source
  contributes its newest 26 eligible discovered videos to that run.
- `pte run --all --all-videos` removes the per-source discovery limit for every
  processing-enabled source.
- `pte source disable <source-id>` excludes a source from all-source processing;
  `pte source enable <source-id>` restores it. An explicit
  `pte run --source-id <source-id>` remains an intentional override.
- `pte run --source-id 12 --source-id 19` performs the workflow for exactly the
  listed existing sources. Repeat `--source-id` for each source.
- `pte run --failed-only` retries failed videos across all sources while
  preserving successful transcript and extraction artifacts.
- `pte run --all --stage-offline-inputs` downloads immutable source audio and
  available captions, then writes a checksum-pinned manifest for a later offline
  `--resume-stage` run. `--stage-audio-only` remains an alias.
- `pte run <url> --pastor <slug> --skip-review` skips review export after
  extraction, audio assurance, and configured source archival.
- `pte review <pastor-slug>`
- `pte review-ground-truth <youtube-video-id>`
- `pte review-next-ground-truth --reviewer "Reviewer Name"`
- `pte validate-fixtures [fixture-directory]`
- `pte evaluate [--fixture-dir PATH] [--results-dir PATH] [--base-dir PATH]`
- `./venv-shell`

## Church Database Import

Import complete pastor/channel pairs directly from the local
`church-youtube-finder` database. The source database is opened read-only. PTE
stores a namespaced church key and imported-record fingerprint so later runs can
report new, unchanged, reused, or conflicting records. Import eligibility
requires a resolved `youtube_channel_key`; immutable channel keys—not handles or
URL spellings—are used to match existing PTE sources.

Preview an import:

```bash
pte import-church-db \
  /Users/briancummings/Documents/church-youtube-finder/churches.db \
  --dry-run \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Apply it by removing `--dry-run`, then acquire the six newest videos from every
source captured by that provider:

```bash
pte sync-imported-sources \
  --latest 6 \
  --all-audio \
  --download-jobs 2 \
  --jobs 2 \
  --extract \
  --archive-sources \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

By default, normal runs and synchronization skip caption requests, audio
downloads, and local ASR for videos that already have any transcript artifact.
For videos without transcripts, captions are tried before audio is downloaded
for local ASR. Add `--all-audio` to acquire and transcribe audio for every
eligible video. Add `--extract` when the synchronized recordings
should immediately become sermon-fixture candidates. `--archive-sources` requires
`--extract` and an archive destination previously configured with `pte media
archive-sources --archive-root PATH`. Synchronization uses separate download /
normalization and transcription worker pools, then queues verified source audio
to one background NAS archive worker while processing continues. Before
admitting each transcription batch, PTE reserves disk from the discovered video
durations and requires projected local
free space to remain at least 20%; it waits for pending archival when that can
restore the reserve. Source audio is archive-safe when its normalized copy covers
the isolated sermon or independently matches the complete recording. The
normalized processing copy remains local, and archive failures remain retryable.
If a separate `pte media archive-sources` process already holds the archive lock,
the sync archive worker stays pending and retries until that process finishes;
download admission can continue while the disk reservation remains safe.
The `--latest` window is preserved through captions, local ASR, extraction,
registration, and archival; older videos already attached to a reused source are
not pulled into downstream work merely because `--all-audio` is enabled.
Videos with a known duration outside the universal sermon-video duration range,
along with scheduled future events and active or upcoming live broadcasts, are
bypassed before the per-source discovery limit is applied, so they do not consume
download slots. The duration and publication policy also prevents caption
acquisition, local ASR, extraction, and reclassification of already-discovered
ineligible videos. Live status blocks new media downloads but does not invalidate
source audio that was already registered and verified, since a latest metadata
snapshot can be stale after a broadcast finishes. Unknown durations otherwise
remain eligible. The defaults are 12 minutes minimum and 3 hours maximum;
configure them once for every workflow:

```bash
export PTE_MIN_SERMON_DURATION_SECONDS=720
export PTE_MAX_SERMON_DURATION_SECONDS=10800
```

Imported channel-identity or publisher-association conflicts are never silently
overwritten.

Imported church identities now create publishing organizations and source
associations. Imported pastor names are retained as provenance-grounded,
unreviewed affiliation claims; they do not automatically create pastor records,
speaker profiles, affiliations, or speaker membership. A changed pastor name
appends evidence, while a changed resolved channel identity remains a manual
reconciliation conflict.

## Organizations and source ownership

Publishing ownership is independent of pastor query context:

```bash
pte organization add sample-church "Sample Church" --type church
pte source add 'https://www.youtube.com/@samplechurch' --organization sample-church
pte source add 'https://www.youtube.com/@unknownpublisher'
pte source set-organization 12 sample-church
pte pastor affiliate pastor-a sample-church --role "Senior Pastor" --status current
```

The legacy `pte add URL --pastor SLUG` workflow remains supported. Its pastor is
now an explicit target-policy compatibility projection, not the source's
publisher. See [docs/SOURCE_OWNERSHIP.md](docs/SOURCE_OWNERSHIP.md) for the
schema semantics, migration audit, and production-copy validation commands.

## Ground-Truth Review

Create a detector-assisted draft and review it against the video and timestamped
transcript before writing a manually approved fixture:

```bash
pte review-ground-truth l6mZEQvArkE --reviewer "Brian Cummings" --open-video
pte sync-source-families evaluation/source-families.json --base-dir /path/to/app-data
pte review-next-ground-truth --reviewer "Brian Cummings" --base-dir /path/to/app-data
pte validate-fixtures evaluation/fixtures
pte validate-source-families evaluation/source-families.json --base-dir /path/to/app-data
pte evaluate --base-dir /path/to/app-data
```

Unreviewed proposals are stored under `evaluation/drafts/`. Only explicitly
approved fixtures are written under `evaluation/fixtures/`; evaluator code must
never treat drafts as ground truth.

An approved fixture does not change production artifacts by itself. For a
reviewed positive fixture containing one continuous sermon span, explicitly
promote its timestamps through the production and speaker-evidence pipeline:

```bash
pte review-ground-truth YOUTUBE_VIDEO_ID \
  --reviewer "Brian Cummings" \
  --open-video \
  --base-dir /path/to/app-data

caffeinate pte apply-fixture-correction YOUTUBE_VIDEO_ID \
  --fixture-dir evaluation/fixtures \
  --base-dir /path/to/app-data
```

`apply-fixture-correction` validates the exact fixture, writes an auditable
`review/window_override.json`, force-reclassifies only that existing extraction
using cached inference where possible, and persists a speaker observation whose
window and fingerprint match the corrected extraction. It reports the previous
and current fingerprints plus automatic pair-selection eligibility. Historical
observations remain immutable and become stale automatically. The command fails
closed for negative fixtures, multiple retained spans, or allowed interruptions,
because those cases cannot be represented faithfully by one observation window.

Speaker reviews marked `multiple_speakers` or `invalid_audio` remain attached
to their exact immutable observation window; they do not reject every future
window from the same recording. Audit current negative windows without changing
data, then review the highest-priority current window:

```bash
pte identity audit-speaker-negative-windows \
  --base-dir /Users/briancummings/Documents/PastorSearchData

pte identity review-next-speaker-negative-window \
  --reviewer "Brian Cummings" \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

The queue prioritizes broad and recording-edge windows, excludes observations
already superseded by a corrected extraction, and prints the exact
`apply-fixture-correction` command after a continuous sermon fixture is approved.
Repeat review and correction until the audit reports no actionable windows, then
run `pte identity run --base-dir ...` to refresh identity candidates.

`review-next-ground-truth` deterministically rotates through boundary-risk,
no-candidate, and standard-candidate proposal strata. It excludes videos that
already have a draft or fixture, keeps whole source families in their frozen
evaluation partition, and favors underrepresented source families, recording
conditions, and objective diagnostic signals. Signals include rule/LLM
disagreement, rescue or fallback activation, continuity expansion,
fragmentation, close candidate scores, recording-edge proximity, low transcript
coverage, and extreme caption deduplication. Proposal strata and signals are
selection hints only: they never assign `sermon`, `no_sermon`, or approved
boundaries. Selection provenance is retained in the draft and approved fixture,
including when an interrupted automatic draft is resumed manually. Add new
sources with `sync-source-families` before they can be nominated. Existing
family assignments are preserved; new channel identities receive deterministic
family-level partitions.

## Reclassification and Regression Evaluation

Use `reclassify` to rerun adaptive sermon detection against existing timestamped
transcript segments. It does not download or transcribe the video again. The
`--video-id` value is the numeric database ID shown by `pte video list`, not the
YouTube video ID.

```bash
./venv-shell
export PTE_LLM_MODEL=gemma3:4b

pte doctor --base-dir /path/to/app-data
pte video list --limit 250 --base-dir /path/to/app-data
pte reclassify --video-id 46 --force --base-dir /path/to/app-data
pte reclassify --source-id 3 --force --base-dir /path/to/app-data
```

Use `--force` while testing algorithm, prompt, or adjudication changes. Raw LLM
responses are cached separately from ranking and adjudication, so an unchanged
second pass should normally report zero cache misses.

Production classification is a cascade: `gemma3:4b` localizes sermon-like
blocks, then the configured recording verifier handles only recordings that
would otherwise require review. The default verifier is local `gemma3:12b`.
TypeSafe/Jev is available as an explicit external backend:

```bash
pip install -e '.[typesafe]'
export TYPESAFE_API_KEY='...'

pte reclassify \
  --review-required \
  --force \
  --recording-verifier-backend typesafe \
  --recording-verifier-model jev-1.13.0 \
  --base-dir /path/to/app-data
```

To make Jev the first semantic localization pass, with the configured local
Ollama model retained as a fallback, use both TypeSafe switches:

```bash
pte run \
  --classifier typesafe \
  --recording-verifier-backend typesafe \
  --recording-verifier-model jev-1.13.0 \
  --base-dir /path/to/app-data
```

The Jev-first classifier first converts rolling captions into a deduplicated semantic
transcript while retaining a lossless mapping to the original segment indexes. It
then maps five-minute blocks in batches, refines only the plausible sermon regions
at one-minute resolution, and lets code select and validate the resulting interval.
When a one-minute edge is still ambiguous, it uses one request to choose among the
deduplicated transcript-segment cuts in a local three-block edge neighborhood and a
second request to validate the selected cut. It accepts a refined edge only at the
automatic confidence threshold. Its cache keys block judgments,
candidate-set selections, and selected-cut validations by model, question version,
title, timestamps, and text. A rerun asks Jev only for missing or changed judgments.
`pte reclassify` automatically uses this Jev-first path when its recording verifier
backend is `typesafe`.

The one-minute fine pass also asks four independent, observation-only semantic
questions in the same TypeSafe request: exegetical exposition, narrative
illustration, doctrinal argument, and practical application. Their raw
probabilities, exact fine-block time ranges, segment indexes, model id, and question
version are stored under `classification.search.semantic_analysis`. They do not
affect sermon detection, boundaries, disposition, or current comparison features.
They are retained for possible future analysis only when the recording is ultimately
accepted as a sermon and projected through effective reviewed speaker-profile
membership.

The fine pass also collects the versioned
`topics-v3-mission-discourse-boundary` observation pack: twenty
independent five-level Score questions covering broad sermon topics. Each cached
topic answer preserves its expected score, complete level distribution, confidence,
bounded sentence context, source-segment provenance, and a separate deterministic
density/reliability record under `classification.search.topic_analysis`. Role,
homiletic-treatment, and topic answers have independent content-addressed cache
identities, so adding or changing one pack does not invalidate the others. Topic
observations have `policy_effect: none`; they do not affect sermon classification,
boundaries, or disposition. A read-only sermon projection excludes zero-overlap,
partial or mixed, sparse, and non-sermon-role blocks, reports its eligible-time
denominator, and links aggregate measurements back to evidence blocks. Pastor-level
aggregation remains blocked pending reviewed profile membership.

Projection-eligible blocks whose cached `salvation_gospel` supporting-or-above
probability is at least `0.55` also enter the independently cached
`salvation-relationships-v9-consequence-conduct-boundary` leaf pack. The twelve Noul
probabilities are stored under
`classification.search.salvation_relationship_analysis`; code derives affirmative
observations from the frozen
`salvation-relationship-observation-thresholds-v9-nine-leaf-final`
policy. Nine relationships retain explicit per-leaf thresholds, including the
frozen `conversion_new_birth` at `0.55`. V9 freezes the revised
obedience-as-consequence semantics for raw research evidence, moves atonement to
`0.68`, and retains judgment at `0.65` with one known overlap. Repentance,
obedience-as-condition/means, and obedience-as-consequence/evidence are marked
`block_level_unresolved`: their raw probabilities are retained for research and
debugging, but none can produce a collected or pastor-level observation. Unresolved
is not zero and is not evidence that a pastor rejects any relationship. The raw
probabilities remain policy-independent evidence, so changing a collection
threshold does not require another provider request. Relationship observations are
still observation-only: they do not change sermon boundaries, disposition, or a
pastor profile. If TypeSafe abstains and classification falls back, its raw leaf
evidence is preserved and reconciled with the final sermon projection: blocks that
are no longer routed stop contributing observations, while a newly routed block
without cached leaf evidence is reported as incomplete rather than silently
treated as negative.

The configured thresholds are assurance `0.61`, atonement `0.68`, conversion `0.55`,
divine grace `0.65`, receiving faith `0.65`, forgiveness `0.68`, final destiny
`0.65`, justification `0.70`, and sanctification `0.70`. V7 demonstrated that no
defensible threshold can
separate repentance as a salvation response from repentance discussed in salvation
context at this block size. The provider-free condition/means upper-tail review
likewise found affirmatives from `0.30` through `0.51` interleaved with the reverse
causal relationship at `0.40` and a negative at `0.36`; no numeric boundary supports
projection. Prompt tuning stops rather than creating V10. The ordinary-classification
audit subsequently reopened only conversion because a reviewed positive at `0.54`
ranked below a reviewed negative at `0.55`. Fresh cached neighbors reproduced the
semantic-ordering defect: saving vocabulary, figurative conversion, or later growth
could outrank a genuine saving-state transition. V8 therefore strengthens only the
requirement for an asserted entry or transition into saving life; the other ten
leaves remain unchanged. Its regression and held-out review passes, so V8 and the
`0.55` conversion threshold are frozen. One unconventional affirmative at `0.20`
is retained as a false-negative watch rather than a prompt-tuning target.

After refreshing the frozen twelve-sermon validation cohort through ordinary
`pte reclassify`, build its bounded collected-observation review without calling a
provider:

```bash
pte analysis salvation-collected-observations-review \
  --base-dir /path/to/app-data
```

The command rejects missing or stale question packs and threshold policies,
recomputes every stored collection decision from the raw probability, and writes a
fingerprinted JSON/Markdown packet with the strongest rejected and weakest collected
judgment for each leaf. An unchanged rerun reuses the packet byte-for-byte.

The post-V8 ordinary-classification audit authorizes one final bounded packet before
another cohort refresh. It uses cached V8 probabilities for atonement and judgment,
evaluates the revised V9 consequence-obedience question on two regressions plus eight
fresh held-outs, and includes a timestamped transcription check for one garbled case:

```bash
pte analysis salvation-final-boundary-calibration \
  --model jev-1.13.0 \
  --base-dir /path/to/app-data
```

The reviewed packet freezes V9 consequence-obedience at `0.60`, moves atonement to
`0.68`, and retains judgment at `0.65`. The command is now archived so it cannot
overwrite the reviewed packet. The `1037:58` caption word was subsequently heard as
“usurp,” making the case affirmative: spiritual sleep is presented as capable of
defeating God's intended saving outcome. Because its cached probability is only
`0.51`, the provider-free upper tail was reviewed with:

```bash
pte analysis salvation-condition-boundary-review \
  --base-dir /path/to/app-data
```

The completed review showed that the probability ordering cannot separate
condition/means from consequence/evidence. The command is now archived, the raw
condition/means judgments remain available, and the leaf is excluded from projection.

The V7 calibration command is archived after its terminal review so it cannot
overwrite the fingerprinted evidence. Refreshing the cohort evaluates the full
twelve-question pack through the normal content-addressed cache, preserves all three
unresolved probabilities, and projects the nine thresholded leaves.

Conversion V8 and the nine measurable boundaries are frozen. Historical semantic,
final-calibration, condition-boundary, and consequence-boundary commands fail closed
so they cannot overwrite their fingerprinted review packets with a later policy.

Build the one remaining provider-free ordering check without reclassifying:

```bash
pte analysis salvation-consequence-boundary-review \
  --base-dir /path/to/app-data
```

The completed review reused cached V9 judgments and reproduced the ordering inversion
on held-out cases: affirmatives at `0.55` and `0.61` fell below negatives at `0.56`
and `0.63`. No numeric boundary resolves that overlap. The raw V9 judgments remain
available, but consequence/evidence is the third unresolved leaf and the command is
archived. No V10 wording pass is authorized.
Refresh cohort classifications through ordinary `pte reclassify`; unaffected
recording, topic, role, and treatment packs continue to replay from their existing
per-video caches.

The refreshed collection packet at fingerprint
`7865d2213837191ea50764fddfa93df591434e19911e13d6a6c097a5a16aa8fd` is approved as
the terminal nine-leaf policy review. Build the next provider-free diagnostic with:

```bash
pte analysis salvation-profile-repeatability \
  --base-dir /path/to/app-data
```

This report is bound to that approved packet and the current cached source artifacts.
It gives every sermon equal weight, reports leave-one-sermon and series/period
sensitivity, and reuses an unchanged JSON/Markdown result by fingerprint. It does not
call TypeSafe, compare pastors, establish a theological stance, or represent the
three unresolved leaves as zero.

The first three-sermon report is intentionally insufficient for repeatability. In
the v2 diagnostic, zero detections are labeled `insufficient_positive_evidence`, and
series/period deltas carry explicit within-stratum replication status. Build the
provider-free expansion inventory with:

```bash
pte analysis salvation-repeatability-expansion-plan \
  --base-dir /path/to/app-data
```

This command inventories only currently eligible, reviewed-profile sermons for the
four baseline profiles. It does not call TypeSafe or pretend that similar titles
prove series membership. Return the generated packet for an exact proposed cohort;
the operator does not need to select sermons or author cohort JSON.

If that inventory is insufficient, do not relax the twelve-sermon replicated-strata
design. Refresh the inventory so reviewed baseline period evidence is carried forward
when database publication metadata is absent, then audit the candidate pipeline:

```bash
pte analysis salvation-repeatability-expansion-plan \
  --base-dir /path/to/app-data

pte analysis salvation-candidate-discovery-audit \
  --base-dir /path/to/app-data
```

The discovery audit distinguishes configured-pastor ingestion, canonical speaker
linkage, production eligibility, analytical gate blockers, candidate-query parity,
and date provenance. It performs no inference and authorizes no identity, boundary,
or reclassification change.

When the audit shows recordings that are already production eligible and canonically
linked but blocked solely by missing topic analysis, build the exact backfill plan:

```bash
pte analysis salvation-analytical-backfill-plan
```

The generated Markdown contains a cache-aware loop that continues after individual
failures and then refreshes the inventory and discovery audit. Its selection rule is
strict: `profile_linked_analytical_gate_blocked`, production eligible, and exactly
`topic_analysis_unavailable`. Configured-but-unlinked videos and all identity changes
remain out of scope.

When a refreshed collection review exposes a question-ordering defect, validate the
revised four-question v5 pack on the reviewed regressions and fresh held-out cases:

```bash
pte analysis salvation-v5-calibration \
  --base-dir /path/to/app-data
```

The command leaves every threshold unchanged, uses the shared per-video pack cache,
and becomes provider-free after its first bounded run.

After reviewing that packet and freezing the v5 question meanings, build the final
numeric-boundary packet entirely from its saved probabilities:

```bash
pte analysis salvation-v5-threshold-review
```

This command makes no provider request and needs no application database. It reviews
every existing v5 conversion judgment from `0.45` through `0.70`, plus four nearest
boundary judgments for each of the other three revised leaves. An unchanged rerun
reuses the fingerprinted JSON/Markdown output byte-for-byte.

Prepare the bounded review packet for the named video 4548 regression cases
without making another provider request:

```bash
pte analysis topic-review \
  --video-id 4548 \
  --base-dir /path/to/app-data
```

The command writes JSON and Markdown beside the extraction artifacts. The packet
contains the lyric blocks 52–55, prodigal-son block 69, and closing-prayer region
77–81 with every Score distribution, confidence, context, density field, role
distribution, and projection decision. It also reports the deterministic
pastor-projection gate: the current accepted-sermon disposition, exact speaker
observation, effective direct or inherited reviewed profile membership, and
canonical profile lifecycle. The gate is evidence only; profile aggregation
remains disabled. Its input fingerprint makes an unchanged rerun a cache hit and
changes when either topic evidence or effective membership changes.

For any other naturally processed video, the same command automatically prepares
at most eight prospective cases from cached observations. The versioned deterministic
sampler prioritizes up to two projection-boundary windows, up to two meaningful broad
Score distributions, and domain-diverse positive evidence. It assigns no reviewed
interpretation and makes no TypeSafe request. Use `--maximum-cases N` to lower the
bound, or `--prospective` to apply this sampler to a video that already has named
regression cases.

Prepare the separate whole-sermon Stage 3 artifact from the same cached evidence:

```bash
pte analysis topic-review \
  --video-id VIDEO_ID \
  --whole-sermon \
  --base-dir /path/to/app-data
```

Whole-sermon mode includes every observed block in timeline order for missed-episode,
false-positive, sparse-evidence, and projection-boundary review. It uses the same
packet schema and raw distributions but a separate policy version and filename, so
it neither overwrites the bounded packet nor makes a provider request.

TypeSafe block packs are cached independently of provider batch composition. Full
fine-pass batches are capped at 75 questions, and a provider token-limit rejection
splits only that failed batch; successful block packs remain reusable on rerun.

After inspecting a packet, create a separate adjudication draft and freeze the
review without editing or replacing the cached evidence. A fingerprint-bound
proposal may prefill concrete corrections and notes while leaving every required
human-review check incomplete:

```bash
pte analysis topic-review-draft /path/to/topic-review-packet.json
pte analysis topic-review-draft \
  /path/to/topic-review-packet.json \
  --proposal /path/to/fingerprint-bound-proposal.json
pte analysis topic-review-finalize \
  /path/to/topic-review-packet.review-draft.json \
  --reviewer REVIEWER \
  --accept-as-reviewed
```

`--accept-as-reviewed` confirms the required review checks after inspection. If a
packet needs corrections, edit only the generated draft's correction lists and
check fields, then finalize without that flag. The finalized artifact is bound to
the source packet's logical fingerprint and exact file hash. A prepared proposal's
exact content hash is also retained in the draft and final review fingerprint.
Finalization reopens both sources and fails closed if either exact file has changed;
artifact paths themselves do not affect the logical review fingerprint. Rerunning
draft generation reuses an unchanged draft and refuses to overwrite review edits.
The generated draft Markdown is self-contained: it explains the 0-4 prominence
levels and approval decision, compares each proposal with the cached Score and full
probability distribution, and embeds the source packet's transcript context, content
roles, projection decisions, and complete topic evidence. Confidence is shown as
distribution concentration, never as a correctness grade.

Validate the frozen synthetic topic behavior contract without making a provider
request:

```bash
pte analysis evaluate-topic-behavior --validate-only
```

Run its 21 bounded cases against the default pinned Jev model:

```bash
pte analysis evaluate-topic-behavior
```

The evaluator requests only the independently cached topic pack. It writes a
fingerprinted JSON/Markdown report with all twenty Score distributions for every
case and evaluates 41 frozen score ranges. Cached reruns make zero provider
requests, and confidence is retained only as distribution concentration—not as a
correctness threshold. This synthetic contract checks question behavior; even a
pass does not establish whole-sermon or pastor-level analytical validity.

Prepare the provider-free uncertainty packet for the frozen salvation cohorts:

```bash
pte analysis salvation-pastor-uncertainty --base-dir /path/to/app-data
```

The JSON/Markdown packet reports positive-sermon counts, checkpoint movement,
leave-one-sermon-out ranges, period/series comparisons, and routed-sermon-only
denominator sensitivity. Equal-sermon rates including zero-routed sermons remain
primary; missing evidence stays unmeasured. Omission ranges are sample sensitivity
diagnostics, and zero detections mean insufficient positive evidence. The command
shares a fingerprint-checked measurement cache with `salvation-nine-leaf-convergence`,
skipping classification reads and projection work on unchanged inputs. See the
[current implementation plan](docs/PASTOR_PROFILE_IMPLEMENTATION_PLAN.md) for the
next-agent handoff. Brian accepted salvation measurement readiness on 2026-10-13:
the nine V9 leaves are frozen for broader use, while pastor-level sample-size
sufficiency remains unestablished. Listener-directive question validation is already complete. The current next implementation is the descriptive profile screen, with the worked example and claim/gap map delivered alongside code.

TypeSafe with `jev-1.13.0` is the default classifier and recording verifier for
`pte run`, `pte extract`, and `pte reclassify`, so those flags are only needed for
an explicit override. `--base-dir /path/to/app-data` takes the application-data
directory, not the `app.db` file; PTE resolves the database as
`/path/to/app-data/app.db`. An explicitly supplied base directory is remembered,
and `PTE_BASE_DIR` is also supported.

The same `--recording-verifier-backend typesafe` option is available on `pte
run`, `pte extract`, and `pte apply-fixture-correction`. TypeSafe receives the
selected candidate's opening, middle, and ending transcript excerpts plus the
recording title. Low-confidence choices, service failures, missing credentials,
and unsupported responses remain `review_required`. Explicit Bible Class,
Sabbath School, graduation, concert, technical test, and named student-program
titles can still be resolved by the versioned high-precision title policy without
calling either verifier. Guest-speaker safeguards continue to take precedence.

Run the frozen regression set after reclassifying its videos:

```bash
pte reclassify \
  --fixture-dir evaluation/fixtures \
  --force \
  --jobs 2 \
  --recording-verifier-model gemma3:12b \
  --recording-verifier-cache-root evaluation/recording-verifier/cache \
  --base-dir /path/to/app-data

pte validate-fixtures evaluation/fixtures
pte evaluate --base-dir /path/to/app-data
```

After the fixture evaluation is accepted, propagate the classifier to every
video with reusable extraction segments. On macOS, `caffeinate` keeps the run
active while two videos are classified concurrently:

```bash
caffeinate pte reclassify \
  --all \
  --force \
  --jobs 2 \
  --recording-verifier-model gemma3:12b \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Corpus-wide reclassification skips videos without a readable `proposed.json`
containing timestamped segments. Completed inference remains resumable through
the per-video raw inference and recording-verifier caches. Each video persists
`recording-verification-v1.json` alongside `llm-classification-v1.json`, and the
final summary reports reclassified, reused, skipped, and failed counts.

Evaluation creates `results.json`, a human-readable `report.md`, and relevant
failure-analysis files under `evaluation/results/<timestamp>/`. Metrics are
computed against original transcript segments rather than timestamp overlap
alone. The report also replays persisted confidence evidence under the current,
no-rule-overlap, and soft-rule-overlap policies without changing production
artifacts. Never promote generated drafts or detector boundaries to ground truth;
only manually approved files under `evaluation/fixtures/` are authoritative.

For the current local data path, frozen fixture list, accepted benchmark, and
exact comparison gates, see `docs/HANDOFF.md`.

Run the repository tests with the standard-library runner:

```bash
.venv/bin/python -m unittest discover -s tests -q
```

## Offline Interaction Diagnostics

Compare models on fixed, deduplicated excerpts from the Sabbath School, normal-sermon,
and multi-speaker sermon sentinels without changing database records or production
extraction artifacts:

```bash
pte diagnose-interaction \
  --model gemma3:4b \
  --model gemma3:12b \
  --base-dir /path/to/app-data
```

The constrained 12B diagnostic may require a longer request timeout:

```bash
PTE_LLM_TIMEOUT_SECONDS=180 pte diagnose-interaction \
  --model gemma3:12b \
  --base-dir /path/to/app-data
```

Raw structured responses, stable current-excerpt evidence line IDs, validation failures, and a Markdown
comparison report are written under `evaluation/interaction-diagnostics/`. Inference
is cached by model digest, prompt, schema, and deduplicated excerpt.

## Sermon Classification

The normal extraction path defaults to `--classifier typesafe` with the
`typesafe` recording verifier and pinned `jev-1.13.0` model. Set
`TYPESAFE_API_KEY` for `pte extract`, `pte review`, and `pte run`:

```bash
export TYPESAFE_API_KEY='...'
pte doctor
pte extract --force
pte review sample-church
pte run 'https://www.youtube.com/watch?v=abc123' --pastor sample-church
```

Classifier modes:

- `--classifier typesafe` uses the cached TypeSafe/Jev recording gate and
  sermon-window search; this is the production default.
- `--classifier auto` tries Ollama by default and safely falls back to rules.
- `--classifier rules` never calls a local LLM.
- `--classifier llm` requires Ollama and fails visibly if classification fails.

Use `--classifier rules --recording-verifier-backend none` for a fully local,
deterministic opt-out. Use `--classifier auto --recording-verifier-backend ollama`
to select the previous Ollama-first behavior explicitly.

`pte extract`, review preparation, and the extraction stage inside `pte run`
all call the same adaptive extraction batch service. Review preparation never
silently switches to rules-only extraction.

## End-to-End CLI

Run one source and produce both `review.md` and `review.json` under the pastor's
exports directory:

```bash
export PTE_LLM_MODEL=gemma3:4b
pte run 'https://www.youtube.com/watch?v=abc123' \
  --pastor sample-church \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Run all configured sources with the same extraction and review behavior:

```bash
pte run --all \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Run a selected group of configured sources:

```bash
pte run --source-id 12 --source-id 19 \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Stage network-dependent inputs while on a fast connection, then process exactly
that batch offline. Staging bypasses videos that already have a transcript,
downloads immutable source audio for the remaining videos, requests YouTube
captions only for audio downloaded by that staging run, and stops before
normalization, Whisper, extraction, review, and archival. The resume command
verifies every staged audio artifact and disables network download fallback:

```bash
pte run --all \
  --stage-offline-inputs \
  --skip-discovery \
  --download-jobs 6 \
  --base-dir /Users/briancummings/Documents/PastorSearchData

# Use the exact manifest path printed by the staging command.
pte run \
  --resume-stage /Users/briancummings/Documents/PastorSearchData/logs/audio-stages/STAGE_FINGERPRINT.json \
  --acquire-captions \
  --jobs 2 \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Use `--acquire-captions` when the resume machine is online. It runs caption
acquisition only for manifest entries downloaded by that staging run before local
ASR, while preserving persisted captions. Whisper only handles videos with no
acquired transcript.
Large caption batches wait five
seconds between requests and retry infrequent YouTube 429 responses with bounded
backoff. When caption acquisition is rate limited, confirmed caption misses plus
a bounded cooldown-sized batch are released to Whisper so the configured workers
stay occupied. Remaining caption candidates are retried after 5, 15, and 30
minute cooldowns; videos still blocked after the last retry are then released to
Whisper. Persisted captions and transcripts are skipped throughout. Normal
`pte run` uses the same coordinated caption and Whisper queues. Omit the option
for a fully offline run.

The legacy `--stage-audio-only` spelling remains an alias. The same staging
option works with a URL plus `--pastor`, or with one or more `--source-id`
values. Re-running staging bypasses acquired transcripts, reuses verified source
artifacts for remaining videos, and only downloads missing inputs.

Add `--skip-discovery` with `--all` or `--source-id` to select the newest
eligible videos already stored in the catalog without contacting source feeds.
`--limit` still applies per source; use `--all-videos` to select the complete
eligible existing catalog for the chosen sources.

To complete extraction and media maintenance without creating or refreshing
review exports:

```bash
pte run 'https://www.youtube.com/watch?v=abc123' \
  --pastor sample-church \
  --skip-review \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

The classifier labels contextual transcript blocks but never rewrites their
text. Results and raw structured responses are saved in each video's
`extracted/llm-classification-v1.json` artifact. Extraction also persists a
final disposition: `accepted_sermon`, `review_required`, `rejected_no_sermon`,
or `rejected_ambiguous_speakers`. Diagnostic candidates remain auditable, but
rejected videos do not fall back to the full transcript in pastor review output.
Production confidence uses soft rule overlap: low rule/LLM agreement can reduce
an otherwise-high result to medium, but cannot force it to low by itself.
Uncertainty, empty retention, and central-consistency failures remain safety caps.
Fine-label continuity that expands for more than ten minutes to a recording edge
also requires review instead of producing an automatic high-confidence acceptance.

## Pastor Identity Shadow Mode

Pastor recognition is being added as an independent identity-assurance layer.
The current increment records source metadata, a context-only evidence ledger,
and a `profile_unavailable` identity assessment under each video's `identity/`
directory. These assessments run in shadow mode: they show that identity would
require review, but do not change existing extraction or review exports.

Extraction now creates an identity-neutral principal-speaker observation for
every valid sermon window, including organization-owned imported videos that
have no preselected pastor. Those targetless observations retain grounded name
claims and can enter speaker-pair/profile workflows without creating a pastor
profile or treating publisher context as identity proof. When a pastor target is
present, the existing target-specific shadow assessment is added as a separate
compatibility projection.

Video target context is explicitly recorded as an expectation, not proof that
the requested pastor delivered the sermon. Publishing organization and pastor
affiliation are not identity proof. Manual sermon-window overrides apply only
to content boundaries and do not suppress guest-speaker concerns.

Automatic speaker-pair nomination is limited to current, accepted sermon
observations. `pte identity review-next-speaker-pair` requires a readable latest
extraction whose top-level disposition is `accepted_sermon`, an observation
from that extraction with boundaries matching its current sermon window,
usable diagnostic spans, and verified normalized media. Review-required,
rejected, malformed, and stale observations are excluded conservatively.
Explicit `review-speaker-pair` requests remain a manual workflow.

Prewarm deterministic review clips and unchanged-file media-verification
receipts before a validation review session:

```bash
pte identity prepare-speaker-review-audio \
  --evaluation-scope validation \
  --base-dir /path/to/app-data
```

This cache-only operation creates no pair drafts, reviews, fixtures, registry
memberships, or identity claims.

To prepare the observations most likely to be selected for profile growth or
automation-readiness review, use the selector-aware bounded prewarmer:

```bash
pte identity prepare-actionable-review-audio \
  --limit 24 \
  --base-dir /path/to/app-data
```

It prioritizes current association confirmations, discovery frontiers, and
acoustic growth nominations, then prepares the exact activity-qualified clips
used by blinded review. It also persists the usable prepared-observation pool
and shared association-nomination index. For profile-growth and
automation-readiness work, `review-next-speaker-pair` consumes that bounded pool
without falling back to a corpus-wide rebuild. If the pool is missing, exhausted,
or stale, the command exits quickly and prints the preparation command to run.
Prewarming creates no draft and does not consume a nomination.

Completing a speaker-pair review only writes the append-only review event (and
an eligible frozen fixture). It does not synchronize registry evidence, rerun
association neighborhoods, or calculate leverage snapshots. The command prints
the exact `sync-reviewed-speaker-evidence` command at the end so synchronization
can be performed explicitly when the review batch is ready.

Backfill neutral speaker observations and, where a pastor target exists, shadow
identity artifacts for existing extractions without invoking classification or
rewriting sermon artifacts:

```bash
pte identity backfill --base-dir /path/to/app-data
```

Audit end-to-end association coverage after backfill or association runs:

```bash
pte identity association-audit \
  --base-dir /path/to/app-data
```

The audit writes an immutable, content-addressed report under
`logs/association-audits/` and exits nonzero unless every latest extraction is
accounted for. Accepted sermons must have a current observation that is already
profiled, has a valid association attempt from the required policy, or has an
explicit blocker such as unavailable verified media. Rejected and
review-required content is recorded as content-terminal. Failed attempts,
missing/stale observations, stale-policy attempts, and eligible observations
without an attempt are gaps. Invalid association artifacts also fail strict
mode. Association attempts produced by the legacy non-speech-grounded sampler
are stale; current attempts must use the versioned transcript-grounded span
contract. Accepted observations without enough meaningful sermon-labeled text
are recorded as an explicit blocker. Use `--allow-gaps` only when collecting a
baseline report.

Profile exemplar preparation is observable inside the normal `identity run`.
For every reviewed member considered as an acoustic exemplar, the run records
the exact production stage—observation consistency, extraction lookup, media
registration/verification, transcript span selection, activity qualification,
or eligible completion—against a fingerprint of the observation, extraction,
media, model, policy, and span-selection version. These operational records live
only in the ignored speaker-pair cache; they do not extend diagnostic truth or
profile membership. Deterministic failures are not recomputed until one of those
inputs changes, while transient runtime failures remain retryable.

Within the same `identity run`, a newly observed media blocker receives one
bounded attempt through the existing canonical-audio preparation path. When
canonical inputs change, the cache-backed association pass is retried once. The
affected profiles receive automatic before/after `exemplar_media_fix` leverage
snapshots, and the normal association policy consumes any repaired exemplar
immediately.
Missing extraction/span evidence is routed to extraction repair, and too-few
activity-qualified spans are routed to human exemplar review; neither condition
weakens acoustic thresholds or the independent multi-exemplar membership guard.

Association routing is source-first. Each observation is compared with every
eligible profile represented on the same source, plus any profile reached by an
explicit normalized name or a pending confirmation. A blind acoustic search is
held in reserve while those comparisons run. If source-local comparisons end in
`no_match` or `insufficient_evidence`, the observation receives one bounded
nearest-profile cross-source check by default. This supports the uncommon guest
pastor case without treating routine movement between churches as the base-rate
assumption. `--maximum-global-profiles` can widen only that fallback.

Current transcript-grounded sampling oversamples up to fifteen distributed
sermon-speech candidates, measures speech activity relative to the recording,
and embeds five qualified clips. Distribution remains primary. Only when those
five are internally inconsistent may a fallback replace up to two outliers
from the remaining qualified candidates, minimizing lost temporal coverage and
using no target-profile evidence. If no coherent repair exists, normal policy
abstention remains in force. This prevents quiet recordings and low-activity
sermon edges from being mislabeled as unusable acoustic evidence without
silently selecting clips to fit a profile.
When a coherent repair replaces a clip within the first or last 10% of the
sermon window, the association artifact and CLI record a
`speaker_inconsistent_edge` sermon-window quality flag with the exact span.
The flag is diagnostic and can nominate boundary review; it never changes the
window, disposition, or profile membership automatically.

Coordinate the shadow identity state for one new extraction:

```bash
pte identity coordinate \
  --youtube-video-id YOUTUBE_ID \
  --base-dir /path/to/app-data
```

This read-only mode combines strict association coverage, current proposal
state, provisional confirmation opportunities, and the next required action
into one content-addressed report under `logs/identity-coordination/`. Add
`--execute-shadow` to run a missing association for that one extraction before
reconciling the report. It never promotes components, confirms memberships, or
performs any other registry mutation. Use `--all` for a read-only corpus-wide
action inventory. The coordinator loads the newest current discovery artifact so
previously evaluated observations wait for new evidence instead of repeatedly
requesting the same batch. Only observations absent from that artifact request
discovery. Anonymous profile discovery remains a separately scheduled batch
because a single extraction cannot establish a three-recording component.

The grounded-attribution shadow pass extracts only exact names from title,
description, chapter, introduction, and handoff evidence. Metadata observations
retain their artifact hash, source kind, field path, and exact excerpt. Spoken
observations retain a stable transcript segment line ID, timestamp range, and
exact excerpt. Repeated credits for the same person share one correlation group
and count as one independent attribution source.

Attribution outcomes are diagnostic only: they do not promote the identity
state beyond `profile_unavailable`, alter the coordinator's effective status,
or use sermon topic, style, or theology as evidence.

The neutral registry separates speaker observations, disposable future cluster
hypotheses, curated profiles, and grounded name claims. Configured pastors are
created as named but unprofiled query identities. Sermon observations and names
are never attached to profiles automatically; membership, naming, and merge
redirects require append-only review events. A shadow profile-discovery backend
can now propose conservative anonymous components, but it cannot mutate the
registry.

Inspect profile-discovery coverage without acoustic execution:

```bash
pte identity shadow-discover-profiles \
  --plan-only \
  --base-dir /path/to/app-data
```

Execute the shadow discovery pass by omitting `--plan-only`. It prepares one
deterministic acoustic signature per eligible unassigned observation from five
distributed 12-second spans grounded in meaningful sermon-labeled transcript
text. The same exact spans are reused in every pair decision. It then nominates a
bounded strong-only global nearest-neighbor graph plus source-local retrieval.
Small source groups receive complete pair coverage; large source groups use a
per-observation quota. Source is recorded as retrieval context and never counts
as identity evidence. A guarded `[0.50, 0.60)` deferred closure may test a third
candidate only against an existing strong same-speaker seed, and both endpoint
comparisons must acoustically agree before either identity edge is admitted. It
applies the pinned pair policy and proposes a
provisional anonymous profile only for a complete-link same-speaker component
with at least three distinct recordings. Non-speech/repetitive transcript
regions, reviewed different-speaker constraints, unresolved required
comparisons, and conflicting explicit names block or exclude evidence.
Versioned artifacts are written below
`evaluation/speaker-profile-discovery/shadow-runs/`; registry mutations remain
zero. Artifacts report global, source-local, strong closure, and guarded deferred
counts separately and expose near-same ambiguous edges for blinded review.
One-edge frontiers are reviewed first. Strong candidates with two ambiguous seed
links enter a bounded staged frontier: the weaker bottleneck is reviewed first,
and only a durable same-speaker judgment plus a new discovery run can expose the
companion edge. Staged review is additionally capped at `0.15` distance from the
same-speaker boundary; farther ambiguous results remain recorded as non-actionable
instead of consuming human review. This review-efficiency limit does not change
the acoustic same/different thresholds. `profile-status` reports immediate,
staged, and distant-only component counts, and `automation-readiness` prioritizes
only the actionable visual-confirmation reviews.
A calibrated observation-consistency report can be supplied with
`--consistency-report` and `--minimum-consistency-score`.

Verified components enter a reversible candidate loop with
`pte identity promote-discovered-profiles --discovery-report <artifact>`.
Without `--apply` it reports the exact qualifying components. With `--apply`,
it creates stable provisional profiles and attaches their complete-link seed
observations. Those profiles participate in subsequent shadow association but
remain automatic-blocked until `pte identity confirm-discovered-profiles`
accepts a current multi-exemplar proposal from an independent recording.

Profile promotion can also use a Jev probability instead of requiring the
complete-link component to pass every deterministic promotion gate. The design
and evidence contract are in
[`docs/JEV_PROFILE_PROMOTION.md`](docs/JEV_PROFILE_PROMOTION.md). First evaluate
the bounded candidate groupings:

```bash
pte identity evaluate-profile-promotions \
  --discovery-report <artifact> \
  --details
```

Then inspect the promotion plan using those judgments:

```bash
pte identity promote-discovered-profiles \
  --discovery-report <artifact>
```

Cached probability judgments are included by default; use
`--no-probability-judgments` only for a deterministic-only diagnostic. Add
`--apply` only after reviewing that plan. Promotion eligibility is expected
utility, `p(same principal speaker) * successful_profile_value -
(1 - p) * contaminated_profile_cost`, rather than a new confidence gate. The
default successful-profile value is `1` and the default contamination cost is
`3`, giving positive utility above `0.75`. These remain policy, not model input.

Jev evaluation is content-addressed and cached per proposed grouping. Its cache
identity includes the exact question and evidence schema, pinned model identity,
discovery report, current observations, and selected transcript/metadata
evidence. Successful judgments and failures are both cached. Repeating the same
evaluation makes zero Jev calls; changing only the utility weights reuses the raw
probability. Changed evidence, question wording, schema, or model produces a new
immutable judgment artifact. Promotion reloads and verifies the current cache
entry instead of calling Jev itself, so application is reproducible and cannot
silently use a stale result.

The same stages can run together during the corpus identity workflow:

```bash
pte identity run --all
```

Corpus identity runs evaluate only cache misses and print the combined promotion
plan by default. Use `--no-evaluate-profile-promotions` for a deterministic-only
diagnostic. Add `--apply-promotions` to apply the plan; without it, the run does
not mutate profile membership.

While confirmation is pending, a provisional discovery profile remains
source-local or attribution-routed instead of becoming a global comparison
target. Confirmation work therefore avoids comparing every unrelated sermon
against every newly promoted profile.
Confirmation is also plan-only unless `--apply` is passed; acoustic
model/policy approval remains a separate gate.
Association preprocessing gives every promoted profile awaiting confirmation a
bounded retrieval lane: its two nearest eligible observations from independent
recordings are routed against its exemplars before ordinary global matching.
Retrieval distance is only a nomination hint. A proposed confirmation must
still satisfy the unchanged multi-exemplar acoustic policy and then survive an
exhaustive comparison against every usable profile. Runs report the pending
profiles covered by this lane and proposal counts by target profile.

Reviewed two-recording profiles may participate as `review_ready` comparison
targets before they are shadow-ready when source-local or attribution routing
supports the comparison. A resulting proposal can nominate the ordinary
blinded human pair workflow, but cannot create a machine assignment; automatic
assignment still requires the stronger automatic-profile-ready gate.
Automatic readiness is based on a contradiction-free certified core, not every
peripheral member of a unified profile. Reviewed same-speaker bridges may attach
new members or join already certified components without demoting the profile.
Only members inside a redundant reviewed core—or a promoted discovery seed with
independent confirmation—may serve as automatic association exemplars. Known
different-speaker evidence or conflicting attribution still blocks the whole
profile. `profile-status` groups primary readiness blockers below its compact
profile table and separately lists ready profiles whose peripheral members are
excluded from automatic exemplars.
Conservative leading title credits such as `Andy Crosby - Genuine Conversion`
are derived at selection time as attribution hints. They do not rewrite speaker
observations and may route review, but never establish profile membership or an
expected pair answer.

After any completed speaker-pair adjudication, the CLI preserves the append-only
review event and immediately runs the same idempotent reviewed-evidence sync used
by `identity run`. This materializes qualifications, memberships, difference
constraints, and reviewed profile merges before the next selection. A sync
conflict leaves the review intact, defers only the affected registry mutation,
and prints the standalone recovery command. The explicit
`sync-reviewed-speaker-evidence` command remains available for replay and
recovery.

Configured pastor profiles with no reviewed observations are bootstrapped only
through `profile-growth` human review. Two source-local title matches, or one
title match plus cached same-speaker acoustic support, may nominate a blinded
pair. A full configured name or an honorific plus its source-local surname
(`Pastor Baciu`) is a nomination hint only. It is not persisted as attribution,
does not attach either observation, and cannot determine the review answer.

When explicit attribution places a provisional discovery profile beside an
established profile for the same configured pastor, normal `profile-growth`
review nominates a cross-profile bridge. A confirmed same-speaker judgment lets
reviewed-evidence sync move the provisional members into the established linked
profile and retire the discovery profile with an append-only redirect. The
linked profile is preserved as canonical; multiple configured identities and
reviewed different-speaker constraints block consolidation.

## Commands

- `pte init`
- `pte add <url> --pastor <pastor-slug>` (legacy target compatibility)
- `pte organization add <slug> <display-name>`
- `pte organization list`
- `pte organization review <slug>`
- `pte source add <url> [--organization <slug>] [--target-pastor <slug>]`
- `pte source set-organization <source-id> <organization-slug>`
- `pte source clear-organization <source-id>`
- `pte pastor affiliate <pastor-slug> <organization-slug>`
- `pte organization claims [--organization <slug>]`
- `pte pastor affiliate-claim <pastor-slug> <claim-id>`
- `pte organization reject-affiliation-claim <claim-id>`
- `pte source-ownership migrate [--dry-run]`
- `pte source-ownership audit --strict`
- `pte status`
- `pte doctor`
- `pte discover`
- `pte fetch`
- `pte transcribe`
- `pte extract`
- `pte reclassify --video-id <database-id>`
- `pte reclassify --source-id <source-id>`
- `pte review <pastor-slug>`
- `pte review-ground-truth <youtube-video-id>`
- `pte validate-fixtures evaluation/fixtures`
- `pte evaluate --base-dir <app-data>`
- `pte diagnose-interaction --model <ollama-model>`
- `pte run <url> --pastor <pastor-slug>`
- `pte run <url> --pastor <pastor-slug> --identity`
- `pte run --all`
- `pte run --source-id <id> --source-id <id>`
- `pte run <url> --pastor <pastor-slug> --skip-review`
- `pte video exclude <video-id>`
- `pte video unexclude <youtube-video-id>`
- `pte video excluded`
- `pte pastor add <slug> <display-name>`
- `pte pastor list`
- `pte identity profile-status --base-dir <app-data>`
- `pte identity consolidate-source-profiles --list-sources`
- `pte identity consolidate-source-profiles --source-id <id> --plan-only`
- `pte identity consolidate-source-profiles --all-eligible`
- `pte identity association-audit --base-dir <app-data>`
- `pte identity coordinate --all --base-dir <app-data>`
- `pte identity coordinate --youtube-video-id <id> --execute-shadow --base-dir <app-data>`
- `pte identity shadow-discover-profiles --plan-only --base-dir <app-data>`
- `pte identity review-next-speaker-pair --selection-objective profile-growth`
- `pte identity review-next-speaker-pair --selection-objective profile-growth --profile-id <id>`
- `pte identity review-next-speaker-pair --selection-objective automation-readiness`
- `pte identity sync-reviewed-speaker-evidence --base-dir <app-data>`
- `pte identity shadow-associate-speakers --all-eligible --plan-only`
- `pte identity shadow-associate-speakers --neighborhood-profile-id <id>`
- `pte identity profile-leverage-snapshot --profile-id <id> --decision-kind readiness_promotion`
- `pte identity shadow-association-status --base-dir <app-data>`
- `pte identity machine-assignment-status --base-dir <app-data>`
- `pte identity rollback-machine-assignments --policy-fingerprint <sha256>`

`automation-readiness` reuses the normal contextual pair-review packet. It first
selects an exact candidate-to-profile edge from a current multi-exemplar shadow
association proposal when available, then an immediate near-same edge that can
complete a blocked component, then
a staged bottleneck edge from a strong two-ambiguity bundle, then a decisive
unresolved overlap edge. It next prioritizes attribution-backed cross-profile
bridges, then falls back to reviewed-profile reinforcement and positive-evidence
profile growth. Cross-profile bridges remain nomination-only until a human
same-speaker review; a different-speaker review becomes a durable merge guard.
The packet exposes affected profile IDs and existing machine revocation or
circuit-breaker context, and profile consolidation never changes machine policy.
Profile growth first requires either an
explicit attribution shared across reviewed components or an exact,
provenance-bound cached same-speaker acoustic ranking. When those signals are
exhausted, its human-review-only exploratory tier may nominate an unreviewed
`strong_strong` pair that the model classified as `insufficient_evidence` due
to ambiguous similarity. Merely lacking a known different-speaker constraint—and
merely sharing a source—is still not enough. Automation-readiness does not use
the exploratory tier. Observations belonging to automatic-ready profiles are
terminal for routine nomination. Current observations that supersede older
members of those profiles retain exclusion-only lineage, so a new immutable
fingerprint cannot re-enter generic profile growth. Discovery applies the same
lineage exclusion, preventing a replacement from being reclustered merely
because its membership belongs to an older immutable observation. Older
observations already attached to a profile remain valid automatic exemplars:
their immutable observation window and the source recording's media are
verified unless a review explicitly invalidates the observation. Later
extraction artifacts do not retroactively redefine it. Pair nomination also
retains exact historical profile exemplars referenced by compatible saved
multi-exemplar association proposals, even if a metadata provenance refresh
created a new observation fingerprint. These exemplars are byte-verified at
selection and pinned through packet preparation; they cannot enter generic
name-only nomination or transfer a judgment to the replacement observation.
Invalidation, negative qualifications, different-speaker constraints, and prior
pair reviews still apply to the exact historical evidence. Exemplar
selection counts at most one observation version per recording, so
re-extractions do not manufacture independent identity evidence. A provisional
discovery component's own members still do not count as its independent
confirmation; they now participate as exemplars used to find that confirmation.
Registry synchronization also repairs legacy system detach events whose only
basis was observation supersession. If that old behavior split one recording's
lineage across two otherwise compatible profiles, synchronization merges those
profiles back into the original canonical lineage. Explicit observation
invalidation, incompatible attribution, a different-speaker judgment, or an
attachment to a non-mergeable identity remains a hard guard.
A targeted
`review-next-speaker-pair --selection-objective profile-growth --profile-id ...`
review can bridge an older named profile to a successor profile already holding
its replacements, or bridge two fully superseded same-name profiles. Lineage
and names nominate the blinded review only; an approved same-speaker judgment
remains required before cross-source consolidation. The human-on-loop policy
automatically consolidates profiles when they have one exact normalized
attribution and share at least one source, unless reviewed difference or manual
claim evidence conflicts. After synchronization, repeating the
same canonical `--profile-id` selects its strongest remaining superseded-lineage
neighbor by the number of replacement recordings already converging on that
profile. The
selection manifest records the discovery artifact,
stage, companion edge, and downstream observations unlocked; undersized
two-recording seeds without a qualified frontier wait instead of consuming human
review. The next discovery run consumes the approved pair judgment directly as
a fingerprinted same/different constraint, allowing the answer to resolve or
safely block the affected component before registry synchronization.
Pass `--profile-id` with `--selection-objective profile-growth` to constrain
nomination to a canonical profile. Targeted selection does not depend on the
global prewarmed pool; it scans eligible metadata and prepares only the selected
pair on demand. Redirected profile IDs are resolved before selection.

When one source contains several fractured profiles, preview the
eligible source inventory first:

```bash
pte identity consolidate-source-profiles \
  --list-sources \
  --base-dir /path/to/app-data
```

The read-only table defaults to sources with at least two safe, canonical,
named or anonymous profiles and reports profile, member, exemplar, excluded-profile, and
maximum acoustic-comparison counts. Use `--minimum-profiles 1` to include
single-profile sources. Select a source and preview its bounded cohort with:

```bash
pte identity consolidate-source-profiles \
  --source-id SOURCE_ID \
  --plan-only \
  --base-dir /path/to/app-data
```

Omit `--plan-only` to run the pinned acoustic policy across up to three
independent recording exemplars per profile and write an immutable proposal
artifact. Before opening audio, the command inspects saved association
snapshots for those profile members. It reuses individual diagnostics only
when the snapshot receipt, exact observation/window, current registered parent
audio hash, full model fingerprint and pinned policy match. An outdated
association pack or changed profile membership does not alone invalidate a
compatible diagnostic. Conflicting saved outcomes remain unresolved; no best
score is selected. Reuse receipts and rejection counts appear in the report.

A valid observation remains eligible after its parent normalized
audio is archived: consolidation uses its checksum-bound canonical clips when
they are available, without reopening the full recording during signature or
pair analysis. If an initial exemplar cannot supply the five policy-required
activity-qualified clips, the bounded selector tries additional independent
members from that profile. If neither saved comparisons, verified canonical
clips nor parent audio cover a pair, the profile stays in a partial review
report, with the exact observation-level preparation failures and missing-pair
review commands. Missing audio no longer aborts the whole source report, and
missing comparisons remain unknown. Fresh listening still needs the relevant
verified clips or archive access; saved scores do not create new clips.
Source membership
only retrieves the cohort and never counts as identity evidence. A profile pair
qualifies only when every cross-exemplar comparison is `same_speaker` or an
exact, qualified human same-speaker review resolves an abstention. Missing,
ambiguous and different-speaker evidence remains blocking; reviewed differences
and conflicting human reviews cannot be overridden by name approval. Multi-profile proposals are complete-link at the profile
level, so every profile pair must qualify.

Confirmed names and configured pastor bindings remain merge candidates. They
produce warnings, including differing name spellings, instead of disappearing
from the plan. Merging them requires `--allow-confirmed-names` in addition to
`--apply --reviewer REVIEWER_ID` and the cohort approval prompt. The command
shows the canonical target before approval, preferring a configured identity,
then a confirmed name. Use `--canonical-profile-id PROFILE_ID` with a single
source apply run to retain a particular profile. Confirmed name claims are
preserved as append-only attachments; original configured bindings remain
recorded and resolve through profile redirects. This consolidates speaker
profiles, not the underlying configured pastor records. Names alone never
establish a vocal match.

For every ambiguous comparison, the terminal output and the Markdown/JSON
review report provide an exact `pte identity review-speaker-pair` command with
both `--observation-fingerprint-a` and `--observation-fingerprint-b` pinned.
These options preserve the original extraction windows even when the videos
have newer observations, and also allow comparing two windows of the same
video. Add `--prepare-only` to prepare without adjudicating. After reviewing,
rerun the consolidation plan: it reuses qualified, non-conflicting exact pair
judgments without rewriting the acoustic results or treating a pair review as
approval of a whole cohort.

To attempt every currently eligible source in one invocation, use
`--all-eligible`. It snapshots the eligible sources first, then processes each
cohort in turn and continues when one source's acoustic inputs cannot be
prepared. It works with `--plan-only` and `--apply`; applying still prompts for
human approval for every proposed cohort.

```bash
pte identity consolidate-source-profiles \
  --all-eligible \
  --base-dir /path/to/app-data
```

Apply proposals with one human check of each cohort's acoustically weakest edge:

```bash
pte identity consolidate-source-profiles \
  --source-id SOURCE_ID \
  --apply \
  --reviewer REVIEWER_ID \
  --base-dir /path/to/app-data
```

When proposals exist, the planning run prints this exact next command with the
selected source and application-data path filled in. The apply run revalidates
the evidence, opens the weakest-edge packet by default, and asks once whether
to merge every profile listed in that proposal. If no proposal passes, the
command explicitly prints `NO MERGE ACTION`; running `--apply` is unnecessary.

Approval merges the whole coherent cohort through the existing append-only
membership and redirect events and records the exact acoustic artifact hash in
their reason. Deferral writes no registry mutation. The apply path revalidates
canonical membership, source overlap, required name overrides, and
reviewed different-speaker constraints immediately before merging.

Profile-state experiments use an explicit before/after ledger. The
`automation-readiness` review command automatically creates the baseline for
association confirmation, profile reinforcement, and duplicate-profile cleanup,
replays only the affected persisted profile neighborhood after approved binary
identity evidence, and writes the observed result. The standalone recovery flow
is to create a
`profile-leverage-snapshot` before the human decision, replay only the affected
persisted evidence neighborhood with `--neighborhood-profile-id`, then create a
second snapshot with `--baseline` pointing at the first. The result reports
observed newly resolved sermons, newly enabled proposals, eliminated
abstentions, repaired exemplar exclusions, yield per human decision, and any
prospective confirmations entered with `--prospective-correct` or
`--prospective-incorrect`. It never substitutes the selector's predicted
`observations_unlocked` value for observed yield and never changes membership.

Automatic nomination also binds packet preparation to the selector's exact
immutable observation fingerprints. The review command fails closed if either
fingerprint no longer belongs to the selected video, preventing a newer
observation for the same recording from silently replacing the nominated
evidence. Reviewed and drafted exclusions likewise apply to the exact immutable
fingerprint pair, not permanently to the two videos: if sermon reclassification
creates replacement observations, their new pair may be reviewed while the old
pair remains excluded. Video reuse is still counted and deprioritized by the
normal ranking policy. Audit current and legacy selection provenance without
mutation with `pte identity audit-speaker-review-selection`.

`profile-growth` has a precision-first nomination tier when a verified
discovery artifact contains an unreviewed `strong_strong` pair in the pinned
same-speaker band. It ranks otherwise-valid growth pairs by acoustic margin and
centroid similarity. Only after positive-evidence candidates are exhausted, a
second tier ranks provenance-bound `ambiguous_similarity` results for blinded
human review only while they remain within 0.15 of the pinned same-speaker
boundary. Their acoustic outcome remains `insufficient_evidence`; they do
not receive an expected answer or become profile membership. Every cached result
is recorded in the selection manifest as `review_ranking_only`; it is not
identity evidence, cannot attach observations, and cannot replace the blinded
human judgment. Reviewed different-speaker constraints and component safety
checks remain authoritative.

When a current shadow association cannot match an observation to an existing
profile, profile growth can also nominate its nearest unassociated discovery
neighbor. Source-local neighbors rank before global neighbors, and both
observations must still be unprofiled, reviewable, and free of reviewed
different-speaker conflicts. This is a bootstrap route for speakers whose
profiles do not exist yet, not a relaxed machine match: the acoustic result is
selection provenance only and remains hidden from the blinded packet. An
approved `same` judgment creates or joins the anonymous reviewed component; a
later reviewed bridge to an existing profile consolidates memberships through
the normal canonical-profile and redirect workflow. An approved `different`
judgment blocks that merge.

Exploratory rankings are also bound to the reviewed constraints captured by the
discovery artifact. After a new same/different judgment involving its
observations, rerun `pte identity run --all` before further exploratory review.
This lets discovery use a new same-speaker seed for closure retrieval instead of
walking down stale, increasingly distant comparisons.

`pte identity run` writes the shadow-association artifacts consumed by these
confirmation nominations. Content-oriented `pte run` can refresh the complete
identity workflow after extraction with `--identity`; this is explicit because
it launches a corpus acoustic pass. Association scores and expected outcomes
remain absent from the listening packet and never become durable identity
evidence without the approved blinded review.

Corpus association uses staged profile routing. Every same-source or explicit
name route is retained first, then cached observation centroids select up to
three additional global profiles for detailed multi-exemplar comparison. This
keeps cross-source guest and pastor matches possible without comparing every
candidate to every mature profile. A shortlisted proposal triggers a second
exhaustive validation pass before it is persisted; abstentions avoid that cost
and flow to nearest-unassociated review. The artifact records the route,
complete profile count, priority targets, shortlist, and whether the comparison
was exhaustive. As a fail-closed defense, any non-exhaustive proposal cannot
create machine-assignment evidence or automatically confirm a discovery
profile. Legacy exhaustive artifacts remain replayable.

Shadow association precomputes the complete content-addressed input fingerprint
before detailed profile comparison. If the candidate, accepted observation,
normalized media, selected spans, routing, profile exemplars, reviewed
constraints, model, and policy are unchanged, the existing verified artifact is
replayed and the acoustic comparisons are skipped. Re-running the consolidated
identity workflow is therefore idempotent at the association stage.

Aggregate association reports also seed a verified content-addressed cache of
individual candidate-to-exemplar diagnostics. Profile promotion or confirmation
may legitimately change routing and invalidate an aggregate report, but
unchanged acoustic edges are replayed independently; only comparisons against
new or changed exemplars execute. The first run after this cache is introduced
primes it from checksum-verified historical association artifacts. The routing
summary reports pair-cache hits and misses so incremental work is visible.

Association preparation also saves content-addressed snapshots of successfully
prepared profiles below the configured base directory's
`evaluation/speaker-pairs/cache/prepared-profiles/`. An unchanged profile reuses
its exact spans and selections after current eligibility and media verification.
Membership, source, attribution, readiness, review, transcript, audio, model and
policy changes invalidate the relevant snapshot. Compatible member preparation
remains independently reusable when profile membership or names change.
Partially blocked profiles retain the existing failure and retry rules while
reusing successful members; cached success cannot override a later blocker.
`pte identity shadow-associate-speakers` reports `profiles_reused`,
`profiles_rebuilt`, `members_reused` and `members_prepared`. Its `--plan-only`
output reports snapshot presence separately from runtime-verified reuse and does
not consume acoustically qualified snapshots. Selection, routing, thresholds and
assignment authority are unchanged. A cold snapshot build adds metadata work;
runtime speedup requires dataset validation.

`pte identity profile-status` uses authoritative registered media metadata for
its read-only inventory; it does not stat or hash every local or SMB audio
artifact. Its qualification funnel counts only the latest observation for each
recording and reports superseded immutable registry rows separately. Profile
evidence labels immutable member rows separately from distinct recordings so
re-extraction history is not presented as independent recording evidence.
Commands that select, compare, or consume audio continue to verify the actual
media bytes and fail closed when they are unavailable or corrupt.

The same run now projects qualifying current proposals into a separate,
append-only machine-evidence ledger. It requires a current accepted-sermon
observation, an automatic-profile-ready target, a unique multi-exemplar match,
no conflicting attribution or reviewed difference, and excludes held-out
fixture observations. The checked-in human-on-loop policy permits explicitly
requested provisional activation, while normal runs only record replayable
evidence. Neither mode creates reviewed membership.
`machine-assignment-status` reports evidence, active,
confirmed, revoked, and circuit-breaker state by exact policy fingerprint.
Use `--details` for the current sermon-level ledger, with `--profile-id` and
`--state` to narrow it. `profile-status` keeps reviewed membership separate and
lists compact per-profile counts for automatically associated sermons below the
main table, so human-on-loop growth is visible without widening the table.
Historical association files are not bulk-imported: only artifacts produced or
reused by the current identity invocation can enter the ledger.

Export the sermon transcript collection for a reviewed speaker profile
with:

```bash
pte identity export-profile --profile-id PROFILE_ID --base-dir /path/to/app-data
```

Profile redirects resolve to the canonical profile. The command writes
`transcripts.md` and a provenance-rich `transcripts.json` manifest beneath
`exports/profiles/profile-PROFILE_ID/`. Membership is intentionally limited to
effectively attached reviewed observations; provisional machine assignments do
not enter the collection.

When grounded attribution leaves a reviewed voice profile unnamed, run
`pte identity review-profile-attribution --reviewer REVIEWER_ID`. The command
selects the largest unnamed canonical profile (or accepts `--profile-id`), opens
an HTML packet with representative member videos at persisted identity-clip
timestamps, and prompts for the backing video and speaker name. Cached profile
metadata analysis may propose a name as the prompt default; insufficient or
conflicting metadata is explicitly routed to human review. Approval creates and
attaches an append-only manual attribution claim. An exact unique configured
pastor-name match links its placeholder identity to the voice profile; unmatched
names remain attributed but unlinked, and existing links are never merged from
name similarity alone.
Review every current metadata-backed name proposal in one session with:

```bash
pte identity review-profile-attribution --all-proposals --reviewer REVIEWER_ID --base-dir /path/to/app-data
pte identity review-profile-attribution --source-pastor-candidate --reviewer REVIEWER_ID --base-dir /path/to/app-data
pte identity review-profile-attribution --all-anonymous-profiles --plan-only --reviewer REVIEWER_ID --base-dir /path/to/app-data
pte identity review-profile-attribution --all-anonymous-profiles --reviewer REVIEWER_ID --base-dir /path/to/app-data
```

The batch continues after approvals, corrections, deferrals, and cancellations;
only an approved name becomes reviewed registry evidence.
`--source-pastor-candidate` selects the largest unnamed profile only when every
effective member belongs to one source, that source has a configured pastor,
and the pastor is not already represented by a profile member on that source.
The source pastor is shown as a review suggestion, not speaker evidence; the
reviewer must still confirm the identity from the backing clips.

Inspect or correct a profile name directly with the same review command:

```bash
pte identity review-profile-attribution --profile-id 255 --reviewer Brian --inspect-names
pte identity review-profile-attribution --profile-id 255 --reviewer Brian --reject-name "Summer Shorts" --reason "Series title, not the speaker name"
pte identity review-profile-attribution --profile-id PROFILE_ID --reviewer Brian --clear-name --reason "Existing name is unsupported"
pte identity review-profile-attribution --profile-id PROFILE_ID --reviewer Brian --name "Verified Person" --reason "Identified in backing video"
pte identity review-profile-attribution --name-quality-packet --reviewer Brian
```

Inspection makes no writes. Corrections append review events atomically and save
Markdown/JSON receipts under the application logs. They preserve voice membership
and profile redirects. Clearing a configured pastor identity requires resolving
its binding first; rejecting a separate erroneous name does not change that binding.
The bounded quality packet contains source examples, positive controls, backing
video links, proposed handling, and the exact single-profile validation command.
It performs no model calls or registry mutations and is saved under the configured
application evaluation directory.

For close spelling variants of confirmed names within one profile, use:

```bash
pte identity review-name-variants --profile-id 130 --reviewer Brian --base-dir /path/to/app-data
```

The command suggests fuzzy matches, asks whether they identify the same person,
and prompts for the preferred spelling. Omit `--profile-id` to queue all matching
profiles, or add `--plan-only` to prepare suggestions without approval prompts.
Approvals preserve original claims as aliases, append review events, and update
the preferred display label. Markdown/JSON reports go under the configured
evaluation directory. No audio comparisons, voice membership changes, or profile
merges occur. Readiness reuses approved aliases; new conflicting names and
different-speaker constraints remain blockers. Names already attached when a
human approved a profile merge also retain their alias authority.

Earlier association routing, voice-match attribution checks, and automatic
assignment validation also recognize approved aliases. A new fuzzy spelling can
route a profile for comparison but cannot authorize assignment. When a unique
voice match is held by that spelling, the saved association includes a name-only
review suggestion and a companion `.name-review.md` file with its exact command:

```bash
pte identity review-name-variants --association-report /path/to/association.json --reviewer Brian --base-dir /path/to/app-data
```

This approval does not move the incoming recording or its claims to another
profile. On the next association pass, the earlier voice comparisons can be
reused when observation/audio identities, exemplars, spans, model, policy, and
routing still match. Current different-speaker constraints still take priority.
Historical association JSON files are preserved unchanged.

Association preparation uses the same metadata scope reducer for single-video,
neighborhood, and full-corpus runs. Full coverage makes the reduction a no-op.
Scoped runs prepare source/name routes first, deferring unrelated profile audio
and global retrieval centroids until a weak local result needs bounded fallback.
Candidate eligibility is checked before preparing exemplar audio. Single-video
cache priming inspects only that video's current and historical observation reports.

Extracted names remain unconfirmed proposals until attached through name review.
Neither capitalization nor a title separator establishes a speaker credit.
Same-voice review does not approve a name. Rejected claims do not veto acoustic
matches or block profile readiness; active reviewed conflicts and configured
identities retain their safeguards. Historical attachments remain effective until
explicitly superseded. The profile table labels unreviewed claims as unconfirmed.

The consolidated workflow exposes the same backend choice as metadata analysis:

```bash
pte identity run --all --plan-only
```

Both commands default to `typesafe`, independently of local Ollama enablement.
Use `--metadata-backend ollama` on `identity run`, or `--backend ollama` on
`analyze-profile-metadata`, to explicitly select the local backend. The versioned
TypeSafe question distinguishes speaker credits,
other people, non-person text, and ambiguity; two distinct supporting recordings
and human confirmation remain necessary for a profile name. Question changes
require new compatible judgments; historical artifacts are preserved. Name rejection
also suppresses cached proposal defaults and future metadata proposals for that
profile. Unchanged occurrence judgments remain reusable when only review or
aggregation state changes. The promotion judgment receives reviewed name authority
separately and excludes rejected claims.

Rerun only metadata consolidation—without acoustic association or discovery—with:

```bash
pte identity enrich-metadata --video-id VIDEO_DATABASE_ID --base-dir /path/to/app-data
pte identity enrich-metadata --profile-id PROFILE_ID --base-dir /path/to/app-data
pte identity enrich-metadata --all-anonymous-profiles --plan-only --base-dir /path/to/app-data
pte identity enrich-metadata --all-anonymous-profiles --base-dir /path/to/app-data
pte identity analyze-profile-metadata --all --base-dir /path/to/app-data
pte identity analyze-profile-metadata --all-anonymous-profiles --plan-only --base-dir /path/to/app-data
pte identity analyze-profile-metadata --all-anonymous-profiles --base-dir /path/to/app-data
pte identity analyze-profile-metadata --profile-id PROFILE_ID --base-dir /path/to/app-data
pte identity analyze-profile-metadata --all --details --base-dir /path/to/app-data
pte identity analyze-profile-metadata --backend typesafe --model jev-1.13.0 --profile-id PROFILE_ID --details --base-dir /path/to/app-data
pte identity analyze-profile-metadata --backend typesafe --model jev-1.13.0 --all --details --base-dir /path/to/app-data
```

Metadata enrichment reads each selected video's latest immutable metadata
snapshot and fetches full per-video yt-dlp metadata only when that snapshot has
no nonblank description. Successful fetches append a content-addressed snapshot;
reruns skip videos whose latest snapshot is already complete. Unavailable videos
are reported individually without stopping the remaining profile members.
The broader `--all-anonymous-profiles` selector uses the same current canonical,
unnamed-profile eligibility rules as metadata attribution. Preview it first with
`--plan-only`, which performs no network requests or writes.

`--details` prints proposed names, grounded evidence, validation failures, cache
state, and artifact paths. Every model attempt is persisted beside its validated
result, including the supplied metadata, raw structured response, and validation
error. Exact failed inputs are replayed as cached failures until profile
membership, metadata, prompt version, model, or model digest changes. Name
support is grounded deterministically against the original fields across
distinct recordings; the model does not need to reproduce punctuation or the
supporting excerpt verbatim.

The default backend is `typesafe`. The `ollama` backend remains available as an
explicit override. TypeSafe extracts conservative exact person-name spans in code and asks Jev only to
classify each occurrence as an explicit sermon-speaker credit, another person,
non-person text, or ambiguous. Code owns confidence routing and requires the same
normalized candidate to have high-confidence speaker credit in at least two distinct
recordings. Competing supported candidates require human review; missing,
ambiguous, low-confidence, invalid, or unavailable Jev results fail closed with
no Ollama fallback. TypeSafe artifacts and per-occurrence judgments are keyed by
the pinned model identity and exact question/source state. Aggregate results also
include policy versions, profile membership, and name rejections. Legacy Ollama
attempts cannot satisfy a TypeSafe run.
Displayed identity proposals omit a leading `Pastor`; other honorifics remain
visible, while common variants such as `Doctor`/`Dr.` and `Reverend`/`Rev.` are
removed from the normalized identity used for matching.

Run the complete identity layer independently with the same scope convention as
top-level `pte run`:

```bash
pte identity run YOUTUBE_VIDEO_ID --base-dir /path/to/app-data
pte identity run --all --base-dir /path/to/app-data
pte identity run --all --apply-automatic --base-dir /path/to/app-data
pte identity run --all --jobs 2 --base-dir /path/to/app-data
pte identity run --all --plan-only --base-dir /path/to/app-data
```

Execution first synchronizes already-reviewed speaker evidence, then chains
neutral-artifact backfill, shadow association, validated confirmation planning,
corpus discovery for `--all`, provisional-promotion planning, and a final
coordination audit. After promotion, one cached Ollama metadata-consolidation
pass runs for each unnamed profile whose exact membership or source metadata
has changed. It may produce an evidence-grounded name proposal, but never
creates acoustic membership or applies a name without human confirmation.
An executing `--all` run then prewarms exact review clips
for up to 24 actionable observations before normalized archival. Set
`--review-prewarm-limit 0` to disable this bounded stage or choose another
limit. Discovery and association remain shadow computations.
Identity acoustic pair comparisons use two concurrent jobs by default. Adjust
this with `--jobs`; result aggregation, artifacts, registry changes, and
archival remain deterministically ordered and serialized. The standalone
`shadow-associate-speakers` and `shadow-discover-profiles` commands expose the
same option.
`--apply-automatic` applies validated confirmations and promotions and activates
eligible reversible human-on-loop assignments to automatic-ready profiles. The
older `--apply-confirmations`, `--apply-promotions`, and
`--apply-machine-canary` switches remain available for granular control. Human
pair review, profile attribution, conflicts, and policy changes are never
inferred by the runner. Use `--skip-discovery` when only association
reconciliation is wanted.

Provisional machine assignment is the human-on-loop path for sermons uniquely
matched to an automatic-ready profile. The checked-in policy pins the allowed
association-policy hash and model fingerprint, requires two agreeing exemplars,
rejects attribution conflicts, caps active assignments, and leaves every
assignment reversible. Activate it with the consolidated workflow:

```bash
pte identity run --all \
  --apply-automatic \
  --base-dir /path/to/app-data
```

Active provisional assignments remain outside reviewed profile membership and
cannot become acoustic exemplars. They do count toward a profile's *analysis* (Brian,
2026-11-26): `pte analysis backfill`, profile aggregates and the benchmark-explainer pool use reviewed members
plus active machine assignments (`profile_analysis.resolve_profile_sermon_scope`). A reviewed decision wins (an
observation reviewed into another profile, or detached from this one, is left out), and a revoked assignment drops
out at the next backfill. Exports, exemplars and review still use reviewed membership only. Automatic-ready profile proposals no longer
consume any routine pair-review capacity, including prospective confirmation
and machine-validation lanes. Operators can inspect assignment state with
`machine-assignment-status`; evidence-currency regressions are routed through
the explicit superseded-member restoration workflow. Reviewed membership is projected
over every evidence row whether or not it was first activated; reviewed
contradictions trip the exact policy fingerprint. Stale active assignments are
revoked conservatively. Rollback is plan-only unless `--apply` is passed. A
different policy can still be supplied explicitly with
`--machine-assignment-policy`.

## Planning Docs

- `docs/V1_SPEC.md`
- `docs/HANDOFF.md`
- `evaluation/speaker-pairs/README.md` for the offline, abstention-first acoustic pair experiment
- `evaluation/speaker-associations/README.md` for non-mutating profile association
- `evaluation/speaker-profile-discovery/README.md` for non-mutating anonymous profile discovery
- `docs/MEDIA_FOUNDATION.md` for transcript-independent audio acquisition and migration
- `docs/SOURCE_OWNERSHIP.md` for publisher ownership, target contexts, and migration validation
- `docs/SERMON_ANALYSIS.md` for deterministic sermon measurements and Scripture evidence

Archive comparison-independent source audio to a recorded NAS destination:

```bash
pte media archive-sources \
  --archive-root /Volumes/home/SermonExtractorAudio \
  --base-dir /Users/briancummings/Documents/PastorSearchData

pte media archive-status \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

If the NAS is unavailable, PTE records the failed attempt and retries pending
entries the next time `archive-sources` is run.

Maintain generated evaluation storage with the same configured archive destination:

```bash
# Plans only and writes evaluation/storage-manifests/compact-plan.json.
pte storage compact \
  --base-dir /Users/briancummings/Documents/PastorSearchData \
  --repo-root /Users/briancummings/code/pastor-transcript-extractor

# Applies the reviewed retention and archival plan.
pte storage compact --apply \
  --base-dir /Users/briancummings/Documents/PastorSearchData \
  --repo-root /Users/briancummings/code/pastor-transcript-extractor
```

The generated-storage workflow keeps the three newest diagnostic runs and irreversibly
discards older diagnostics. Unreferenced `speaker_span_v1` cache pairs use a different
action: they are archived and verified before local removal. Reviewed evidence, pending
drafts, current span caches, and canonical audio stay local. Apply is rerunnable and the
manifest states the action and reason for every candidate.

After archival, audit remaining physical audio and safely replace only
byte-identical, checksum-verified archived duplicates with symlinks:

```bash
pte media sweep-audio \
  --report /tmp/pte-audio-sweep.json \
  --base-dir /Users/briancummings/Documents/PastorSearchData

pte media sweep-audio --apply \
  --report /tmp/pte-audio-sweep-applied.json \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

The first command is read-only. Apply mode leaves unmatched, failed, pending,
and unverified files untouched. See `docs/MEDIA_FOUNDATION.md` for the complete
safety and offline semantics.

Prepare canonical speaker inputs explicitly, without requiring pair comparison,
discovery, or human review:

```bash
pte media prepare-canonical-audio --all-eligible --dry-run \
  --base-dir /Users/briancummings/Documents/PastorSearchData

pte media prepare-canonical-audio --all-eligible \
  --base-dir /Users/briancummings/Documents/PastorSearchData
```

Preparation binds the authoritative normalized SHA-256 to the exact current
observation fingerprint, sermon window, and clip policy. It is idempotent and
is also performed automatically before normalized archival by
`pte identity run` and top-level `pte run --identity`/`--run-identity`.
