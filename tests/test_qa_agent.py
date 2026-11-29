"""Pydantic AI Q&A uses only mocked structured model responses."""

import asyncio
from contextlib import asynccontextmanager
from uuid import UUID

import pytest
from pydantic_ai.messages import ModelResponse, ToolCallPart
from pydantic_ai.models.function import FunctionModel

from app import agent, retrieval

TRANSCRIPT_ID = UUID("2bb697f4-44aa-4fa0-920c-c450f43e020d")
CHUNK_ID = UUID("63143170-1e09-4a1e-9ee9-2ed0e2875661")


def passage():
    return retrieval.RetrievedPassage(
        source=retrieval.SourceReference(
            transcript_id=TRANSCRIPT_ID,
            chunk_id=CHUNK_ID,
            chunk_index=0,
            start_char=4,
            end_char=31,
            excerpt="we returned after the break",
        ),
        similarity=0.92,
    )


def install_model(monkeypatch, function):
    @asynccontextmanager
    async def configured():
        yield FunctionModel(function)
    monkeypatch.setattr(agent, "configured_model", configured)


def output(info, answer, sources, insufficient=False):
    return ModelResponse(
        parts=[ToolCallPart(info.output_tools[0].name, {
            "answer": answer,
            "source_chunk_ids": sources,
            "insufficient_evidence": insufficient,
        })]
    )


def test_grounded_answer_returns_only_verifiable_retrieved_chunk_ids(monkeypatch):
    def model(messages, info):
        payload = messages[-1].parts[0].content
        assert "we returned after the break" in str(payload)
        assert "only the supplied transcript passages" in str(messages).lower()
        return output(info, "They returned after the break.", [str(CHUNK_ID)])
    install_model(monkeypatch, model)

    result = asyncio.run(agent.answer_from_passages("What happened?", [passage()]))

    assert result.answer == "They returned after the break."
    assert result.source_chunk_ids == [CHUNK_ID]
    assert result.insufficient_evidence is False


def test_invalid_source_id_retries_once_then_returns_safe_invalid(monkeypatch):
    attempts = []
    def model(_messages, info):
        attempts.append(1)
        return output(info, "Unsupported claim.", [str(TRANSCRIPT_ID)])
    install_model(monkeypatch, model)

    with pytest.raises(agent.AnnotationInvalid):
        asyncio.run(agent.answer_from_passages("Question?", [passage()]))

    assert len(attempts) == 2


def test_agent_can_abstain_without_citations(monkeypatch):
    def model(_messages, info):
        return output(info, "The passage does not say.", [], insufficient=True)
    install_model(monkeypatch, model)

    result = asyncio.run(agent.answer_from_passages("Unsupported?", [passage()]))

    assert result.insufficient_evidence is True
    assert result.source_chunk_ids == []


def test_chat_provider_failure_is_sanitized(monkeypatch):
    def model(_messages, _info):
        raise RuntimeError("synthetic-private-chat-provider-response")
    install_model(monkeypatch, model)

    with pytest.raises(agent.AnnotationFailed) as error:
        asyncio.run(agent.answer_from_passages("Question?", [passage()]))

    assert "synthetic-private-chat-provider-response" not in str(error.value)
