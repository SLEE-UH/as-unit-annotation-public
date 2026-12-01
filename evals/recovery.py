"""Approval-gated recovery for only the original failed v2 three-shot cases."""

from __future__ import annotations

import asyncio
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any, cast

import logfire
from openai import APIError, APITimeoutError
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)

from app.agent import AnnotationUnavailable
from app.telemetry import configure_safe_telemetry
from evals.artifacts import EvaluationArtifacts
from evals.data import (
    EvaluationCase,
    load_cases,
    load_prompt_examples,
    render_prompt_examples,
)
from evals.judge import judge_segmentation
from evals.runner import (
    EvaluationApprovalRequired,
    ResultStore,
    _create_artifacts,
    _evaluation_paths,
    _model_environment,
    _request_case_annotation,
    acoustic_payload,
)
from evals.scoring import CasePrediction, score_predictions

RECOVERY_CASE_IDS = (
    "case_32", "case_38", "case_41", "case_45", "case_57", "case_63",
    "case_80", "case_87", "case_95", "case_97", "case_98",
)
FOLLOWUP_ANNOTATION_CASE_IDS = ("case_32", "case_38", "case_63", "case_80", "case_98")
FOLLOWUP_JUDGE_CASE_ID = "case_57"


def followup_targets(checkpoint: dict[str, object]) -> tuple[tuple[str, ...], str]:
    """Validate the sanitized recovery checkpoint and return only unfinished work."""
    saved = cast(dict[str, Any], checkpoint)
    try:
        conditions = saved["conditions"]
        candidate = conditions["candidate_three_shot"]
        cases = candidate["cases"]
    except (KeyError, TypeError) as error:
        raise ValueError("The saved recovery checkpoint is malformed.") from error
    if not isinstance(cases, dict) or set(cases) != set(RECOVERY_CASE_IDS):
        raise ValueError("The saved recovery checkpoint case set differs.")
    failures = tuple(
        case_id for case_id in RECOVERY_CASE_IDS
        if isinstance(cases[case_id], dict)
        and cases[case_id].get("execution_status") == "failed_request"
    )
    if failures != FOLLOWUP_ANNOTATION_CASE_IDS or any(
        cases[case_id].get("failure_category") != "provider_error"
        for case_id in failures
    ):
        raise ValueError("Follow-up requires the five remaining provider-error annotations.")
    judge_case = cases.get(FOLLOWUP_JUDGE_CASE_ID)
    if (
        not isinstance(judge_case, dict)
        or judge_case.get("execution_status") != "success"
        or judge_case.get("judge_status") != "failed_request"
        or not isinstance(judge_case.get("segments"), list)
    ):
        raise ValueError("Follow-up requires the incomplete case_57 judge evaluation.")
    successful_ids = {
        case_id for case_id in RECOVERY_CASE_IDS
        if isinstance(cases[case_id], dict)
        and cases[case_id].get("execution_status") == "success"
    }
    if successful_ids != set(RECOVERY_CASE_IDS) - set(FOLLOWUP_ANNOTATION_CASE_IDS):
        raise ValueError("The saved recovery success set differs.")
    return FOLLOWUP_ANNOTATION_CASE_IDS, FOLLOWUP_JUDGE_CASE_ID


