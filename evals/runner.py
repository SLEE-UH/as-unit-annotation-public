"""Approval-gated, fixed-set Pydantic Evals runner for the two prompt conditions."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, cast

from openai import APIError, APITimeoutError
from pydantic_ai.exceptions import (
    ModelAPIError,
    ModelTimeoutError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
    UserError,
)
from pydantic_evals import Case, Dataset
from pydantic_evals.evaluators import Evaluator, EvaluatorContext

from app.agent import (
    ANNOTATION_TIMEOUT,
    AS_UNIT_RULES,
    AnnotationFailed,
    AnnotationInvalid,
    AnnotationTimedOut,
    AnnotationUnavailable,
    TextAnalysisRequest,
    TextAnalysisResponse,
    suggest_as_units,
)
from app.prosody import MIN_INTERVAL_SECONDS
from app.rules import boundary_offsets
from app.telemetry import configure_safe_telemetry
from evals.artifacts import (
    CONDITIONS,
    EvaluationArtifacts,
    create_run_fingerprint,
)
from evals.data import (
    CASES_FILE,
    CASES_V2_FILE,
    EXAMPLES_FILE,
    AcousticObservation,
    EvaluationCase,
    PromptExample,
    audit_artifacts,
    load_cases,
    load_prompt_examples,
    render_prompt_examples,
)
from evals.judge import JUDGE_INSTRUCTIONS, judge_segmentation
from evals.scoring import (
    CasePrediction,
    PooledScores,
    lexical_spans,
    map_offsets_to_word_gaps,
    score_predictions,
)

Condition = Literal["baseline_zero_shot", "candidate_three_shot"]
DatasetVersion = Literal[1, 2]
EXPECTED_MODEL_NAME = "GPT-6 Luna"
DEFAULT_RESULTS_DIR = Path(__file__).resolve().parent / "results" / "v1"
RESULTS_DIR = DEFAULT_RESULTS_DIR.parent


class EvaluationApprovalRequired(RuntimeError):
    """The requested run lacks one or more explicit user approvals."""


def _evaluation_paths(
    dataset_version: DatasetVersion,
    results_dir: Path | None,
) -> tuple[Path, Path]:
    if type(dataset_version) is not int or dataset_version not in (1, 2):
        raise ValueError("Dataset version must be 1 or 2.")
    dataset_file = {1: CASES_FILE, 2: CASES_V2_FILE}[dataset_version]
    default_results = RESULTS_DIR / f"v{dataset_version}"
    selected_results = results_dir if results_dir is not None else default_results
    if dataset_version == 2 and selected_results.resolve() == DEFAULT_RESULTS_DIR.resolve():
        raise ValueError("Version 2 results must be isolated from evals/results/v1.")
    return dataset_file, selected_results


@dataclass
class ResultStore:
    cases: dict[str, EvaluationCase]
    predictions: dict[str, CasePrediction] = field(default_factory=dict)
    segmented_outputs: dict[str, list[str]] = field(default_factory=dict)
    judge_scores: dict[str, dict[str, int]] = field(default_factory=dict)
    judge_failures: set[str] = field(default_factory=set)
    failure_categories: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class ConditionResult:
    condition: Condition
    scores: PooledScores
    predictions: tuple[CasePrediction, ...]
    segmented_outputs: dict[str, tuple[str, ...]]
    judge_scores: dict[str, dict[str, int]]
    judge_failures: tuple[str, ...]


@dataclass
class BoundaryMetricsEvaluator(Evaluator[str, str]):
    """Score metrics from private in-memory records; eval traces contain IDs/scores."""

    result_store: ResultStore

    def evaluate(self, ctx: EvaluatorContext[str, str]) -> dict[str, int | float]:
        prediction = self.result_store.predictions[ctx.inputs]
        reference = set(prediction.reference_gaps)
        predicted = (
            set(prediction.predicted_gaps)
            if prediction.execution_status == "success" and prediction.transcript_reconstructed
            else set()
        )
        return {
            "true_positive": len(reference & predicted),
            "false_positive": len(predicted - reference),
            "false_negative": len(reference - predicted),
            "exact_segmentation": float(
                prediction.execution_status == "success"
                and prediction.transcript_reconstructed
                and predicted == reference
            ),
            "exact_transcript_reconstruction": float(
                prediction.execution_status == "success"
                and prediction.transcript_reconstructed
            ),
        }


@dataclass
class LLMJudgeEvaluator(Evaluator[str, str]):
    """Run the approved rubric separately; return numeric scores only to Evals."""

    result_store: ResultStore
    acoustic_adjustments_approved: bool
    artifacts: EvaluationArtifacts | None = None
    condition: Condition = "baseline_zero_shot"

    async def evaluate(self, ctx: EvaluatorContext[str, str]) -> dict[str, int]:
        case_id = ctx.inputs
        if ctx.output != "success" or case_id not in self.result_store.segmented_outputs:
            return {"judge_completed": 0}
        saved_record = (
            self.artifacts.case_record(self.condition, case_id)
            if self.artifacts is not None else None
        )
        if saved_record is not None and saved_record["judge_status"] != "pending":
            scores = saved_record["judge_scores"]
            if saved_record["judge_status"] == "completed" and isinstance(scores, dict):
                self.result_store.judge_scores[case_id] = scores
                return {"judge_completed": 1, **scores}
            return {"judge_completed": 0}
        case = self.result_store.cases[case_id]
        cue_payload = acoustic_payload(
            case.acoustic_observations,
            approval_recorded=self.acoustic_adjustments_approved,
        )
        try:
            assessment = await judge_segmentation(
                case.transcript,
                cue_payload,
                self.result_store.segmented_outputs[case_id],
                live_evaluation_approved=True,
                judge_rubric_approved=True,
            )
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
            self.result_store.judge_failures.add(case_id)
            if self.artifacts is not None:
                self.artifacts.record_judge(
                    self.condition, case_id, status="failed_request", scores=None
                )
            return {"judge_completed": 0}
        scores = {
            "linguistic_correctness": assessment.linguistic_correctness,
            "principle_application": assessment.principle_application,
            "acoustic_compatibility": assessment.acoustic_compatibility,
            "no_invented_evidence": assessment.no_invented_evidence,
            "transcript_preservation": assessment.transcript_preservation,
            "total_score": assessment.total_score,
        }
        self.result_store.judge_scores[case_id] = scores
        if self.artifacts is not None:
            self.artifacts.record_judge(
                self.condition, case_id, status="completed", scores=scores
            )
        return {
            "judge_completed": 1,
            **scores,
        }


def build_pydantic_dataset(
    cases: list[EvaluationCase],
    result_store: ResultStore,
    *,
    acoustic_adjustments_approved: bool,
    artifacts: EvaluationArtifacts | None = None,
    condition: Condition = "baseline_zero_shot",
) -> Dataset[str, str, None]:
    """Keep transcript, cues, and gold boundaries out of Pydantic Evals span fields."""
    eval_cases = [Case(name=case.case_id, inputs=case.case_id) for case in cases]
    return Dataset(
        name="as_unit_annotation_v1",
        cases=eval_cases,
        evaluators=[
            BoundaryMetricsEvaluator(result_store),
            LLMJudgeEvaluator(
                result_store, acoustic_adjustments_approved, artifacts, condition
            ),
        ],
    )


def acoustic_payload(
    observations: list[AcousticObservation], *, approval_recorded: bool
) -> str:
    """Apply the proposed extractor-compatible input policy after explicit approval.

    The source observations in the case file are preserved. Terminal observations are
    omitted because production cues require an adjacent word pair. Pause durations
    below 100 ms become unavailable while their supplied pitch direction is retained.
    """
    if not approval_recorded:
        raise EvaluationApprovalRequired(
            "Acoustic input adjustments require approval before evaluation."
        )
    payload = [
        {
            "word_pair": [cue.left_word, cue.right_word],
            "pause_duration_ms": (
                cue.pause_duration_ms
                if cue.pause_duration_ms is not None
                and cue.pause_duration_ms >= MIN_INTERVAL_SECONDS * 1_000
                else None
            ),
            "pitch_direction": cue.pitch_direction,
        }
        for cue in observations
        if cue.representable_as_internal_word_pair
    ]
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _reference_gaps(case: EvaluationCase) -> tuple[int, ...]:
    return tuple(sorted(pair.left_word_index for pair in case.reference_internal_boundaries))


def _record_invalid(case: EvaluationCase, status: Literal["invalid_output", "failed_request"]):
    return CasePrediction(
        case_id=case.case_id,
        reference_gaps=_reference_gaps(case),
        predicted_gaps=(),
        transcript_reconstructed=False,
        execution_status=status,
    )


def _record_response(case: EvaluationCase, response: TextAnalysisResponse) -> CasePrediction:
    try:
        offsets = boundary_offsets(case.transcript, response.segments)
        gaps = map_offsets_to_word_gaps(
            case.transcript, lexical_spans(case.transcript), offsets
        )
    except ValueError:
        return _record_invalid(case, "invalid_output")
    return CasePrediction(
        case_id=case.case_id,
        reference_gaps=_reference_gaps(case),
        predicted_gaps=gaps,
        transcript_reconstructed=True,
    )


def _task(
    condition: Condition,
    result_store: ResultStore,
    prompt_examples: tuple[str, ...],
    acoustic_adjustments_approved: bool,
    environment_snapshot: tuple[str, str, str],
    artifacts: EvaluationArtifacts | None = None,
):
    async def run_case(case_id: str) -> str:
        case = result_store.cases[case_id]
        if tuple(os.environ.get(key, "") for key in (
            "LLM_API_TOKEN", "LLM_API_GATEWAY", "LLM_MODEL"
        )) != environment_snapshot:
            raise EvaluationApprovalRequired("Model configuration changed during the run.")
        if artifacts is not None:
            restored = _restore_saved_case(condition, case_id, result_store, artifacts)
            if restored is not None:
                return restored
        prediction = await _request_case_annotation(
            condition,
            case,
            prompt_examples,
            acoustic_adjustments_approved,
            result_store,
        )
        result_store.predictions[case_id] = prediction
        if artifacts is not None:
            artifacts.record_annotation(
                condition,
                prediction,
                result_store.segmented_outputs.get(case_id),
                result_store.failure_categories.get(case_id),
            )
        return prediction.execution_status

    return run_case


def _restore_saved_case(
    condition: Condition,
    case_id: str,
    result_store: ResultStore,
    artifacts: EvaluationArtifacts,
) -> str | None:
    saved = artifacts.case_record(condition, case_id)
    if saved is None:
        return None
    prediction = CasePrediction(
        case_id=case_id,
        reference_gaps=tuple(cast(list[int], saved["reference_word_gaps"])),
        predicted_gaps=tuple(cast(list[int], saved["predicted_word_gaps"])),
        transcript_reconstructed=bool(saved["transcript_reconstructed"]),
        execution_status=cast(
            Literal["success", "invalid_output", "failed_request"],
            saved["execution_status"],
        ),
    )
    result_store.predictions[case_id] = prediction
    segments = saved["segments"]
    if isinstance(segments, list):
        result_store.segmented_outputs[case_id] = segments
    judge_scores = saved["judge_scores"]
    if saved["judge_status"] == "completed" and isinstance(judge_scores, dict):
        result_store.judge_scores[case_id] = judge_scores
    elif saved["judge_status"] == "failed_request":
        result_store.judge_failures.add(case_id)
    return prediction.execution_status


async def _request_case_annotation(
    condition: Condition,
    case: EvaluationCase,
    prompt_examples: tuple[str, ...],
    acoustic_adjustments_approved: bool,
    result_store: ResultStore,
) -> CasePrediction:
    try:
        response = await suggest_as_units(
            TextAnalysisRequest(
                transcript=case.transcript,
                prosodic_cues=acoustic_payload(
                    case.acoustic_observations,
                    approval_recorded=acoustic_adjustments_approved,
                ),
            ),
            prompt_examples=(prompt_examples if condition == "candidate_three_shot" else ()),
        )
        prediction = _record_response(case, response)
        if prediction.execution_status == "success":
            result_store.segmented_outputs[case.case_id] = response.segments
    except AnnotationInvalid:
        prediction = _record_invalid(case, "invalid_output")
        result_store.failure_categories[case.case_id] = "output_validation"
    except AnnotationTimedOut:
        prediction = _record_invalid(case, "failed_request")
        result_store.failure_categories[case.case_id] = "timeout"
    except AnnotationFailed as error:
        prediction = _record_invalid(case, "failed_request")
        result_store.failure_categories[case.case_id] = error.category
    except AnnotationUnavailable:
        prediction = _record_invalid(case, "failed_request")
        result_store.failure_categories[case.case_id] = "provider_error"
    except (OSError, RuntimeError, ValueError):
        # Keep provider/library exception messages out of case outputs and traces.
        prediction = _record_invalid(case, "failed_request")
        result_store.failure_categories[case.case_id] = "provider_error"
    return prediction


def _model_environment() -> tuple[str, str, str]:
    values = tuple(os.environ.get(key, "") for key in (
        "LLM_API_TOKEN", "LLM_API_GATEWAY", "LLM_MODEL"
    ))
    if not all(value.strip() for value in values):
        raise EvaluationApprovalRequired("LLM model configuration is unavailable.")
    normalized_name = values[2].replace("-", "").replace(" ", "").casefold()
    expected_name = EXPECTED_MODEL_NAME.replace("-", "").replace(" ", "").casefold()
    if normalized_name != expected_name:
        raise EvaluationApprovalRequired("LLM_MODEL must identify GPT-6 Luna.")
    return cast(tuple[str, str, str], values)


def _validate_run_approvals(
    *,
    dataset_approved: bool,
    scoring_method_approved: bool,
    live_evaluation_approved: bool,
    acoustic_adjustments_approved: bool,
    failure_policy_approved: bool,
    judge_rubric_approved: bool,
) -> None:
    if not all((
        dataset_approved,
        scoring_method_approved,
        live_evaluation_approved,
        acoustic_adjustments_approved,
        failure_policy_approved,
        judge_rubric_approved,
    )):
        raise EvaluationApprovalRequired(
            "Dataset, scoring method, acoustic policy, failure policy, judge rubric, "
            "and live evaluation must be approved first."
        )


def _create_artifacts(
    cases: list[EvaluationCase],
    examples: list[PromptExample],
    environment_snapshot: tuple[str, str, str],
    *,
    acoustic_adjustments_approved: bool,
    cloud_tracing_approved: bool,
    results_dir: Path,
    dataset_file: Path = CASES_FILE,
    dataset_version: DatasetVersion = 1,
) -> EvaluationArtifacts:
    audit = audit_artifacts(cases, examples)
    expected_case_count = {1: 15, 2: 100}[dataset_version]
    if (len(cases) != expected_case_count or len(examples) != 3
            or audit.overlapping_transcripts):
        raise ValueError(
            f"The fixed v{dataset_version} evaluation artifacts do not pass their audit."
        )
    if cloud_tracing_approved and (
        os.environ.get("LOGFIRE_SEND_TO_CLOUD", "").casefold() != "true"
        or not os.environ.get("LOGFIRE_TOKEN", "").strip()
    ):
        raise EvaluationApprovalRequired(
            "Cloud tracing requires LOGFIRE_SEND_TO_CLOUD=true and a configured token."
        )
    fingerprint = create_run_fingerprint(
        dataset_bytes=dataset_file.read_bytes(),
        examples_bytes=EXAMPLES_FILE.read_bytes(),
        prompt_rules="\n\n".join((AS_UNIT_RULES, *render_prompt_examples(examples))),
        judge_rubric=JUDGE_INSTRUCTIONS,
        model_name=environment_snapshot[2],
        model_endpoint=environment_snapshot[1],
        model_settings={
            "reasoning_effort": "none",
            "temperature": None,
            "agent_retries": 1,
            "request_limit": 2,
            "timeout_seconds": ANNOTATION_TIMEOUT,
            "concurrency": 1,
            "repeat": 1,
            "acoustic_adjustments_approved": acoustic_adjustments_approved,
            "minimum_pause_ms": MIN_INTERVAL_SECONDS * 1_000,
        },
    )
    return EvaluationArtifacts(results_dir, fingerprint, [case.case_id for case in cases])


def _run_condition(
    condition: Condition,
    cases: list[EvaluationCase],
    rendered_examples: tuple[str, ...],
    acoustic_adjustments_approved: bool,
    environment_snapshot: tuple[str, str, str],
    artifacts: EvaluationArtifacts,
) -> ConditionResult:
    store = ResultStore({case.case_id: case for case in cases})
    work_case_ids = artifacts.pending_work_case_ids(condition)
    work_cases = [case for case in cases if case.case_id in work_case_ids]
    if work_cases:
        dataset = build_pydantic_dataset(
            work_cases,
            store,
            acoustic_adjustments_approved=acoustic_adjustments_approved,
            artifacts=artifacts,
            condition=condition,
        )
        outputs = dataset.evaluate_sync(
            _task(
                condition,
                store,
                rendered_examples,
                acoustic_adjustments_approved,
                environment_snapshot,
                artifacts,
            ),
            name=condition,
            max_concurrency=1,
            repeat=1,
            metadata={"condition": condition},
        )
        outputs.print(include_input=True, include_output=True, include_durations=False)
    for case in cases:
        if _restore_saved_case(condition, case.case_id, store, artifacts) is None:
            raise RuntimeError("The checkpoint is missing a completed evaluation case.")
    if not artifacts.condition_complete(condition):
        raise RuntimeError("The condition still has pending annotation or judge work.")
    ordered = tuple(store.predictions[case.case_id] for case in cases)
    return ConditionResult(
        condition=condition,
        scores=score_predictions(list(ordered)),
        predictions=ordered,
        segmented_outputs={
            case_id: tuple(segments)
            for case_id, segments in store.segmented_outputs.items()
        },
        judge_scores=dict(store.judge_scores),
        judge_failures=tuple(sorted(store.judge_failures)),
    )


def run_primary_comparison(
    *,
    dataset_approved: bool,
    scoring_method_approved: bool,
    live_evaluation_approved: bool,
    acoustic_adjustments_approved: bool,
    failure_policy_approved: bool,
    judge_rubric_approved: bool,
    cloud_tracing_approved: bool = False,
    dataset_version: DatasetVersion = 1,
    results_dir: Path | None = None,
) -> tuple[ConditionResult, ConditionResult]:
    """Run or resume the selected fixed dataset comparison and save local artifacts."""
    _validate_run_approvals(
        dataset_approved=dataset_approved,
        scoring_method_approved=scoring_method_approved,
        live_evaluation_approved=live_evaluation_approved,
        acoustic_adjustments_approved=acoustic_adjustments_approved,
        failure_policy_approved=failure_policy_approved,
        judge_rubric_approved=judge_rubric_approved,
    )
    dataset_file, selected_results_dir = _evaluation_paths(dataset_version, results_dir)
    environment_snapshot = _model_environment()
    cases = load_cases(dataset_file)
    examples = load_prompt_examples()
    artifacts = _create_artifacts(
        cases,
        examples,
        environment_snapshot,
        acoustic_adjustments_approved=acoustic_adjustments_approved,
        cloud_tracing_approved=cloud_tracing_approved,
        results_dir=selected_results_dir,
        dataset_file=dataset_file,
        dataset_version=dataset_version,
    )
    rendered_examples = render_prompt_examples(examples)
    if cloud_tracing_approved:
        configure_safe_telemetry(send_to_cloud=True)
    results = [
        _run_condition(
            condition,
            cases,
            rendered_examples,
            acoustic_adjustments_approved,
            environment_snapshot,
            artifacts,
        )
        for condition in CONDITIONS
    ]
    case_by_id = {case.case_id: case for case in cases}
    projected_inputs = {
        case.case_id: json.loads(acoustic_payload(
            case.acoustic_observations,
            approval_recorded=acoustic_adjustments_approved,
        ))
        for case in cases
    }
    artifacts.write_final_artifacts(
        cases=case_by_id,
        aggregate_scores={result.condition: result.scores for result in results},
        projected_acoustic_inputs=projected_inputs,
    )
    return results[0], results[1]


def main() -> None:
    raise SystemExit(
        "Live evaluation is approval-gated. Call run_primary_comparison only after "
        "the dataset, adjustments, failure policy, rubric, and live run are approved."
    )


if __name__ == "__main__":
    main()
