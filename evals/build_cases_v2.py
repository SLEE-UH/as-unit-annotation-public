"""Normalize the 85 manually annotated cases into the version 2 dataset."""

from __future__ import annotations

import json
import re
from pathlib import Path

from evals.data import CASES_FILE, CASES_V2_FILE
from evals.scoring import lexical_spans

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "evals" / "AS_unit_annotated_cases_16-100.txt"
CASE_HEADER = re.compile(r"(?m)^Case (\d+)\s*$")
CUE = re.compile(
    r"^\s*(\d+)\s*->\s*(\d+)\s+(.+?)\s*->\s*(.+?):\s*"
    r"(?:(\d+) ms|pause unknown);\s*(falling|rising|flat|unknown) pitch\s*$"
)


def _parse_annotation(
    transcript: str,
    annotated: str,
    spans: list[tuple[int, int]],
    words: list[str],
    number: str,
) -> tuple[list[dict[str, object]], list[str]]:
    # Markers are only formatting: their whitespace is normalized to the
    # transcript's existing single inter-word spaces, with all other text exact.
    marker_gaps: list[int] = []
    pieces = re.split(r"\s*\|\s*", annotated)
    reconstructed = " ".join(pieces)
    if reconstructed != transcript:
        raise ValueError(f"Boundary markers alter transcript content in case {number}.")
    right_offset = len(pieces[0]) + 1
    for piece_index, _piece in enumerate(pieces[:-1]):
        if right_offset >= len(transcript) or not transcript[right_offset - 1].isspace():
            raise ValueError(f"Boundary is not at a word gap in case {number}.")
        gap = next((i for i, (start, _) in enumerate(spans) if start == right_offset), None)
        if gap is None or gap == 0:
            raise ValueError(f"Boundary is not an internal lexical gap in case {number}.")
        marker_gaps.append(gap - 1)
        if piece_index + 1 < len(pieces) - 1:
            right_offset += len(pieces[piece_index + 1]) + 1
    if marker_gaps != sorted(set(marker_gaps)):
        raise ValueError(f"Duplicate or unordered boundaries in case {number}.")

    boundaries = [
        {
            "left_word_index": gap,
            "left_word": words[gap],
            "right_word_index": gap + 1,
            "right_word": words[gap + 1],
        }
        for gap in marker_gaps
    ]
    cut_offsets = [spans[gap + 1][0] for gap in marker_gaps]
    segments: list[str] = []
    prior = 0
    for offset in cut_offsets:
        segments.append(transcript[prior:offset])
        prior = offset
    segments.append(transcript[prior:])
    return boundaries, segments


def _parse_cues(body: str, words: list[str], number: str) -> list[dict[str, object]]:
    cues: list[dict[str, object]] = []
    for line in body.splitlines():
        if "->" not in line:
            continue
        match = CUE.fullmatch(line)
        if match is None:
            raise ValueError(f"Unrecognized acoustic cue in case {number}: {line.strip()}")
        left_num, right_num, left_label, right_label, pause, pitch = match.groups()
        left_index, right_index = int(left_num) - 1, int(right_num) - 1
        if right_index != left_index + 1 or right_index >= len(words):
            raise ValueError(f"Cue is not an adjacent internal word pair in case {number}.")
        if (_clean_label(left_label).casefold() != words[left_index].casefold()
                or _clean_label(right_label).casefold() != words[right_index].casefold()):
            raise ValueError(f"Cue labels do not match indexed words in case {number}.")
        cues.append({
            "left_word_index": left_index,
            "left_word": words[left_index],
            "right_word_index": right_index,
            "right_word": words[right_index],
            "pause_duration_ms": int(pause) if pause is not None else None,
            "pitch_direction": pitch,
            "pitch_change_semitones": None,
            "acoustic_status": "pause unavailable" if pause is None else None,
            "is_terminal_observation": False,
            "representable_as_internal_word_pair": True,
            "human_specified_synthetic_override": False,
        })
    return cues


def _clean_label(value: str) -> str:
    return re.sub(r"^\W+|\W+$", "", value, flags=re.UNICODE)


def _case_block(number: str, body: str) -> dict[str, object]:
    transcript_match = re.search(r"(?m)^Transcript: (.+)$", body)
    annotation_match = re.search(r"(?m)^Your annotation: (.+)$", body)
    if transcript_match is None or annotation_match is None:
        raise ValueError(f"Case {number} is missing its transcript or annotation.")
    transcript = transcript_match.group(1)
    spans = lexical_spans(transcript)
    words = [transcript[start:end] for start, end in spans]
    boundaries, segments = _parse_annotation(
        transcript, annotation_match.group(1), spans, words, number
    )
    return {
        "case_id": f"case_{int(number):02d}",
        "version": 2,
        "transcript": transcript,
        "word_tokens": words,
        "acoustic_observations": _parse_cues(body, words, number),
        "reference_internal_boundaries": boundaries,
        "reference_segments": segments,
    }


def build_v2_cases() -> list[dict[str, object]]:
    original = [json.loads(line) for line in CASES_FILE.read_text(encoding="utf-8").splitlines() if line]
    for case in original:
        case["version"] = 2
        for cue in case["acoustic_observations"]:
            cue.setdefault("human_specified_synthetic_override", False)
    source = SOURCE.read_text(encoding="utf-8-sig")
    headers = list(CASE_HEADER.finditer(source))
    additions = [
        _case_block(match.group(1), source[match.end():headers[i + 1].start() if i + 1 < len(headers) else len(source)])
        for i, match in enumerate(headers)
    ]
    cases = original + additions
    if len(original) != 15 or len(additions) != 85 or [item["case_id"] for item in cases] != [f"case_{n:02d}" for n in range(1, 101)]:
        raise ValueError("Expected the ordered, complete 100-case set.")
    return cases


def main() -> None:
    cases = build_v2_cases()
    CASES_V2_FILE.parent.mkdir(parents=True, exist_ok=True)
    CASES_V2_FILE.write_text(
        "".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases),
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
