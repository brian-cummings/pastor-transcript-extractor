from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
from itertools import combinations
import json
import math

from pastor_transcript_extractor.models import SpeakerProfileAnalysisRun, Video
from pastor_transcript_extractor.sermon_analysis import (
    ANALYZER_VERSION as SERMON_ANALYZER_VERSION,
    OLD_TESTAMENT_BOOKS,
    prepare_sermon_analysis,
)
from pastor_transcript_extractor.storage import Database


PROFILE_ANALYZER_KEY = "profile-scripture-usage"
PROFILE_ANALYZER_VERSION = "4"
PROFILE_ANALYSIS_SCHEMA_VERSION = 1

CANONICAL_DIVISIONS: dict[str, tuple[str, ...]] = {
    "pentateuch": ("Genesis", "Exodus", "Leviticus", "Numbers", "Deuteronomy"),
    "historical": (
        "Joshua", "Judges", "Ruth", "1 Samuel", "2 Samuel", "1 Kings",
        "2 Kings", "1 Chronicles", "2 Chronicles", "Ezra", "Nehemiah", "Esther",
    ),
    "wisdom_poetry": ("Job", "Psalms", "Proverbs", "Ecclesiastes", "Song of Solomon"),
    "major_prophets": ("Isaiah", "Jeremiah", "Lamentations", "Ezekiel", "Daniel"),
    "minor_prophets": (
        "Hosea", "Joel", "Amos", "Obadiah", "Jonah", "Micah", "Nahum",
        "Habakkuk", "Zephaniah", "Haggai", "Zechariah", "Malachi",
    ),
    "gospels": ("Matthew", "Mark", "Luke", "John"),
    "acts": ("Acts",),
    "pauline_epistles": (
        "Romans", "1 Corinthians", "2 Corinthians", "Galatians", "Ephesians",
        "Philippians", "Colossians", "1 Thessalonians", "2 Thessalonians",
        "1 Timothy", "2 Timothy", "Titus", "Philemon",
    ),
    "general_epistles": (
        "Hebrews", "James", "1 Peter", "2 Peter", "1 John", "2 John",
        "3 John", "Jude",
    ),
    "revelation": ("Revelation",),
}
BOOK_TO_DIVISION = {
    book: division
    for division, books in CANONICAL_DIVISIONS.items()
    for book in books
}

PROFILE_FEATURE_ORDER = (
    "analysis_coverage_fraction",
    "zero_detected_reference_sermon_fraction",
    "references_per_1000_words",
    "book_breadth_per_10_references",
    "chapter_breadth_per_10_references",
    "book_concentration_hhi",
    "effective_book_count",
    "old_testament_share",
    "pentateuch_share",
    "historical_share",
    "wisdom_poetry_share",
    "major_prophets_share",
    "minor_prophets_share",
    "gospels_share",
    "acts_share",
    "pauline_epistles_share",
    "general_epistles_share",
    "revelation_share",
    "sustained_chapter_reference_ratio",
    "multi_verse_reference_ratio",
    "cross_sermon_anchor_coverage",
    "mean_pairwise_book_distribution_cosine",
    "reference_density_consistency",
    "scripture_text_engagement_fraction",
    "sermons_with_text_alignment_fraction",
    "anchored_text_alignment_fraction",
    "mean_scripture_text_alignment_score",
    "aligned_passage_concentration_hhi",
)


@dataclass(frozen=True, slots=True)
class ProfileSermonScope:
    requested_profile_id: int
    profile_id: int
    observation_ids: tuple[int, ...]
    videos: tuple[Video, ...]
    machine_observation_ids: tuple[int, ...] = ()   # the subset that comes from machine assignments


# Brian, 2026-11-26: active machine assignments count toward a profile's *analysis* (backfill, profile aggregates,
# the explainer pool), not toward reviewed membership. Acoustic exemplars, exports and review still use reviewed
# membership only. A revoked assignment leaves the scope, so the next backfill rebuilds the profile without it.
COUNT_MACHINE_ASSIGNMENTS_IN_ANALYSIS = True
MACHINE_ASSIGNMENT_ANALYSIS_ACTIONS = frozenset({"activate", "confirm"})


