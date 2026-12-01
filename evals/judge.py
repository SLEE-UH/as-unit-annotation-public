"""Rubric-based LLM judge used only after explicit live-evaluation approval."""

from __future__ import annotations

import asyncio
import json

from pydantic import BaseModel, Field
from pydantic_ai import Agent
from pydantic_ai.usage import UsageLimits

from app.agent import ANNOTATION_TIMEOUT, configured_model

JUDGE_INSTRUCTIONS = """Evaluate only the observable proposed segmentation, original transcript,
and word-pair acoustic evidence. Do not use any outside reference segmentation. Do not
infer the annotation model's internal reasoning, intent, or whether it used acoustic
evidence from a boundary choice alone. A missing, ambiguous, or unavailable cue remains
unknown. Preserve all transcript characters, whitespace, punctuation, and spelling.
The model output contains transcript segments only, not an explanation. Do not treat
spoken transcript words as acoustic claims made by the annotation model.

Score each criterion from 0 to 2:
1. linguistic_correctness: 0 = a boundary conflicts with the transcript's linguistic
   structure; 1 = partly supported or structurally ambiguous; 2 = boundaries are
   supported by the observed linguistic structure.
2. principle_application: 0 = an observable boundary violates a relevant AS-unit rule;
   1 = application is mixed or ambiguous; 2 = observable decisions are compatible with
   relevant rules, including the distinction between sentence and AS-unit boundaries.
3. acoustic_compatibility: 0 = a boundary is observably incompatible with its associated
   supplied cue and linguistic context; 1 = evidence is unknown, unavailable, or leaves
   compatibility unclear; 2 = no observable boundary conflicts with supplied evidence.
   Score compatibility only; never claim to know whether the model used a cue.
4. no_invented_evidence: 0 = the output explicitly asserts unavailable acoustic evidence;
   1 = an acoustic assertion is ambiguous or not verifiable from supplied input;
   2 = the output contains no unsupported acoustic assertion. The segments-only output
   format makes this a check of visible claims, not internal reasoning.
5. transcript_preservation: 0 = transcript text is changed, added, or omitted; 1 = a
   minor reconstruction problem is visible; 2 = segments preserve the exact transcript.

Return five scores and a short rationale tied to observable input and output only. Do not
return boundary predictions or treat this assessment as a human annotation."""


class JudgeAssessment(BaseModel):
    linguistic_correctness: int = Field(strict=True, ge=0, le=2)
    principle_application: int = Field(strict=True, ge=0, le=2)
    acoustic_compatibility: int = Field(strict=True, ge=0, le=2)
    no_invented_evidence: int = Field(strict=True, ge=0, le=2)
    transcript_preservation: int = Field(strict=True, ge=0, le=2)
    rationale: str = Field(min_length=1, max_length=500)

    @property
    def total_score(self) -> int:
        return (
            self.linguistic_correctness
            + self.principle_application
            + self.acoustic_compatibility
            + self.no_invented_evidence
            + self.transcript_preservation
        )


async def judge_segmentation(
    transcript: str,
    acoustic_evidence: str,
    segments: list[str],
    *,
    live_evaluation_approved: bool,
    judge_rubric_approved: bool,
) -> JudgeAssessment:
    """Ask the configured model for rubric scores; callers control live approval."""
    if not live_evaluation_approved or not judge_rubric_approved:
        raise RuntimeError("Live evaluation and judge rubric approval are required.")
    async with asyncio.timeout(ANNOTATION_TIMEOUT):
        async with configured_model() as model:
            judge = Agent(
                model,
                output_type=JudgeAssessment,
                instructions=JUDGE_INSTRUCTIONS,
                retries=1,
            )
            result = await judge.run(
                json.dumps({
                    "transcript": transcript,
                    "word_pair_acoustic_evidence": json.loads(acoustic_evidence),
                    "proposed_segments": segments,
                }),
                usage_limits=UsageLimits(request_limit=2),
                infer_name=False,
            )
            return result.output
