"""Minimal Neon PostgreSQL persistence for transcript review records."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from threading import Lock
from uuid import UUID, uuid4

import psycopg
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.prosody import BoundaryCue, preserve_cues_after_edit
from app.rules import boundary_offsets
from app.transcription import WordTiming

_SCHEMA_FILE = Path(__file__).resolve().parents[1] / "database" / "migrations" / "001_initial.sql"
_SCHEMA_INITIALIZED = False
_SCHEMA_LOCK = Lock()


class DatabaseUnavailable(Exception):
    """Database configuration or service is unavailable."""


class TranscriptSaveRequest(BaseModel):
    """Transcript, source timings/cues, and the reviewed exact segmentation."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    original_transcript: str = Field(min_length=1, max_length=100_000)
    edited_transcript: str = Field(min_length=1, max_length=100_000)
    words: list[WordTiming]
    boundary_cues: list[BoundaryCue]
    reviewed_segments: list[str]

    @model_validator(mode="after")
    def validate_review_links(self) -> TranscriptSaveRequest:
        boundary_offsets(self.edited_transcript, self.reviewed_segments)
        if [word.index for word in self.words] != list(range(len(self.words))):
            raise ValueError("Word indices must be contiguous and ordered.")
        if any(word.start < 0 or word.end < word.start for word in self.words):
            raise ValueError("Word timestamps must have nonnegative, ordered bounds.")
        transcript_tokens = [
            token.casefold()
            for token in re.findall(r"\w+(?:['’]\w+)*", self.original_transcript)
        ]
        timed_tokens = [
            token.casefold()
            for word in self.words
            for token in re.findall(r"\w+(?:['’]\w+)*", word.text)
        ]
        if transcript_tokens != timed_tokens:
            raise ValueError("Transcript word tokens must match the source word timings.")
        valid_pairs = {(word.index, word.index + 1) for word in self.words[:-1]}
        if any((cue.left_word_index, cue.right_word_index) not in valid_pairs for cue in self.boundary_cues):
            raise ValueError("Prosodic cues must reference adjacent transcript words.")
        return self


class SavedTranscript(BaseModel):
    id: UUID
    original_transcript: str
    edited_transcript: str
    words: list[WordTiming]
    boundary_cues: list[BoundaryCue]
    reviewed_segments: list[str]


def _connect():
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise DatabaseUnavailable from None
    try:
        from psycopg.rows import dict_row

        return psycopg.connect(database_url, row_factory=dict_row)
    except (psycopg.Error, ValueError):
        raise DatabaseUnavailable from None


def _prepare_schema(connection) -> None:
    """Apply the idempotent schema once per process before database operations."""
    global _SCHEMA_INITIALIZED
    if _SCHEMA_INITIALIZED:
        return
    with _SCHEMA_LOCK:
        if _SCHEMA_INITIALIZED:
            return
        schema = _SCHEMA_FILE.read_text(encoding="utf-8")
        with connection.transaction():
            for statement in schema.split(";"):
                if statement.strip():
                    connection.execute(statement)
        _SCHEMA_INITIALIZED = True


def save_transcript(request: TranscriptSaveRequest) -> UUID:
    """Save linked transcript, timing, cue, and reviewed annotation rows atomically."""
    transcript_id = uuid4()
    annotation_id = uuid4()
    cues = preserve_cues_after_edit(request.words, request.boundary_cues, request.edited_transcript)
    connection = _connect()
    try:
        _prepare_schema(connection)
        with connection:
            connection.execute(
                "INSERT INTO transcripts (id, original_transcript, edited_transcript) VALUES (%s, %s, %s)",
                (transcript_id, request.original_transcript, request.edited_transcript),
            )
            connection.executemany(
                "INSERT INTO word_timestamps (transcript_id, word_index, text, start_seconds, end_seconds) VALUES (%s, %s, %s, %s, %s)",
                [
                    (transcript_id, word.index, word.text, word.start, word.end)
                    for word in request.words
                ],
            )
            connection.executemany(
                "INSERT INTO prosodic_cues (transcript_id, left_word_index, right_word_index, pause_duration_ms, pitch_direction) VALUES (%s, %s, %s, %s, %s)",
                [
                    (
                        transcript_id,
                        cue.left_word_index,
                        cue.right_word_index,
                        cue.pause_duration_ms,
                        cue.pitch_direction,
                    )
                    for cue in cues
                ],
            )
            connection.execute(
                "INSERT INTO as_unit_annotations (id, transcript_id, segments, reviewed_text) VALUES (%s, %s, %s::jsonb, %s)",
                (annotation_id, transcript_id, json.dumps(request.reviewed_segments), "".join(request.reviewed_segments)),
            )
    except (psycopg.Error, OSError):
        raise DatabaseUnavailable from None
    finally:
        connection.close()
    return transcript_id


def get_transcript(transcript_id: UUID) -> SavedTranscript | None:
    """Load a saved review and all linked records after a process restart."""
    connection = _connect()
    try:
        _prepare_schema(connection)
        with connection:
            transcript = connection.execute(
                "SELECT id, original_transcript, edited_transcript FROM transcripts WHERE id = %s",
                (transcript_id,),
            ).fetchone()
            if transcript is None:
                return None
            word_rows = connection.execute(
                "SELECT word_index, text, start_seconds, end_seconds FROM word_timestamps WHERE transcript_id = %s ORDER BY word_index",
                (transcript_id,),
            ).fetchall()
            cue_rows = connection.execute(
                "SELECT left_word_index, right_word_index, pause_duration_ms, pitch_direction FROM prosodic_cues WHERE transcript_id = %s ORDER BY left_word_index",
                (transcript_id,),
            ).fetchall()
            annotation = connection.execute(
                "SELECT segments FROM as_unit_annotations WHERE transcript_id = %s",
                (transcript_id,),
            ).fetchone()
            if annotation is None:
                raise DatabaseUnavailable
            return SavedTranscript(
                id=transcript["id"],
                original_transcript=transcript["original_transcript"],
                edited_transcript=transcript["edited_transcript"],
                words=[WordTiming(index=row["word_index"], text=row["text"], start=row["start_seconds"], end=row["end_seconds"]) for row in word_rows],
                boundary_cues=[BoundaryCue(**row) for row in cue_rows],
                reviewed_segments=annotation["segments"],
            )
    except DatabaseUnavailable:
        raise
    except (psycopg.Error, OSError, ValueError, TypeError, KeyError):
        raise DatabaseUnavailable from None
    finally:
        connection.close()