def machine_assigned_observation_ids(database: Database, profile_id: int) -> list[int]:
    """Observations whose latest machine-assignment event places them in this (canonical) profile.

    A reviewed decision always wins: an observation reviewed as detached from this profile, or attached to another
    profile, is left out."""
    with database.connect() as connection:
        rows = connection.execute(
            """
            SELECT event.observation_id, event.profile_id, event.action
            FROM speaker_machine_assignment_events event
            JOIN (
                SELECT machine_evidence_id, MAX(id) AS event_id
                FROM speaker_machine_assignment_events
                GROUP BY machine_evidence_id
            ) latest ON latest.event_id = event.id
            """
        ).fetchall()
        reviewed = connection.execute(
            """
            SELECT event.observation_id, event.profile_id, event.action
            FROM profile_observation_events event
            JOIN (
                SELECT profile_id, observation_id, MAX(id) AS event_id
                FROM profile_observation_events
                GROUP BY profile_id, observation_id
            ) latest ON latest.event_id = event.id
            """
        ).fetchall()
    # Resolve each distinct profile once: every resolution opens connections,
    # and the event tables repeat the same few hundred profile ids thousands of times.
    resolved: dict[int, int] = {}

    def resolve(raw_profile_id: int) -> int:
        if raw_profile_id not in resolved:
            resolved[raw_profile_id] = database.resolve_speaker_profile_id(raw_profile_id)
        return resolved[raw_profile_id]

    attached_elsewhere: set[int] = set()
    detached_here: set[int] = set()
    for row in reviewed:
        owner = resolve(int(row["profile_id"]))
        if row["action"] == "attach" and owner != profile_id:
            attached_elsewhere.add(int(row["observation_id"]))
        elif row["action"] == "detach" and owner == profile_id:
            detached_here.add(int(row["observation_id"]))
    chosen: set[int] = set()
    for row in rows:
        observation_id = int(row["observation_id"])
        if row["action"] not in MACHINE_ASSIGNMENT_ANALYSIS_ACTIONS:
            continue
        if resolve(int(row["profile_id"])) != profile_id:
            continue
        if observation_id in attached_elsewhere or observation_id in detached_here:
            continue
        chosen.add(observation_id)
    return sorted(chosen)


@dataclass(frozen=True, slots=True)
class ProfileAnalysisOutcome:
    run: SpeakerProfileAnalysisRun
    created: bool


