"""Lightweight RMS pause detection and librosa pyin pitch cues."""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise
from typing import Literal

import librosa
import numpy as np
from pydantic import BaseModel

from app.transcription import SAMPLE_RATE, WordTiming

PITCH_HOP_LENGTH = 160  # 10 ms at 16 kHz.
RMS_FRAME_LENGTH = 320  # 20 ms at 16 kHz.
RMS_HOP_LENGTH = 160
MIN_INTERVAL_SECONDS = 0.1
SILENCE_THRESHOLD_DB = 25.0
PAUSE_ASSOCIATION_TOLERANCE = RMS_HOP_LENGTH / SAMPLE_RATE


@dataclass(frozen=True)
class SilenceInterval:
    start: float
    end: float


class BoundaryCue(BaseModel):
    left_word_index: int
    right_word_index: int
    pause_duration_ms: int | None
    pitch_direction: Literal["falling", "rising", "flat", "unknown"]


def detect_silence_intervals(samples: np.ndarray) -> list[SilenceInterval]:
    """Find RMS-defined silent intervals, measuring interval endpoints directly."""
    if samples.size < RMS_FRAME_LENGTH:
        return []
    rms_values = np.asarray(
        librosa.feature.rms(
            y=samples,
            frame_length=RMS_FRAME_LENGTH,
            hop_length=RMS_HOP_LENGTH,
            center=True,
        )
    ).reshape(-1)
    maximum_rms = float(np.max(rms_values)) if rms_values.size else 0.0
    if maximum_rms <= 0.0:
        return []

    silent_frames = rms_values <= maximum_rms * (10.0 ** (-SILENCE_THRESHOLD_DB / 20.0))
    raw_intervals = _frame_runs_to_intervals(silent_frames, samples.size)
    merged: list[SilenceInterval] = []
    for interval in raw_intervals:
        if merged and interval.start - merged[-1].end < MIN_INTERVAL_SECONDS:
            previous = merged.pop()
            merged.append(SilenceInterval(previous.start, interval.end))
        else:
            merged.append(interval)
    return [
        interval
        for interval in merged
        if interval.end - interval.start >= MIN_INTERVAL_SECONDS
    ]


