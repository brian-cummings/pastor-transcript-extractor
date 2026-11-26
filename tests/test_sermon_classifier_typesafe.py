from __future__ import annotations

from dataclasses import asdict
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from pastor_transcript_extractor.models import TranscriptSegmentLabel
from pastor_transcript_extractor.extraction import (
    WINDOW_ARBITRATION_POLICY_VERSION,
    _arbitrate_hybrid_window,
    _classification_is_current,
)
from pastor_transcript_extractor.segmentation import SegmentDraft
from pastor_transcript_extractor.sermon_classifier_typesafe import (
    BLOCK_BUILDER_VERSION,
    COARSE_DISCOVERY_VERSION,
    FINE_PARENT_CONTEXT_KEY,
    FINE_COMPONENT_VERSION,
    QUESTION_SET_VERSION,
    ROLE_CHOICES,
    SEARCH_ALGORITHM_VERSION,
    TypeSafeBoundaryAnswer,
    TypeSafeBoundaryCandidate,
    TypeSafeBoundarySelection,
    TypeSafeBlockAnswer,
    TypeSafeBlockCache,
    TypeSafeFirstPassSermonClassifier,
    TypeSafeRecordingGateAnswer,
    MAX_FINE_QUESTION_BUDGET,
    ROLE_CONTEXT_MAX_CHARS_PER_BLOCK,
    ROLE_PACK,
    SALVATION_RELATIONSHIPS_PACK,
    TOPIC_PACK,
    TREATMENT_PACK,
    _boundary_candidates,
    _candidate_components,
    _candidate_components_with_recovery,
    _edge_neighborhood,
    _hash,
    _recording_context_for_blocks,
    _routed_salvation_relationship_blocks,
    _salvation_relationship_analysis_artifact,
    _semantic_analysis_artifact,
    _topic_analysis_artifact,
    build_role_contexts,
    role_question,
)
from pastor_transcript_extractor.sermon_semantic_dimensions import (
    SEMANTIC_ANALYSIS_QUESTION_VERSION,
    SEMANTIC_DIMENSIONS,
    semantic_question_inventory,
)
from pastor_transcript_extractor.sermon_salvation_relationships import (
    SALVATION_RELATIONSHIPS,
    SALVATION_RELATIONSHIPS_PACK_VERSION,
    SALVATION_RELATIONSHIP_OBSERVATION_POLICY_VERSION,
    SALVATION_RELATIONSHIP_OBSERVATION_THRESHOLDS,
    SALVATION_RELATIONSHIP_MEASUREMENT_STATUSES,
    UNRESOLVED_SALVATION_RELATIONSHIP_OBSERVATIONS,
)
from pastor_transcript_extractor.sermon_classification import (
    TranscriptBlock,
    build_transcript_blocks,
)
from pastor_transcript_extractor.sermon_topics import (
    TOPIC_PACK_VERSION,
    TOPIC_PROJECTION_POLICY_VERSION,
    TOPICS,
    build_topic_context,
    refresh_topic_analysis_projection,
    topic_pack_inventory,
    topic_question_inventory,
)
from pastor_transcript_extractor.sermon_detection import SermonWindowResult


class FakeBlockClient:
    def __init__(self) -> None:
        self.calls = 0
        self.block_ids: list[list[int]] = []
        self.gate_states: list[dict] = []
        self.recording_contexts: list[dict] = []
        self.requested_packs: list[frozenset[str]] = []

    def assess_recording_gate(self, state):
        self.gate_states.append(dict(state))
        self.calls += 1
        probabilities = {
            "target_worship_service_or_sermon": 0.97,
            "unclear": 0.03,
        }
        return TypeSafeRecordingGateAnswer(
            "target_worship_service_or_sermon",
            probabilities,
            0.95,
            "jev-1.13.0",
        )

    def assess_blocks(
        self,
        recording_context,
        blocks,
        *,
        collect_semantic_analysis=False,
        collect_topic_analysis=False,
        requested_packs=None,
        role_contexts=None,
        topic_contexts=None,
    ):
        self.recording_contexts.append(dict(recording_context))
        self.calls += 1
        self.block_ids.append([block.block_id for block in blocks])
        answers = {}
        packs = requested_packs or frozenset(
            {
                ROLE_PACK,
                *([TREATMENT_PACK] if collect_semantic_analysis else []),
                *([TOPIC_PACK] if collect_topic_analysis else []),
            }
        )
        self.requested_packs.append(frozenset(packs))
        for block in blocks:
            sermon = "SERMON" in block.text
            choice = "principal_sermon" if sermon else "administration_or_transition"
            probabilities = {role: 0.0 for role in ROLE_CHOICES}
            probabilities[choice] = 0.95
            probabilities["unclear"] = 0.05
            answers[block.block_id] = TypeSafeBlockAnswer(
                choice,
                probabilities,
                0.9,
                "jev-1.13.0",
                (
                    {
                        dimension: (
                            0.8 if sermon and dimension == "exegetical_exposition" else 0.1
                        )
                        for dimension in SEMANTIC_DIMENSIONS
                    }
                    if TREATMENT_PACK in packs
                    else {}
                ),
                (
                    SEMANTIC_ANALYSIS_QUESTION_VERSION
                    if TREATMENT_PACK in packs
                    else None
                ),
                (
                    {
                        topic: {
                            "score": 3.0 if sermon and topic == "salvation_gospel" else 0.0,
                            "probabilities": {
                                "0": 0.0 if sermon and topic == "salvation_gospel" else 1.0,
                                "1": 0.0,
                                "2": 0.0,
                                "3": 1.0 if sermon and topic == "salvation_gospel" else 0.0,
                                "4": 0.0,
                            },
                            "confidence": 0.9,
                        }
                        for topic in TOPICS
                    }
                    if TOPIC_PACK in packs
                    else {}
                ),
                TOPIC_PACK_VERSION if TOPIC_PACK in packs else None,
                (
                    {
                        **topic_contexts[block.block_id].state_payload(),
                        "diagnostics": dict(topic_contexts[block.block_id].diagnostics),
                    }
                    if TOPIC_PACK in packs and topic_contexts
                    else {}
                ),
                {"request_key": f"request-{self.calls}"},
                salvation_relationship_probabilities=(
                    {
                        relationship: 0.8
                        for relationship in SALVATION_RELATIONSHIPS
                    }
                    if SALVATION_RELATIONSHIPS_PACK in packs
                    else {}
                ),
                salvation_relationship_question_version=(
                    SALVATION_RELATIONSHIPS_PACK_VERSION
                    if SALVATION_RELATIONSHIPS_PACK in packs
                    else None
                ),
                salvation_relationship_context=(
                    {
                        **topic_contexts[block.block_id].state_payload(),
                        "diagnostics": dict(
                            topic_contexts[block.block_id].diagnostics
                        ),
                    }
                    if SALVATION_RELATIONSHIPS_PACK in packs and topic_contexts
                    else {}
                ),
            )
        return answers

    def select_boundary_candidate(self, title, edge, candidates):
        del title, edge
        self.calls += 1
        selected = next(
            (
                candidate
                for candidate in candidates
                if "CLOSING PRAYER" in candidate.before_text
            ),
            None,
        )
        choice = selected.candidate_id if selected is not None else "no_clear_boundary"
        return TypeSafeBoundarySelection(
            choice,
            {choice: 0.9},
            0.9,
            "jev-1.13.0",
        )

    def validate_boundary_candidate(self, title, edge, candidate):
        del title, edge
        self.calls += 1
        return TypeSafeBoundaryAnswer(
            0.9 if "CLOSING PRAYER" in candidate.before_text else 0.1,
            "jev-1.13.0",
        )