def recover_remaining_failures(
    *,
    live_recovery_approved: bool,
    cloud_tracing_approved: bool,
) -> dict[str, object]:
    """Retry only five provider failures and the saved case_57 judge failure."""
    if not live_recovery_approved:
        raise EvaluationApprovalRequired("Live recovery requires explicit approval.")
    if not cloud_tracing_approved:
        raise EvaluationApprovalRequired("Cloud tracing requires explicit approval.")

    original_dir = Path(__file__).resolve().parent / "results" / "v2"
    original_results = original_dir / "results.json"
    original_document = json.loads(original_results.read_text(encoding="utf-8"))
    failed_candidate_case_ids(original_results)
    recovery_dir = original_dir / "recovery"
    saved_recovery = json.loads((recovery_dir / "checkpoint.json").read_text(encoding="utf-8"))
    annotation_ids, judge_case_id = followup_targets(saved_recovery)
    dataset_file, _ = _evaluation_paths(2, None)
    cases = load_cases(dataset_file)
    examples = load_prompt_examples()
    environment = _model_environment()
    followup_dir = original_dir / "recovery_followup"
    artifacts = _create_artifacts(
        cases,
        examples,
        environment,
        acoustic_adjustments_approved=True,
        cloud_tracing_approved=True,
        results_dir=followup_dir,
        dataset_file=dataset_file,
        dataset_version=2,
    )
    if artifacts.fingerprint != original_document.get("run_fingerprint"):
        raise ValueError("Follow-up inputs or settings differ from the original v2 run.")
    configure_safe_telemetry(send_to_cloud=True)

    case_by_id = {case.case_id: case for case in cases}
    store = ResultStore(case_by_id)
    prompt_examples = render_prompt_examples(examples)
    attempted_annotation_ids: list[str] = []
    attempted_judge_ids: list[str] = []
    for case_id in annotation_ids:
        saved = artifacts.case_record("candidate_three_shot", case_id)
        case = case_by_id[case_id]
        if saved is None:
            attempted_annotation_ids.append(case_id)
            prediction = asyncio.run(
                _request_case_annotation(
                    "candidate_three_shot", case, prompt_examples, True, store
                )
            )
            artifacts.record_annotation(
                "candidate_three_shot",
                prediction,
                store.segmented_outputs.get(case_id),
                store.failure_categories.get(case_id),
            )
            saved = artifacts.case_record("candidate_three_shot", case_id)
        if saved is not None and saved.get("judge_status") == "pending":
            segments = saved.get("segments")
            if (
                saved.get("execution_status") == "success"
                and saved.get("transcript_reconstructed") is True
                and isinstance(segments, list)
            ):
                _run_followup_judge(case, segments, artifacts)
                attempted_judge_ids.append(case_id)

    saved_case_57 = saved_recovery["conditions"]["candidate_three_shot"]["cases"][judge_case_id]
    saved_case_57_followup = artifacts.case_record("candidate_three_shot", judge_case_id)
    if saved_case_57_followup is None:
        saved_prediction = CasePrediction(
            case_id=judge_case_id,
            reference_gaps=tuple(saved_case_57["reference_word_gaps"]),
            predicted_gaps=tuple(saved_case_57["predicted_word_gaps"]),
            transcript_reconstructed=bool(saved_case_57["transcript_reconstructed"]),
            execution_status="success",
        )
        artifacts.record_annotation(
            "candidate_three_shot", saved_prediction, saved_case_57["segments"]
        )
        saved_case_57_followup = artifacts.case_record("candidate_three_shot", judge_case_id)
    if _run_saved_followup_judge(
            case_by_id[judge_case_id],
            saved_case_57_followup,
            artifacts,
    ):
        attempted_judge_ids.append(judge_case_id)

    result: dict[str, object] = {
        "schema_version": 1,
        "source_run_fingerprint": original_document["run_fingerprint"],
        "source_recovery_checkpoint": "recovery/checkpoint.json",
        "annotation_case_ids_attempted": attempted_annotation_ids,
        "judge_case_ids_attempted": attempted_judge_ids,
        "recovery_cases": {
            case_id: artifacts.case_record("candidate_three_shot", case_id)
            for case_id in (*annotation_ids, judge_case_id)
        },
        "logfire_flush_succeeded": logfire.force_flush(timeout_millis=10_000),
    }
    EvaluationArtifacts._write_json(followup_dir / "recovery_results.json", result)
    return result


