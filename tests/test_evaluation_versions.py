from __future__ import annotations

from unittest.mock import Mock

import pytest


def test_runner_selects_versioned_dataset_and_isolated_result_directory():
    from evals import runner
    from evals.data import CASES_FILE, CASES_V2_FILE

    assert runner._evaluation_paths(1, None) == (CASES_FILE, runner.DEFAULT_RESULTS_DIR)
    assert runner._evaluation_paths(2, None) == (
        CASES_V2_FILE,
        CASES_V2_FILE.parent.parent / "results" / "v2",
    )
    with pytest.raises(ValueError, match="isolated"):
        runner._evaluation_paths(2, runner.DEFAULT_RESULTS_DIR)


def test_v2_artifact_fingerprint_uses_v2_dataset_bytes(
    monkeypatch, tmp_path, synthetic_prompt_examples
):
    from evals import runner
    from evals.artifacts import EvaluationCheckpointMismatch
    from evals.data import CASES_V2_FILE, load_cases
    from evals.scoring import CasePrediction

    environment = ("synthetic-token", "https://example.invalid/v1", "gpt-6-luna")
    cases = load_cases(CASES_V2_FILE)
    examples = synthetic_prompt_examples
    examples_file = tmp_path / "synthetic-prompt-examples.json"
    examples_file.write_bytes(b"synthetic test fixture fingerprint")
    monkeypatch.setattr(runner, "EXAMPLES_FILE", examples_file)
    artifacts = runner._create_artifacts(
        cases,
        examples,
        environment,
        acoustic_adjustments_approved=True,
        cloud_tracing_approved=False,
        results_dir=tmp_path / "v2",
        dataset_file=CASES_V2_FILE,
        dataset_version=2,
    )

    assert artifacts.case_ids == tuple(case.case_id for case in cases)
    assert len(artifacts.case_ids) == 100
    assert artifacts.output_dir == tmp_path / "v2"
    first_case = cases[0]
    artifacts.record_annotation(
        "baseline_zero_shot",
        CasePrediction(first_case.case_id, (), (), transcript_reconstructed=True),
        [first_case.transcript],
    )
    resumed = runner._create_artifacts(
        cases,
        examples,
        environment,
        acoustic_adjustments_approved=True,
        cloud_tracing_approved=False,
        results_dir=tmp_path / "v2",
        dataset_file=CASES_V2_FILE,
        dataset_version=2,
    )
    assert resumed.pending_case_ids("baseline_zero_shot") == [
        case.case_id for case in cases[1:]
    ]
    checkpoint_before_mismatch = (tmp_path / "v2" / "checkpoint.json").read_bytes()
    with pytest.raises(EvaluationCheckpointMismatch):
        runner.EvaluationArtifacts(
            artifacts.output_dir,
            "0" * 64,
            [case.case_id for case in cases],
        )
    assert (tmp_path / "v2" / "checkpoint.json").read_bytes() == checkpoint_before_mismatch


def test_shared_prompt_clarifies_syntax_and_prosodic_ambiguity_without_losing_rules():
    from app.agent import AS_UNIT_RULES, build_as_unit_instructions

    clarification = (
        "Prioritize syntactic structure when identifying AS-unit boundaries. "
        "An AS-unit consists of an independent clause or a subclausal unit, "
        "together with any associated subordinate clause(s). Use prosodic "
        "evidence to resolve structural ambiguity in accordance with the "
        "AS-unit annotation guidelines. Do not insert boundaries solely "
        "because of long pauses or pitch changes."
    )
    shared = build_as_unit_instructions()
    normalized_shared = " ".join(shared.split())
    three_shot = build_as_unit_instructions(("approved example",))

    assert clarification in normalized_shared
    assert three_shot.startswith(shared)
    assert "Coordinate verb phrases normally remain within one AS-unit." in normalized_shared
    assert "falling or rising intonation followed by a pause of at least 500 ms" in normalized_shared
    assert AS_UNIT_RULES == shared


def test_v2_comparison_selects_v2_and_keeps_results_isolated(
    monkeypatch, synthetic_prompt_examples
):
    from evals import runner
    from evals.data import CASES_V2_FILE
    from evals.data import load_cases as actual_load_cases
    from evals.scoring import CasePrediction, score_predictions

    loaded_paths = []
    artifact_arguments = []
    run_conditions = []
    fake_artifacts = Mock()

    def load_selected(path=None):
        loaded_paths.append(path)
        return actual_load_cases(path)

    def create_artifacts(*args, **kwargs):
        artifact_arguments.append(kwargs)
        return fake_artifacts

    def run_condition(condition, cases, *args, **kwargs):
        run_conditions.append(condition)
        predictions = tuple(CasePrediction(
            case.case_id,
            tuple(boundary.left_word_index for boundary in case.reference_internal_boundaries),
            (),
            transcript_reconstructed=True,
        ) for case in cases)
        return runner.ConditionResult(
            condition,
            score_predictions(list(predictions)),
            predictions,
            {},
            {},
            (),
        )

    monkeypatch.setattr(runner, "load_cases", load_selected)
    monkeypatch.setattr(runner, "load_prompt_examples", lambda: synthetic_prompt_examples)
    monkeypatch.setattr(
        runner,
        "_model_environment",
        lambda: ("synthetic-token", "https://example.invalid/v1", "gpt-6-luna"),
    )
    monkeypatch.setattr(runner, "_create_artifacts", create_artifacts)
    monkeypatch.setattr(runner, "_run_condition", run_condition)

    result = runner.run_primary_comparison(
        dataset_approved=True,
        scoring_method_approved=True,
        live_evaluation_approved=True,
        acoustic_adjustments_approved=True,
        failure_policy_approved=True,
        judge_rubric_approved=True,
        dataset_version=2,
    )

    assert loaded_paths == [CASES_V2_FILE]
    assert artifact_arguments[0]["dataset_file"] == CASES_V2_FILE
    assert artifact_arguments[0]["dataset_version"] == 2
    assert artifact_arguments[0]["results_dir"] == CASES_V2_FILE.parent.parent / "results" / "v2"
    assert run_conditions == ["baseline_zero_shot", "candidate_three_shot"]
    assert result[0].scores.case_count == result[1].scores.case_count == 100
    fake_artifacts.write_final_artifacts.assert_called_once()
    assert runner.DEFAULT_RESULTS_DIR.name == "v1"
    assert runner._evaluation_paths(1, None)[1] == runner.DEFAULT_RESULTS_DIR
