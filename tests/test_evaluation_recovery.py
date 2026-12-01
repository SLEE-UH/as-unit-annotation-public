import json
from pathlib import Path

import pytest

from app.agent import AnnotationFailed, AnnotationInvalid, AnnotationTimedOut
from evals import recovery, runner
from evals.artifacts import EvaluationArtifacts
from evals.data import CASES_V2_FILE, load_cases
from evals.scoring import CasePrediction


def test_recovery_selection_is_exactly_original_failed_three_shot_cases(tmp_path):
    failed_ids = list(recovery.RECOVERY_CASE_IDS)
    doc = {
        "conditions": {
            "candidate_three_shot": {
                "cases": [
                    {"case_id": case_id, "execution_status": "failed_request"}
                    for case_id in failed_ids
                ]
                + [{"case_id": "case_01", "execution_status": "success"}]
            }
        }
    }
    source = tmp_path / "original.json"
    source.write_text(json.dumps(doc), encoding="utf-8")

    assert recovery.failed_candidate_case_ids(source) == tuple(failed_ids)


def test_recovery_refuses_changed_failure_set(tmp_path):
    source = tmp_path / "original.json"
    source.write_text(json.dumps({"conditions": {}}), encoding="utf-8")

    with pytest.raises(ValueError, match="original failed three-shot"):
        recovery.failed_candidate_case_ids(source)


def test_recovery_does_not_include_successful_case_ids():
    assert len(recovery.RECOVERY_CASE_IDS) == 11
    assert "case_01" not in recovery.RECOVERY_CASE_IDS


def test_followup_selection_retries_only_five_provider_errors_and_case_57_judge():
    checkpoint = {
        "conditions": {
            "candidate_three_shot": {
                "cases": {
                    **{
                        case_id: {
                            "execution_status": "failed_request",
                            "failure_category": "provider_error",
                            "judge_status": "not_judgeable",
                            "segments": None,
                        }
                        for case_id in ("case_32", "case_38", "case_63", "case_80", "case_98")
                    },
                    **{
                        f"case_{case:02d}": {
                            "execution_status": "success",
                            "failure_category": None,
                            "judge_status": "completed",
                            "segments": ["saved"],
                        }
                        for case in (41, 45, 57, 87, 95, 97)
                    },
                    "case_57": {
                        "execution_status": "success",
                        "failure_category": None,
                        "judge_status": "failed_request",
                        "segments": ["saved"],
                    },
                }
            }
        }
    }

    assert recovery.followup_targets(checkpoint) == (
        ("case_32", "case_38", "case_63", "case_80", "case_98"),
        "case_57",
    )


def test_followup_selection_rejects_changed_annotation_failure_category():
    checkpoint = {
        "conditions": {
            "candidate_three_shot": {
                "cases": {
                    **{
                        case_id: {
                            "execution_status": "failed_request",
                            "failure_category": (
                                "timeout" if case_id == "case_32" else "provider_error"
                            ),
                            "judge_status": "not_judgeable",
                            "segments": None,
                        }
                        for case_id in ("case_32", "case_38", "case_63", "case_80", "case_98")
                    },
                    **{
                        f"case_{case:02d}": {
                            "execution_status": "success",
                            "failure_category": None,
                            "judge_status": "completed",
                            "segments": ["saved"],
                        }
                        for case in (41, 45, 57, 87, 95, 97)
                    },
                    "case_57": {
                        "execution_status": "success",
                        "failure_category": None,
                        "judge_status": "failed_request",
                        "segments": ["saved"],
                    },
                }
            }
        }
    }

    with pytest.raises(ValueError, match="five remaining provider-error"):
        recovery.followup_targets(checkpoint)


def test_recovery_requires_live_approval_before_loading_inputs():
    with pytest.raises(runner.EvaluationApprovalRequired, match="explicit approval"):
        recovery.recover_three_shot_failures(
            live_recovery_approved=False, cloud_tracing_approved=True
        )


def test_followup_requires_live_approval_before_loading_inputs():
    with pytest.raises(runner.EvaluationApprovalRequired, match="explicit approval"):
        recovery.recover_remaining_failures(
            live_recovery_approved=False, cloud_tracing_approved=True
        )