def drafts() -> list[SegmentDraft]:
    result = []
    for index in range(40):
        text = "SERMON sustained biblical exposition" if 10 <= index < 30 else "SERVICE announcements"
        result.append(
            SegmentDraft(
                index * 30.0,
                (index + 1) * 30.0,
                text,
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
        )
    return result


def rule_window() -> SermonWindowResult:
    return SermonWindowResult(
        0.0,
        300.0,
        0.8,
        ["fixture"],
        "rule_based_v1",
        list(range(10)),
        list(range(10, 40)),
        False,
        [],
    )


class TypeSafeFirstPassTests(unittest.TestCase):
    def test_uncached_request_shape_and_cached_replay(self) -> None:
        from pastor_transcript_extractor.recording_verifier_typesafe import (
            TypeSafeSdkAdapter,
        )

        class CapturingSdk:
            def __init__(self) -> None:
                self.requests = []

            def system_one(self, state, questions, **kwargs):
                self.requests.append((state, questions))
                choices = {}
                nouls = {}
                scores = {}
                for key in questions:
                    if key == "recording_type":
                        choice = "target_worship_service_or_sermon"
                        choices[key] = SimpleNamespace(
                            choice=choice, probabilities={choice: 0.99},
                            confidence=0.99,
                        )
                    elif key.startswith("block_"):
                        position = int(key.split("_")[1])
                        sermon = "SERMON" in state["target_blocks"][position]["text"]
                        choice = "principal_sermon" if sermon else "administration_or_transition"
                        choices[key] = SimpleNamespace(
                            choice=choice, probabilities={choice: 0.95},
                            confidence=0.95,
                        )
                    elif key.startswith("semantic_") or key.startswith(
                        "salvation_relationship_"
                    ):
                        nouls[key] = SimpleNamespace(noul=0.7)
                    elif key.startswith("topic_"):
                        topic = next(
                            name for name in TOPICS if key.endswith("_" + name)
                        )
                        supporting = topic == "salvation_gospel"
                        scores[key] = SimpleNamespace(
                            score=3.0 if supporting else 0.0,
                            probabilities={
                                0: 0.0 if supporting else 1.0,
                                1: 0.0, 2: 0.0,
                                3: 1.0 if supporting else 0.0,
                                4: 0.0,
                            },
                            confidence=0.9,
                        )
                return SimpleNamespace(
                    choices=choices, nouls=nouls, scores=scores,
                    model="jev-1.13.0",
                    usage=SimpleNamespace(input_tokens=100, output_tokens=20),
                )

        sdk = CapturingSdk()
        adapter = object.__new__(TypeSafeSdkAdapter)
        adapter.model = "jev-1.13.0"
        adapter.timeout_seconds = 45.0
        adapter._client = sdk
        adapter._Choice = lambda **kwargs: kwargs
        adapter._Noul = lambda **kwargs: kwargs
        adapter._Score = lambda **kwargs: kwargs
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0", client=adapter
        )
        transcript = [
            SegmentDraft(
                draft.start_seconds, draft.end_seconds,
                draft.text + " grace and mercy explained for this congregation" * 4,
                draft.speaker_hint, draft.label, draft.confidence,
            )
            for draft in drafts()
        ]
        with tempfile.TemporaryDirectory() as tmp:
            first = classifier.classify_sermon(
                transcript, rule_window(), title="Service", cache_dir=Path(tmp)
            )
            request_count = len(sdk.requests)
            replay = classifier.classify_sermon(
                transcript, rule_window(), title="Service", cache_dir=Path(tmp)
            )

        self.assertEqual(request_count, len(sdk.requests))
        self.assertEqual(0, replay.cache_stats["misses"])
        coarse = [state for state, _ in sdk.requests if "target_blocks" in state
                  and "topic_blocks" not in state and "salvation_blocks" not in state]
        fine = [state for state, _ in sdk.requests if "topic_blocks" in state]
        leaves = [state for state, _ in sdk.requests if "salvation_blocks" in state]
        self.assertTrue(coarse and fine and leaves)
        coarse_ids = [block["block_id"] for state in coarse for block in state["target_blocks"]]
        fine_ids = [block["block_id"] for state in fine for block in state["target_blocks"]]
        self.assertEqual(len(coarse_ids), len(set(coarse_ids)))
        self.assertEqual(len(fine_ids), len(set(fine_ids)))
        self.assertEqual(
            len(first.blocks),
            len(coarse_ids) + len(fine_ids),
        )
        for state in fine:
            self.assertTrue(all("target_text" not in item for item in state["topic_blocks"]))
            self.assertEqual(len(state["target_blocks"]), len(state["topic_blocks"]))
        for state in coarse + fine:
            self.assertLessEqual(len(state["recording"]["recording_outline"]), 2)
        self.assertTrue(all("target_blocks" not in state for state in leaves))
        fine_targets = {
            block["text"] for state in fine for block in state["target_blocks"]
        }
        self.assertTrue(all(
            item["target_text"] in fine_targets
            for state in leaves for item in state["salvation_blocks"]
        ))
        usage = first.search["discovery"]["provider_usage"]
        for stage in ("recording_gate", "coarse", "fine", "leaf"):
            self.assertGreater(usage["stages"][stage]["request_count"], 0)
            self.assertIsNotNone(usage["stages"][stage]["input_tokens"])

    def test_salvation_leaf_route_uses_projected_broad_topic_evidence(self) -> None:
        block = TranscriptBlock(7, [3], 10.0, 20.0, "Grace saves.")
        topic_analysis = {
            "blocks": [
                {
                    "block_id": 7,
                    "scores": {
                        topic: {
                            "score": 2.0 if topic == "salvation_gospel" else 0.0,
                            "probabilities": (
                                {
                                    "0": 0.1,
                                    "1": 0.2,
                                    "2": 0.6,
                                    "3": 0.1,
                                    "4": 0.0,
                                }
                                if topic == "salvation_gospel"
                                else {
                                    "0": 1.0,
                                    "1": 0.0,
                                    "2": 0.0,
                                    "3": 0.0,
                                    "4": 0.0,
                                }
                            ),
                        }
                        for topic in TOPICS
                    },
                    "projection_eligibility": {"eligible": True},
                }
            ]
        }

        selected, routes = _routed_salvation_relationship_blocks(
            topic_analysis,
            [block],
        )

        self.assertEqual([block], selected)
        self.assertTrue(routes[7]["route"])
        self.assertEqual(0.7, routes[7]["supporting_or_above_probability"])

    def test_salvation_artifact_preserves_raw_values_and_collects_by_leaf(self) -> None:
        block = TranscriptBlock(7, [3], 10.0, 20.0, "Grace changes conduct.")
        probabilities = {
            relationship: 0.69 for relationship in SALVATION_RELATIONSHIPS
        }
        probabilities["assurance_security"] = 0.61
        probabilities["atonement_as_basis"] = 0.67
        probabilities["conversion_new_birth"] = 0.55
        probabilities["obedience_as_consequence_or_evidence"] = 0.60
        answer = TypeSafeBlockAnswer(
            "principal_sermon",
            {"principal_sermon": 1.0},
            1.0,
            "jev-1.13.0",
            request_provenance={
                SALVATION_RELATIONSHIPS_PACK: {"request_key": "salvation-1"}
            },
            salvation_relationship_probabilities=probabilities,
            salvation_relationship_question_version=(
                SALVATION_RELATIONSHIPS_PACK_VERSION
            ),
            salvation_relationship_context={"target_text": block.text},
        )

        artifact = _salvation_relationship_analysis_artifact(
            [block],
            {7: answer},
            {7: {"route": True, "supporting_or_above_probability": 0.8}},
            requested_model_id="jev-1.13.0",
        )

        self.assertEqual("observations_only", artifact["status"])
        self.assertEqual(
            SALVATION_RELATIONSHIP_OBSERVATION_POLICY_VERSION,
            artifact["observation_policy_version"],
        )
        self.assertEqual(
            SALVATION_RELATIONSHIP_OBSERVATION_THRESHOLDS,
            artifact["observation_thresholds"],
        )
        self.assertEqual(
            SALVATION_RELATIONSHIP_MEASUREMENT_STATUSES,
            artifact["measurement_statuses"],
        )
        self.assertEqual(
            sorted(UNRESOLVED_SALVATION_RELATIONSHIP_OBSERVATIONS),
            artifact["projection_excluded_relationships"],
        )
        raw = artifact["blocks"][0]
        self.assertEqual(probabilities, raw["probabilities"])
        collected = {
            item["relationship"] for item in raw["observations"]
        }
        self.assertIn("assurance_security", collected)
        self.assertIn("conversion_new_birth", collected)
        self.assertIn("forgiveness_pardon", collected)
        self.assertNotIn("obedience_as_consequence_or_evidence", collected)
        self.assertNotIn("repentance_as_receiving_response", collected)
        self.assertNotIn("obedience_as_condition_or_means", collected)
        self.assertNotIn("atonement_as_basis", collected)
        self.assertEqual(1, len(artifact["provider_requests"]))

    def test_finds_span_not_limited_to_rule_window(self) -> None:
        client = FakeBlockClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0",
            client=client,
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = classifier.classify_sermon(
                drafts(),
                rule_window(),
                title="Worship Service",
                recording_metadata={
                    "title": "Worship Service",
                    "description": "Weekly divine worship livestream",
                },
                cache_dir=Path(tmp),
            )

        self.assertEqual(SEARCH_ALGORITHM_VERSION, result.method)
        self.assertEqual("high", result.confidence_tier)
        usage = result.search["discovery"]["provider_usage"]
        self.assertGreater(usage["provider_request_attempts"], 0)
        self.assertGreater(usage["stages"]["coarse"]["request_count"], 0)
        self.assertGreater(usage["stages"]["fine"]["request_count"], 0)
        self.assertEqual(list(range(10, 30)), result.retained_segment_indexes)
        candidate = result.search["candidates"][0]
        self.assertEqual(300.0, candidate["start_seconds"])
        self.assertEqual(900.0, candidate["end_seconds"])
        self.assertEqual("typesafe_first", candidate["source"])
        self.assertGreaterEqual(
            candidate["boundary_recovery"]["start"]["transition_strength"],
            0.72,
        )
        self.assertEqual(
            "Weekly divine worship livestream",
            client.gate_states[0]["metadata"]["description"],
        )
        context = client.recording_contexts[0]
        self.assertTrue(context["deterministic_detection"]["window_found"])
        self.assertEqual(300.0, context["deterministic_detection"]["duration_seconds"])
        self.assertLessEqual(len(context["recording_outline"]), 2)
        fine_contexts = [
            item
            for item in client.recording_contexts
            if FINE_PARENT_CONTEXT_KEY in item
        ]
        self.assertTrue(fine_contexts)
        for fine_context in fine_contexts:
            parent_findings = fine_context[FINE_PARENT_CONTEXT_KEY]
            self.assertTrue(parent_findings)
            for finding in parent_findings.values():
                self.assertIn("advisory", finding["policy"].lower())
                self.assertTrue(finding["coarse_findings"])
                primary = [
                    item
                    for item in finding["coarse_findings"]
                    if item["primary_parent"]
                ]
                self.assertEqual(1, len(primary))
                self.assertIn(primary[0]["selected_role"], ROLE_CHOICES)
                self.assertIn("sermon_probability", primary[0])
                self.assertIn("candidate_component", primary[0])
        semantic = result.search["semantic_analysis"]
        self.assertEqual("observations_only", semantic["status"])
        self.assertEqual("none", semantic["policy_effect"])
        self.assertEqual(
            SEMANTIC_ANALYSIS_QUESTION_VERSION,
            semantic["question_version"],
        )
        self.assertEqual(list(SEMANTIC_DIMENSIONS), semantic["dimensions"])
        self.assertTrue(semantic["blocks"])
        self.assertTrue(
            any(item["within_selected_candidate"] for item in semantic["blocks"])
        )
        self.assertEqual(
            set(SEMANTIC_DIMENSIONS),
            set(semantic["blocks"][0]["probabilities"]),
        )
        salvation = result.search["salvation_relationship_analysis"]
        self.assertEqual("not_routed", salvation["status"])
        self.assertEqual(0, salvation["routed_block_count"])
        self.assertFalse(salvation["blocks"])

    def test_manual_window_routes_relationships_from_final_projection(self) -> None:
        transcript = drafts()
        for index in (34, 35):
            transcript[index] = SegmentDraft(
                index * 30.0,
                (index + 1) * 30.0,
                "SERMON isolated reviewed conclusion about salvation " * 8,
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
        projection_window = SermonWindowResult(
            300.0,
            1080.0,
            1.0,
            ["manual review override applied"],
            "manual_override_v1",
            list(range(10, 36)),
            [*range(10), *range(36, 40)],
            False,
            [],
        )
        client = FakeBlockClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0",
            client=client,
        )

        with tempfile.TemporaryDirectory() as tmp:
            result = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
                projection_window=projection_window,
            )
            calls_after_collection = client.calls
            replay = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
                projection_window=projection_window,
            )

        self.assertEqual(list(range(10, 30)), result.retained_segment_indexes)
        topic_analysis = result.search["topic_analysis"]
        self.assertEqual(
            "override",
            topic_analysis["sermon_projection"]["window_source"],
        )
        conclusion = next(
            block
            for block in topic_analysis["blocks"]
            if block["segment_indexes"] == [34, 35]
        )
        self.assertIn(
            conclusion["block_id"],
            topic_analysis["sermon_projection"]["eligible_block_ids"],
        )
        relationship_blocks = result.search["salvation_relationship_analysis"][
            "blocks"
        ]
        self.assertIn(
            conclusion["block_id"],
            [block["block_id"] for block in relationship_blocks],
        )
        self.assertEqual(calls_after_collection, client.calls)
        self.assertEqual(0, replay.cache_stats["misses"])

    def test_semantic_question_inventory_uses_shared_dimension_inventory(self) -> None:
        inventory = semantic_question_inventory(2)

        self.assertEqual(len(SEMANTIC_DIMENSIONS), len(inventory))
        self.assertEqual(
            set(SEMANTIC_DIMENSIONS),
            {item["dimension"] for item in inventory.values()},
        )
        self.assertTrue(
            all("`target_blocks[2].text`" in str(item["instructions"])
                for item in inventory.values())
        )

    def test_topic_inventory_has_twenty_independent_five_level_scores(self) -> None:
        inventory = topic_question_inventory(3)

        self.assertEqual(20, len(TOPICS))
        self.assertEqual(20, len(inventory))
        self.assertEqual(
            set(TOPICS), {item["topic"] for item in inventory.values()}
        )
        self.assertTrue(all(len(item["criteria"]) == 5 for item in inventory.values()))
        self.assertTrue(
            all(
                "`topic_blocks[3].target_text`" in str(item["instructions"])
                for item in inventory.values()
            )
        )
        domains = topic_pack_inventory()["domains"]
        self.assertEqual(4, len(domains))
        self.assertTrue(all(not domain["scored"] for domain in domains.values()))
        church = next(
            item
            for item in inventory.values()
            if item["topic"] == "church_worship_community"
        )
        self.assertIn("performing music", str(church["instructions"]))
        self.assertIn("separate code", str(church["instructions"]))
        mission = next(
            item
            for item in inventory.values()
            if item["topic"] == "mission_evangelism_witness"
        )
        mission_instructions = str(mission["instructions"])
        self.assertIn("command to preach to peoples or nations", mission_instructions)
        self.assertIn("Christians being witnesses", mission_instructions)
        self.assertIn("merely performs a gospel presentation", mission_instructions)
        self.assertIn("present hearers", mission_instructions)

    def test_topic_context_is_bounded_and_keeps_target_text_exact(self) -> None:
        transcript = [
            SegmentDraft(0.0, 10.0, "Earlier complete sentence. " * 40, None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(10.0, 20.0, "Exact target text", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(20.0, 30.0, "Following complete sentence. " * 40, None, TranscriptSegmentLabel.UNKNOWN, 0.5),
        ]
        block = TranscriptBlock(7, [1], 10.0, 20.0, "Exact target text")

        context = build_topic_context(transcript, block)

        self.assertEqual("Exact target text", context.target_text)
        self.assertLessEqual(len(context.leading_context), 400)
        self.assertLessEqual(len(context.trailing_context), 400)
        self.assertEqual(
            "topic-context-sentences-normalized-v2",
            context.diagnostics["policy_version"],
        )
        self.assertLessEqual(
            context.diagnostics["leading"]["selected_sentence_units"], 2
        )
        self.assertLessEqual(
            context.diagnostics["trailing"]["selected_sentence_units"], 2
        )

    def test_role_context_uses_one_bounded_sentence_per_side(self) -> None:
        blocks = [
            TranscriptBlock(
                index,
                [index],
                float(index * 60),
                float((index + 1) * 60),
                text,
            )
            for index, text in enumerate(
                (
                    "Spoken sermon conclusion.",
                    "The speaker announces a performed selection. " + "x" * 700,
                    "Earlier performed words. Performed theological words continue.",
                    "More performed words continue. Latest performed sentence.",
                    "The speaker returns to spoken exhortation. Later unrelated sentence.",
                )
            )
        ]

        context = build_role_contexts(blocks)[3].state_payload()

        self.assertEqual(
            [2],
            [item["block_id"] for item in context["preceding_blocks"]],
        )
        self.assertEqual(
            [4],
            [item["block_id"] for item in context["following_blocks"]],
        )
        self.assertEqual(
            "Performed theological words continue.",
            context["preceding_blocks"][0]["text"],
        )
        self.assertEqual(
            "The speaker returns to spoken exhortation.",
            context["following_blocks"][0]["text"],
        )
        self.assertTrue(
            all(
                len(item["text"]) <= ROLE_CONTEXT_MAX_CHARS_PER_BLOCK
                for side in ("preceding_blocks", "following_blocks")
                for item in context[side]
            )
        )
        self.assertEqual("role-adjacent-sentences-v2", context["policy_version"])

    def test_role_question_states_general_music_and_prayer_boundaries(self) -> None:
        boundary = role_question()["instructions"]["boundary"]

        self.assertIn("regardless of instrumentation", boundary)
        self.assertIn("performer identity", boundary)
        self.assertIn("theological alignment", boundary)
        self.assertIn("clear return to spoken exhortation", boundary)
        self.assertIn("immediately continues the concluding appeal", boundary)
        self.assertIn("intervening service material", boundary)

    def test_topic_context_normalizes_rolling_caption_fragments(self) -> None:
        transcript = [
            SegmentDraft(0.0, 5.0, "Before words", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(5.0, 10.0, "Before words continue.", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(10.0, 20.0, "Exact target", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(20.0, 25.0, "After words", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
            SegmentDraft(25.0, 30.0, "After words continue.", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
        ]
        block = TranscriptBlock(
            1,
            [2],
            10.0,
            20.0,
            "Exact target",
            normalization={"normalizer_version": "rolling-caption-v1"},
        )

        context = build_topic_context(transcript, block)

        self.assertEqual("Before words continue.", context.leading_context)
        self.assertEqual("After words continue.", context.trailing_context)
        self.assertGreater(
            context.diagnostics["leading_normalization"]["deduplication_ratio"],
            0.0,
        )

    def test_topic_artifact_preserves_complete_scores_density_and_overlap(self) -> None:
        transcript = [
            SegmentDraft(0.0, 30.0, "[Music]", None, TranscriptSegmentLabel.MUSIC, 0.9),
            SegmentDraft(30.0, 60.0, "Grace saves us.", None, TranscriptSegmentLabel.UNKNOWN, 0.5),
        ]
        block = TranscriptBlock(2, [0, 1], 0.0, 60.0, "[Music]\nGrace saves us.")
        context = build_topic_context(transcript, block)
        answer = TypeSafeBlockAnswer(
            "principal_sermon",
            {"principal_sermon": 1.0},
            1.0,
            "jev-1.13.0",
            topic_scores={
                topic: {
                    "score": 2.0,
                    "probabilities": {"0": 0.0, "1": 0.0, "2": 1.0, "3": 0.0, "4": 0.0},
                    "confidence": 1.0,
                }
                for topic in TOPICS
            },
            topic_question_version=TOPIC_PACK_VERSION,
            topic_context={
                **context.state_payload(),
                "diagnostics": dict(context.diagnostics),
            },
            request_provenance={
                TOPIC_PACK: {
                    "request_key": "request-1",
                    "question_count": 20,
                    "input_tokens": 10,
                    "output_tokens": 20,
                }
            },
        )

        artifact = _topic_analysis_artifact(
            [block],
            {block.block_id: answer},
            requested_model_id="jev-1.13.0",
            retained_segment_indexes={1},
            selected_start_seconds=30.0,
            selected_end_seconds=60.0,
        )

        self.assertEqual("observations_only", artifact["status"])
        self.assertEqual("none", artifact["policy_effect"])
        self.assertEqual(20, len(artifact["inventory"]["topics"]))
        observation = artifact["blocks"][0]
        self.assertEqual(set(TOPICS), set(observation["scores"]))
        self.assertTrue(observation["reliability"]["sparse"])
        self.assertEqual(30.0, observation["reliability"]["final_sermon_overlap_seconds"])
        self.assertEqual([1], observation["reliability"]["retained_source_segment_indexes"])
        self.assertFalse(observation["projection_eligibility"]["eligible"])
        self.assertIn(
            "partial_or_mixed_retained_coverage",
            observation["projection_eligibility"]["exclusion_reasons"],
        )
        self.assertEqual(
            TOPIC_PROJECTION_POLICY_VERSION,
            artifact["sermon_projection"]["policy_version"],
        )
        self.assertEqual(1, len(artifact["provider_requests"]))

    def test_semantic_artifact_ignores_role_only_answers(self) -> None:
        block = TranscriptBlock(1, [3], 10.0, 20.0, "sermon text")
        answer = TypeSafeBlockAnswer(
            "principal_sermon",
            {"principal_sermon": 1.0},
            1.0,
            "jev-1.13.0",
        )

        artifact = _semantic_analysis_artifact([block], {1: answer})

        self.assertEqual("not_collected", artifact["status"])
        self.assertEqual([], artifact["blocks"])

    def test_topic_projection_excludes_lyrics_sparse_and_partial_blocks(self) -> None:
        def observation(
            block_id: int,
            *,
            role: str,
            segment_indexes: list[int],
            sparse: bool = False,
        ) -> dict:
            return {
                "block_id": block_id,
                "start_seconds": (block_id - 1) * 60.0,
                "end_seconds": block_id * 60.0,
                "segment_indexes": segment_indexes,
                "content_role": role,
                "scores": {
                    topic: {
                        "score": 3.0 if topic == "salvation_gospel" else 0.0,
                        "probabilities": {
                            "0": 0.0,
                            "1": 0.0,
                            "2": 0.0,
                            "3": 1.0,
                            "4": 0.0,
                        },
                    }
                    for topic in TOPICS
                },
                "reliability": {
                    "block_duration_seconds": 60.0,
                    "sparse": sparse,
                    "non_analyzable": False,
                },
            }

        analysis = {
            "blocks": [
                observation(1, role="principal_sermon", segment_indexes=[1]),
                observation(2, role="worship_music_or_service_prayer", segment_indexes=[2]),
                observation(3, role="principal_sermon", segment_indexes=[3], sparse=True),
                observation(4, role="principal_sermon", segment_indexes=[4, 5]),
                observation(5, role="principal_sermon", segment_indexes=[6]),
            ]
        }

        refresh_topic_analysis_projection(
            analysis,
            retained_segment_indexes={1, 2, 3, 4},
            selected_start_seconds=0.0,
            selected_end_seconds=240.0,
            eligible_roles={"principal_sermon", "sermon_integrated_prayer_or_scripture"},
            final_disposition_status="accepted_sermon",
            window_source="hybrid_llm",
        )

        projection = analysis["sermon_projection"]
        self.assertEqual([1], projection["eligible_block_ids"])
        self.assertEqual(60.0, projection["eligible_sermon_seconds"])
        exclusions = {
            item["block_id"]: item["reasons"]
            for item in projection["excluded_blocks"]
        }
        self.assertIn("non_sermon_content_role", exclusions[2])
        self.assertIn("sparse_transcript_evidence", exclusions[3])
        self.assertIn("partial_or_mixed_retained_coverage", exclusions[4])
        self.assertIn("outside_final_sermon", exclusions[5])
        salvation = projection["measurements"]["salvation_gospel"]
        self.assertEqual(0.75, salvation["mean_normalized_expected_prominence"])
        self.assertEqual(1.0, salvation["mean_supporting_or_above_probability"])

    def test_item_cache_prevents_duplicate_jev_requests(self) -> None:
        client = FakeBlockClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0",
            client=client,
        )
        with tempfile.TemporaryDirectory() as tmp:
            first = classifier.classify_sermon(
                drafts(), rule_window(), title="Worship Service", cache_dir=Path(tmp)
            )
            first_call_count = client.calls
            second = classifier.classify_sermon(
                drafts(), rule_window(), title="Worship Service", cache_dir=Path(tmp)
            )

        self.assertGreater(first_call_count, 0)
        self.assertEqual(first_call_count, client.calls)
        self.assertGreater(first.cache_stats["misses"], 0)
        self.assertEqual(0, second.cache_stats["misses"])
        self.assertEqual(first.cache_stats["misses"], second.cache_stats["hits"])

    def test_item_cache_survives_changed_batch_composition(self) -> None:
        client = FakeBlockClient()
        blocks = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            context = {"metadata": {"title": "Worship Service"}}
            cache.assess(client, context, blocks[:2])
            first_call_count = client.calls
            cache.assess(client, context, blocks)

        self.assertEqual(first_call_count + 1, client.calls)
        self.assertEqual(2, cache.hits)
        self.assertEqual(len(blocks), cache.misses)

    def test_previous_request_layout_packs_migrate_without_provider_call(self) -> None:
        block = TranscriptBlock(1, [1], 60.0, 120.0, "SERMON grace")
        context = {
            "metadata": {"title": "Service"},
            "recording_outline": [
                {"start_seconds": float(index * 60),
                 "end_seconds": float((index + 1) * 60),
                 "opening": f"opening {index}"}
                for index in range(10)
            ],
        }
        topic_context = build_topic_context(drafts(), block)
        client = FakeBlockClient()
        answer = client.assess_blocks(
            context, [block], requested_packs=frozenset({ROLE_PACK, TOPIC_PACK}),
            topic_contexts={block.block_id: topic_context},
        )[block.block_id]
        initial_calls = client.calls
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            role = cache._pack_identity(
                context, block, pack=ROLE_PACK, role_context=None,
                topic_context=topic_context,
            )
            role["recording_context"] = _recording_context_for_blocks(
                context, [block], bound_outline=False
            )
            topic = cache._pack_identity(
                context, block, pack=TOPIC_PACK, role_context=None,
                topic_context=topic_context,
            )
            topic["questions"] = topic_question_inventory(0)
            for pack, identity in ((ROLE_PACK, role), (TOPIC_PACK, topic)):
                cache._write_pack(
                    cache._pack_path(pack, identity), identity,
                    cache._pack_payload(answer, pack), count_miss=False,
                )
            result = cache.assess(
                client, context, [block], collect_topic_analysis=True,
                topic_contexts={block.block_id: topic_context},
            )
        self.assertEqual(initial_calls, client.calls)
        self.assertEqual(0, cache.misses)
        self.assertTrue(result[block.block_id].topic_scores)

    def test_boundary_requests_omit_recording_outline_and_replay(self) -> None:
        class CapturingClient(FakeBlockClient):
            def __init__(self) -> None:
                super().__init__()
                self.boundary_contexts = []

            def select_boundary_candidate(self, context, edge, candidates):
                self.boundary_contexts.append(dict(context))
                return super().select_boundary_candidate(context, edge, candidates)

            def validate_boundary_candidate(self, context, edge, candidate):
                self.boundary_contexts.append(dict(context))
                return super().validate_boundary_candidate(context, edge, candidate)

        client = CapturingClient()
        context = {
            "metadata": {"title": "Service"},
            "recording_outline": [{"opening": "SERMON"}] * 100,
        }
        candidate = TypeSafeBoundaryCandidate(
            "start:60", 60.0, "before", "after", (1,)
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            cache.select_boundary(client, context, "start", [candidate])
            cache.validate_boundary(client, context, "start", candidate)
            first_calls = client.calls
            cache.select_boundary(client, context, "start", [candidate])
            cache.validate_boundary(client, context, "start", candidate)
            usage = cache.usage_summary()
        self.assertEqual(first_calls, client.calls)
        self.assertTrue(all("recording_outline" not in item for item in client.boundary_contexts))
        self.assertEqual(1, usage["stages"]["boundary_selection"]["request_count"])
        self.assertEqual(1, usage["stages"]["boundary_validation"]["request_count"])

    def test_oversized_provider_batch_splits_without_changing_pack_cache(self) -> None:
        class SizeLimitedClient(FakeBlockClient):
            def assess_blocks(self, recording_context, blocks, **kwargs):
                self.calls += 1
                self.block_ids.append([block.block_id for block in blocks])
                if len(blocks) > 2:
                    error = RuntimeError('{"error_type":"max_tokens_exceeded"}')
                    error.typesafe_request_shape = {"context_characters": 7}
                    raise error
                # Avoid double-counting successful calls in the base fake.
                self.calls -= 1
                self.block_ids.pop()
                return super().assess_blocks(recording_context, blocks, **kwargs)

        client = SizeLimitedClient()
        blocks = [
            TranscriptBlock(index, [index], float(index), float(index + 1), "SERMON")
            for index in range(1, 6)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            first = cache.assess(client, {"metadata": {}}, blocks)
            calls_after_first = client.calls
            replay = cache.assess(client, {"metadata": {}}, blocks)

        self.assertEqual(set(range(1, 6)), set(first))
        self.assertEqual(set(first), set(replay))
        self.assertGreater(calls_after_first, 3)
        self.assertEqual(calls_after_first, client.calls)
        self.assertEqual(calls_after_first, cache.provider_requests)
        self.assertEqual(5, cache.misses)
        self.assertEqual(5, cache.hits)
        usage = cache.usage_summary()
        self.assertEqual(calls_after_first, usage["stages"]["coarse"]["request_count"])
        self.assertGreater(usage["stages"]["coarse"]["failed_request_count"], 0)
        self.assertEqual(
            7 * usage["stages"]["coarse"]["failed_request_count"],
            sum(
                request["context_characters"]
                for request in usage["requests"]
                if request["stage"] == "coarse" and request["status"] == "error"
            ),
        )
        self.assertEqual(calls_after_first, usage["provider_request_attempts"])

    def test_non_size_provider_failure_is_not_split(self) -> None:
        class FailingClient(FakeBlockClient):
            def assess_blocks(self, recording_context, blocks, **kwargs):
                self.calls += 1
                raise RuntimeError("authentication failed")

        client = FailingClient()
        blocks = [
            TranscriptBlock(index, [index], float(index), float(index + 1), "SERMON")
            for index in range(1, 4)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            with self.assertRaisesRegex(RuntimeError, "authentication failed"):
                cache.assess(client, {"metadata": {}}, blocks)

        self.assertEqual(1, client.calls)
        self.assertEqual(1, cache.provider_requests)
        self.assertEqual(1, cache.usage_summary()["stages"]["coarse"]["failed_request_count"])

    def test_successful_split_is_cached_before_later_singleton_failure(self) -> None:
        class PartiallyFailingClient(FakeBlockClient):
            def assess_blocks(self, recording_context, blocks, **kwargs):
                self.calls += 1
                if len(blocks) > 2 or blocks[0].block_id == 3:
                    raise RuntimeError('{"error_type":"max_tokens_exceeded"}')
                self.calls -= 1
                return super().assess_blocks(recording_context, blocks, **kwargs)

        blocks = [
            TranscriptBlock(index, [index], float(index), float(index + 1), "SERMON")
            for index in range(1, 5)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            with self.assertRaisesRegex(RuntimeError, "max_tokens_exceeded"):
                cache.assess(PartiallyFailingClient(), {"metadata": {}}, blocks)

            replay_client = FakeBlockClient()
            replay_cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            replay = replay_cache.assess(
                replay_client, {"metadata": {}}, blocks
            )

        self.assertEqual(set(range(1, 5)), set(replay))
        self.assertEqual(2, replay_cache.hits)
        self.assertEqual(2, replay_cache.misses)
        self.assertEqual([[3, 4]], replay_client.block_ids)

    def test_full_fine_pack_uses_conservative_question_budget(self) -> None:
        questions_per_block = 1 + len(SEMANTIC_DIMENSIONS) + len(TOPICS)

        self.assertEqual(75, MAX_FINE_QUESTION_BUDGET)
        self.assertEqual(
            3,
            TypeSafeBlockCache._batch_size(
                frozenset({ROLE_PACK, TREATMENT_PACK, TOPIC_PACK})
            ),
        )
        self.assertLessEqual(3 * questions_per_block, MAX_FINE_QUESTION_BUDGET)

    def test_semantic_question_pack_has_separate_cache_identity(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Worship Service"}}
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            role_only = cache.assess(client, context, [block])
            with_semantics = cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
            )
            calls_after_both = client.calls
            replay = cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
            )

        self.assertEqual({}, role_only[block.block_id].semantic_probabilities)
        self.assertEqual(
            set(SEMANTIC_DIMENSIONS),
            set(with_semantics[block.block_id].semantic_probabilities),
        )
        self.assertEqual(calls_after_both, client.calls)
        self.assertEqual(
            with_semantics[block.block_id].semantic_probabilities,
            replay[block.block_id].semantic_probabilities,
        )

    def test_missing_pack_planner_reuses_role_and_treatment_for_topic_addition(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Worship Service"}}
        topic_context = {block.block_id: build_topic_context(drafts(), block)}
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
            )
            enriched = cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
                collect_topic_analysis=True,
                topic_contexts=topic_context,
            )
            calls_after_enrichment = client.calls
            replay = cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
                collect_topic_analysis=True,
                topic_contexts=topic_context,
            )

        self.assertEqual(frozenset({ROLE_PACK, TREATMENT_PACK}), client.requested_packs[0])
        self.assertEqual(frozenset({TOPIC_PACK}), client.requested_packs[1])
        self.assertEqual(calls_after_enrichment, client.calls)
        self.assertEqual(set(TOPICS), set(enriched[block.block_id].topic_scores))
        self.assertEqual(
            enriched[block.block_id].topic_scores,
            replay[block.block_id].topic_scores,
        )

    def test_changed_role_context_recomputes_only_role_pack(self) -> None:
        client = FakeBlockClient()
        blocks = [
            TranscriptBlock(1, [0], 0.0, 60.0, "Music is introduced."),
            TranscriptBlock(2, [1], 60.0, 120.0, "SERMON target text."),
            TranscriptBlock(3, [2], 120.0, 180.0, "Spoken conclusion."),
        ]
        target = blocks[1]
        topic_contexts = {
            target.block_id: build_topic_context(
                [
                    SegmentDraft(
                        0.0,
                        60.0,
                        blocks[0].text,
                        None,
                        TranscriptSegmentLabel.UNKNOWN,
                        0.5,
                    ),
                    SegmentDraft(
                        60.0,
                        120.0,
                        target.text,
                        None,
                        TranscriptSegmentLabel.UNKNOWN,
                        0.5,
                    ),
                    SegmentDraft(
                        120.0,
                        180.0,
                        blocks[2].text,
                        None,
                        TranscriptSegmentLabel.UNKNOWN,
                        0.5,
                    ),
                ],
                target,
            )
        }
        first_role_context = {target.block_id: build_role_contexts(blocks)[target.block_id]}
        changed_neighbors = [
            TranscriptBlock(1, [0], 0.0, 60.0, "A service prayer is introduced."),
            target,
            blocks[2],
        ]
        changed_role_context = {
            target.block_id: build_role_contexts(changed_neighbors)[target.block_id]
        }
        context = {
            "metadata": {"title": "Worship Service"},
            FINE_PARENT_CONTEXT_KEY: {
                str(target.block_id): {"selected_role": "principal_sermon"}
            },
        }
        changed_context = {
            "metadata": {"title": "Worship Service"},
            FINE_PARENT_CONTEXT_KEY: {
                str(target.block_id): {
                    "selected_role": "worship_music_or_service_prayer"
                }
            },
        }

        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            cache.assess(
                client,
                context,
                [target],
                collect_semantic_analysis=True,
                collect_topic_analysis=True,
                role_contexts=first_role_context,
                topic_contexts=topic_contexts,
            )
            cache.assess(
                client,
                changed_context,
                [target],
                collect_semantic_analysis=True,
                collect_topic_analysis=True,
                role_contexts=changed_role_context,
                topic_contexts=topic_contexts,
            )

        self.assertEqual(
            [
                frozenset({ROLE_PACK, TREATMENT_PACK, TOPIC_PACK}),
                frozenset({ROLE_PACK}),
            ],
            client.requested_packs,
        )

    def test_contextual_treatment_cache_is_migrated_without_provider_call(self) -> None:
        client = FakeBlockClient()
        block = TranscriptBlock(7, [1], 60.0, 120.0, "SERMON target text.")
        context = {
            "metadata": {"title": "Worship Service"},
            FINE_PARENT_CONTEXT_KEY: {
                str(block.block_id): {"selected_role": "principal_sermon"}
            },
        }
        legacy_context = {
            "metadata": {"title": "Worship Service"},
            FINE_PARENT_CONTEXT_KEY: {
                str(block.block_id): {
                    "selected_role": "administration_or_transition"
                }
            },
        }
        payload = {
            "resolved_model_id": "jev-1.13.0",
            "request_provenance": {"request_key": "legacy-treatment"},
            "semantic_probabilities": {
                dimension: 0.25 for dimension in SEMANTIC_DIMENSIONS
            },
            "semantic_question_version": SEMANTIC_ANALYSIS_QUESTION_VERSION,
        }

        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            identity = cache._pack_identity(
                context,
                block,
                pack=TREATMENT_PACK,
                role_context=None,
                topic_context=None,
            )
            legacy_identity = {
                **identity,
                "recording_context": _recording_context_for_blocks(
                    legacy_context, [block]
                ),
            }
            cache._write_pack(
                cache._pack_path(TREATMENT_PACK, legacy_identity),
                legacy_identity,
                payload,
                count_miss=False,
            )
            answer = cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({TREATMENT_PACK}),
            )[block.block_id]

        self.assertEqual(0, client.calls)
        self.assertEqual(payload["semantic_probabilities"], answer.semantic_probabilities)
        self.assertEqual(1, cache.hits)
        self.assertEqual(0, cache.misses)

    def test_explicit_pack_assessment_can_request_topics_without_role(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Synthetic topic fixture"}}
        topic_contexts = {
            block.block_id: build_topic_context(drafts(), block)
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            first = cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({TOPIC_PACK}),
                topic_contexts=topic_contexts,
            )
            replay = cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({TOPIC_PACK}),
                topic_contexts=topic_contexts,
            )

        self.assertEqual([frozenset({TOPIC_PACK})], client.requested_packs)
        self.assertEqual({}, first[block.block_id].probabilities)
        self.assertEqual(
            first[block.block_id].topic_scores,
            replay[block.block_id].topic_scores,
        )

    def test_salvation_relationship_pack_has_independent_replayable_cache(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Synthetic salvation fixture"}}
        topic_contexts = {
            block.block_id: build_topic_context(drafts(), block)
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            first = cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                topic_contexts=topic_contexts,
            )
            replay = cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                topic_contexts=topic_contexts,
            )

        self.assertEqual(
            [frozenset({SALVATION_RELATIONSHIPS_PACK})],
            client.requested_packs,
        )
        self.assertEqual({}, first[block.block_id].topic_scores)
        self.assertEqual(
            set(SALVATION_RELATIONSHIPS),
            set(first[block.block_id].salvation_relationship_probabilities),
        )
        self.assertEqual(
            first[block.block_id].salvation_relationship_probabilities,
            replay[block.block_id].salvation_relationship_probabilities,
        )
        self.assertEqual(1, cache.hits)
        self.assertEqual(1, cache.misses)

    def test_malformed_salvation_relationship_cache_is_repaired_once(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Synthetic salvation fixture"}}
        topic_contexts = {
            block.block_id: build_topic_context(drafts(), block)
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cache = TypeSafeBlockCache(root, model="jev-1.13.0")
            cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                topic_contexts=topic_contexts,
            )
            pack_path = next(
                (cache.root / "packs" / SALVATION_RELATIONSHIPS_PACK).glob("*.json")
            )
            payload = json.loads(pack_path.read_text(encoding="utf-8"))
            payload["answer"]["salvation_relationship_probabilities"].pop(
                "assurance_security"
            )
            pack_path.write_text(json.dumps(payload), encoding="utf-8")

            repair_cache = TypeSafeBlockCache(root, model="jev-1.13.0")
            repaired = repair_cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                topic_contexts=topic_contexts,
            )
            calls_after_repair = client.calls
            replay = repair_cache.assess_packs(
                client,
                context,
                [block],
                requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                topic_contexts=topic_contexts,
            )

        self.assertEqual(
            set(SALVATION_RELATIONSHIPS),
            set(repaired[block.block_id].salvation_relationship_probabilities),
        )
        self.assertEqual(calls_after_repair, client.calls)
        self.assertEqual(
            repaired[block.block_id].salvation_relationship_probabilities,
            replay[block.block_id].salvation_relationship_probabilities,
        )
        self.assertEqual(1, repair_cache.misses)
        self.assertEqual(1, repair_cache.hits)

    def test_malformed_provider_relationship_pack_is_not_cached(self) -> None:
        class IncompleteRelationshipClient(FakeBlockClient):
            def assess_blocks(self, recording_context, blocks, **kwargs):
                answers = super().assess_blocks(recording_context, blocks, **kwargs)
                malformed = {}
                for block_id, answer in answers.items():
                    payload = asdict(answer)
                    payload["salvation_relationship_probabilities"].pop(
                        "assurance_security"
                    )
                    malformed[block_id] = TypeSafeBlockAnswer(**payload)
                return malformed

        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Synthetic salvation fixture"}}
        topic_contexts = {
            block.block_id: build_topic_context(drafts(), block)
        }
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            with self.assertRaisesRegex(ValueError, "malformed answer pack"):
                cache.assess_packs(
                    IncompleteRelationshipClient(),
                    context,
                    [block],
                    requested_packs=frozenset({SALVATION_RELATIONSHIPS_PACK}),
                    topic_contexts=topic_contexts,
                )

            pack_directory = cache.root / "packs" / SALVATION_RELATIONSHIPS_PACK
            self.assertFalse(list(pack_directory.glob("*.json")))

    def test_legacy_combined_cache_is_migrated_without_provider_call(self) -> None:
        client = FakeBlockClient()
        block = build_transcript_blocks(
            drafts(), target_seconds=300.0, max_chars=9000
        )[0]
        context = {"metadata": {"title": "Worship Service"}}
        legacy_answer = TypeSafeBlockAnswer(
            "principal_sermon",
            {"principal_sermon": 0.95, "unclear": 0.05},
            0.9,
            "jev-1.13.0",
            {dimension: 0.25 for dimension in SEMANTIC_DIMENSIONS},
            SEMANTIC_ANALYSIS_QUESTION_VERSION,
        )
        with tempfile.TemporaryDirectory() as tmp:
            cache = TypeSafeBlockCache(Path(tmp), model="jev-1.13.0")
            identity = cache._legacy_identity(
                context, block, include_semantic=True
            )
            path = cache.root / f"{_hash(identity)}.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"identity": identity, "answer": asdict(legacy_answer)}),
                encoding="utf-8",
            )

            migrated = cache.assess(
                client,
                context,
                [block],
                collect_semantic_analysis=True,
            )

        self.assertEqual(0, client.calls)
        self.assertEqual("principal_sermon", migrated[block.block_id].choice)
        self.assertEqual(
            set(SEMANTIC_DIMENSIONS),
            set(migrated[block.block_id].semantic_probabilities),
        )
        self.assertEqual(0, cache.misses)

    def test_recording_gate_bypasses_localization_and_is_cached(self) -> None:
        class SabbathSchoolClient(FakeBlockClient):
            def __init__(self) -> None:
                super().__init__()
                self.block_calls = 0

            def assess_recording_gate(self, state):
                del state
                self.calls += 1
                return TypeSafeRecordingGateAnswer(
                    "religious_education_or_bible_class",
                    {
                        "religious_education_or_bible_class": 0.97,
                        "target_worship_service_or_sermon": 0.02,
                        "unclear": 0.01,
                    },
                    0.95,
                    "jev-1.13.0",
                )

            def assess_blocks(
                self, recording_context, blocks, *, collect_semantic_analysis=False, **kwargs
            ):
                self.block_calls += 1
                return super().assess_blocks(
                    recording_context,
                    blocks,
                    collect_semantic_analysis=collect_semantic_analysis,
                    **kwargs,
                )

        client = SabbathSchoolClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0",
            client=client,
        )
        metadata = {
            "title": "Sabbath School Lesson",
            "description": "Quarterly lesson study",
        }
        with tempfile.TemporaryDirectory() as tmp:
            first = classifier.classify_sermon(
                drafts(),
                rule_window(),
                title=metadata["title"],
                recording_metadata=metadata,
                cache_dir=Path(tmp),
            )
            second = classifier.classify_sermon(
                drafts(),
                rule_window(),
                title=metadata["title"],
                recording_metadata=metadata,
                cache_dir=Path(tmp),
            )

        self.assertEqual(1, client.calls)
        self.assertEqual(0, client.block_calls)
        self.assertEqual([], first.retained_segment_indexes)
        gate = first.search["discovery"]["recording_gate"]
        self.assertEqual("bypass_non_target", gate["route"])
        self.assertEqual(0, second.cache_stats["misses"])

    def test_refines_weak_end_inside_adjacent_mixed_block_and_caches_it(self) -> None:
        class MixedEdgeClient(FakeBlockClient):
            def assess_blocks(
                self, title, blocks, *, collect_semantic_analysis=False, **kwargs
            ):
                answers = super().assess_blocks(
                    title,
                    blocks,
                    collect_semantic_analysis=collect_semantic_analysis,
                    **kwargs,
                )
                for block in blocks:
                    if "CLOSING PRAYER" not in block.text:
                        continue
                    probabilities = {role: 0.0 for role in ROLE_CHOICES}
                    probabilities["principal_sermon"] = 0.4
                    probabilities["administration_or_transition"] = 0.55
                    probabilities["unclear"] = 0.05
                    answers[block.block_id] = TypeSafeBlockAnswer(
                        "administration_or_transition",
                        probabilities,
                        0.4,
                        "jev-1.13.0",
                    )
                return answers

        transcript = drafts()
        transcript[30] = SegmentDraft(
            900.0,
            930.0,
            "CLOSING PRAYER in your name we pray amen",
            None,
            TranscriptSegmentLabel.UNKNOWN,
            0.5,
        )
        transcript[31] = SegmentDraft(
            930.0,
            960.0,
            "SERVICE ADMIN final hymn and luncheon",
            None,
            TranscriptSegmentLabel.UNKNOWN,
            0.5,
        )
        client = MixedEdgeClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0", client=client
        )
        with tempfile.TemporaryDirectory() as tmp:
            first = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
            )
            first_calls = client.calls
            second = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
            )

        candidate = first.search["candidates"][0]
        refinement = candidate["boundary_recovery"]["end"]["segment_refinement"]
        self.assertEqual(930.0, candidate["end_seconds"])
        self.assertIn(30, first.retained_segment_indexes)
        self.assertNotIn(31, first.retained_segment_indexes)
        self.assertTrue(refinement["accepted"])
        self.assertEqual("high", first.confidence_tier)
        self.assertEqual(first_calls, client.calls)
        self.assertEqual(0, second.cache_stats["misses"])

    def test_refines_high_strength_edge_when_outside_block_is_mixed(self) -> None:
        class MixedOutsideClient(FakeBlockClient):
            def assess_blocks(
                self, title, blocks, *, collect_semantic_analysis=False, **kwargs
            ):
                answers = super().assess_blocks(
                    title,
                    blocks,
                    collect_semantic_analysis=collect_semantic_analysis,
                    **kwargs,
                )
                for block in blocks:
                    if "CLOSING PRAYER" not in block.text:
                        continue
                    probabilities = {role: 0.0 for role in ROLE_CHOICES}
                    probabilities["principal_sermon"] = 0.2
                    probabilities["administration_or_transition"] = 0.75
                    probabilities["unclear"] = 0.05
                    answers[block.block_id] = TypeSafeBlockAnswer(
                        "administration_or_transition",
                        probabilities,
                        0.6,
                        "jev-1.13.0",
                    )
                return answers

        transcript = drafts()
        transcript[30] = SegmentDraft(
            900.0,
            930.0,
            "CLOSING PRAYER in your name we pray amen",
            None,
            TranscriptSegmentLabel.UNKNOWN,
            0.5,
        )
        transcript[31] = SegmentDraft(
            930.0,
            960.0,
            "SERVICE ADMIN final hymn and luncheon",
            None,
            TranscriptSegmentLabel.UNKNOWN,
            0.5,
        )
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0", client=MixedOutsideClient()
        )

        with tempfile.TemporaryDirectory() as tmp:
            result = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
            )

        candidate = result.search["candidates"][0]
        edge = candidate["boundary_recovery"]["end"]
        self.assertEqual(0.2, edge["outside_probability"])
        self.assertEqual(930.0, candidate["end_seconds"])
        self.assertTrue(edge["segment_refinement"]["accepted"])

    def test_boundary_candidates_can_move_inside_selected_or_into_outside_block(self) -> None:
        transcript = [
            SegmentDraft(
                float(index * 10),
                float((index + 1) * 10),
                f"segment {index}",
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
            for index in range(4)
        ]
        selected = TranscriptBlock(1, [0, 1], 0.0, 20.0, "selected")
        outside = TranscriptBlock(2, [2, 3], 20.0, 40.0, "outside")

        candidates = _boundary_candidates(
            transcript,
            edge="end",
            selected_indexes=[0, 1],
            neighborhood_blocks=[selected, outside],
        )

        by_boundary = {
            candidate.boundary_seconds: candidate.retained_segment_indexes
            for candidate in candidates
        }
        self.assertEqual((0,), by_boundary[10.0])
        self.assertEqual((0, 1, 2), by_boundary[30.0])

    def test_boundary_candidates_collapse_subsecond_caption_duplicates(self) -> None:
        transcript = [
            SegmentDraft(
                start,
                end,
                text,
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
            for start, end, text in [
                (0.0, 10.0, "complete caption phrase"),
                (10.0, 10.01, "repeated caption tail"),
                (10.01, 20.0, "new material"),
            ]
        ]
        block = TranscriptBlock(1, [0, 1, 2], 0.0, 20.0, "combined")

        candidates = _boundary_candidates(
            transcript,
            edge="end",
            selected_indexes=[0, 1],
            neighborhood_blocks=[block],
        )

        self.assertEqual([10.0], [item.boundary_seconds for item in candidates])

    def test_boundary_candidates_normalize_legacy_rolling_captions(self) -> None:
        transcript = [
            SegmentDraft(
                start,
                end,
                text,
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
            for start, end, text in [
                (0.0, 10.0, "welcome church"),
                (5.0, 15.0, "welcome church announcements now"),
                (10.0, 15.01, "welcome church announcements now"),
                (15.01, 25.0, "Today we open scripture"),
                (20.0, 30.0, "Today we open scripture together"),
            ]
        ]
        block = TranscriptBlock(1, list(range(5)), 0.0, 30.0, "combined")

        candidates = _boundary_candidates(
            transcript,
            edge="start",
            selected_indexes=[3, 4],
            neighborhood_blocks=[block],
            normalize_rolling_captions=True,
        )

        candidate = next(
            item for item in candidates if item.boundary_seconds == 15.01
        )
        self.assertLess(len(candidates), len(transcript))
        self.assertEqual((3, 4), candidate.retained_segment_indexes)
        self.assertEqual("welcome church announcements now", candidate.before_text)
        self.assertEqual("Today we open scripture together", candidate.after_text)

    def test_boundary_candidates_are_bounded_without_losing_transition_cues(self) -> None:
        transcript = [
            SegmentDraft(
                float(index),
                float(index + 1),
                (
                    "All right sermon begins"
                    if index == 30
                    else f"ordinary fragment {index}"
                ),
                None,
                TranscriptSegmentLabel.UNKNOWN,
                0.5,
            )
            for index in range(60)
        ]
        block = TranscriptBlock(1, list(range(60)), 0.0, 60.0, "combined")

        candidates = _boundary_candidates(
            transcript,
            edge="start",
            selected_indexes=list(range(30, 60)),
            neighborhood_blocks=[block],
            normalize_rolling_captions=True,
        )

        self.assertEqual(24, len(candidates))
        self.assertIn(30.0, [candidate.boundary_seconds for candidate in candidates])

    def test_edge_neighborhood_uses_elapsed_time_not_two_block_limit(self) -> None:
        blocks = [
            TranscriptBlock(
                index, [index], index * 70.0, (index + 1) * 70.0, str(index)
            )
            for index in range(7)
        ]

        neighborhood = _edge_neighborhood(blocks, 1, edge="end")

        self.assertEqual([1, 2, 3, 4], [block.block_id for block in neighborhood])

    def test_edge_neighborhood_stops_at_competing_component(self) -> None:
        blocks = [
            TranscriptBlock(
                index, [index], index * 60.0, (index + 1) * 60.0, str(index)
            )
            for index in range(5)
        ]

        neighborhood = _edge_neighborhood(
            blocks,
            4,
            edge="start",
            barrier_block_ids={2},
        )

        self.assertEqual([3, 4], [block.block_id for block in neighborhood])

    def test_candidate_components_bridge_one_locally_ambiguous_block(self) -> None:
        blocks = [
            TranscriptBlock(
                index, [index], index * 60.0, (index + 1) * 60.0, str(index)
            )
            for index in range(4)
        ]

        def answer(
            probability: float, choice: str = "principal_sermon"
        ) -> TypeSafeBlockAnswer:
            probabilities = {role: 0.0 for role in ROLE_CHOICES}
            probabilities["principal_sermon"] = probability
            probabilities["administration_or_transition"] = 1.0 - probability
            return TypeSafeBlockAnswer(choice, probabilities, 0.5, "jev-1.13.0")

        components = _candidate_components(
            blocks,
            {
                0: answer(0.9),
                1: answer(0.57),
                2: answer(0.95),
                3: answer(0.1, "administration_or_transition"),
            },
            threshold=0.66,
        )

        self.assertEqual(
            [[0, 1, 2]],
            [[block.block_id for block in item] for item in components],
        )

    def test_candidate_components_do_not_bridge_confident_nonsermon_block(self) -> None:
        blocks = [
            TranscriptBlock(
                index, [index], index * 60.0, (index + 1) * 60.0, str(index)
            )
            for index in range(3)
        ]
        answers = {}
        for index, probability in enumerate((0.9, 0.1, 0.95)):
            probabilities = {role: 0.0 for role in ROLE_CHOICES}
            probabilities["principal_sermon"] = probability
            probabilities["administration_or_transition"] = 1.0 - probability
            answers[index] = TypeSafeBlockAnswer(
                "principal_sermon" if probability >= 0.5 else "administration_or_transition",
                probabilities,
                0.9,
                "jev-1.13.0",
            )

        components = _candidate_components(blocks, answers, threshold=0.66)

        self.assertEqual(
            [[0], [2]],
            [[block.block_id for block in item] for item in components],
        )

    def test_candidate_components_recover_video_4548_sparse_closing_prayer_gap(self) -> None:
        blocks = [
            TranscriptBlock(76, [100, 101], 4230.0, 4290.0, "SERMON conclusion"),
            TranscriptBlock(77, [102, 103], 4290.0, 4350.0, "Let us open the door for Jesus. outside"),
            TranscriptBlock(78, [104], 4350.0, 4380.0, "Oh,"),
            TranscriptBlock(79, [105], 4380.0, 4470.0, "I"),
            TranscriptBlock(80, [106, 107], 4470.0, 4530.0, "Dear Father, help us respond to your love in this closing prayer." * 3),
            TranscriptBlock(81, [108, 109], 4530.0, 4590.0, "Open our hearts and help us accept you and listen for your knocking." * 3),
        ]

        def answer(choice: str, sermon_probability: float) -> TypeSafeBlockAnswer:
            probabilities = {role: 0.0 for role in ROLE_CHOICES}
            probabilities[choice] = sermon_probability if choice in ROLE_CHOICES else 0.0
            if choice in {"principal_sermon", "sermon_integrated_prayer_or_scripture"}:
                probabilities["administration_or_transition"] = 1.0 - sermon_probability
            else:
                probabilities["principal_sermon"] = sermon_probability
                probabilities[choice] = 1.0 - sermon_probability
            return TypeSafeBlockAnswer(
                choice,
                probabilities,
                0.5,
                "jev-1.13.0",
            )

        components, recovered = _candidate_components_with_recovery(
            blocks,
            {
                76: answer("principal_sermon", 0.93),
                77: answer("principal_sermon", 0.61),
                78: answer("unclear", 0.25),
                79: answer("principal_sermon", 0.52),
                80: answer("sermon_integrated_prayer_or_scripture", 0.79),
                81: answer("sermon_integrated_prayer_or_scripture", 0.72),
            },
            threshold=0.66,
        )

        self.assertEqual({77, 78, 79}, recovered)
        self.assertEqual(
            [[76, 77, 78, 79, 80, 81]],
            [[block.block_id for block in component] for component in components],
        )

    def test_sparse_gap_does_not_bridge_confident_music_separator(self) -> None:
        blocks = [
            TranscriptBlock(1, [1], 0.0, 60.0, "SERMON conclusion"),
            TranscriptBlock(2, [2], 60.0, 120.0, "song"),
            TranscriptBlock(3, [3], 120.0, 180.0, "closing prayer words " * 10),
            TranscriptBlock(4, [4], 180.0, 240.0, "more closing prayer words " * 10),
        ]
        answers = {
            1: TypeSafeBlockAnswer("principal_sermon", {"principal_sermon": 0.95}, 0.9, "jev-1.13.0"),
            2: TypeSafeBlockAnswer("worship_music_or_service_prayer", {"principal_sermon": 0.05, "worship_music_or_service_prayer": 0.95}, 0.9, "jev-1.13.0"),
            3: TypeSafeBlockAnswer("sermon_integrated_prayer_or_scripture", {"sermon_integrated_prayer_or_scripture": 0.9}, 0.9, "jev-1.13.0"),
            4: TypeSafeBlockAnswer("sermon_integrated_prayer_or_scripture", {"sermon_integrated_prayer_or_scripture": 0.9}, 0.9, "jev-1.13.0"),
        }

        components, recovered = _candidate_components_with_recovery(
            blocks, answers, threshold=0.66
        )

        self.assertEqual(set(), recovered)
        self.assertEqual(
            [[1], [3, 4]],
            [[block.block_id for block in component] for component in components],
        )

    def test_currentness_tracks_typesafe_first_versions(self) -> None:
        classification = {
            "method": SEARCH_ALGORITHM_VERSION,
            "block_builder_version": BLOCK_BUILDER_VERSION,
            "coarse_discovery_version": COARSE_DISCOVERY_VERSION,
            "fine_component_version": FINE_COMPONENT_VERSION,
            "model": "jev-1.13.0",
            "prompt_version": QUESTION_SET_VERSION,
            "confidence_policy_version": "typesafe-boundary-confidence-v1",
            "window_arbitration_policy_version": WINDOW_ARBITRATION_POLICY_VERSION,
            "recording_verification": {"source": "not_required", "reason_codes": []},
        }

        self.assertTrue(
            _classification_is_current(
                classification,
                model="jev-1.13.0",
                prompt_version=QUESTION_SET_VERSION,
                method=SEARCH_ALGORITHM_VERSION,
                block_builder_version=BLOCK_BUILDER_VERSION,
                coarse_discovery_version=COARSE_DISCOVERY_VERSION,
                fine_component_version=FINE_COMPONENT_VERSION,
                confidence_policy_version="typesafe-boundary-confidence-v1",
            )
        )

    def test_typesafe_local_edges_resolve_rule_disagreement(self) -> None:
        client = FakeBlockClient()
        classifier = TypeSafeFirstPassSermonClassifier(
            model="jev-1.13.0", client=client
        )
        transcript = drafts()
        with tempfile.TemporaryDirectory() as tmp:
            result = classifier.classify_sermon(
                transcript,
                rule_window(),
                title="Worship Service",
                cache_dir=Path(tmp),
            )
        window = {
            "source": "detected",
            "method": "rule_based_v1",
            "start_seconds": 0.0,
            "end_seconds": 300.0,
            "confidence": 0.8,
            "included_segment_indexes": list(range(10)),
            "excluded_segment_indexes": list(range(10, 40)),
            "suspicious_boundary": False,
            "suspicious_boundary_reasons": [],
        }

        arbitration = _arbitrate_hybrid_window(
            window,
            transcript,
            result,
            recording_sermon_confirmed=True,
            recording_single_sustained_message=True,
        )

        self.assertEqual((300.0, 900.0), (window["start_seconds"], window["end_seconds"]))
        self.assertEqual("adaptive_selected", arbitration["decision"])
        self.assertFalse(arbitration["unresolved_material_edge_disagreement"])
        self.assertTrue(
            all(
                edge.get("resolution")
                == "adaptive_boundary_has_typesafe_local_transition"
                for edge in arbitration["edge_decisions"]
            )
        )


if __name__ == "__main__":
    unittest.main()


class SermonMinutesTests(unittest.TestCase):
    """v13 (pilot-1): a short talk by another speaker no longer competes with a full sermon."""

    @staticmethod
    def component(first_id: int, start: float, minutes: int, probability: float):
        from pastor_transcript_extractor.sermon_classification import TranscriptBlock
        from pastor_transcript_extractor.sermon_classifier_typesafe import TypeSafeBlockAnswer
        blocks = [TranscriptBlock(first_id + i, [first_id + i], start + 60.0 * i, start + 60.0 * (i + 1), 'text')
                  for i in range(minutes)]
        answers = {b.block_id: TypeSafeBlockAnswer('principal_sermon', {'principal_sermon': probability}, 0.9, 'jev')
                   for b in blocks}
        return blocks, answers

    def test_a_five_minute_talk_is_well_under_the_rival_threshold(self):
        from pastor_transcript_extractor.sermon_classifier_typesafe import _component_score, _sermon_minutes
        sermon, a1 = self.component(0, 1600.0, 16, 0.98)
        talk, a2 = self.component(100, 1300.0, 5, 0.98)
        answers = {**a1, **a2}
        self.assertGreaterEqual(_component_score(talk, answers) / _component_score(sermon, answers), 0.75)  # old rule
        self.assertAlmostEqual(_sermon_minutes(sermon, answers), 16 * 0.98)
        self.assertLess(_sermon_minutes(talk, answers) / _sermon_minutes(sermon, answers), 0.45)


class SilentGapTests(unittest.TestCase):
    """v14 (4575): 30 s with no caption block does not split one sermon; a longer silence or any block does."""

    @staticmethod
    def run_with_gap(gap_seconds: float, *, block_in_gap: bool = False):
        from pastor_transcript_extractor.sermon_classification import TranscriptBlock
        from pastor_transcript_extractor.sermon_classifier_typesafe import (
            MAX_FINE_SILENT_GAP_SECONDS, TypeSafeBlockAnswer, _candidate_components_with_recovery)
        sermon = TypeSafeBlockAnswer('principal_sermon', {'principal_sermon': 0.98}, 0.9, 'jev')
        hymn = TypeSafeBlockAnswer('music_or_song', {'music_or_song': 0.98}, 0.9, 'jev')
        blocks = [TranscriptBlock(i, [i], 60.0 * i, 60.0 * (i + 1), 'text') for i in range(3)]
        answers = {b.block_id: sermon for b in blocks}
        start = 180.0
        if block_in_gap:
            blocks.append(TranscriptBlock(3, [3], start, start + gap_seconds, 'song'))
            answers[3] = hymn
            start += gap_seconds
        else:
            start += gap_seconds
        for i in range(4, 7):
            blocks.append(TranscriptBlock(i, [i], start, start + 60.0, 'text'))
            answers[i] = sermon
            start += 60.0
        fine, _ = _candidate_components_with_recovery(
            blocks, answers, threshold=0.66, max_silent_gap_seconds=MAX_FINE_SILENT_GAP_SECONDS)
        coarse, _ = _candidate_components_with_recovery(blocks, answers, threshold=0.66)
        return len(fine), len(coarse)

    def test_a_thirty_second_caption_dropout_keeps_one_stretch(self):
        self.assertEqual(self.run_with_gap(30.0), (1, 2))  # coarse keeps the 1 s rule

    def test_a_longer_silence_still_splits(self):
        self.assertEqual(self.run_with_gap(90.0)[0], 2)

    def test_a_block_in_between_still_splits(self):
        self.assertEqual(self.run_with_gap(30.0, block_in_gap=True)[0], 2)

