import asyncio
import json

import pytest

from evals.artifacts import (
    Condition,
    EvaluationArtifacts,
    EvaluationCheckpointMismatch,
    create_run_fingerprint,
)
from evals.data import EvaluationCase
from evals.scoring import CasePrediction, score_predictions


def _case() -> EvaluationCase:
    return EvaluationCase(
        case_id="case_synthetic_01",
        version=1,
        transcript="We talked.",
        word_tokens=["We", "talked"],
        acoustic_observations=[],
        reference_internal_boundaries=[],
        reference_segments=["We talked."],
    )


def _record_success(artifacts: EvaluationArtifacts, condition: Condition) -> None:
    case = _case()
    artifacts.record_annotation(
        condition,
        CasePrediction(
            case_id=case.case_id,
            reference_gaps=(),
            predicted_gaps=(),
            transcript_reconstructed=True,
        ),
        [case.transcript],
    )
    artifacts.record_judge(
        condition,
        case.case_id,
        status="completed",
        scores={
            "linguistic_correctness": 2,
            "principle_application": 2,
            "acoustic_compatibility": 2,
            "no_invented_evidence": 2,
            "transcript_preservation": 2,
            "total_score": 10,
        },
    )


def test_run_fingerprint_changes_for_data_prompt_endpoint_or_model_settings():
    def fingerprint(*, data=b"cases", examples=b"local examples", rules="rules",
                    rubric="rubric", model="model-a", endpoint="endpoint-a", settings=None):
        return create_run_fingerprint(
            dataset_bytes=data,
            examples_bytes=examples,
            prompt_rules=rules,
            judge_rubric=rubric,
            model_name=model,
            model_endpoint=endpoint,
            model_settings=settings or {"reasoning_effort": "none"},
        )

    baseline = fingerprint()

    assert len(baseline) == 64
    assert fingerprint(data=b"different cases") != baseline
    assert fingerprint(examples=b"different local examples") != baseline
    assert fingerprint(rules="changed rules") != baseline
    assert fingerprint(rubric="changed rubric") != baseline
    assert fingerprint(model="model-b") != baseline
    assert fingerprint(endpoint="endpoint-b") != baseline
    assert fingerprint(settings={"reasoning_effort": "high"}) != baseline
    assert "local examples" not in baseline
    assert "endpoint-a" not in baseline


def test_checkpoint_records_each_annotation_and_judge_atomically_and_resumes(tmp_path):
    condition = "baseline_zero_shot"
    case = _case()
    artifacts = EvaluationArtifacts(tmp_path, "a" * 64, [case.case_id])

    assert artifacts.pending_case_ids(condition) == [case.case_id]
    artifacts.record_annotation(
        condition,
        CasePrediction(case.case_id, (), (), transcript_reconstructed=True),
        [case.transcript],
    )
    assert artifacts.pending_case_ids(condition) == []
    assert artifacts.pending_judge_case_ids(condition) == [case.case_id]
    checkpoint = json.loads((tmp_path / "checkpoint.json").read_text(encoding="utf-8"))
    assert checkpoint["conditions"][condition]["cases"][case.case_id]["judge_status"] == "pending"
    assert not list(tmp_path.glob("*.tmp"))

    artifacts.record_judge(
        condition,
        case.case_id,
        status="completed",
        scores={
            "linguistic_correctness": 2,
            "principle_application": 2,
            "acoustic_compatibility": 2,
            "no_invented_evidence": 2,
            "transcript_preservation": 2,
            "total_score": 10,
        },
    )
    resumed = EvaluationArtifacts(tmp_path, "a" * 64, [case.case_id])
    assert resumed.pending_case_ids(condition) == []
    assert resumed.pending_judge_case_ids(condition) == []
    assert resumed.condition_complete(condition)


def test_failed_annotations_are_saved_as_unjudgeable_false_negative_cases(tmp_path):
    condition = "baseline_zero_shot"
    case = _case()
    artifacts = EvaluationArtifacts(tmp_path, "f" * 64, [case.case_id])

    artifacts.record_annotation(
        condition,
        CasePrediction(
            case.case_id,
            reference_gaps=(1,),
            predicted_gaps=(),
            transcript_reconstructed=False,
            execution_status="failed_request",
        ),
        None,
    )

    record = artifacts.case_record(condition, case.case_id)
    assert record is not None
    assert record["execution_status"] == "failed_request"
    assert record["deterministic_scores"]["false_negative"] == 1
    assert record["deterministic_scores"]["false_positive"] == 0
    assert record["judge_status"] == "not_judgeable"
    assert artifacts.condition_complete(condition)


