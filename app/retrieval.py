"""Transcript-scoped chunking, external embeddings, pgvector search, and Q&A."""

from __future__ import annotations

import asyncio
import hashlib
import math
import os
from uuid import UUID, uuid4

import psycopg
from openai import APIError, AsyncOpenAI
from pydantic import BaseModel, Field, field_validator

from app import agent, database
from app.agent import (
    AnnotationFailed,
    AnnotationInvalid,
    AnnotationTimedOut,
    AnnotationUnavailable,
)

EMBEDDING_DIMENSIONS = 1536
DEFAULT_CHUNK_CHARACTERS = 1200
DEFAULT_CHUNK_OVERLAP = 120
MAX_RETRIEVED_PASSAGES = 4
NO_EVIDENCE_ANSWER = "I couldn't find enough information in this transcript to answer that question."


class EmbeddingUnavailable(Exception):
    """External embedding service is unavailable or returned invalid output."""


class RetrievalUnavailable(Exception):
    """Transcript retrieval storage is unavailable."""


class TranscriptNotFound(Exception):
    """The selected saved transcript does not exist."""


class TranscriptChunk(BaseModel):
    transcript_id: UUID
    chunk_index: int
    start_char: int
    end_char: int
    content: str


class SourceReference(BaseModel):
    transcript_id: UUID
    chunk_id: UUID
    chunk_index: int
    start_char: int
    end_char: int
    excerpt: str


class RetrievedPassage(BaseModel):
    source: SourceReference
    similarity: float


class QuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)

    @field_validator("question")
    @classmethod
    def validate_question(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("A nonblank question is required.")
        return value


class AnswerResponse(BaseModel):
    transcript_id: UUID
    answer: str
    sources: list[SourceReference]


def chunk_transcript(
    transcript_id: UUID,
    text: str,
    *,
    max_chars: int = DEFAULT_CHUNK_CHARACTERS,
    overlap: int = DEFAULT_CHUNK_OVERLAP,
) -> list[TranscriptChunk]:
    """Split exact transcript character ranges into bounded overlapping chunks."""
    if max_chars < 1 or overlap < 0 or overlap >= max_chars:
        raise ValueError("Chunk size and overlap are invalid.")
    if not text.strip():
        return []
    chunks: list[TranscriptChunk] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        content = text[start:end]
        if content.strip():
            chunks.append(
                TranscriptChunk(
                    transcript_id=transcript_id,
                    chunk_index=len(chunks),
                    start_char=start,
                    end_char=end,
                    content=content,
                )
            )
        if end == len(text):
            break
        start = end - overlap
    return chunks


def transcript_content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _embedding_configuration() -> tuple[str, str, str]:
    token = os.environ.get("EMBEDDING_API_TOKEN")
    gateway = os.environ.get("EMBEDDING_API_GATEWAY")
    model = os.environ.get("EMBEDDING_MODEL")
    if not all(value and value.strip() for value in (token, gateway, model)):
        raise EmbeddingUnavailable("Transcript embeddings are not configured on the server.")
    assert token is not None and gateway is not None and model is not None
    return token, gateway, model


async def embed_texts(texts: list[str]) -> list[list[float]]:
    """Request vectors from the configured external OpenAI-compatible API."""
    if not texts:
        return []
    token, gateway, model = _embedding_configuration()
    try:
        async with AsyncOpenAI(
            api_key=token,
            base_url=gateway,
            max_retries=0,
            timeout=30,
        ) as client:
            response = await client.embeddings.create(model=model, input=texts)
        items = sorted(response.data, key=lambda item: item.index)
        if len(items) != len(texts) or [item.index for item in items] != list(range(len(texts))):
            raise EmbeddingUnavailable("The embedding service returned invalid output.")
        vectors = [list(item.embedding) for item in items]
        if any(
            len(vector) != EMBEDDING_DIMENSIONS
            or any(not math.isfinite(float(value)) for value in vector)
            for vector in vectors
        ):
            raise EmbeddingUnavailable("The embedding service returned invalid output.")
        return [[float(value) for value in vector] for vector in vectors]
    except EmbeddingUnavailable:
        raise
    except (APIError, OSError, RuntimeError, ValueError, TypeError):
        raise EmbeddingUnavailable("Transcript embeddings are temporarily unavailable.") from None


def _vector_literal(values: list[float]) -> str:
    if len(values) != EMBEDDING_DIMENSIONS or any(not math.isfinite(value) for value in values):
        raise ValueError("Embedding vector has invalid dimensions or values.")
    return "[" + ",".join(format(value, ".9g") for value in values) + "]"


def index_is_current(transcript_id: UUID, content_hash: str, expected_chunks: int) -> bool:
    """Check that every chunk stored for the transcript matches its current text."""
    connection = None
    try:
        connection = database.connect_database()
        with connection:
            row = connection.execute(
                "SELECT count(*) AS count, count(DISTINCT content_hash) AS hashes, "
                "min(content_hash) AS content_hash FROM transcript_chunks WHERE transcript_id = %s",
                (transcript_id,),
            ).fetchone()
            return (
                row is not None
                and row["count"] == expected_chunks
                and row["hashes"] == 1
                and row["content_hash"].strip() == content_hash
            )
    except (database.DatabaseUnavailable, psycopg.Error, OSError, TypeError, KeyError):
        raise RetrievalUnavailable("Transcript search is temporarily unavailable.") from None
    finally:
        if connection is not None:
            connection.close()


def replace_transcript_index(
    chunks: list[TranscriptChunk], vectors: list[list[float]], content_hash: str
) -> None:
    """Atomically replace stale chunks only after all external vectors exist."""
    if len(chunks) != len(vectors):
        raise ValueError("Each transcript chunk must have one embedding.")
    if not chunks:
        return
    transcript_id = chunks[0].transcript_id
    if any(chunk.transcript_id != transcript_id for chunk in chunks):
        raise ValueError("An index operation must contain one transcript.")
    prepared = [
        (
            uuid4(),
            transcript_id,
            chunk.chunk_index,
            chunk.start_char,
            chunk.end_char,
            chunk.content,
            content_hash,
            _vector_literal(vector),
        )
        for chunk, vector in zip(chunks, vectors, strict=True)
    ]
    connection = None
    try:
        connection = database.connect_database()
        with connection:
            connection.execute(
                "DELETE FROM transcript_chunks WHERE transcript_id = %s",
                (transcript_id,),
            )
            with connection.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO transcript_chunks "
                    "(chunk_id, transcript_id, chunk_index, start_char, end_char, content, content_hash, embedding) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s::vector)",
                    prepared,
                )
    except (database.DatabaseUnavailable, psycopg.Error, OSError):
        raise RetrievalUnavailable("Transcript search is temporarily unavailable.") from None
    finally:
        if connection is not None:
            connection.close()


