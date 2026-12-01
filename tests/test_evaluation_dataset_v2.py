"""Focused integrity checks for the expanded, manually annotated v2 set."""

from evals.build_cases_v2 import build_v2_cases
from evals.data import CASES_FILE, CASES_V2_FILE, EvaluationCase, load_cases


def test_v2_dataset_is_complete_and_retains_v1_references():
    cases = load_cases(CASES_V2_FILE)
    original = load_cases(CASES_FILE)
    assert [case.model_dump() for case in cases] == build_v2_cases()

    assert len(cases) == 100
    assert [case.case_id for case in cases] == [f"case_{number:02d}" for number in range(1, 101)]
    assert len({case.case_id for case in cases}) == 100
    assert all(case.version == 2 for case in cases)
    assert sum(len(case.reference_internal_boundaries) for case in cases) == 96
    assert sum(len(case.reference_internal_boundaries) for case in cases[15:]) == 91

    for v1_case, v2_case in zip(original, cases[:15], strict=True):
        assert v2_case.model_copy(update={"version": 1}) == v1_case


def test_v2_transcripts_boundaries_and_acoustic_cues_are_aligned():
    cases = load_cases(CASES_V2_FILE)

    for case in cases:
        validated = EvaluationCase.model_validate(case.model_dump())
        assert "".join(validated.reference_segments) == validated.transcript
        for boundary in validated.reference_internal_boundaries:
            assert boundary.right_word_index == boundary.left_word_index + 1
        for cue in validated.acoustic_observations:
            assert validated.word_tokens[cue.left_word_index] == cue.left_word
            if cue.is_terminal_observation:
                assert cue.right_word_index is None
                assert cue.right_word is None
            else:
                assert cue.right_word_index == cue.left_word_index + 1
                assert validated.word_tokens[cue.right_word_index] == cue.right_word

    assert sum(len(case.acoustic_observations) for case in cases) == 312
    assert sum(
        cue.is_terminal_observation
        for case in cases
        for cue in case.acoustic_observations
    ) == 15
    assert sum(
        cue.pause_duration_ms is None
        for case in cases
        for cue in case.acoustic_observations
    ) == 46