def _run_followup_judge(
    case: EvaluationCase,
    segments: list[str],
    artifacts: EvaluationArtifacts,
) -> None:
    try:
        assessment = asyncio.run(judge_segmentation(
            case.transcript,
            acoustic_payload(case.acoustic_observations, approval_recorded=True),
            segments,
            live_evaluation_approved=True,
            judge_rubric_approved=True,
        ))
        scores = {
            "linguistic_correctness": assessment.linguistic_correctness,
            "principle_application": assessment.principle_application,
            "acoustic_compatibility": assessment.acoustic_compatibility,
            "no_invented_evidence": assessment.no_invented_evidence,
            "transcript_preservation": assessment.transcript_preservation,
            "total_score": assessment.total_score,
        }
        artifacts.record_judge("candidate_three_shot", case.case_id, status="completed", scores=scores)
    except (
        APIError,
        APITimeoutError,
        AnnotationUnavailable,
        ModelAPIError,
        ModelTimeoutError,
        OSError,
        RuntimeError,
        TimeoutError,
        UnexpectedModelBehavior,
        UsageLimitExceeded,
        UserError,
        ValueError,
    ):
        artifacts.record_judge("candidate_three_shot", case.case_id, status="failed_request", scores=None)


def _run_saved_followup_judge(
    case: EvaluationCase,
    saved: dict[str, object] | None,
    artifacts: EvaluationArtifacts,
) -> bool:
    if (
        saved is None
        or saved.get("judge_status") != "pending"
        or saved.get("execution_status") != "success"
    ):
        return False
    segments = saved.get("segments")
    if not isinstance(segments, list):
        return False
    _run_followup_judge(case, segments, artifacts)
    return True


def failed_candidate_case_ids(results_file: Path) -> tuple[str, ...]:
    """Validate that the published failure set still matches the approved recovery set."""
    document = json.loads(results_file.read_text(encoding="utf-8"))
    condition = document.get("conditions", {}).get("candidate_three_shot", {})
    cases = condition.get("cases", [])
    observed = tuple(
        case["case_id"] for case in cases
        if case.get("execution_status") == "failed_request"
    )
    if set(observed) != set(RECOVERY_CASE_IDS) or len(observed) != len(RECOVERY_CASE_IDS):
        raise ValueError("Recovery requires the original failed three-shot case set.")
    return RECOVERY_CASE_IDS


def _updated_metrics(
    cases: list, original_document: dict, artifacts: EvaluationArtifacts
) -> tuple[dict[str, object], int, dict[str, float | None]]:
    original_cases = original_document["conditions"]["candidate_three_shot"]["cases"]
    original_by_id = {item["case_id"]: item for item in original_cases}
    merged: list[CasePrediction] = []
    judge_records: list[dict[str, int]] = []
    judge_fields = (
        "acoustic_compatibility", "linguistic_correctness", "no_invented_evidence",
        "principle_application", "transcript_preservation", "total_score",
    )
    for case in cases:
        case_id = case.case_id
        recovered = artifacts.case_record("candidate_three_shot", case_id)
        source = cast(dict[str, Any], recovered or original_by_id[case_id])
        merged.append(CasePrediction(
            case_id=case_id,
            reference_gaps=tuple(source["reference_word_gaps"]),
            predicted_gaps=tuple(source["predicted_word_gaps"]),
            transcript_reconstructed=bool(source["transcript_reconstructed"]),
            execution_status=source["execution_status"],
        ))
        scores = source.get("judge_scores")
        if isinstance(scores, dict) and all(type(scores.get(field)) is int for field in judge_fields):
            judge_records.append(cast(dict[str, int], scores))
    means: dict[str, float | None] = {field: None for field in judge_fields}
    if judge_records:
        means = {
            field: sum(scores[field] for scores in judge_records) / len(judge_records)
            for field in judge_fields
        }
    return asdict(score_predictions(merged)), len(judge_records), means