def search_index(
    transcript_id: UUID,
    query_vector: list[float],
    *,
    limit: int = MAX_RETRIEVED_PASSAGES,
) -> list[RetrievedPassage]:
    """Return cosine-nearest chunks belonging only to the selected transcript."""
    vector_text = _vector_literal(query_vector)
    connection = None
    try:
        connection = database.connect_database()
        with connection:
            rows = connection.execute(
                "SELECT chunk_id, transcript_id, chunk_index, start_char, end_char, content, "
                "1 - (embedding <=> %s::vector) AS similarity "
                "FROM transcript_chunks WHERE transcript_id = %s "
                "ORDER BY embedding <=> %s::vector LIMIT %s",
                (vector_text, transcript_id, vector_text, limit),
            ).fetchall()
            return [
                RetrievedPassage(
                    source=SourceReference(
                        transcript_id=row["transcript_id"],
                        chunk_id=row["chunk_id"],
                        chunk_index=row["chunk_index"],
                        start_char=row["start_char"],
                        end_char=row["end_char"],
                        excerpt=row["content"],
                    ),
                    similarity=float(row["similarity"]),
                )
                for row in rows
            ]
    except (database.DatabaseUnavailable, psycopg.Error, OSError, TypeError, KeyError, ValueError):
        raise RetrievalUnavailable("Transcript search is temporarily unavailable.") from None
    finally:
        if connection is not None:
            connection.close()


async def _ensure_indexed(
    transcript_id: UUID,
    text: str,
    chunks: list[TranscriptChunk],
    content_hash: str,
) -> None:
    current = await asyncio.to_thread(
        index_is_current, transcript_id, content_hash, len(chunks)
    )
    if not current:
        chunk_vectors = await embed_texts([chunk.content for chunk in chunks])
        await asyncio.to_thread(
            replace_transcript_index, chunks, chunk_vectors, content_hash
        )


def _build_answer_response(
    transcript_id: UUID,
    passages: list[RetrievedPassage],
    result: agent.GroundedAnswer,
) -> AnswerResponse:
    if result.insufficient_evidence:
        return AnswerResponse(
            transcript_id=transcript_id,
            answer=NO_EVIDENCE_ANSWER,
            sources=[],
        )
    by_id = {passage.source.chunk_id: passage.source for passage in passages}
    sources = [by_id[chunk_id] for chunk_id in result.source_chunk_ids]
    return AnswerResponse(transcript_id=transcript_id, answer=result.answer, sources=sources)


async def answer_question(transcript_id: UUID, question: str) -> AnswerResponse:
    """Refresh stale selected-transcript embeddings and answer with cited chunks."""
    request = QuestionRequest(question=question)
    if not request.question.strip():
        raise ValueError("A nonblank question is required.")
    try:
        saved = await asyncio.to_thread(database.get_transcript, transcript_id)
    except database.DatabaseUnavailable:
        raise RetrievalUnavailable("Transcript search is temporarily unavailable.") from None
    if saved is None:
        raise TranscriptNotFound from None

    text = saved.edited_transcript
    chunks = chunk_transcript(transcript_id, text)
    if not chunks:
        return AnswerResponse(
            transcript_id=transcript_id,
            answer=NO_EVIDENCE_ANSWER,
            sources=[],
        )
    digest = transcript_content_hash(text)
    await _ensure_indexed(transcript_id, text, chunks, digest)
    query_vector = (await embed_texts([request.question]))[0]
    passages = await asyncio.to_thread(search_index, transcript_id, query_vector)
    if not passages:
        return AnswerResponse(
            transcript_id=transcript_id,
            answer=NO_EVIDENCE_ANSWER,
            sources=[],
        )
    try:
        result = await agent.answer_from_passages(request.question, passages)
    except (AnnotationUnavailable, AnnotationFailed, AnnotationInvalid, AnnotationTimedOut):
        raise RetrievalUnavailable("Question answering is temporarily unavailable.") from None
    return _build_answer_response(transcript_id, passages, result)