def test_checkpoint_rejects_a_different_run_without_overwriting(tmp_path):
    condition = "baseline_zero_shot"
    case = _case()
    artifacts = EvaluationArtifacts(tmp_path, "a" * 64, [case.case_id])
    artifacts.record_annotation(
        condition,
        CasePrediction(case.case_id, (), (), transcript_reconstructed=True),
        [case.transcript],
    )
    before = (tmp_path / "checkpoint.json").read_bytes()

    with pytest.raises(EvaluationCheckpointMismatch):
        EvaluationArtifacts(tmp_path, "b" * 64, [case.case_id])

    assert (tmp_path / "checkpoint.json").read_bytes() == before


def test_task_resumes_saved_annotation_without_an_annotation_request(monkeypatch, tmp_path):
    from evals import runner
    from evals.data import load_cases

    case = load_cases()[0]
    condition = "baseline_zero_shot"
    artifacts = EvaluationArtifacts(tmp_path, "d" * 64, [case.case_id])
    reference_gaps = tuple(
        boundary.left_word_index for boundary in case.reference_internal_boundaries
    )
    artifacts.record_annotation(
        condition,
        CasePrediction(
            case.case_id,
            reference_gaps,
            (),
            transcript_reconstructed=True,
        ),
        [case.transcript],
    )
    monkeypatch.setenv("LLM_API_TOKEN", "synthetic-test-token")
    monkeypatch.setenv("LLM_API_GATEWAY", "https://example.invalid")
    monkeypatch.setenv("LLM_MODEL", "gpt-6-luna")

    def unexpected_request(*args, **kwargs):
        raise AssertionError("A saved annotation must not be requested again.")

    monkeypatch.setattr(runner, "suggest_as_units", unexpected_request)
    store = runner.ResultStore({case.case_id: case})
    task = runner._task(
        condition,
        store,
        (),
        True,
        ("synthetic-test-token", "https://example.invalid", "gpt-6-luna"),
        artifacts,
    )

    status = asyncio.run(task(case.case_id))

    assert status == "success"
    assert store.predictions[case.case_id].reference_gaps == reference_gaps
    assert artifacts.pending_judge_case_ids(condition) == [case.case_id]


def test_completed_judge_result_is_reused_without_another_judge_request(monkeypatch, tmp_path):
    from pydantic_evals.evaluators import EvaluatorContext

    from evals import runner
    from evals.data import load_cases

    case = load_cases()[0]
    condition = "candidate_three_shot"
    artifacts = EvaluationArtifacts(tmp_path, "e" * 64, [case.case_id])
    prediction = CasePrediction(
        case.case_id,
        tuple(boundary.left_word_index for boundary in case.reference_internal_boundaries),
        (),
        transcript_reconstructed=True,
    )
    artifacts.record_annotation(condition, prediction, [case.transcript])
    scores = {
        "linguistic_correctness": 2,
        "principle_application": 2,
        "acoustic_compatibility": 2,
        "no_invented_evidence": 2,
        "transcript_preservation": 2,
        "total_score": 10,
    }
    artifacts.record_judge(condition, case.case_id, status="completed", scores=scores)
    store = runner.ResultStore({case.case_id: case})
    store.segmented_outputs[case.case_id] = [case.transcript]
    evaluator = runner.LLMJudgeEvaluator(store, True, artifacts, condition)

    def unexpected_judge(*args, **kwargs):
        raise AssertionError("A completed judge result must not be requested again.")

    monkeypatch.setattr(runner, "judge_segmentation", unexpected_judge)
    context = EvaluatorContext(
        name=None,
        inputs=case.case_id,
        metadata=None,
        expected_output=None,
        output="success",
        duration=0,
        _span_tree=None,
        attributes={},
        metrics={},
    )

    result = asyncio.run(evaluator.evaluate(context))

    assert result == {"judge_completed": 1, **scores}
    assert store.judge_scores[case.case_id] == scores


