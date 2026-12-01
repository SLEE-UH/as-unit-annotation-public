"""Build the versioned case file from the independent manual-annotation packet."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
PACKET = ROOT / "evals" / "manual_annotation_inputs_v1.md"
OUTPUT = ROOT / "evals" / "cases" / "v1.jsonl"
WORD = re.compile(r"\w+(?:['\u2019]\w+)*", flags=re.UNICODE)
ROW = re.compile(
    r"^- `(?P<left>[^`]+)`(?P<label_context>[^:]*): "
    r"(?P<terminal>excerpt-final )?pause (?P<pause>\d+) ms; pitch "
    r"(?P<pitch>.*)$"
)
PITCH_DIRECTION = re.compile(r"\((falling|rising|flat)\)")
PITCH_VALUE = re.compile(r"change ([-+\u2212]?\d+(?:\.\d+)?) semitones")

REFERENCES: dict[str, list[tuple[str, int, str]]] = {
    "case_04": [("arrived", 0, "but")],
    "case_05": [("one", 0, "the")],
    "case_06": [("tomorrow", 0, "or")],
    "case_08": [("her", 0, "but")],
    "case_15": [("again", 0, "so")],
}


def _parse_observation(row: str, words: list[str], case_id: str,
                       previous_left_index: int) -> tuple[dict[str, Any], int] | None:
    match = ROW.match(row)
    if match is None:
        return None
    context = match.group("label_context")
    candidates = [
        index for index, word in enumerate(words)
        if word.casefold() == match.group("left").casefold()
        and index > previous_left_index
        and (
            (wanted := re.search(r"after `([^`]+)`", context)) is None
            or (index > 0 and words[index - 1].casefold() == wanted.group(1).casefold())
        )
    ]
    if not candidates:
        raise ValueError(f"Word association is ambiguous for {case_id}.")
    left_index = candidates[0]
    terminal = match.group("terminal") is not None
    right_index = None if terminal else left_index + 1
    if right_index is not None and right_index >= len(words):
        raise ValueError(f"Nonterminal cue has no following word in {case_id}.")
    pitch = match.group("pitch")
    direction = PITCH_DIRECTION.search(pitch)
    value = PITCH_VALUE.search(pitch)
    semitones = float(value.group(1).replace("\u2212", "-")) if value else None
    reason = pitch.partition("(")[2].rstrip(")") if pitch.startswith("unknown") else None
    return ({
        "left_word_index": left_index,
        "left_word": words[left_index],
        "right_word_index": right_index,
        "right_word": words[right_index] if right_index is not None else None,
        "pause_duration_ms": int(match.group("pause")),
        "pitch_direction": direction.group(1) if direction else "unknown",
        "pitch_change_semitones": semitones,
        "acoustic_status": reason or None,
        "is_terminal_observation": terminal,
        "representable_as_internal_word_pair": not terminal,
    }, left_index)


def _read_transcript(body: str, case_id: str) -> str:
    match = re.search(
        r"\*\*Transcript\*\*\s+(.+?)\s+\*\*Acoustic observations\*\*",
        body,
        flags=re.DOTALL,
    )
    if match is None:
        raise ValueError(f"Transcript section missing for {case_id}.")
    return match.group(1)


def _parse_observations(body: str, words: list[str], case_id: str) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    previous_left_index = -1
    for row in body.splitlines():
        parsed = _parse_observation(row, words, case_id, previous_left_index)
        if parsed is not None:
            observation, previous_left_index = parsed
            observations.append(observation)
    return observations


def _reference_pairs(case_id: str, words: list[str]) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    for left_text, occurrence, right_text in REFERENCES.get(case_id, []):
        matching = [i for i, word in enumerate(words) if word.casefold() == left_text.casefold()]
        if occurrence >= len(matching):
            raise ValueError(f"Reference word not found in {case_id}: {left_text}")
        left_index = matching[occurrence]
        right_index = left_index + 1
        if words[right_index].casefold() != right_text.casefold():
            raise ValueError(f"Reference word pair mismatch in {case_id}.")
        pairs.append({
            "left_word_index": left_index,
            "left_word": words[left_index],
            "right_word_index": right_index,
            "right_word": words[right_index],
        })
    return pairs


def _reference_segments(transcript: str, spans: list[tuple[int, int]],
                        pairs: list[dict[str, Any]], case_id: str) -> list[str]:
    cuts = sorted(pair["right_word_index"] for pair in pairs)
    offsets = [spans[cut][0] for cut in cuts]
    prior = 0
    segments = []
    for offset in offsets:
        segments.append(transcript[prior:offset])
        prior = offset
    segments.append(transcript[prior:])
    if "".join(segments) != transcript:
        raise ValueError(f"Reference segmentation changed transcript in {case_id}.")
    return segments


def _make_case(case_id: str, body: str) -> dict[str, Any]:
    transcript = _read_transcript(body, case_id)
    matches = list(WORD.finditer(transcript))
    words = [match.group(0) for match in matches]
    spans = [(match.start(), match.end()) for match in matches]
    observations = _parse_observations(body, words, case_id)
    if case_id == "case_05":
        override = next(item for item in observations
                        if item["left_word_index"] == 2 and item["right_word"] == "the")
        override.update({
            "pause_duration_ms": 600,
            "pitch_direction": "falling",
            "pitch_change_semitones": None,
            "acoustic_status": "human-specified synthetic operational value",
            "human_specified_synthetic_override": True,
        })
    pairs = _reference_pairs(case_id, words)
    return {
        "case_id": case_id,
        "version": 1,
        "transcript": transcript,
        "word_tokens": words,
        "acoustic_observations": observations,
        "reference_internal_boundaries": pairs,
        "reference_segments": _reference_segments(transcript, spans, pairs, case_id),
    }


def _parse_packet() -> list[dict[str, Any]]:
    sections = re.split(r"(?m)^## Case (\d{2})\s*$", PACKET.read_text(encoding="utf-8-sig"))
    return [
        _make_case(f"case_{sections[index]}", sections[index + 1])
        for index in range(1, len(sections), 2)
    ]


def main() -> None:
    cases = _parse_packet()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases),
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
