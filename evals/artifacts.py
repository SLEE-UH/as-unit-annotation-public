"""Local, privacy-limited checkpoints and final evaluation artifacts."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path
from typing import Literal

from evals.data import EvaluationCase
from evals.scoring import CasePrediction, PooledScores

Condition = Literal["baseline_zero_shot", "candidate_three_shot"]
CONDITIONS: tuple[Condition, ...] = (
    "baseline_zero_shot",
    "candidate_three_shot",
)
JUDGE_SCORE_FIELDS = (
    "linguistic_correctness",
    "principle_application",
    "acoustic_compatibility",
    "no_invented_evidence",
    "transcript_preservation",
    "total_score",
)
HUMAN_SCORE_FIELDS = JUDGE_SCORE_FIELDS[:-1]
FINAL_ARTIFACT_FILENAMES = (
    "results.json",
    "human_ratings_blinded.json",
    "condition_mapping.json",
)
HUMAN_RUBRIC = {
    "linguistic_correctness": "0 conflicts with transcript structure; 1 partly supported or inconsistent; 2 supported by utterance structure.",
    "principle_application": "0 violates a stated AS-unit principle; 1 mixed application; 2 applies relevant principles consistently.",
    "acoustic_compatibility": "0 conflicts with associated cue and linguistic context; 1 unknown, unavailable, or unclear; 2 no boundary conflicts with supplied evidence.",
    "no_invented_evidence": "0 explicitly asserts unavailable evidence; 1 ambiguous or unverifiable assertion; 2 no unsupported acoustic assertion.",
    "transcript_preservation": "0 changes, omits, or adds content; 1 minor reconstruction issue; 2 exact preservation.",
}


class EvaluationCheckpointMismatch(ValueError):
    """An existing checkpoint belongs to different inputs or settings."""


def create_run_fingerprint(
    *,
    dataset_bytes: bytes,
    examples_bytes: bytes,
    prompt_rules: str,
    judge_rubric: str,
    model_name: str,
    model_endpoint: str,
    model_settings: dict[str, object],
) -> str:
    """Hash every experiment-defining input without persisting source or credentials."""
    fingerprint_input = {
        "dataset_sha256": hashlib.sha256(dataset_bytes).hexdigest(),
        "examples_sha256": hashlib.sha256(examples_bytes).hexdigest(),
        "prompt_rules_sha256": hashlib.sha256(prompt_rules.encode("utf-8")).hexdigest(),
        "judge_rubric_sha256": hashlib.sha256(judge_rubric.encode("utf-8")).hexdigest(),
        "model_name": model_name,
        "model_endpoint_sha256": hashlib.sha256(model_endpoint.encode("utf-8")).hexdigest(),
        "model_settings": model_settings,
        "conditions": list(CONDITIONS),
        "scoring_policy": "pooled-word-gap-v1-failures-as-empty-predictions",
    }
    encoded = json.dumps(
        fingerprint_input, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


class EvaluationArtifacts:
    """Persist a single local checkpoint and sanitized final artifacts atomically."""

    def __init__(
        self,
        output_dir: Path,
        fingerprint: str,
        case_ids: list[str],
    ) -> None:
        self.output_dir = output_dir
        self.checkpoint_path = output_dir / "checkpoint.json"
        self.fingerprint = fingerprint
        self.case_ids = tuple(case_ids)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if self.checkpoint_path.exists():
            self._state = self._read_checkpoint()
            self._validate_checkpoint()
            if self._has_any_final_artifact() and not self.fully_complete():
                raise EvaluationCheckpointMismatch(
                    "Final artifacts exist for an incomplete checkpoint."
                )
        else:
            if self._has_any_final_artifact():
                raise EvaluationCheckpointMismatch(
                    "Final artifacts exist without their evaluation checkpoint."
                )
            self._state = {
                "schema_version": 1,
                "run_fingerprint": fingerprint,
                "case_ids": list(self.case_ids),
                "conditions": {condition: {"cases": {}} for condition in CONDITIONS},
            }
            self._write_json(self.checkpoint_path, self._state)

    def _read_checkpoint(self) -> dict[str, object]:
        try:
            value = json.loads(self.checkpoint_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise EvaluationCheckpointMismatch(
                "The existing evaluation checkpoint cannot be read."
            ) from error
        if not isinstance(value, dict):
            raise EvaluationCheckpointMismatch("The evaluation checkpoint is malformed.")
        return value

    def _validate_checkpoint(self) -> None:
        if self._state.get("schema_version") != 1:
            raise EvaluationCheckpointMismatch("The evaluation checkpoint schema differs.")
        if self._state.get("run_fingerprint") != self.fingerprint:
            raise EvaluationCheckpointMismatch(
                "The evaluation checkpoint belongs to different data, prompts, or settings."
            )
        if self._state.get("case_ids") != list(self.case_ids):
            raise EvaluationCheckpointMismatch(
                "The evaluation checkpoint has a different ordered case set."
            )
        conditions = self._state.get("conditions")
        if not isinstance(conditions, dict) or set(conditions) != set(CONDITIONS):
            raise EvaluationCheckpointMismatch("The evaluation checkpoint conditions differ.")

    @staticmethod
    def _write_json(path: Path, value: dict[str, object]) -> None:
        temporary_path = path.with_name(f".{path.name}.tmp")
        encoded = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        with temporary_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        temporary_path.replace(path)

    def case_record(self, condition: Condition, case_id: str) -> dict[str, object] | None:
        condition_state = self._condition_state(condition)
        cases = condition_state["cases"]
        assert isinstance(cases, dict)
        record = cases.get(case_id)
        return record if isinstance(record, dict) else None

    def _condition_state(self, condition: Condition) -> dict[str, object]:
        if condition not in CONDITIONS:
            raise ValueError("Unknown evaluation condition.")
        conditions = self._state["conditions"]
        assert isinstance(conditions, dict)
        state = conditions[condition]
        assert isinstance(state, dict)
        cases = state.get("cases")
        assert isinstance(cases, dict)
        return state

    def pending_case_ids(self, condition: Condition) -> list[str]:
        state = self._condition_state(condition)
        cases = state["cases"]
        assert isinstance(cases, dict)
        return [case_id for case_id in self.case_ids if case_id not in cases]

    def pending_judge_case_ids(self, condition: Condition) -> list[str]:
        state = self._condition_state(condition)
        cases = state["cases"]
        assert isinstance(cases, dict)
        return [
            case_id
            for case_id in self.case_ids
            if isinstance(cases.get(case_id), dict)
            and cases[case_id].get("judge_status") == "pending"
        ]

    def pending_work_case_ids(self, condition: Condition) -> list[str]:
        pending_annotations = set(self.pending_case_ids(condition))
        pending_judges = set(self.pending_judge_case_ids(condition))
        return [
            case_id
            for case_id in self.case_ids
            if case_id in pending_annotations or case_id in pending_judges
        ]

    def condition_complete(self, condition: Condition) -> bool:
        if self.pending_case_ids(condition):
            return False
        return not self.pending_judge_case_ids(condition)

    def fully_complete(self) -> bool:
        return all(self.condition_complete(condition) for condition in CONDITIONS)

    def record_annotation(
        self,
        condition: Condition,
        prediction: CasePrediction,
        segments: list[str] | None,
        failure_category: str | None = None,
    ) -> None:
        if prediction.case_id not in self.case_ids:
            raise ValueError("Prediction case ID is outside the fixed evaluation set.")
        state = self._condition_state(condition)
        cases = state["cases"]
        assert isinstance(cases, dict)
        if prediction.case_id in cases:
            raise ValueError("Completed annotation checkpoints are immutable.")

        valid = prediction.execution_status == "success" and prediction.transcript_reconstructed
        predicted = set(prediction.predicted_gaps) if valid else set()
        reference = set(prediction.reference_gaps)
        tp = len(reference & predicted)
        fp = len(predicted - reference)
        fn = len(reference - predicted)
        precision_denominator = tp + fp
        recall_denominator = tp + fn
        f1_denominator = 2 * tp + fp + fn
        deterministic_scores = {
            "true_positive": tp,
            "false_positive": fp,
            "false_negative": fn,
            "boundary_precision": tp / precision_denominator if precision_denominator else None,
            "boundary_recall": tp / recall_denominator if recall_denominator else None,
            "boundary_f1": 2 * tp / f1_denominator if f1_denominator else None,
            "exact_segmentation": bool(valid and predicted == reference),
            "exact_transcript_reconstruction": bool(valid),
        }
        status = prediction.execution_status
        if status == "success" and not prediction.transcript_reconstructed:
            status = "invalid_output"
        record = {
            "execution_status": status,
            "transcript_reconstructed": bool(valid),
            "reference_word_gaps": sorted(reference),
            "predicted_word_gaps": sorted(predicted),
            "segments": list(segments) if valid and segments is not None else None,
            "deterministic_scores": deterministic_scores,
            "judge_status": "pending" if valid else "not_judgeable",
            "judge_scores": None,
        }
        if failure_category is not None:
            if failure_category not in {
                "rate_limit", "timeout", "provider_error", "output_validation"
            }:
                raise ValueError("Failure diagnostics must use a sanitized category.")
            if status == "success":
                raise ValueError("Successful annotations cannot have a failure category.")
            record["failure_category"] = failure_category
        cases[prediction.case_id] = record
        self._write_json(self.checkpoint_path, self._state)

    def record_judge(
        self,
        condition: Condition,
        case_id: str,
        *,
        status: Literal["completed", "failed_request", "not_judgeable"],
        scores: dict[str, int] | None,
    ) -> None:
        record = self.case_record(condition, case_id)
        if record is None:
            raise ValueError("A judge result requires a saved annotation result.")
        if record["judge_status"] != "pending":
            raise ValueError("A terminal judge result cannot be replaced.")
        if status == "completed":
            if scores is None or set(scores) != set(JUDGE_SCORE_FIELDS):
                raise ValueError("Completed judge results require the six approved numeric scores.")
            if any(type(score) is not int for score in scores.values()):
                raise ValueError("Judge scores must be integers.")
            if any(scores[field] < 0 or scores[field] > 2 for field in JUDGE_SCORE_FIELDS[:-1]):
                raise ValueError("Judge criterion scores must be between zero and two.")
            if not 0 <= scores["total_score"] <= 10:
                raise ValueError("The judge total score is outside its approved range.")
            stored_scores: dict[str, int] | None = {
                field: scores[field] for field in JUDGE_SCORE_FIELDS
            }
        else:
            if scores is not None:
                raise ValueError("Failed or unjudgeable cases cannot have judge scores.")
            stored_scores = None

        record["judge_status"] = status
        record["judge_scores"] = stored_scores
        self._write_json(self.checkpoint_path, self._state)

    def final_artifacts_exist(self) -> bool:
        return all(
            (self.output_dir / filename).is_file()
            for filename in FINAL_ARTIFACT_FILENAMES
        )

    def _has_any_final_artifact(self) -> bool:
        return any(
            (self.output_dir / filename).exists()
            for filename in FINAL_ARTIFACT_FILENAMES
        )

    def _validate_existing_final_artifacts(self) -> None:
        for filename in FINAL_ARTIFACT_FILENAMES:
            try:
                existing = json.loads(
                    (self.output_dir / filename).read_text(encoding="utf-8")
                )
            except (OSError, json.JSONDecodeError) as error:
                raise EvaluationCheckpointMismatch(
                    "An existing final evaluation artifact cannot be read."
                ) from error
            if (
                not isinstance(existing, dict)
                or existing.get("schema_version") != 1
                or existing.get("run_fingerprint") != self.fingerprint
            ):
                raise EvaluationCheckpointMismatch(
                    "Existing final artifacts belong to a different evaluation."
                )

    def _build_results_document(
        self,
        cases: dict[str, EvaluationCase],
        aggregate_scores: dict[Condition, PooledScores],
        projected_acoustic_inputs: dict[str, list[dict[str, object]]],
    ) -> tuple[dict[str, object], list[dict[str, object]]]:
        condition_state = self._state["conditions"]
        assert isinstance(condition_state, dict)
        result_conditions: dict[str, object] = {}
        shuffled_trials: list[dict[str, object]] = []
        for condition in CONDITIONS:
            condition_entry = condition_state[condition]
            assert isinstance(condition_entry, dict)
            saved_cases = condition_entry["cases"]
            assert isinstance(saved_cases, dict)
            result_cases: list[dict[str, object]] = []
            for case_id in self.case_ids:
                saved = saved_cases[case_id]
                assert isinstance(saved, dict)
                result_cases.append({
                    "case_id": case_id,
                    "execution_status": saved["execution_status"],
                    "transcript_reconstructed": saved["transcript_reconstructed"],
                    "reference_word_gaps": saved["reference_word_gaps"],
                    "predicted_word_gaps": saved["predicted_word_gaps"],
                    "segments": saved["segments"],
                    "deterministic_scores": saved["deterministic_scores"],
                    "judge_status": saved["judge_status"],
                    "judge_scores": saved["judge_scores"],
                    "failure_category": saved.get("failure_category"),
                })
                shuffled_trials.append({
                    "case_id": case_id,
                    "condition": condition,
                    "transcript": cases[case_id].transcript,
                    "acoustic_evidence": projected_acoustic_inputs[case_id],
                    "proposed_segments": saved["segments"],
                    "judgeable": saved["execution_status"] == "success"
                    and saved["transcript_reconstructed"],
                })
            result_conditions[condition] = {
                "aggregate_metrics": asdict(aggregate_scores[condition]),
                "cases": result_cases,
            }
        return ({
            "schema_version": 1,
            "run_fingerprint": self.fingerprint,
            "conditions": result_conditions,
        }, shuffled_trials)

    def _build_blinded_documents(
        self,
        shuffled_trials: list[dict[str, object]],
        shuffle: Callable[[list[dict[str, object]]], None] | None,
    ) -> tuple[dict[str, object], dict[str, object]]:
        if shuffle is None:
            secrets.SystemRandom().shuffle(shuffled_trials)
        else:
            shuffle(shuffled_trials)
        blinded_trials: list[dict[str, object]] = []
        condition_map: dict[str, object] = {}
        for index, source in enumerate(shuffled_trials, start=1):
            trial_id = f"trial-{index:03d}"
            judgeable = bool(source["judgeable"])
            blinded_trials.append({
                "trial_id": trial_id,
                "transcript": source["transcript"],
                "acoustic_evidence": source["acoustic_evidence"],
                "proposed_segments": source["proposed_segments"],
                "judgeable": judgeable,
                "human_scores": {field: None for field in HUMAN_SCORE_FIELDS}
                if judgeable else None,
                "human_rationale": None,
            })
            condition_map[trial_id] = {
                "case_id": source["case_id"],
                "condition": source["condition"],
            }
        ratings_document: dict[str, object] = {
            "schema_version": 1,
            "run_fingerprint": self.fingerprint,
            "instructions": (
                "Rate observable output only. Keep the condition blind; mark failed cases "
                "not judgeable and do not infer the annotation model's reasoning."
            ),
            "score_range": [0, 2],
            "criteria": HUMAN_RUBRIC,
            "trials": blinded_trials,
        }
        mapping_document: dict[str, object] = {
            "schema_version": 1,
            "run_fingerprint": self.fingerprint,
            "trials": condition_map,
        }
        return ratings_document, mapping_document

    def write_final_artifacts(
        self,
        *,
        cases: dict[str, EvaluationCase],
        aggregate_scores: dict[Condition, PooledScores],
        projected_acoustic_inputs: dict[str, list[dict[str, object]]],
        shuffle: Callable[[list[dict[str, object]]], None] | None = None,
    ) -> None:
        if not self.fully_complete():
            raise ValueError("Final artifacts require completed cases and judge statuses.")
        if self.final_artifacts_exist():
            self._validate_existing_final_artifacts()
            return
        if set(cases) != set(self.case_ids) or set(aggregate_scores) != set(CONDITIONS):
            raise ValueError("Final artifacts must cover the fixed cases and both conditions.")
        results_document, shuffled_trials = self._build_results_document(
            cases, aggregate_scores, projected_acoustic_inputs
        )
        ratings_document, mapping_document = self._build_blinded_documents(
            shuffled_trials, shuffle
        )
        self._write_json(self.output_dir / "results.json", results_document)
        self._write_json(self.output_dir / "human_ratings_blinded.json", ratings_document)
        self._write_json(self.output_dir / "condition_mapping.json", mapping_document)
