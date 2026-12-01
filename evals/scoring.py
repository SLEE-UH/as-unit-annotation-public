"""Deterministic boundary mapping and pooled AS-unit evaluation metrics."""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

WORD_PATTERN = re.compile(r"\w+(?:['’]\w+)*", flags=re.UNICODE)


@dataclass(frozen=True)
class CasePrediction:
    case_id: str
    reference_gaps: tuple[int, ...]
    predicted_gaps: tuple[int, ...]
    transcript_reconstructed: bool
    execution_status: Literal["success", "invalid_output", "failed_request"] = "success"


@dataclass(frozen=True)
class PooledScores:
    true_positive: int
    false_positive: int
    false_negative: int
    boundary_precision: float | None
    boundary_recall: float | None
    pooled_boundary_f1: float | None
    exact_segmentation_accuracy: float
    exact_transcript_reconstruction_rate: float
    case_count: int
    invalid_output_count: int
    failed_request_count: int


def lexical_spans(transcript: str) -> list[tuple[int, int]]:
    """Return Unicode character spans for transcript words, excluding punctuation."""
    return [(match.start(), match.end()) for match in WORD_PATTERN.finditer(transcript)]


def map_offsets_to_word_gaps(
    transcript: str,
    spans: list[tuple[int, int]],
    offsets: list[int],
) -> tuple[int, ...]:
    """Map cuts in punctuation/whitespace to lexical gaps; reject cuts inside words."""
    if spans != lexical_spans(transcript):
        raise ValueError("Word spans do not match the transcript.")
    gaps: list[int] = []
    for offset in offsets:
        if offset < 0 or offset > len(transcript):
            raise ValueError("Boundary offset is outside the transcript.")
        if any(start < offset < end for start, end in spans):
            raise ValueError("Boundary offset falls within a word.")
        matches = [
            index
            for index, ((_, left_end), (right_start, _)) in enumerate(pairwise(spans))
            if left_end <= offset <= right_start
        ]
        if len(matches) != 1:
            raise ValueError("Boundary offset does not map to one internal word gap.")
        gaps.append(matches[0])
    return tuple(sorted(set(gaps)))


def score_predictions(predictions: list[CasePrediction]) -> PooledScores:
    """Score all cases, applying the proposed conservative failure policy.

    Invalid outputs and failed requests count as empty predictions and failed exact
    reconstructions. Thus all gold boundaries in those cases become false negatives;
    no failed case is silently dropped from any denominator.
    """
    if not predictions:
        raise ValueError("At least one evaluation prediction is required.")
    if len({item.case_id for item in predictions}) != len(predictions):
        raise ValueError("Evaluation case IDs must be unique.")

    true_positive = false_positive = false_negative = 0
    exact_cases = reconstructed_cases = 0
    invalid_outputs = failed_requests = 0
    for item in predictions:
        reference = set(item.reference_gaps)
        if item.execution_status == "success" and item.transcript_reconstructed:
            predicted = set(item.predicted_gaps)
            reconstructed_cases += 1
        else:
            predicted = set()
            if item.execution_status == "invalid_output":
                invalid_outputs += 1
            elif item.execution_status == "failed_request":
                failed_requests += 1

        true_positive += len(reference & predicted)
        false_positive += len(predicted - reference)
        false_negative += len(reference - predicted)
        if predicted == reference and item.execution_status == "success" and item.transcript_reconstructed:
            exact_cases += 1

    precision_denominator = true_positive + false_positive
    recall_denominator = true_positive + false_negative
    f1_denominator = 2 * true_positive + false_positive + false_negative
    count = len(predictions)
    return PooledScores(
        true_positive=true_positive,
        false_positive=false_positive,
        false_negative=false_negative,
        boundary_precision=(true_positive / precision_denominator
                            if precision_denominator else None),
        boundary_recall=(true_positive / recall_denominator
                         if recall_denominator else None),
        pooled_boundary_f1=(2 * true_positive / f1_denominator
                            if f1_denominator else None),
        exact_segmentation_accuracy=exact_cases / count,
        exact_transcript_reconstruction_rate=reconstructed_cases / count,
        case_count=count,
        invalid_output_count=invalid_outputs,
        failed_request_count=failed_requests,
    )
