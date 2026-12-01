import pytest
from pydantic import ValidationError

from evals.judge import JUDGE_INSTRUCTIONS, JudgeAssessment


def test_judge_assessment_has_five_separate_bounded_scores():
    assessment = JudgeAssessment(
        linguistic_correctness=2,
        principle_application=2,
        acoustic_compatibility=1,
        no_invented_evidence=2,
        transcript_preservation=2,
        rationale="The boundary is compatible with the supplied cue and preserves the text.",
    )

    assert assessment.total_score == 9
    with pytest.raises(ValidationError):
        JudgeAssessment(
            linguistic_correctness=3,
            principle_application=2,
            acoustic_compatibility=2,
            no_invented_evidence=2,
            transcript_preservation=2,
            rationale="Invalid score.",
        )


def test_judge_instructions_keep_human_references_out_of_ai_judgments():
    instructions = " ".join(JUDGE_INSTRUCTIONS.casefold().split())
    assert "outside reference segmentation" in instructions
    assert "unavailable" in instructions
    assert "exact transcript" in instructions
    assert "do not infer" in instructions
    assert "score compatibility only" in instructions
    assert "not an explanation" in instructions
    assert "spoken transcript words" in instructions
