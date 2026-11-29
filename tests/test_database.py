import json
from copy import deepcopy
from uuid import UUID

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import database, main
from app.database import (
    DatabaseUnavailable,
    SavedTranscript,
    TranscriptSaveRequest,
    _connect,
    get_transcript,
    save_transcript,
)
from app.prosody import BoundaryCue
from app.transcription import WordTiming


def sample_request() -> TranscriptSaveRequest:
    return TranscriptSaveRequest(
        original_transcript="We paused, then we returned.",
        edited_transcript="We paused, then we returned.",
        words=[
            WordTiming(index=0, text=" We", start=0.0, end=0.2),
            WordTiming(index=1, text=" paused,", start=0.2, end=0.5),
            WordTiming(index=2, text=" then", start=1.1, end=1.3),
            WordTiming(index=3, text=" we", start=1.3, end=1.4),
            WordTiming(index=4, text=" returned.", start=1.4, end=1.8),
        ],
        boundary_cues=[
            BoundaryCue(
                left_word_index=1,
                right_word_index=2,
                pause_duration_ms=600,
                pitch_direction="falling",
            )
        ],
        reviewed_segments=["We paused, ", "then we returned."],
    )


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

    def executemany(self, statement, parameters):
        for params in parameters:
            self.connection.execute(statement, params)


class FakeConnection:
    def __init__(self, shared=None):
        self.shared = shared if shared is not None else {}
        self.statements = []
        self.closed = False
        self.fail_on_annotation = False

    def __enter__(self):
        self.snapshot = deepcopy(self.shared)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is not None:
            self.shared.clear()
            self.shared.update(self.snapshot)
        return False

    def transaction(self):
        return self

    def execute(self, statement, params=None):
        self.statements.append((statement, params))
        if "INSERT INTO transcripts" in statement:
            self.shared["transcript"] = {
                "id": params[0],
                "original_transcript": params[1],
                "edited_transcript": params[2],
            }
            return FakeCursor()
        if "INSERT INTO word_timestamps" in statement:
            self.shared.setdefault("words", []).append(params)
            return FakeCursor()
        if "INSERT INTO prosodic_cues" in statement:
            self.shared.setdefault("cues", []).append(params)
            return FakeCursor()
        if "INSERT INTO as_unit_annotations" in statement:
            if self.fail_on_annotation:
                raise psycopg.OperationalError("synthetic insert failure")
            self.shared["annotation"] = params
            return FakeCursor()
        if "SELECT id, original_transcript" in statement:
            return FakeCursor(row=self.shared.get("transcript"))
        if "SELECT word_index" in statement:
            return FakeCursor(rows=[
                {"word_index": row[1], "text": row[2], "start_seconds": row[3], "end_seconds": row[4]}
                for row in self.shared.get("words", [])
            ])
        if "SELECT left_word_index" in statement:
            return FakeCursor(rows=[
                {"left_word_index": row[1], "right_word_index": row[2], "pause_duration_ms": row[3], "pitch_direction": row[4]}
                for row in self.shared.get("cues", [])
            ])
        if "SELECT segments" in statement:
            annotation = self.shared["annotation"]
            return FakeCursor(row={"id": annotation[0], "segments": json.loads(annotation[2])})
        return FakeCursor()

    def cursor(self):
        return FakeCursor(connection=self)

    def close(self):
        self.closed = True


def test_save_writes_linked_transcript_words_cues_and_reviewed_annotation(monkeypatch):
    connection = FakeConnection()
    monkeypatch.setattr("app.database._connect", lambda: connection)

    record_id = save_transcript(sample_request())

    assert isinstance(record_id, UUID)
    assert any("INSERT INTO transcripts" in sql for sql, _ in connection.statements)
    assert len(connection.shared["words"]) == 5
    assert connection.shared["cues"][0][1:4] == (1, 2, 600)
    assert connection.shared["annotation"][2] == '["We paused, ", "then we returned."]'
    assert connection.closed


