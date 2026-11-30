import numpy as np
import pytest

from app import prosody
from app.prosody import (
    BoundaryCue,
    SilenceInterval,
    _classify_pitch_window,
    detect_silence_intervals,
    extract_prosody,
    preserve_cues_after_edit,
)
from app.transcription import WordTiming

SAMPLE_RATE = 16_000


@pytest.mark.parametrize(
    ("last_frequency", "expected"),
    [(170.0, "falling"), (240.0, "rising"), (210.0, "flat")],
)
def test_semitone_pitch_direction_categories(last_frequency: float, expected: str) -> None:
    frame_times = np.arange(30, dtype=np.float64) * 0.01
    f0 = np.full(30, 200.0)
    f0[20:] = last_frequency
    voiced = np.ones(30, dtype=bool)

    direction = _classify_pitch_window(f0, voiced, frame_times, 0.3)

    assert direction == expected


def test_pitch_direction_is_unknown_with_fewer_than_five_valid_frames() -> None:
    frame_times = np.arange(30, dtype=np.float64) * 0.01
    voiced = np.zeros(30, dtype=bool)
    voiced[:4] = True

    direction = _classify_pitch_window(np.full(30, 200.0), voiced, frame_times, 0.3)

    assert direction == "unknown"


def tone(frequency: float, duration: float) -> np.ndarray:
    times = np.arange(round(duration * SAMPLE_RATE), dtype=np.float32) / SAMPLE_RATE
    return (0.4 * np.sin(2 * np.pi * frequency * times)).astype(np.float32)


def test_rms_silence_interval_measures_synthetic_pause_endpoints() -> None:
    samples = np.concatenate((tone(160, 0.5), np.zeros(10_400, dtype=np.float32), tone(160, 0.5)))

    intervals = detect_silence_intervals(samples)

    assert len(intervals) == 1
    assert abs((intervals[0].end - intervals[0].start) - 0.65) <= 0.03


def test_pyin_classifies_synthetic_falling_pitch() -> None:
    duration = 0.8
    times = np.arange(round(duration * SAMPLE_RATE), dtype=np.float32) / SAMPLE_RATE
    slope = (110.0 - 190.0) / 0.6
    phase = 2 * np.pi * (190.0 * times + 0.5 * slope * times**2)
    samples = (0.4 * np.sin(phase)).astype(np.float32)
    words = [
        WordTiming(index=0, text=" falling", start=0.05, end=0.6),
        WordTiming(index=1, text=" now", start=0.65, end=0.78),
    ]

    cues = extract_prosody(samples, words)

    assert cues[0].pitch_direction == "falling"


def test_extracted_pause_is_linked_to_its_adjacent_word_pair() -> None:
    samples = np.concatenate((tone(160, 0.5), np.zeros(10_400, dtype=np.float32), tone(160, 0.5)))
    words = [
        WordTiming(index=0, text=" first", start=0.05, end=0.5),
        WordTiming(index=1, text=" second", start=1.15, end=1.45),
    ]

    cues = extract_prosody(samples, words)

    assert cues == [
        BoundaryCue(
            left_word_index=0,
            right_word_index=1,
            pause_duration_ms=650,
            pitch_direction="flat",
        )
    ]


def test_pause_overlapping_a_word_boundary_is_not_assigned_by_midpoint(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    words = [
        WordTiming(index=0, text=" first", start=0.0, end=0.2),
        WordTiming(index=1, text=" second", start=0.5, end=0.7),
    ]
    monkeypatch.setattr(
        prosody,
        "detect_silence_intervals",
        lambda _samples: [SilenceInterval(start=0.15, end=0.55)],
    )
    monkeypatch.setattr(prosody, "_pitch_directions", lambda _samples, _words: ["unknown"])

    cues = extract_prosody(np.zeros(1_000, dtype=np.float32), words)

    assert cues[0].pause_duration_ms is None


def test_editing_nonadjacent_words_invalidates_pause_and_pitch_cues() -> None:
    words = [
        WordTiming(index=0, text=" we", start=0.0, end=0.1),
        WordTiming(index=1, text=" left", start=0.2, end=0.3),
        WordTiming(index=2, text=" and", start=0.4, end=0.5),
        WordTiming(index=3, text=" returned", start=0.6, end=0.8),
    ]
    original = [
        BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=550, pitch_direction="falling"),
        BoundaryCue(left_word_index=1, right_word_index=2, pause_duration_ms=None, pitch_direction="flat"),
        BoundaryCue(left_word_index=2, right_word_index=3, pause_duration_ms=250, pitch_direction="rising"),
    ]

    aligned = preserve_cues_after_edit(words, original, "we quickly left and returned")

    assert aligned == [
        BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=None, pitch_direction="unknown"),
        BoundaryCue(left_word_index=1, right_word_index=2, pause_duration_ms=None, pitch_direction="flat"),
        BoundaryCue(left_word_index=2, right_word_index=3, pause_duration_ms=250, pitch_direction="rising"),
    ]


def test_unchanged_repeated_word_sequence_preserves_cues_by_original_indices() -> None:
    words = [
        WordTiming(index=0, text=" no", start=0.0, end=0.1),
        WordTiming(index=1, text=" no", start=0.2, end=0.3),
        WordTiming(index=2, text=" today", start=0.4, end=0.5),
    ]
    original = [
        BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=600, pitch_direction="falling"),
        BoundaryCue(left_word_index=1, right_word_index=2, pause_duration_ms=300, pitch_direction="flat"),
    ]

    aligned = preserve_cues_after_edit(words, original, "no no today")

    assert aligned == original


def test_edited_repeated_word_sequence_keeps_only_unambiguous_adjacent_cues() -> None:
    words = [
        WordTiming(index=0, text=" no", start=0.0, end=0.1),
        WordTiming(index=1, text=" no", start=0.2, end=0.3),
        WordTiming(index=2, text=" today", start=0.4, end=0.5),
    ]
    original = [
        BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=600, pitch_direction="falling"),
        BoundaryCue(left_word_index=1, right_word_index=2, pause_duration_ms=300, pitch_direction="flat"),
    ]

    aligned = preserve_cues_after_edit(words, original, "no no really today")

    assert aligned == [
        BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=None, pitch_direction="unknown"),
        BoundaryCue(left_word_index=1, right_word_index=2, pause_duration_ms=None, pitch_direction="unknown"),
    ]


def test_reordered_word_sequence_invalidates_nonmonotonic_cue_alignment() -> None:
    words = [
        WordTiming(index=0, text=" A", start=0.0, end=0.1),
        WordTiming(index=1, text=" B", start=0.2, end=0.3),
        WordTiming(index=2, text=" C", start=0.4, end=0.5),
        WordTiming(index=3, text=" D", start=0.6, end=0.7),
    ]
    cues = [
        BoundaryCue(
            left_word_index=1,
            right_word_index=2,
            pause_duration_ms=550,
            pitch_direction="falling",
        )
    ]

    aligned = preserve_cues_after_edit(words, cues, "A D B C")

    assert aligned == [
        BoundaryCue(
            left_word_index=1,
            right_word_index=2,
            pause_duration_ms=None,
            pitch_direction="unknown",
        )
    ]