def _sha256(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def profile_membership_fingerprint(
    database: Database, scope: ProfileSermonScope
) -> str:
    """Fingerprint exact effective membership, including extraction observations."""
    observations = [
        database.get_speaker_observation(observation_id)
        for observation_id in scope.observation_ids
    ]
    return _sha256(
        [
            {
                "extraction_result_id": observation.extraction_result_id,
                "observation_id": observation.id,
                "video_id": observation.video_id,
            }
            for observation in observations
            if observation is not None
        ]
    )


def profile_analysis_input_fingerprint(
    *,
    profile_id: int,
    membership_fingerprint: str,
    sermon_analysis_run_ids: list[int] | tuple[int, ...],
    analyzer_version: str = PROFILE_ANALYZER_VERSION,
) -> str:
    return _sha256(
        {
            "analyzer_key": PROFILE_ANALYZER_KEY,
            "analyzer_version": analyzer_version,
            "membership_fingerprint": membership_fingerprint,
            "profile_id": profile_id,
            "schema_version": PROFILE_ANALYSIS_SCHEMA_VERSION,
            "sermon_analysis_run_ids": sorted(sermon_analysis_run_ids),
        }
    )


def get_current_profile_scripture_run(
    database: Database, profile_id: int
) -> SpeakerProfileAnalysisRun | None:
    """Find an exact-current aggregate without running analysis or writing data."""
    try:
        scope = resolve_profile_sermon_scope(database, profile_id)
    except ValueError:
        return None
    run_ids = []
    for video in scope.videos:
        try:
            prepared = prepare_sermon_analysis(database, video)
        except ValueError:
            continue
        run = database.get_sermon_analysis_run_by_fingerprint(prepared.input_fingerprint)
        if run is not None:
            run_ids.append(run.id)
    fingerprint = profile_analysis_input_fingerprint(
        profile_id=scope.profile_id,
        membership_fingerprint=profile_membership_fingerprint(database, scope),
        sermon_analysis_run_ids=run_ids,
    )
    return database.get_speaker_profile_analysis_run_by_fingerprint(fingerprint)


def resolve_profile_sermon_scope(
    database: Database, profile_id: int
) -> ProfileSermonScope:
    if database.get_speaker_profile(profile_id) is None:
        raise ValueError(f"Unknown speaker profile: {profile_id}")
    resolved_profile_id = database.resolve_speaker_profile_id(profile_id)
    reviewed_ids = database.list_effective_observation_ids_for_profile(resolved_profile_id)
    machine_ids = (
        [i for i in machine_assigned_observation_ids(database, resolved_profile_id) if i not in set(reviewed_ids)]
        if COUNT_MACHINE_ASSIGNMENTS_IN_ANALYSIS
        else []
    )
    observation_ids = tuple(sorted({*reviewed_ids, *machine_ids}))
    observations = [
        observation
        for observation_id in observation_ids
        if (observation := database.get_speaker_observation(observation_id)) is not None
    ]
    video_ids = {observation.video_id for observation in observations}
    videos = tuple(
        video for video in database.list_videos() if video.id in video_ids
    )
    if not videos:
        raise ValueError(
            f"Speaker profile {resolved_profile_id} has no effectively attached or machine-assigned sermon observations."
        )
    return ProfileSermonScope(
        requested_profile_id=profile_id,
        profile_id=resolved_profile_id,
        observation_ids=observation_ids,
        videos=videos,
        machine_observation_ids=tuple(machine_ids),
    )


def _decoded_measurements(database: Database, run_id: int) -> dict[str, object]:
    return {
        measurement.metric_key: json.loads(measurement.value_json)
        for measurement in database.list_sermon_analysis_measurements(run_id)
    }


def _rounded_ratio(numerator: float, denominator: float) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 6)


def _cosine_similarity(left: Counter[str], right: Counter[str]) -> float:
    shared = set(left) | set(right)
    dot = sum(left[key] * right[key] for key in shared)
    left_norm = math.sqrt(sum(value * value for value in left.values()))
    right_norm = math.sqrt(sum(value * value for value in right.values()))
    if left_norm == 0 or right_norm == 0:
        raise ValueError("Cosine similarity requires two non-empty distributions")
    return dot / (left_norm * right_norm)


