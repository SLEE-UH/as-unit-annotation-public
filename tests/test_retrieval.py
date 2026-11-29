"""Synthetic transcript retrieval tests; provider and PostgreSQL calls are mocked."""

from __future__ import annotations

import asyncio
from itertools import pairwise
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import agent, main, retrieval
from app.database import DatabaseUnavailable, SavedTranscript
from app.prosody import BoundaryCue
from app.transcription import WordTiming

TRANSCRIPT_ID = UUID("2bb697f4-44aa-4fa0-920c-c450f43e020d")
CHUNK_ID = UUID("63143170-1e09-4a1e-9ee9-2ed0e2875661")
EMBEDDING_DIMENSIONS = retrieval.EMBEDDING_DIMENSIONS


def vector(value: float = 0.0) -> list[float]:
    return [value] * EMBEDDING_DIMENSIONS


def test_chunking_preserves_exact_character_offsets_and_overlap():
    text = "one two three four five six seven eight nine ten"

    chunks = retrieval.chunk_transcript(TRANSCRIPT_ID, text, max_chars=18, overlap=4)

    assert chunks
    assert all(text[chunk.start_char:chunk.end_char] == chunk.content for chunk in chunks)
    assert chunks[0].start_char == 0
    assert chunks[-1].end_char == len(text)
    assert all(left.start_char < right.start_char for left, right in pairwise(chunks))
    assert all(left.end_char > right.start_char for left, right in pairwise(chunks))


def test_chunking_rejects_invalid_limits_and_empty_text():
    with pytest.raises(ValueError):
        retrieval.chunk_transcript(TRANSCRIPT_ID, "text", max_chars=0, overlap=0)
    with pytest.raises(ValueError):
        retrieval.chunk_transcript(TRANSCRIPT_ID, "text", max_chars=4, overlap=4)
    assert retrieval.chunk_transcript(TRANSCRIPT_ID, " \n\t") == []


def test_embedding_configuration_is_separate_and_safe(monkeypatch):
    monkeypatch.delenv("EMBEDDING_API_TOKEN", raising=False)
    with pytest.raises(retrieval.EmbeddingUnavailable) as error:
        asyncio.run(retrieval.embed_texts(["synthetic text"]))
    assert "EMBEDDING_API_TOKEN" not in str(error.value)
    assert "synthetic text" not in str(error.value)