def test_edited_transcript_invalidates_cue_when_same_adjacent_words_are_not_preserved(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    request = sample_request().model_copy(
        update={"edited_transcript": "We paused, definitely then we returned."}
    )
    connection = FakeConnection()
    monkeypatch.setattr("app.database._connect", lambda: connection)
    save_transcript(request)

    assert connection.shared["cues"][0][3] is None
    assert connection.shared["cues"][0][4] == "unknown"


def test_saved_transcript_can_be_loaded_with_linked_records(monkeypatch):
    shared = {}
    connections = iter((FakeConnection(shared), FakeConnection(shared)))
    monkeypatch.setattr("app.database._connect", lambda: next(connections))
    record_id = save_transcript(sample_request())

    loaded = get_transcript(record_id)

    assert isinstance(loaded, SavedTranscript)
    assert loaded.id == record_id
    assert loaded.edited_transcript == "We paused, then we returned."
    assert len(loaded.words) == 5
    assert loaded.reviewed_segments == ["We paused, ", "then we returned."]


def test_failed_annotation_insert_rolls_back_all_linked_rows(monkeypatch):
    connection = FakeConnection()
    connection.fail_on_annotation = True
    monkeypatch.setattr(database, "_connect", lambda: connection)
    with pytest.raises(DatabaseUnavailable):
        save_transcript(sample_request())

    assert connection.shared == {}


def test_runtime_database_requests_do_not_apply_schema_ddl(monkeypatch):
    shared = {}
    first, second = FakeConnection(shared), FakeConnection(shared)
    connections = iter((first, second))
    monkeypatch.setattr(database, "_connect", lambda: next(connections))
    transcript_id = save_transcript(sample_request())

    loaded = get_transcript(transcript_id)

    assert loaded is not None
    assert not any("CREATE TABLE" in sql for sql, _ in first.statements)
    assert not any("CREATE TABLE" in sql for sql, _ in second.statements)


def test_save_api_rejects_segments_that_do_not_reconstruct_transcript(monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setattr("app.main.save_transcript", lambda _: pytest.fail("invalid data must not reach storage"))
    payload = sample_request().model_dump(mode="json")
    payload["reviewed_segments"] = ["content changed"]

    response = client.post("/transcripts", json=payload)

    assert response.status_code == 422


def test_database_request_rejects_word_timestamps_unrelated_to_source_text():
    payload = sample_request().model_dump()
    payload["words"][0]["text"] = " unrelated"

    with pytest.raises(ValueError, match="word tokens must match"):
        TranscriptSaveRequest.model_validate(payload)


def test_save_and_reload_api_uses_persistent_repository_contract(monkeypatch):
    client = TestClient(main.app)
    saved = sample_request()
    record_id = UUID("cb2bc560-2022-4677-9574-948d315e5726")
    stored = SavedTranscript(
        id=record_id,
        original_transcript=saved.original_transcript,
        edited_transcript=saved.edited_transcript,
        words=saved.words,
        boundary_cues=saved.boundary_cues,
        reviewed_segments=saved.reviewed_segments,
    )
    monkeypatch.setattr(main, "save_transcript", lambda _request: record_id)
    monkeypatch.setattr(main, "get_transcript", lambda _record_id: stored)

    created = client.post("/transcripts", json=saved.model_dump(mode="json"))
    reopened = client.get(f"/transcripts/{record_id}")

    assert created.status_code == 201
    assert created.json() == {"id": str(record_id)}
    assert reopened.status_code == 200
    assert reopened.json()["reviewed_segments"] == ["We paused, ", "then we returned."]


def test_database_configuration_failure_is_sanitized(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)

    with pytest.raises(DatabaseUnavailable):
        _connect()


def test_migration_links_records_and_contains_no_audio_storage():
    from pathlib import Path

    migration = Path("database/migrations/001_initial.sql").read_text(encoding="utf-8")

    assert "REFERENCES transcripts(id) ON DELETE CASCADE" in migration
    assert "REFERENCES word_timestamps(transcript_id, word_index)" in migration
    assert "CREATE TABLE IF NOT EXISTS as_unit_annotations" in migration
    assert "audio BYTEA" not in migration


def test_schema_migrations_use_separate_migration_connection(monkeypatch):
    from app import migrations

    class MigrationConnection(FakeConnection):
        def __init__(self):
            super().__init__()
            self.urls = []

        def execute(self, statement, params=None):
            self.statements.append((statement, params))
            if "SELECT 1 FROM schema_migrations" in statement:
                return FakeCursor(row=None)
            return FakeCursor()

    connection = MigrationConnection()
    monkeypatch.setenv("DATABASE_MIGRATION_URL", "postgresql://synthetic-migration.invalid/db")
    monkeypatch.setattr("app.migrations.psycopg.connect", lambda url: connection)

    applied = migrations.migrate_schema()

    assert applied == ["001_initial.sql", "002_transcript_chunks.sql"]
    sql = [statement for statement, _ in connection.statements]
    assert any("CREATE TABLE IF NOT EXISTS schema_migrations" in statement for statement in sql)
    assert any("CREATE EXTENSION IF NOT EXISTS vector" in statement for statement in sql)


def test_migration_runner_requires_migration_role_configuration(monkeypatch):
    from app.migrations import MigrationUnavailable, migrate_schema

    monkeypatch.delenv("DATABASE_MIGRATION_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql://synthetic-runtime.invalid/db")

    with pytest.raises(MigrationUnavailable):
        migrate_schema()