def recover_three_shot_failures(
    *,
    live_recovery_approved: bool,
    cloud_tracing_approved: bool,
) -> dict[str, object]:
    """Retry only the fixed failure set and write results under results/v2/recovery."""
    if not live_recovery_approved:
        raise EvaluationApprovalRequired("Live recovery requires explicit approval.")
    if not cloud_tracing_approved:
        raise EvaluationApprovalRequired("Cloud tracing requires explicit approval.")

    original_dir = Path(__file__).resolve().parent / "results" / "v2"
    original_results = original_dir / "results.json"
    case_ids = failed_candidate_case_ids(original_results)
    dataset_file, _ = _evaluation_paths(2, None)
    cases = load_cases(dataset_file)
    examples = load_prompt_examples()
    environment = _model_environment()
    recovery_dir = original_dir / "recovery"
    artifacts = _create_artifacts(
        cases,
        examples,
        environment,
        acoustic_adjustments_approved=True,
        cloud_tracing_approved=True,
        results_dir=recovery_dir,
        dataset_file=dataset_file,
        dataset_version=2,
    )
    original_document = json.loads(original_results.read_text(encoding="utf-8"))
    if artifacts.fingerprint != original_document.get("run_fingerprint"):
        raise ValueError("Recovery inputs or settings differ from the original v2 run.")
    configure_safe_telemetry(send_to_cloud=True)

    case_by_id = {case.case_id: case for case in cases}
    store = ResultStore(case_by_id)
    prompt_examples = render_prompt_examples(examples)
    attempted_ids: list[str] = []
    for case_id in case_ids:
        saved = artifacts.case_record("candidate_three_shot", case_id)
        if saved is not None:
            if saved.get("execution_status") == "success":
                continue
            raise ValueError("A prior recovery attempt is terminal; use its saved result.")
        case = case_by_id[case_id]
        attempted_ids.append(case_id)
        prediction = asyncio.run(
            _request_case_annotation(
                "candidate_three_shot", case, prompt_examples, True, store
            )
        )
        artifacts.record_annotation(
            "candidate_three_shot",
            prediction,
            store.segmented_outputs.get(case_id),
            store.failure_categories.get(case_id),
        )
        if prediction.execution_status == "success":
            try:
                assessment = asyncio.run(judge_segmentation(
                    case.transcript,
                    acoustic_payload(case.acoustic_observations, approval_recorded=True),
                    store.segmented_outputs[case_id],
                    live_evaluation_approved=True,
                    judge_rubric_approved=True,
                ))
                scores = {
                    "linguistic_correctness": assessment.linguistic_correctness,
                    "principle_application": assessment.principle_application,
                    "acoustic_compatibility": assessment.acoustic_compatibility,
                    "no_invented_evidence": assessment.no_invented_evidence,
                    "transcript_preservation": assessment.transcript_preservation,
                    "total_score": assessment.total_score,
                }
                artifacts.record_judge(
                    "candidate_three_shot", case_id, status="completed", scores=scores
                )
            except (
                OSError, RuntimeError, TimeoutError, ValueError,
            ):
                artifacts.record_judge(
                    "candidate_three_shot", case_id, status="failed_request", scores=None
                )

    metrics, judge_count, judge_means = _updated_metrics(cases, original_document, artifacts)
    recovery_results: dict[str, object] = {
        "schema_version": 1,
        "source_run_fingerprint": original_document["run_fingerprint"],
        "recovered_case_ids": list(case_ids),
        "annotation_cases_attempted": len(attempted_ids),
        "updated_candidate_metrics": metrics,
        "updated_judge_completed_count": judge_count,
        "updated_judge_mean_scores": judge_means,
        "recovery_cases": {
            case_id: artifacts.case_record("candidate_three_shot", case_id)
            for case_id in case_ids
        },
        "logfire_flush_succeeded": logfire.force_flush(timeout_millis=10_000),
    }
    EvaluationArtifacts._write_json(recovery_dir / "recovery_results.json", recovery_results)
    return recovery_results
