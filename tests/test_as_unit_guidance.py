"""Synthetic acoustic evidence tests for structured AS-unit suggestions."""

import asyncio
import json
from contextlib import asynccontextmanager

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app import agent
from app.prosody import BoundaryCue
from app.transcription import WordTiming


def words_for(text: str) -> list[WordTiming]:
    tokens = text.split()
    return [
        WordTiming(index=index, text=token, start=index * 0.2, end=(index + 1) * 0.2)
        for index, token in enumerate(tokens)
    ]


def install_model(monkeypatch, function):
    @asynccontextmanager
    async def configured():
        yield FunctionModel(function)

    monkeypatch.setattr(agent, "configured_model", configured)


def output(info, segments):
    return ModelResponse(
        parts=[ToolCallPart(info.output_tools[0].name, {"segments": segments})]
    )


def test_as_unit_agent_uses_word_linked_acoustics_and_preserves_validation(monkeypatch):
    transcript = "😀 We packed the toys, then they went home."
    source_transcript = transcript.removeprefix("😀 ")
    words = words_for(source_transcript)
    cues = [
        BoundaryCue(
            left_word_index=3,
            right_word_index=4,
            pause_duration_ms=600,
            pitch_direction="falling",
        )
    ]
    request = agent.AsUnitAnalysisRequest(
        original_transcript=source_transcript,
        transcript=transcript,
        words=words,
        boundary_cues=cues,
        manual_prosodic_cues="The speaker marks the second clause as a topic shift.",
    )
    calls = []

    def model(messages, info):
        payload = json.loads(messages[0].parts[0].content)
        calls.append(payload)
        evidence = next(
            item
            for item in payload["word_boundary_acoustic_evidence"]
            if item["left_word_index"] == 3
        )
        assert evidence["left_word_index"] == 3
        assert evidence["left_word"] == "toys,"
        assert evidence["left_word_start"] == pytest.approx(0.6)
        assert evidence["left_word_end"] == pytest.approx(0.8)
        assert evidence["right_word_index"] == 4
        assert evidence["right_word"] == "then"
        assert evidence["right_word_start"] == pytest.approx(0.8)
        assert evidence["right_word_end"] == pytest.approx(1.0)
        assert evidence["pause_duration_ms"] == 600
        assert evidence["pitch_direction"] == "falling"
        assert payload["whisper_word_timestamps"][3]["text"] == "toys,"
        assert payload["manual_prosodic_cues"] == (
            "The speaker marks the second clause as a topic shift."
        )
        instructions = " ".join(agent.build_as_unit_instructions().lower().split())
        assert "an independent clause or a subclausal unit" in instructions
        assert "coordinate verb phrases normally remain within one as-unit" in instructions
        assert "falling or rising intonation" in instructions
        assert "pause of at least 500 ms alone is not sufficient" in instructions
        assert "punctuation mark alone is not sufficient" in instructions
        assert "sentence boundaries do" in instructions
        assert "not automatically imply as-unit boundaries" in instructions
        assert "never invent or infer missing acoustic evidence" in instructions
        return output(info, ["rewritten"] if len(calls) == 1 else [transcript])

    install_model(monkeypatch, model)
    result = asyncio.run(agent.suggest_as_units(request))

    assert result.segments == [transcript]
    assert result.boundary_positions == []
    assert result.prosody_status == "acoustic_and_user_supplied"
    assert len(calls) == 2