def _frame_runs_to_intervals(
    silent_frames: np.ndarray,
    sample_count: int,
) -> list[SilenceInterval]:
    intervals: list[SilenceInterval] = []
    start_frame: int | None = None
    for frame_index, is_silent in enumerate(silent_frames):
        if is_silent and start_frame is None:
            start_frame = frame_index
        if start_frame is not None and (not is_silent or frame_index == len(silent_frames) - 1):
            end_frame = frame_index if not is_silent else frame_index + 1
            start_sample = max(0, start_frame * RMS_HOP_LENGTH - RMS_FRAME_LENGTH // 2)
            end_sample = min(
                sample_count,
                (end_frame - 1) * RMS_HOP_LENGTH + RMS_FRAME_LENGTH // 2,
            )
            if end_sample > start_sample:
                intervals.append(
                    SilenceInterval(start_sample / SAMPLE_RATE, end_sample / SAMPLE_RATE)
                )
            start_frame = None
    return intervals


def _pitch_directions(
    samples: np.ndarray,
    words: list[WordTiming],
) -> list[str]:
    if samples.size < 2_048:
        return ["unknown"] * max(0, len(words) - 1)
    f0, voiced, _ = librosa.pyin(
        samples,
        fmin=75.0,
        fmax=500.0,
        sr=SAMPLE_RATE,
        frame_length=2_048,
        hop_length=PITCH_HOP_LENGTH,
        fill_na=np.nan,
    )
    frame_times = librosa.frames_to_time(
        np.arange(len(f0)),
        sr=SAMPLE_RATE,
        hop_length=PITCH_HOP_LENGTH,
    )
    return [
        _classify_pitch_window(f0, voiced, frame_times, left.end)
        for left in words[:-1]
    ]


def _classify_pitch_window(
    f0: np.ndarray,
    voiced: np.ndarray,
    frame_times: np.ndarray,
    boundary_time: float,
) -> str:
    window_start = max(0.0, boundary_time - 0.3)
    in_window = (frame_times >= window_start) & (frame_times < boundary_time)
    valid = in_window & voiced & np.isfinite(f0)
    if int(np.count_nonzero(valid)) < 5:
        return "unknown"

    first_band = valid & (frame_times < window_start + 0.1)
    last_band = valid & (frame_times >= boundary_time - 0.1)
    if int(np.count_nonzero(first_band)) < 2 or int(np.count_nonzero(last_band)) < 2:
        return "unknown"
    first_median = float(np.median(f0[first_band]))
    last_median = float(np.median(f0[last_band]))
    if first_median <= 0.0 or last_median <= 0.0:
        return "unknown"
    change_semitones = 12.0 * np.log2(last_median / first_median)
    if change_semitones <= -2.0:
        return "falling"
    if change_semitones >= 2.0:
        return "rising"
    return "flat"


def extract_prosody(
    samples: np.ndarray,
    words: list[WordTiming],
) -> list[BoundaryCue]:
    """Associate RMS pauses and pyin pitch directions with adjacent word pairs."""
    if len(words) < 2:
        return []
    silence_intervals = detect_silence_intervals(samples)
    pitch_directions = _pitch_directions(samples, words)
    matching_pairs: dict[int, list[int]] = {}
    for interval_index, interval in enumerate(silence_intervals):
        matching_pairs[interval_index] = [
            pair_index
            for pair_index, (left, right) in enumerate(pairwise(words))
            if interval.start >= left.end - PAUSE_ASSOCIATION_TOLERANCE
            and interval.end <= right.start + PAUSE_ASSOCIATION_TOLERANCE
        ]

    cues: list[BoundaryCue] = []
    for pair_index, (left, right) in enumerate(pairwise(words)):
        pause_ms: int | None = None
        for interval_index, interval in enumerate(silence_intervals):
            if matching_pairs[interval_index] == [pair_index]:
                pause_ms = round((interval.end - interval.start) * 1_000)
                break
        cues.append(
            BoundaryCue(
                left_word_index=left.index,
                right_word_index=right.index,
                pause_duration_ms=pause_ms,
                pitch_direction=pitch_directions[pair_index],
            )
        )
    return cues


def _word_key(text: str) -> str:
    match = re.search(r"[\w]+(?:['’][\w]+)*", text, flags=re.UNICODE)
    return match.group(0).casefold() if match is not None else ""


def preserve_cues_after_edit(
    original_words: list[WordTiming],
    cues: list[BoundaryCue],
    edited_transcript: str,
) -> list[BoundaryCue]:
    """Keep cues only when both words still match uniquely and remain adjacent."""
    original_keys = [_word_key(word.text) for word in original_words]
    edited_keys = [match.group(0).casefold() for match in re.finditer(r"[\w]+(?:['’][\w]+)*", edited_transcript)]
    # When every original word index still names the same token in sequence,
    # repeated words are not ambiguous: retain their cues at those indices.
    if all(original_keys) and original_keys == edited_keys:
        return cues

    original_counts = Counter(key for key in original_keys if key)
    edited_counts = Counter(edited_keys)
    edited_positions = {
        key: index
        for index, key in enumerate(edited_keys)
        if original_counts[key] == 1 and edited_counts[key] == 1
    }
    original_to_edited: dict[int, int] = {
        index: edited_positions[key]
        for index, key in enumerate(original_keys)
        if key and original_counts[key] == 1 and edited_counts[key] == 1
    }
    mapped_positions = [original_to_edited[index] for index in sorted(original_to_edited)]
    monotonic_alignment = all(
        left_position < right_position
        for left_position, right_position in pairwise(mapped_positions)
    )

    retained: list[BoundaryCue] = []
    for cue in cues:
        new_left = original_to_edited.get(cue.left_word_index)
        new_right = original_to_edited.get(cue.right_word_index)
        if monotonic_alignment and new_left is not None and new_right == new_left + 1:
            retained.append(cue)
        else:
            retained.append(
                cue.model_copy(update={"pause_duration_ms": None, "pitch_direction": "unknown"})
            )
    return retained