def _followup_fixture(tmp_path, monkeypatch):
    cases = load_cases(CASES_V2_FILE)
    fingerprint = "fixed-v2-fingerprint"
    run_dir = tmp_path / "evals" / "results" / "v2"
    recovery_dir = run_dir / "recovery"
    recovery_dir.mkdir(parents=True)
    original_results = run_dir / "results.json"
    original_results.write_text(json.dumps({
        "run_fingerprint": fingerprint,
        "conditions": {
            "candidate_three_shot": {
                "cases": [
                    {"case_id": case_id, "execution_status": "failed_request"}
                    for case_id in recovery.RECOVERY_CASE_IDS
                ]
            }
        },
    }), encoding="utf-8")

    recovery_cases = {}
    for case_id in recovery.RECOVERY_CASE_IDS:
        if case_id in recovery.FOLLOWUP_ANNOTATION_CASE_IDS:
            recovery_cases[case_id] = {
                "execution_status": "failed_request",
                "failure_category": "provider_error",
                "judge_status": "not_judgeable",
                "segments": None,
                "transcript_reconstructed": False,
                "reference_word_gaps": [],
                "predicted_word_gaps": [],
            }
        else:
            recovery_cases[case_id] = {
                "execution_status": "success",
                "failure_category": None,
                "judge_status": "completed",
                "segments": ["saved annotation"],
                "transcript_reconstructed": True,
                "reference_word_gaps": [],
                "predicted_word_gaps": [],
            }
    recovery_cases["case_57"]["judge_status"] = "failed_request"
    recovery_checkpoint = recovery_dir / "checkpoint.json"
    recovery_checkpoint.write_text(json.dumps({
        "conditions": {"candidate_three_shot": {"cases": recovery_cases}}
    }), encoding="utf-8")

    monkeypatch.setattr(recovery, "__file__", str(tmp_path / "evals" / "recovery.py"))
    monkeypatch.setattr(recovery, "_evaluation_paths", lambda *_args: (CASES_V2_FILE, None))
    monkeypatch.setattr(recovery, "load_prompt_examples", list)
    monkeypatch.setattr(recovery, "render_prompt_examples", lambda _examples: ("fixed",))
    monkeypatch.setattr(recovery, "_model_environment", lambda: ("token", "gateway", "model"))
    monkeypatch.setattr(recovery, "configure_safe_telemetry", lambda **_kwargs: None)
    monkeypatch.setattr(recovery, "_create_artifacts", lambda *args, **kwargs: EvaluationArtifacts(
        kwargs["results_dir"], fingerprint, [case.case_id for case in cases]
    ))
    monkeypatch.setattr(recovery.logfire, "force_flush", lambda **_kwargs: True)

    annotation_calls = []

    async def annotate(_condition, case, _examples, _acoustic_approved, store):
        annotation_calls.append(case.case_id)
        store.segmented_outputs[case.case_id] = ["new annotation"]
        gaps = tuple(boundary.left_word_index for boundary in case.reference_internal_boundaries)
        return CasePrediction(case.case_id, gaps, gaps, True)

    judge_calls = []

    def judge(case, _segments, artifacts):
        judge_calls.append(case.case_id)
        artifacts.record_judge(
            "candidate_three_shot", case.case_id, status="completed",
            scores={
                "linguistic_correctness": 2, "principle_application": 2,
                "acoustic_compatibility": 2, "no_invented_evidence": 2,
                "transcript_preservation": 2, "total_score": 10,
            },
        )

    monkeypatch.setattr(recovery, "_request_case_annotation", annotate)
    monkeypatch.setattr(recovery, "_run_followup_judge", judge)
    return cases, original_results, recovery_checkpoint, annotation_calls, judge_calls


def test_followup_runs_only_five_annotations_and_six_judges_without_changing_sources(
    tmp_path, monkeypatch
):
    _cases, original, recovery_checkpoint, annotation_calls, judge_calls = _followup_fixture(
        tmp_path, monkeypatch
    )
    original_bytes = original.read_bytes()
    checkpoint_bytes = recovery_checkpoint.read_bytes()

    result = recovery.recover_remaining_failures(
        live_recovery_approved=True, cloud_tracing_approved=True
    )

    assert tuple(annotation_calls) == recovery.FOLLOWUP_ANNOTATION_CASE_IDS
    assert tuple(judge_calls) == (
        "case_32", "case_38", "case_63", "case_80", "case_98", "case_57"
    )
    assert result["annotation_case_ids_attempted"] == list(
        recovery.FOLLOWUP_ANNOTATION_CASE_IDS
    )
    assert result["judge_case_ids_attempted"] == judge_calls
    assert original.read_bytes() == original_bytes
    assert recovery_checkpoint.read_bytes() == checkpoint_bytes
    assert (Path(original.parent) / "recovery_followup" / "recovery_results.json").is_file()


def test_followup_resume_skips_checkpointed_annotation_and_completed_judge(
    tmp_path, monkeypatch
):
    cases, _original, _checkpoint, annotation_calls, judge_calls = _followup_fixture(
        tmp_path, monkeypatch
    )
    fingerprint = "fixed-v2-fingerprint"
    followup_dir = tmp_path / "evals" / "results" / "v2" / "recovery_followup"
    artifacts = EvaluationArtifacts(followup_dir, fingerprint, [case.case_id for case in cases])
    artifacts.record_annotation(
        "candidate_three_shot",
        CasePrediction("case_32", (), (), True),
        ["saved annotation"],
    )
    artifacts.record_judge(
        "candidate_three_shot", "case_32", status="completed",
        scores={
            "linguistic_correctness": 2, "principle_application": 2,
            "acoustic_compatibility": 2, "no_invented_evidence": 2,
            "transcript_preservation": 2, "total_score": 10,
        },
    )
    artifacts.record_annotation(
        "candidate_three_shot",
        CasePrediction("case_57", (), (), True),
        ["saved annotation"],
    )

    result = recovery.recover_remaining_failures(
        live_recovery_approved=True, cloud_tracing_approved=True
    )

    assert tuple(annotation_calls) == ("case_38", "case_63", "case_80", "case_98")
    assert tuple(judge_calls) == (
        "case_38", "case_63", "case_80", "case_98", "case_57"
    )
    assert "case_32" not in result["annotation_case_ids_attempted"]
    assert "case_32" not in result["judge_case_ids_attempted"]


@pytest.mark.parametrize(
    ("error", "category", "status"),
    [
        (AnnotationFailed(category="rate_limit"), "rate_limit", "failed_request"),
        (AnnotationFailed(category="provider_error"), "provider_error", "failed_request"),
        (AnnotationTimedOut(), "timeout", "failed_request"),
        (AnnotationInvalid(), "output_validation", "invalid_output"),
    ],
)
def test_annotation_failures_save_only_sanitized_categories(
    monkeypatch, error, category, status
):
    case = load_cases(CASES_V2_FILE)[31]
    store = runner.ResultStore({case.case_id: case})

    async def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(runner, "suggest_as_units", fail)
    result = __import__("asyncio").run(
        runner._request_case_annotation(
            "candidate_three_shot", case, (), True, store
        )
    )

    assert result.execution_status == status
    assert store.failure_categories[case.case_id] == category