def build_profile_scripture_analysis(
    database: Database,
    profile_id: int,
    *,
    analyzer_version: str = PROFILE_ANALYZER_VERSION,
    sermon_analyzer_version: str = SERMON_ANALYZER_VERSION,
) -> ProfileAnalysisOutcome:
    if not analyzer_version.strip():
        raise ValueError("Profile analyzer version must not be blank")
    scope = resolve_profile_sermon_scope(database, profile_id)

    membership_fingerprint = profile_membership_fingerprint(database, scope)

    sermon_inputs = []
    analyzed_videos: list[Video] = []
    total_words = 0
    reference_mentions = 0
    explicit_mentions = 0
    contextual_mentions = 0
    detection_method_counts: Counter[str] = Counter()
    detection_confidence_counts: Counter[str] = Counter()
    book_counts: Counter[str] = Counter()
    chapter_mentions: Counter[str] = Counter()
    chapter_videos: dict[str, set[int]] = defaultdict(set)
    testament_counts: Counter[str] = Counter()
    quarter_counts: Counter[str] = Counter()
    division_counts: Counter[str] = Counter()
    sermon_book_counts: dict[int, Counter[str]] = {}
    sermon_chapter_counts: dict[int, Counter[str]] = {}
    sermon_word_counts: dict[int, int] = {}
    sermon_run_ids: dict[int, int] = {}
    sermon_explicit_counts: Counter[int] = Counter()
    sermon_contextual_counts: Counter[int] = Counter()
    located_references = 0
    zero_reference_sermons = 0
    multi_verse_references = 0
    alignment_count = 0
    anchored_alignment_count = 0
    independent_alignment_count = 0
    aligned_span_words = 0
    alignment_scores: list[float] = []
    aligned_chapter_counts: Counter[str] = Counter()
    sermon_alignment_counts: Counter[int] = Counter()
    sermon_aligned_span_words: Counter[int] = Counter()

    for video in scope.videos:
        try:
            prepared = prepare_sermon_analysis(
                database, video, analyzer_version=sermon_analyzer_version
            )
        except ValueError:
            continue
        run = database.get_sermon_analysis_run_by_fingerprint(
            prepared.input_fingerprint
        )
        if run is None:
            continue
        sermon_inputs.append((run.id, video.id))
        analyzed_videos.append(video)
        sermon_run_ids[video.id] = run.id
        sermon_book_counts[video.id] = Counter()
        sermon_chapter_counts[video.id] = Counter()
        values = _decoded_measurements(database, run.id)
        word_count = values.get("word_count")
        if isinstance(word_count, int) and not isinstance(word_count, bool):
            total_words += word_count
            sermon_word_counts[video.id] = word_count
        reference_count = values.get("scripture_reference_mentions")
        if isinstance(reference_count, int) and not isinstance(reference_count, bool):
            if reference_count == 0:
                zero_reference_sermons += 1

        sermon_start = values.get("sermon_start_seconds")
        sermon_duration = values.get("sermon_duration_seconds")
        for evidence in database.list_sermon_analysis_evidence(run.id):
            payload = json.loads(evidence.payload_json)
            if evidence.evidence_kind == "scripture_text_alignment":
                alignment_count += 1
                sermon_alignment_counts[video.id] += 1
                alignment_class = payload.get("alignment_class")
                if alignment_class == "anchored":
                    anchored_alignment_count += 1
                elif alignment_class == "independent":
                    independent_alignment_count += 1
                score = payload.get("alignment_score")
                if isinstance(score, (int, float)) and not isinstance(score, bool):
                    alignment_scores.append(float(score))
                span_words = payload.get("transcript_span_word_count")
                if isinstance(span_words, int) and not isinstance(span_words, bool):
                    aligned_span_words += span_words
                    sermon_aligned_span_words[video.id] += span_words
                aligned_book = payload.get("book")
                aligned_chapter = payload.get("chapter")
                if isinstance(aligned_book, str) and isinstance(aligned_chapter, int):
                    aligned_chapter_counts[f"{aligned_book} {aligned_chapter}"] += 1
                continue
            detection_class = payload.get("detection_class")
            if detection_class not in {"explicit", "contextual"}:
                continue
            book = payload.get("book")
            chapter = payload.get("chapter")
            if not isinstance(book, str):
                continue
            reference_mentions += 1
            if detection_class == "explicit":
                explicit_mentions += 1
                sermon_explicit_counts[video.id] += 1
            else:
                contextual_mentions += 1
                sermon_contextual_counts[video.id] += 1
            detection_method = payload.get("detection_method")
            detection_confidence = payload.get("detection_confidence")
            if isinstance(detection_method, str):
                detection_method_counts[detection_method] += 1
            if isinstance(detection_confidence, str):
                detection_confidence_counts[detection_confidence] += 1
            book_counts[book] += 1
            sermon_book_counts[video.id][book] += 1
            testament_counts["old" if book in OLD_TESTAMENT_BOOKS else "new"] += 1
            division = BOOK_TO_DIVISION.get(book)
            if division is not None:
                division_counts[division] += 1
            if isinstance(chapter, int):
                chapter_key = f"{book} {chapter}"
                chapter_mentions[chapter_key] += 1
                chapter_videos[chapter_key].add(video.id)
                sermon_chapter_counts[video.id][chapter_key] += 1
            verse_start = payload.get("verse_start")
            verse_end = payload.get("verse_end")
            if (
                isinstance(verse_start, int)
                and isinstance(verse_end, int)
                and verse_end > verse_start
            ):
                multi_verse_references += 1

            if (
                isinstance(sermon_start, (int, float))
                and not isinstance(sermon_start, bool)
                and isinstance(sermon_duration, (int, float))
                and not isinstance(sermon_duration, bool)
                and sermon_duration > 0
                and evidence.start_seconds is not None
            ):
                position = (evidence.start_seconds - float(sermon_start)) / float(
                    sermon_duration
                )
                quarter = min(4, max(1, int(position * 4) + 1))
                quarter_counts[f"Q{quarter}"] += 1
                located_references += 1

    sermons_attached = len(scope.videos)
    sermons_analyzed = len(analyzed_videos)
    sermons_missing = sermons_attached - sermons_analyzed
    dated = sorted(
        video.published_at.date().isoformat()
        for video in analyzed_videos
        if video.published_at is not None
    )
    old_count = testament_counts["old"]
    new_count = testament_counts["new"]
    top_books = [
        {
            "book": book,
            "mentions": count,
            "share": round(count / reference_mentions, 6) if reference_mentions else None,
        }
        for book, count in sorted(
            book_counts.items(), key=lambda item: (-item[1], item[0])
        )
    ]
    repeated_chapters = [
        {
            "passage": passage,
            "sermon_count": len(chapter_videos[passage]),
            "mentions": chapter_mentions[passage],
            "sermon_fraction": (
                round(len(chapter_videos[passage]) / sermons_analyzed, 6)
                if sermons_analyzed
                else None
            ),
            "video_ids": sorted(chapter_videos[passage]),
            "sermon_analysis_run_ids": sorted(
                sermon_run_ids[video_id] for video_id in chapter_videos[passage]
            ),
        }
        for passage in sorted(
            (
                passage
                for passage, video_ids in chapter_videos.items()
                if len(video_ids) >= 2
            ),
            key=lambda passage: (
                -len(chapter_videos[passage]),
                -chapter_mentions[passage],
                passage,
            ),
        )
    ]
    placement = {
        quarter: {
            "mentions": quarter_counts[quarter],
            "percent": (
                round(100 * quarter_counts[quarter] / located_references, 2)
                if located_references
                else 0.0
            ),
        }
        for quarter in ("Q1", "Q2", "Q3", "Q4")
    }
    detection_diagnostics = {
        "detection_scope": "explicit_numeric_and_reviewed_contextual_v1",
        "explicit_reference_mentions": explicit_mentions,
        "contextual_reference_mentions": contextual_mentions,
        "detection_method_counts": dict(sorted(detection_method_counts.items())),
        "detection_confidence_counts": dict(
            sorted(detection_confidence_counts.items())
        ),
        "sermons_with_zero_explicit_references": sum(
            sermon_explicit_counts[video.id] == 0 for video in analyzed_videos
        ),
        "sermons_with_contextual_references": sum(
            sermon_contextual_counts[video.id] > 0 for video in analyzed_videos
        ),
        "sermons_with_zero_detected_references": zero_reference_sermons,
        "sermons_with_detected_references": sermons_analyzed - zero_reference_sermons,
        "references_with_placement": located_references,
        "references_without_placement": reference_mentions - located_references,
        "placement_precision": "source_segment_start",
    }

    raw_book_concentration_hhi = (
        sum((count / reference_mentions) ** 2 for count in book_counts.values())
        if reference_mentions
        else None
    )
    book_concentration_hhi = (
        round(raw_book_concentration_hhi, 6)
        if raw_book_concentration_hhi is not None
        else None
    )
    effective_book_count = (
        round(1 / raw_book_concentration_hhi, 6)
        if raw_book_concentration_hhi is not None
        and raw_book_concentration_hhi > 0
        else None
    )
    book_breadth = (
        round(10 * len(book_counts) / reference_mentions, 6)
        if reference_mentions
        else None
    )
    chapter_breadth = (
        round(10 * len(chapter_mentions) / reference_mentions, 6)
        if reference_mentions
        else None
    )
    sustained_mentions = sum(
        count
        for counts in sermon_chapter_counts.values()
        for count in counts.values()
        if count >= 2
    )
    sustained_ratio = _rounded_ratio(sustained_mentions, reference_mentions)
    multi_verse_ratio = _rounded_ratio(multi_verse_references, reference_mentions)
    repeated_anchor_coverages = [
        len(video_ids) / sermons_analyzed
        for video_ids in chapter_videos.values()
        if len(video_ids) >= 2 and sermons_analyzed
    ]
    cross_sermon_anchor_coverage = (
        round(max(repeated_anchor_coverages), 6)
        if repeated_anchor_coverages
        else 0.0 if reference_mentions and sermons_analyzed >= 2 else None
    )

    reference_bearing_book_counts = [
        counts for counts in sermon_book_counts.values() if sum(counts.values()) > 0
    ]
    cosine_values = [
        _cosine_similarity(left, right)
        for left, right in combinations(reference_bearing_book_counts, 2)
    ]
    mean_pairwise_cosine = (
        round(sum(cosine_values) / len(cosine_values), 6)
        if cosine_values
        else None
    )
    sermon_densities = [
        1000 * sum(sermon_book_counts[video.id].values()) / sermon_word_counts[video.id]
        for video in analyzed_videos
        if sermon_word_counts.get(video.id, 0) > 0
    ]
    density_consistency = None
    if len(sermon_densities) >= 2:
        density_mean = sum(sermon_densities) / len(sermon_densities)
        if density_mean > 0:
            variance = sum(
                (density - density_mean) ** 2 for density in sermon_densities
            ) / len(sermon_densities)
            coefficient_of_variation = math.sqrt(variance) / density_mean
            density_consistency = round(1 / (1 + coefficient_of_variation), 6)
    raw_aligned_passage_hhi = (
        sum((count / alignment_count) ** 2 for count in aligned_chapter_counts.values())
        if alignment_count
        else None
    )
    aligned_passage_concentration_hhi = (
        round(raw_aligned_passage_hhi, 6)
        if raw_aligned_passage_hhi is not None
        else None
    )

    division_emphasis = {
        division: {
            "mentions": division_counts[division],
            "share": _rounded_ratio(division_counts[division], reference_mentions),
        }
        for division in CANONICAL_DIVISIONS
    }
    sermon_structure = []
    for video in analyzed_videos:
        books = sermon_book_counts[video.id]
        chapters = sermon_chapter_counts[video.id]
        reference_count = sum(books.values())
        top_chapter_count = max(chapters.values(), default=0)
        words = sermon_word_counts.get(video.id)
        sermon_structure.append(
            {
                "video_id": video.id,
                "youtube_video_id": video.youtube_video_id,
                "sermon_analysis_run_id": sermon_run_ids[video.id],
                "word_count": words,
                "reference_mentions": reference_count,
                "explicit_reference_mentions": sermon_explicit_counts[video.id],
                "contextual_reference_mentions": sermon_contextual_counts[video.id],
                "scripture_text_alignments": sermon_alignment_counts[video.id],
                "scripture_aligned_transcript_span_words": sermon_aligned_span_words[
                    video.id
                ],
                "scripture_text_engagement_fraction": _rounded_ratio(
                    sermon_aligned_span_words[video.id], words or 0
                ),
                "reference_density_per_1000_words": (
                    round(1000 * reference_count / words, 6)
                    if words is not None and words > 0
                    else None
                ),
                "distinct_books": len(books),
                "distinct_chapters": len(chapters),
                "top_chapter_share": _rounded_ratio(
                    top_chapter_count, reference_count
                ),
                "book_mentions": dict(sorted(books.items())),
                "chapter_mentions": dict(sorted(chapters.items())),
            }
        )

    feature_values: dict[str, float | None] = {
        "analysis_coverage_fraction": _rounded_ratio(
            sermons_analyzed, sermons_attached
        ),
        "zero_detected_reference_sermon_fraction": _rounded_ratio(
            zero_reference_sermons, sermons_analyzed
        ),
        "references_per_1000_words": (
            round(reference_mentions * 1000 / total_words, 6)
            if total_words
            else None
        ),
        "book_breadth_per_10_references": book_breadth,
        "chapter_breadth_per_10_references": chapter_breadth,
        "book_concentration_hhi": book_concentration_hhi,
        "effective_book_count": effective_book_count,
        "old_testament_share": _rounded_ratio(old_count, reference_mentions),
        **{
            f"{division}_share": division_emphasis[division]["share"]
            for division in CANONICAL_DIVISIONS
        },
        "sustained_chapter_reference_ratio": sustained_ratio,
        "multi_verse_reference_ratio": multi_verse_ratio,
        "cross_sermon_anchor_coverage": cross_sermon_anchor_coverage,
        "mean_pairwise_book_distribution_cosine": mean_pairwise_cosine,
        "reference_density_consistency": density_consistency,
        "scripture_text_engagement_fraction": _rounded_ratio(
            aligned_span_words, total_words
        ),
        "sermons_with_text_alignment_fraction": _rounded_ratio(
            sum(sermon_alignment_counts[video.id] > 0 for video in analyzed_videos),
            sermons_analyzed,
        ),
        "anchored_text_alignment_fraction": _rounded_ratio(
            anchored_alignment_count, alignment_count
        ),
        "mean_scripture_text_alignment_score": (
            round(sum(alignment_scores) / len(alignment_scores), 6)
            if alignment_scores
            else None
        ),
        "aligned_passage_concentration_hhi": aligned_passage_concentration_hhi,
    }
    assert tuple(feature_values) == PROFILE_FEATURE_ORDER
    feature_vector = {
        "schema_version": 2,
        "feature_names": list(PROFILE_FEATURE_ORDER),
        "values": [feature_values[name] for name in PROFILE_FEATURE_ORDER],
        "by_name": feature_values,
    }
    structural_coverage = {
        "sermons_attached": sermons_attached,
        "sermons_analyzed": sermons_analyzed,
        "sermons_with_detected_references": sermons_analyzed
        - zero_reference_sermons,
        "sermons_with_zero_detected_references": zero_reference_sermons,
        "sermons_with_explicit_references": sum(
            sermon_explicit_counts[video.id] > 0 for video in analyzed_videos
        ),
        "sermons_with_contextual_references": sum(
            sermon_contextual_counts[video.id] > 0 for video in analyzed_videos
        ),
        "reference_mentions": reference_mentions,
        "explicit_reference_mentions": explicit_mentions,
        "contextual_reference_mentions": contextual_mentions,
        "scripture_text_alignments": alignment_count,
        "anchored_scripture_text_alignments": anchored_alignment_count,
        "independent_scripture_text_alignments": independent_alignment_count,
        "sermons_with_scripture_text_alignments": sum(
            sermon_alignment_counts[video.id] > 0 for video in analyzed_videos
        ),
        "sermons_with_no_reference_but_text_alignment": sum(
            sermon_book_counts[video.id].total() == 0
            and sermon_alignment_counts[video.id] > 0
            for video in analyzed_videos
        ),
        "reference_bearing_sermon_pairs_compared": len(cosine_values),
        "sermons_with_word_counts": len(sermon_densities),
        "detection_scope": (
            "explicit_numeric_and_reviewed_contextual_v1_plus_"
            "conservative_scripture_text_alignment_v1"
        ),
        "insufficient_values_are_null": True,
    }
    feature_explanations = {
        "analysis_coverage_fraction": "analyzed sermons / effectively attached sermons",
        "zero_detected_reference_sermon_fraction": (
            "analyzed sermons with zero accepted explicit or contextual matches / analyzed sermons"
        ),
        "references_per_1000_words": (
            "1000 * accepted explicit and contextual mentions / words across analyzed sermons"
        ),
        "book_breadth_per_10_references": "10 * distinct books / accepted reference mentions",
        "chapter_breadth_per_10_references": "10 * distinct book-chapters / accepted reference mentions",
        "book_concentration_hhi": "sum of squared book mention shares",
        "effective_book_count": "1 / book concentration HHI",
        "old_testament_share": "Old Testament mentions / accepted reference mentions",
        **{
            f"{division}_share": f"{division} mentions / accepted reference mentions"
            for division in CANONICAL_DIVISIONS
        },
        "sustained_chapter_reference_ratio": (
            "share of mentions whose book-chapter has at least two mentions in that sermon"
        ),
        "multi_verse_reference_ratio": "share of accepted references spanning multiple verses",
        "cross_sermon_anchor_coverage": (
            "largest share of analyzed sermons citing the same book-chapter; "
            "requires at least two sermons"
        ),
        "mean_pairwise_book_distribution_cosine": (
            "mean cosine similarity across reference-bearing sermon book-count vectors"
        ),
        "reference_density_consistency": (
            "1 / (1 + population coefficient of variation) of sermon reference densities"
        ),
        "scripture_text_engagement_fraction": (
            "non-overlapping accepted alignment span words / words across analyzed sermons"
        ),
        "sermons_with_text_alignment_fraction": (
            "analyzed sermons with at least one accepted Scripture-text alignment / analyzed sermons"
        ),
        "anchored_text_alignment_fraction": (
            "accepted alignments anchored by an explicit/contextual reference / accepted alignments"
        ),
        "mean_scripture_text_alignment_score": (
            "mean conservative token-alignment score across accepted alignments"
        ),
        "aligned_passage_concentration_hhi": (
            "sum of squared aligned book-chapter shares across accepted alignments"
        ),
    }
    assert set(feature_explanations) == set(PROFILE_FEATURE_ORDER)

    values: list[tuple[str, object, str | None]] = [
        ("sermons_attached", sermons_attached, "sermons"),
        ("sermons_analyzed", sermons_analyzed, "sermons"),
        ("sermons_missing_analysis", sermons_missing, "sermons"),
        ("total_sermon_words", total_words, "words"),
        ("date_range_start", dated[0] if dated else None, None),
        ("date_range_end", dated[-1] if dated else None, None),
        ("reference_mentions", reference_mentions, "mentions"),
        ("explicit_reference_mentions", explicit_mentions, "mentions"),
        ("contextual_reference_mentions", contextual_mentions, "mentions"),
        ("scripture_text_alignments", alignment_count, "alignments"),
        (
            "anchored_scripture_text_alignments",
            anchored_alignment_count,
            "alignments",
        ),
        (
            "independent_scripture_text_alignments",
            independent_alignment_count,
            "alignments",
        ),
        ("scripture_aligned_transcript_span_words", aligned_span_words, "words"),
        (
            "references_per_1000_words",
            round(reference_mentions * 1000 / total_words, 4) if total_words else 0.0,
            "mentions_per_1000_words",
        ),
        (
            "explicit_references_per_1000_words",
            round(explicit_mentions * 1000 / total_words, 4) if total_words else 0.0,
            "mentions_per_1000_words",
        ),
        ("old_testament_mentions", old_count, "mentions"),
        ("new_testament_mentions", new_count, "mentions"),
        (
            "old_testament_percent",
            round(100 * old_count / reference_mentions, 2) if reference_mentions else 0.0,
            "percent",
        ),
        (
            "new_testament_percent",
            round(100 * new_count / reference_mentions, 2) if reference_mentions else 0.0,
            "percent",
        ),
        ("top_scripture_books", top_books, None),
        ("repeated_scripture_chapters", repeated_chapters, None),
        ("reference_placement_by_quarter", placement, None),
        ("reference_detection_diagnostics", detection_diagnostics, None),
        ("canonical_division_emphasis", division_emphasis, None),
        ("sermon_scripture_structure", sermon_structure, None),
        ("structural_scripture_features", feature_values, None),
        ("structural_coverage_diagnostics", structural_coverage, None),
        ("structural_feature_explanations", feature_explanations, None),
        ("deterministic_profile_feature_vector", feature_vector, None),
    ]
    measurements = [
        (key, json.dumps(value, sort_keys=True), unit) for key, value, unit in values
    ]

    input_fingerprint = profile_analysis_input_fingerprint(
        profile_id=scope.profile_id,
        membership_fingerprint=membership_fingerprint,
        sermon_analysis_run_ids=[run_id for run_id, _ in sermon_inputs],
        analyzer_version=analyzer_version,
    )
    run, created = database.add_speaker_profile_analysis_run(
        profile_id=scope.profile_id,
        analyzer_key=PROFILE_ANALYZER_KEY,
        analyzer_version=analyzer_version,
        membership_fingerprint=membership_fingerprint,
        input_fingerprint=input_fingerprint,
        inputs=sermon_inputs,
        measurements=measurements,
    )
    return ProfileAnalysisOutcome(run=run, created=created)