def test_comparison_resumes_complete_checkpoint_without_repeating_mocked_calls(
    monkeypatch, tmp_path, synthetic_prompt_examples
):
    from app.agent import TextAnalysisResponse
    from evals import runner
    from evals.data import load_cases
    from evals.judge import JudgeAssessment

    fake_token = "synthetic-test-token"
    fake_endpoint = "https://example.invalid/v1"
    fake_model = "gpt-6-luna"
    monkeypatch.setenv("LLM_API_TOKEN", fake_token)
    monkeypatch.setenv("LLM_API_GATEWAY", fake_endpoint)
    monkeypatch.setenv("LLM_MODEL", fake_model)
    monkeypatch.setattr(runner, "_model_environment", lambda: (fake_token, fake_endpoint, fake_model))
    cases = load_cases()
    examples = synthetic_prompt_examples
    examples_file = tmp_path / "synthetic-prompt-examples.json"
    examples_file.write_bytes(b"synthetic test fixture fingerprint")
    monkeypatch.setattr(runner, "EXAMPLES_FILE", examples_file)
    annotation_calls = []
    judge_calls = []

    async def mock_annotation(request, *, prompt_examples=()):
        annotation_calls.append(bool(prompt_examples))
        return TextAnalysisResponse(
            transcript=request.transcript,
            segments=[request.transcript],
            boundary_positions=[],
            prosody_status="user_supplied",
        )

    async def mock_judge(*args, **kwargs):
        judge_calls.append(True)
        return JudgeAssessment(
            linguistic_correctness=2,
            principle_application=2,
            acoustic_compatibility=2,
            no_invented_evidence=2,
            transcript_preservation=2,
            rationale="Synthetic mocked rationale.",
        )

    monkeypatch.setattr(runner, "load_cases", lambda _path: cases)
    monkeypatch.setattr(runner, "load_prompt_examples", lambda: examples)
    monkeypatch.setattr(runner, "suggest_as_units", mock_annotation)
    monkeypatch.setattr(runner, "judge_segmentation", mock_judge)

    def run_once():
        return runner.run_primary_comparison(
            dataset_approved=True,
            scoring_method_approved=True,
            live_evaluation_approved=True,
            acoustic_adjustments_approved=True,
            failure_policy_approved=True,
            judge_rubric_approved=True,
            results_dir=tmp_path,
        )

    first = run_once()
    assert len(annotation_calls) == 30
    assert annotation_calls == [False] * 15 + [True] * 15
    assert len(judge_calls) == 30
    assert first[0].scores.case_count == first[1].scores.case_count == 15

    run_once()

    assert len(annotation_calls) == 30
    assert len(judge_calls) == 30
    for path in tmp_path.glob("*.json"):
        contents = path.read_text(encoding="utf-8")
        assert fake_token not in contents
        assert "Synthetic mocked rationale." not in contents
        for example in examples:
            assert example.transcript not in contents


def test_final_artifacts_separate_blinded_ratings_from_condition_key_and_omit_secrets(
    tmp_path,
):
    case = _case()
    conditions = ["baseline_zero_shot", "candidate_three_shot"]
    artifacts = EvaluationArtifacts(tmp_path, "c" * 64, [case.case_id])
    for condition in conditions:
        _record_success(artifacts, condition)
    aggregate_scores = {
        condition: score_predictions([
            CasePrediction(case.case_id, (), (), transcript_reconstructed=True)
        ])
        for condition in conditions
    }

    artifacts.write_final_artifacts(
        cases={case.case_id: case},
        aggregate_scores=aggregate_scores,
        projected_acoustic_inputs={case.case_id: []},
        shuffle=lambda trials: trials.reverse(),
    )

    results = json.loads((tmp_path / "results.json").read_text(encoding="utf-8"))
    ratings = json.loads(
        (tmp_path / "human_ratings_blinded.json").read_text(encoding="utf-8")
    )
    mapping = json.loads(
        (tmp_path / "condition_mapping.json").read_text(encoding="utf-8")
    )
    assert results["conditions"][conditions[0]]["aggregate_metrics"]["true_positive"] == 0
    assert len(results["conditions"][conditions[0]]["cases"]) == 1
    assert len(ratings["trials"]) == 2
    assert all("condition" not in trial and "case_id" not in trial for trial in ratings["trials"])
    assert all(trial["human_scores"]["linguistic_correctness"] is None for trial in ratings["trials"])
    assert all(trial["human_rationale"] is None for trial in ratings["trials"])
    assert len(mapping["trials"]) == 2
    assert {entry["condition"] for entry in mapping["trials"].values()} == set(conditions)
    assert mapping["trials"][ratings["trials"][0]["trial_id"]]["condition"] == conditions[1]
    for path in tmp_path.glob("*.json"):
        contents = path.read_text(encoding="utf-8")
        assert "local examples" not in contents
        assert "secret-token" not in contents
        assert "provider_payload" not in contents
        assert '"rationale":' not in contents