def test_editing_transcript_invalidates_only_disrupted_boundary_evidence(monkeypatch):
    original = "we left and returned"
    request = agent.AsUnitAnalysisRequest(
        original_transcript=original,
        transcript="we quickly left and returned",
        words=words_for(original),
        boundary_cues=[
            BoundaryCue(left_word_index=0, right_word_index=1,
                        pause_duration_ms=600, pitch_direction="falling"),
            BoundaryCue(left_word_index=1, right_word_index=2,
                        pause_duration_ms=250, pitch_direction="flat"),
        ],
    )

    def model(messages, info):
        payload = json.loads(messages[-1].parts[0].content)
        assert payload["word_boundary_acoustic_evidence"][0]["pause_duration_ms"] is None
        assert payload["word_boundary_acoustic_evidence"][0]["pitch_direction"] == "unknown"
        assert payload["word_boundary_acoustic_evidence"][1]["pause_duration_ms"] == 250
        assert payload["word_boundary_acoustic_evidence"][1]["pitch_direction"] == "flat"
        return output(info, [request.transcript])

    install_model(monkeypatch, model)
    result = asyncio.run(agent.suggest_as_units(request))

    assert result.segments == [request.transcript]


def test_missing_acoustics_are_unknown_and_prompt_distinguishes_sentence_boundaries(monkeypatch):
    transcript = "We finished the task. Then we went home."
    request = agent.AsUnitAnalysisRequest(
        original_transcript=transcript,
        transcript=transcript,
        words=words_for(transcript),
        boundary_cues=[],
    )

    def model(messages, info):
        payload = json.loads(messages[-1].parts[0].content)
        assert all(
            item["pause_duration_ms"] is None
            and item["pitch_direction"] == "unknown"
            for item in payload["word_boundary_acoustic_evidence"]
        )
        instructions = " ".join(agent.build_as_unit_instructions().lower().split())
        assert "sentence boundaries do" in instructions
        assert "not automatically imply as-unit boundaries" in instructions
        assert "falling pitch" in instructions and "clear content shift" in instructions
        assert "never invent or infer missing acoustic evidence" in instructions
        return output(info, [transcript])

    install_model(monkeypatch, model)
    result = asyncio.run(agent.suggest_as_units(request))

    assert result.segments == [transcript]


def test_strong_pause_and_falling_pitch_do_not_override_continuous_clause(monkeypatch):
    transcript = "I like tea and coffee."
    request = agent.AsUnitAnalysisRequest(
        original_transcript=transcript,
        transcript=transcript,
        words=words_for(transcript),
        boundary_cues=[
            BoundaryCue(left_word_index=2, right_word_index=3,
                        pause_duration_ms=700, pitch_direction="falling")
        ],
    )

    def model(messages, info):
        payload = json.loads(messages[-1].parts[0].content)
        evidence = payload["word_boundary_acoustic_evidence"][2]
        assert evidence["pause_duration_ms"] == 700
        assert evidence["pitch_direction"] == "falling"
        instructions = " ".join(agent.build_as_unit_instructions().lower().split())
        assert "prioritize syntactic structure" in instructions
        assert "pause of at least 500 ms alone is not sufficient" in instructions
        assert "pitch change alone is not sufficient" in instructions
        return output(info, [transcript])

    install_model(monkeypatch, model)
    result = asyncio.run(agent.suggest_as_units(request))

    assert result.segments == [transcript]


def test_shared_prompt_builder_keeps_rules_separate_from_examples():
    example = "Input: synthetic example. Output: one exact segment."

    zero_shot = agent.build_as_unit_instructions()
    candidate = agent.build_as_unit_instructions((example,))

    assert candidate.startswith(zero_shot)
    assert "Prompting examples:" in candidate
    assert example in candidate


def test_annotation_uses_only_the_explicitly_supplied_prompt_examples(monkeypatch):
    transcript = "We waited because the train was late."
    request = agent.TextAnalysisRequest(transcript=transcript)
    example = "Human-approved separate example text."
    original_agent = agent.Agent
    captured_instructions = []

    def capture_agent(*args, **kwargs):
        captured_instructions.append(kwargs["instructions"])
        return original_agent(*args, **kwargs)

    monkeypatch.setattr(agent, "Agent", capture_agent)
    install_model(monkeypatch, lambda messages, info: output(info, [transcript]))

    asyncio.run(agent.suggest_as_units(request, prompt_examples=(example,)))

    assert captured_instructions == [agent.build_as_unit_instructions((example,))]
