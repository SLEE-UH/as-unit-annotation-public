"""Versioned evaluation and prompt-example artifact loading and audits."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, model_validator

from app.prosody import MIN_INTERVAL_SECONDS
from evals.scoring import lexical_spans

EVAL_DIR = Path(__file__).resolve().parent
CASES_FILE = EVAL_DIR / "cases" / "v1.jsonl"
CASES_V2_FILE = EVAL_DIR / "cases" / "v2.jsonl"
EXAMPLES_FILE = EVAL_DIR / "prompt_examples_v1.json"


class AcousticObservation(BaseModel):
    left_word_index: int
    left_word: str
    right_word_index: int | None
    right_word: str | None
    pause_duration_ms: int | None
    pitch_direction: Literal["falling", "rising", "flat", "unknown"]
    pitch_change_semitones: float | None
    acoustic_status: str | None
    is_terminal_observation: bool
    representable_as_internal_word_pair: bool
    human_specified_synthetic_override: bool = False


class ReferenceBoundary(BaseModel):
    left_word_index: int
    left_word: str
    right_word_index: int
    right_word: str


class EvaluationCase(BaseModel):
    case_id: str
    version: Literal[1, 2]
    transcript: str
    word_tokens: list[str]
    acoustic_observations: list[AcousticObservation]
    reference_internal_boundaries: list[ReferenceBoundary]
    reference_segments: list[str]

    @model_validator(mode="after")
    def validate_alignment_and_reconstruction(self) -> EvaluationCase:
        self._validate_tokens()
        self._validate_reference_boundaries()
        self._validate_acoustic_observations()
        return self

    def _validate_tokens(self) -> None:
        spans = lexical_spans(self.transcript)
        if len(spans) != len(self.word_tokens):
            raise ValueError(f"Word-token count does not match transcript for {self.case_id}.")
        if [self.transcript[start:end] for start, end in spans] != self.word_tokens:
            raise ValueError(f"Word tokens do not match transcript for {self.case_id}.")
        if not self.reference_segments or "".join(self.reference_segments) != self.transcript:
            raise ValueError(f"Reference segmentation does not reconstruct {self.case_id}.")

    def _validate_reference_boundaries(self) -> None:
        seen: set[int] = set()
        for pair in self.reference_internal_boundaries:
            if (pair.left_word_index < 0 or pair.right_word_index >= len(self.word_tokens)
                    or pair.left_word_index in seen
                    or pair.right_word_index != pair.left_word_index + 1):
                raise ValueError(f"Reference boundary is not a word gap in {self.case_id}.")
            seen.add(pair.left_word_index)
            if (self.word_tokens[pair.left_word_index] != pair.left_word
                    or self.word_tokens[pair.right_word_index] != pair.right_word):
                raise ValueError(f"Reference labels do not match words in {self.case_id}.")
    def _validate_acoustic_observations(self) -> None:
        for cue in self.acoustic_observations:
            if cue.left_word_index < 0 or cue.left_word_index >= len(self.word_tokens):
                raise ValueError(f"Cue left word index is out of range in {self.case_id}.")
            if self.word_tokens[cue.left_word_index] != cue.left_word:
                raise ValueError(f"Cue left word does not match in {self.case_id}.")
            if cue.is_terminal_observation:
                if cue.right_word_index is not None or cue.right_word is not None:
                    raise ValueError(f"Terminal cue has a right word in {self.case_id}.")
            elif (
                cue.right_word_index != cue.left_word_index + 1
                or cue.right_word_index is None
                or cue.right_word_index >= len(self.word_tokens)
                or self.word_tokens[cue.right_word_index] != cue.right_word
            ):
                raise ValueError(f"Cue is not aligned to adjacent words in {self.case_id}.")


class PromptExample(BaseModel):
    example_id: str
    source_example: str
    transcript: str
    acoustic_observations: list[dict[str, object]]
    manual_prosodic_notes: str | None = None
    segmented_transcript: str
    as_unit_count: int
    linguistic_rationale: str

    @model_validator(mode="after")
    def validate_segmentation(self) -> PromptExample:
        if self.segmented_transcript.count("|") != self.as_unit_count - 1:
            raise ValueError(f"Pipe count does not match AS-unit count for {self.example_id}.")
        reconstructed = self.segmented_transcript.replace(" | ", " ")
        if reconstructed != self.transcript:
            raise ValueError(f"Prompt example changes transcript: {self.example_id}.")
        if "::" in self.segmented_transcript:
            raise ValueError(f"Internal clause notation remains in {self.example_id}.")
        return self


@dataclass(frozen=True)
class AcousticAudit:
    subminimum_pause_observations: tuple[str, ...]
    terminal_observations: tuple[str, ...]
    falling_short_pause_observations: tuple[str, ...]
    long_nonfalling_pause_observations: tuple[str, ...]
    overlapping_transcripts: tuple[str, ...]
    transcript_reconstruction_failures: tuple[str, ...]


def load_cases(path: Path = CASES_FILE) -> list[EvaluationCase]:
    return [
        EvaluationCase.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_prompt_examples(path: Path = EXAMPLES_FILE) -> list[PromptExample]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("source_attribution") != "Foster et al. (2000)":
        raise ValueError("All prompt examples must be attributed to Foster et al. (2000).")
    return [PromptExample.model_validate(example) for example in payload["examples"]]


def audit_artifacts(
    cases: list[EvaluationCase], examples: list[PromptExample]
) -> AcousticAudit:
    example_texts = {example.transcript for example in examples}
    overlaps = tuple(case.case_id for case in cases if case.transcript in example_texts)
    short: list[str] = []
    terminal: list[str] = []
    falling_short: list[str] = []
    long_nonfalling: list[str] = []
    reconstruction_failures: list[str] = []
    for case in cases:
        if "".join(case.reference_segments) != case.transcript:
            reconstruction_failures.append(case.case_id)
        for cue in case.acoustic_observations:
            label = (
                f"{case.case_id}:{cue.left_word}"
                f"->{cue.right_word if cue.right_word is not None else '<excerpt-end>'}"
            )
            if cue.is_terminal_observation:
                terminal.append(label)
            if (cue.pause_duration_ms is not None
                    and cue.pause_duration_ms < MIN_INTERVAL_SECONDS * 1_000):
                short.append(f"{label} ({cue.pause_duration_ms} ms)")
            if (cue.pause_duration_ms is not None and cue.pause_duration_ms < 500
                    and cue.pitch_direction == "falling"):
                falling_short.append(label)
            if (cue.pause_duration_ms is not None and cue.pause_duration_ms >= 500
                    and cue.pitch_direction != "falling"):
                long_nonfalling.append(label)
    return AcousticAudit(
        subminimum_pause_observations=tuple(short),
        terminal_observations=tuple(terminal),
        falling_short_pause_observations=tuple(falling_short),
        long_nonfalling_pause_observations=tuple(long_nonfalling),
        overlapping_transcripts=overlaps,
        transcript_reconstruction_failures=tuple(reconstruction_failures),
    )


def render_prompt_examples(examples: list[PromptExample]) -> tuple[str, ...]:
    """Render the separate examples without changing shared production rules."""
    rendered: list[str] = []
    for index, example in enumerate(examples, start=1):
        evidence = json.dumps(example.acoustic_observations, ensure_ascii=False)
        notes = example.manual_prosodic_notes or "None supplied."
        rendered.append(
            f"Example {index} — {example.source_example}\n"
            f"Transcript: {example.transcript}\n"
            f"Acoustic evidence: {evidence}\n"
            f"Manual prosodic notes: {notes}\n"
            f"AS-unit segmentation: {example.segmented_transcript}\n"
            f"AS-unit count: {example.as_unit_count}\n"
            f"Rationale: {example.linguistic_rationale}"
        )
    return tuple(rendered)