def test_embedding_adapter_uses_external_api_and_checks_vector_dimensions(monkeypatch):
    calls = []

    class FakeEmbeddings:
        async def create(self, *, model, input):
            calls.append((model, input))
            return type("Response", (), {"data": [type("Item", (), {"index": 0, "embedding": vector(0.25)})()]})()

    class FakeClient:
        def __init__(self, **kwargs):
            calls.append(kwargs)
            self.embeddings = FakeEmbeddings()

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(retrieval, "AsyncOpenAI", FakeClient)
    monkeypatch.setenv("EMBEDDING_API_TOKEN", "synthetic-token")
    monkeypatch.setenv("EMBEDDING_API_GATEWAY", "https://embedding.example.invalid/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "synthetic-embedding-model")

    vectors = asyncio.run(retrieval.embed_texts(["synthetic text"]))

    assert len(vectors) == 1 and len(vectors[0]) == EMBEDDING_DIMENSIONS
    assert calls[-1] == ("synthetic-embedding-model", ["synthetic text"])
    assert calls[0]["api_key"] == "synthetic-token"
    assert calls[0]["base_url"] == "https://embedding.example.invalid/v1"


def test_embedding_adapter_rejects_wrong_dimensions_without_exposing_text(monkeypatch):
    class FakeEmbeddings:
        async def create(self, *, model, input):
            return type("Response", (), {"data": [type("Item", (), {"index": 0, "embedding": [0.1]})()]})()

    class FakeClient:
        def __init__(self, **_kwargs):
            self.embeddings = FakeEmbeddings()
        async def __aenter__(self):
            return self
        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(retrieval, "AsyncOpenAI", FakeClient)
    monkeypatch.setenv("EMBEDDING_API_TOKEN", "synthetic-token")
    monkeypatch.setenv("EMBEDDING_API_GATEWAY", "https://embedding.example.invalid/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "synthetic-model")
    with pytest.raises(retrieval.EmbeddingUnavailable) as error:
        asyncio.run(retrieval.embed_texts(["synthetic-private-transcript"]))
    assert "synthetic-private-transcript" not in str(error.value)


def test_embedding_provider_failure_is_sanitized(monkeypatch):
    class FakeEmbeddings:
        async def create(self, **_kwargs):
            raise RuntimeError("synthetic-private-provider-response")

    class FakeClient:
        def __init__(self, **_kwargs):
            self.embeddings = FakeEmbeddings()
        async def __aenter__(self):
            return self
        async def __aexit__(self, *_args):
            return None

    monkeypatch.setattr(retrieval, "AsyncOpenAI", FakeClient)
    monkeypatch.setenv("EMBEDDING_API_TOKEN", "synthetic-token")
    monkeypatch.setenv("EMBEDDING_API_GATEWAY", "https://embedding.example.invalid/v1")
    monkeypatch.setenv("EMBEDDING_MODEL", "synthetic-model")
    with pytest.raises(retrieval.EmbeddingUnavailable) as error:
        asyncio.run(retrieval.embed_texts(["synthetic-private-transcript"]))
    assert "synthetic-private-provider-response" not in str(error.value)
    assert "synthetic-private-transcript" not in str(error.value)


class FakeCursor:
    def __init__(self, row=None, rows=None, connection=None):
        self.row = row
        self.rows = rows or []
        self.connection = connection

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def fetchone(self):
        return self.row

    def fetchall(self):
        return self.rows

    def executemany(self, sql, parameters):
        for params in parameters:
            self.connection.execute(sql, params)


class FakeConnection:
    def __init__(self, *, indexed_hash=None, search_rows=None, fail=False,
                 fail_on_chunk_insert=False, stored_chunks=None):
        self.indexed_hash = indexed_hash
        self.search_rows = search_rows or []
        self.statements = []
        self.fail = fail
        self.fail_on_chunk_insert = fail_on_chunk_insert
        self.rows = list(stored_chunks or [])

    def __enter__(self):
        self.snapshot = list(self.rows)
        return self

    def __exit__(self, exc_type, *_args):
        if exc_type is not None:
            self.rows = self.snapshot

    def execute(self, sql, params=None):
        self.statements.append((sql, params))
        if self.fail:
            raise psycopg.OperationalError("synthetic-private-database-detail")
        if self.fail_on_chunk_insert and "INSERT INTO transcript_chunks" in sql:
            raise psycopg.OperationalError("synthetic-private-chunk-insert-error")
        if "SELECT content_hash" in sql:
            return FakeCursor(row={"content_hash": self.indexed_hash})
        if "SELECT chunk_id" in sql:
            return FakeCursor(rows=self.search_rows)
        if "DELETE FROM transcript_chunks" in sql:
            self.rows.clear()
        if "INSERT INTO transcript_chunks" in sql:
            self.rows.append(params)
        return FakeCursor()

    def cursor(self):
        return FakeCursor(connection=self)

    def close(self):
        pass


def test_index_write_replaces_stale_chunks_only_after_embeddings_exist(monkeypatch):
    connection = FakeConnection(indexed_hash="old-hash")
    monkeypatch.setattr(retrieval.database, "connect_database", lambda: connection)
    chunks = retrieval.chunk_transcript(TRANSCRIPT_ID, "new synthetic transcript")
    vectors = [vector(0.1) for _ in chunks]

    retrieval.replace_transcript_index(chunks, vectors, "new-hash")

    sql = [statement for statement, _ in connection.statements]
    assert any("DELETE FROM transcript_chunks" in statement for statement in sql)
    assert len(connection.rows) == len(chunks)
    assert all(row[1] == TRANSCRIPT_ID for row in connection.rows)


def test_search_is_scoped_to_selected_transcript_and_builds_verifiable_source(monkeypatch):
    row = {
        "chunk_id": CHUNK_ID,
        "transcript_id": TRANSCRIPT_ID,
        "chunk_index": 0,
        "start_char": 0,
        "end_char": 26,
        "content": "We returned after the break.",
        "similarity": 0.91,
    }
    connection = FakeConnection(search_rows=[row])
    monkeypatch.setattr(retrieval.database, "connect_database", lambda: connection)

    results = retrieval.search_index(TRANSCRIPT_ID, vector(0.2))

    assert len(results) == 1
    assert results[0].source.transcript_id == TRANSCRIPT_ID
    assert results[0].source.chunk_id == CHUNK_ID
    assert results[0].source.start_char == 0
    sql, params = next((s, p) for s, p in connection.statements if "SELECT chunk_id" in s)
    assert "WHERE transcript_id = %s" in sql
    assert "ORDER BY embedding <=> %s::vector LIMIT %s" in sql
    assert params[1] == TRANSCRIPT_ID


def test_search_database_failure_is_sanitized(monkeypatch):
    monkeypatch.setattr(retrieval.database, "connect_database", lambda: FakeConnection(fail=True))
    with pytest.raises(retrieval.RetrievalUnavailable) as error:
        retrieval.search_index(TRANSCRIPT_ID, vector())
    assert "synthetic-private-database-detail" not in str(error.value)


def test_failed_chunk_replacement_rolls_back_delete_and_partial_inserts(monkeypatch):
    connection = FakeConnection(
        fail_on_chunk_insert=True,
        stored_chunks=[("old indexed chunk",)],
    )
    monkeypatch.setattr(retrieval.database, "connect_database", lambda: connection)
    chunks = retrieval.chunk_transcript(TRANSCRIPT_ID, "new synthetic chunk")

    with pytest.raises(retrieval.RetrievalUnavailable):
        retrieval.replace_transcript_index(chunks, [vector()], "new-hash")

    assert connection.rows == [("old indexed chunk",)]


def test_missing_runtime_database_configuration_is_sanitized(monkeypatch):
    def fail_connection():
        raise DatabaseUnavailable("synthetic-private-connection-string")
    monkeypatch.setattr(retrieval.database, "connect_database", fail_connection)
    with pytest.raises(retrieval.RetrievalUnavailable) as error:
        retrieval.search_index(TRANSCRIPT_ID, vector())
    assert "synthetic-private-connection-string" not in str(error.value)


def test_question_with_no_passages_returns_safe_no_evidence_without_model(monkeypatch):
    monkeypatch.setattr(retrieval.database, "get_transcript", lambda _id: saved_transcript("A synthetic saved transcript."))
    monkeypatch.setattr(retrieval, "index_is_current", lambda *_args: True)
    monkeypatch.setattr(retrieval, "embed_texts", _async_return([vector()]))
    monkeypatch.setattr(retrieval, "search_index", lambda *_args: [])
    monkeypatch.setattr(agent, "answer_from_passages", lambda *_args: pytest.fail("no evidence must skip LLM"))

    result = asyncio.run(retrieval.answer_question(TRANSCRIPT_ID, "unsupported question"))

    assert result.answer == retrieval.NO_EVIDENCE_ANSWER
    assert result.sources == []


def _async_return(value):
    async def call(*_args):
        return value
    return call


def saved_transcript(text: str) -> SavedTranscript:
    return SavedTranscript(
        id=TRANSCRIPT_ID,
        original_transcript=text,
        edited_transcript=text,
        words=[WordTiming(index=0, text=text, start=0, end=1)],
        boundary_cues=[BoundaryCue(left_word_index=0, right_word_index=1, pause_duration_ms=None, pitch_direction="unknown")],
        reviewed_segments=[text],
    )


def test_question_refreshes_outdated_index_and_passes_retrieved_sources_to_agent(monkeypatch):
    transcript = saved_transcript("Synthetic transcript passage supports the answer.")
    source = retrieval.SourceReference(
        transcript_id=TRANSCRIPT_ID, chunk_id=CHUNK_ID, chunk_index=0,
        start_char=0, end_char=len(transcript.edited_transcript),
        excerpt=transcript.edited_transcript,
    )
    passage = retrieval.RetrievedPassage(source=source, similarity=0.9)
    embed_calls = []

    monkeypatch.setattr(retrieval.database, "get_transcript", lambda _id: transcript)
    monkeypatch.setattr(retrieval, "index_is_current", lambda *_args: False)
    async def fake_embed(texts):
        embed_calls.append(texts)
        return [vector(0.1) for _ in texts]
    monkeypatch.setattr(retrieval, "embed_texts", fake_embed)
    monkeypatch.setattr(retrieval, "replace_transcript_index", lambda *_args: None)
    monkeypatch.setattr(retrieval, "search_index", lambda *_args: [passage])
    async def fake_answer(question, passages):
        assert question == "What happened?"
        assert passages == [passage]
        return agent.GroundedAnswer(answer="They returned.", source_chunk_ids=[CHUNK_ID], insufficient_evidence=False)
    monkeypatch.setattr(agent, "answer_from_passages", fake_answer)

    result = asyncio.run(retrieval.answer_question(TRANSCRIPT_ID, "What happened?"))

    assert len(embed_calls) == 2
    assert len(result.sources) == 1 and result.sources[0].chunk_id == CHUNK_ID


def test_missing_transcript_is_not_retrieved(monkeypatch):
    monkeypatch.setattr(retrieval.database, "get_transcript", lambda _id: None)
    monkeypatch.setattr(retrieval, "embed_texts", lambda *_args: pytest.fail("must not embed missing transcript"))
    with pytest.raises(retrieval.TranscriptNotFound):
        asyncio.run(retrieval.answer_question(TRANSCRIPT_ID, "Question?"))


def test_embedding_failure_does_not_replace_existing_index(monkeypatch):
    transcript = saved_transcript("Synthetic text to index.")
    monkeypatch.setattr(retrieval.database, "get_transcript", lambda _id: transcript)
    monkeypatch.setattr(retrieval, "index_is_current", lambda *_args: False)
    async def failed_embed(_texts):
        raise retrieval.EmbeddingUnavailable
    monkeypatch.setattr(retrieval, "embed_texts", failed_embed)
    monkeypatch.setattr(retrieval, "replace_transcript_index", lambda *_args: pytest.fail("stale index must remain on provider failure"))

    with pytest.raises(retrieval.EmbeddingUnavailable):
        asyncio.run(retrieval.answer_question(TRANSCRIPT_ID, "Question?"))


def test_qa_route_limits_question_and_sanitizes_service_errors(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr(main, "answer_transcript_question", lambda *_args: (_ for _ in ()).throw(DatabaseUnavailable()))

    response = client.post("/transcripts/" + str(TRANSCRIPT_ID) + "/questions", json={"question": "What happened?"})

    assert response.status_code == 503
    assert "private" not in response.text


def test_qa_route_returns_exact_source_reference_fields(monkeypatch):
    source = retrieval.SourceReference(
        transcript_id=TRANSCRIPT_ID,
        chunk_id=CHUNK_ID,
        chunk_index=1,
        start_char=12,
        end_char=38,
        excerpt="synthetic cited passage",
    )
    async def answer(_transcript_id, question):
        assert question == "What happened?"
        return retrieval.AnswerResponse(
            transcript_id=TRANSCRIPT_ID,
            answer="A synthetic answer.",
            sources=[source],
        )
    monkeypatch.setattr(main, "answer_transcript_question", answer)

    response = TestClient(main.app).post(
        f"/transcripts/{TRANSCRIPT_ID}/questions",
        json={"question": "What happened?"},
    )

    assert response.status_code == 200
    assert response.json()["sources"] == [source.model_dump(mode="json")]


def test_qa_migration_adds_transcript_scoped_pgvector_storage():
    from pathlib import Path

    migration = Path("database/migrations/002_transcript_chunks.sql").read_text(encoding="utf-8")
    assert "CREATE EXTENSION IF NOT EXISTS vector" in migration
    assert "REFERENCES transcripts(id) ON DELETE CASCADE" in migration
    assert "embedding vector(1536)" in migration
    assert "UNIQUE (transcript_id, chunk_index)" in migration


def test_runtime_database_module_does_not_apply_schema_ddl():
    from pathlib import Path

    source = Path("app/database.py").read_text(encoding="utf-8")
    assert "_prepare_schema(connection)" not in source
