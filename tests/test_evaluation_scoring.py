from evals.scoring import CasePrediction, map_offsets_to_word_gaps, score_predictions


def test_pooled_scoring_handles_empty_gold_cases_and_exact_segmentations():
    predictions = [
        CasePrediction("empty_ok", (), (), transcript_reconstructed=True),
        CasePrediction("hit", (1,), (1,), transcript_reconstructed=True),
        CasePrediction("false_positive", (), (0,), transcript_reconstructed=True),
    ]

    result = score_predictions(predictions)

    assert (result.true_positive, result.false_positive, result.false_negative) == (1, 1, 0)
    assert result.boundary_precision == 0.5
    assert result.boundary_recall == 1.0
    assert result.pooled_boundary_f1 == 2 / 3
    assert result.exact_segmentation_accuracy == 2 / 3
    assert result.exact_transcript_reconstruction_rate == 1.0


def test_zero_boundary_denominators_are_undefined_not_perfect():
    result = score_predictions([
        CasePrediction("empty", (), (), transcript_reconstructed=True),
    ])

    assert result.boundary_precision is None
    assert result.boundary_recall is None
    assert result.pooled_boundary_f1 is None
    assert result.exact_segmentation_accuracy == 1.0


def test_invalid_and_failed_cases_remain_in_denominators_and_miss_gold_boundaries():
    predictions = [
        CasePrediction(
            "invalid", (2,), (), transcript_reconstructed=False,
            execution_status="invalid_output",
        ),
        CasePrediction(
            "failed", (), (), transcript_reconstructed=False,
            execution_status="failed_request",
        ),
    ]

    result = score_predictions(predictions)

    assert (result.true_positive, result.false_positive, result.false_negative) == (0, 0, 1)
    assert result.exact_segmentation_accuracy == 0
    assert result.exact_transcript_reconstruction_rate == 0
    assert (result.invalid_output_count, result.failed_request_count) == (1, 1)


def test_boundary_offsets_map_punctuation_attachment_to_same_word_gap():
    transcript = "We arrived, but stayed."
    spans = [(0, 2), (3, 10), (12, 15), (16, 22)]

    assert map_offsets_to_word_gaps(transcript, spans, [10, 11, 12]) == (1,)


def test_within_word_offsets_are_rejected_instead_of_rounded():
    transcript = "arrived but"
    spans = [(0, 7), (8, 11)]

    try:
        map_offsets_to_word_gaps(transcript, spans, [3])
    except ValueError as error:
        assert "within a word" in str(error)
    else:
        raise AssertionError("within-word boundary must be rejected")


def test_versioned_artifacts_preserve_human_labels_and_prompt_example_separation(
    synthetic_prompt_examples,
):
    from evals.data import audit_artifacts, load_cases

    cases = load_cases()
    audit = audit_artifacts(cases, synthetic_prompt_examples)
    assert len(cases) == 15
    assert sum(len(case.reference_internal_boundaries) for case in cases) == 5
    assert sum(len(case.reference_segments) for case in cases) == 20
    assert len(synthetic_prompt_examples) == 3
    assert not audit.overlapping_transcripts
    assert audit.transcript_reconstruction_failures == ()
    case_five = next(case for case in cases if case.case_id == "case_05")
    overridden = case_five.acoustic_observations[0]
    assert (overridden.left_word, overridden.right_word) == ("one", "the")
    assert (overridden.pause_duration_ms, overridden.pitch_direction) == (600, "falling")


def test_acoustic_compatibility_audit_reports_all_short_and_terminal_observations(
    synthetic_prompt_examples,
):
    from evals.data import audit_artifacts, load_cases

    audit = audit_artifacts(load_cases(), synthetic_prompt_examples)
    assert len(audit.subminimum_pause_observations) == 14
    assert len(audit.terminal_observations) == 15
    assert audit.falling_short_pause_observations == ()
    assert audit.long_nonfalling_pause_observations == ("case_06:tomorrow->or",)


def test_pydantic_eval_cases_and_statuses_do_not_carry_transcripts_or_cues():
    from evals.data import load_cases
    from evals.runner import ResultStore, build_pydantic_dataset

    cases = load_cases()
    dataset = build_pydantic_dataset(
        cases,
        ResultStore({case.case_id: case for case in cases}),
        acoustic_adjustments_approved=False,
    )

    assert [case.inputs for case in dataset.cases] == [case.case_id for case in cases]
    assert all(case.expected_output is None for case in dataset.cases)


def test_approved_acoustic_projection_omits_terminal_and_unextractable_pauses():
    import json

    import pytest

    from evals.data import load_cases
    from evals.runner import EvaluationApprovalRequired, acoustic_payload

    case = load_cases()[0]
    with pytest.raises(EvaluationApprovalRequired):
        acoustic_payload(case.acoustic_observations, approval_recorded=False)

    cues = json.loads(acoustic_payload(case.acoustic_observations, approval_recorded=True))
    assert len(cues) == 2
    assert cues[0]["pause_duration_ms"] == 120
    assert cues[1]["pause_duration_ms"] is None
    assert all(len(cue["word_pair"]) == 2 for cue in cues)


def test_primary_comparison_refuses_to_run_without_all_approvals():
    import pytest

    from evals.runner import EvaluationApprovalRequired, run_primary_comparison

    with pytest.raises(EvaluationApprovalRequired):
        run_primary_comparison(
            dataset_approved=False,
            scoring_method_approved=False,
            live_evaluation_approved=False,
            acoustic_adjustments_approved=False,
            failure_policy_approved=False,
            judge_rubric_approved=False,
        )


def test_logfire_cloud_tracing_requires_explicit_opt_in(monkeypatch):
    from app.telemetry import cloud_tracing_enabled

    monkeypatch.delenv("LOGFIRE_SEND_TO_CLOUD", raising=False)
    monkeypatch.delenv("LOGFIRE_TOKEN", raising=False)

    assert cloud_tracing_enabled() is False


def test_evaluation_accepts_the_configured_model_slug_for_gpt_6_luna(monkeypatch):
    from evals.runner import _model_environment

    monkeypatch.setenv("LLM_API_TOKEN", "test-only")
    monkeypatch.setenv("LLM_API_GATEWAY", "https://example.invalid/v1")
    monkeypatch.setenv("LLM_MODEL", "gpt-6-luna")

    assert _model_environment()[2] == "gpt-6-luna"
