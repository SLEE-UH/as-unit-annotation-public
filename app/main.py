"""FastAPI routes for text analysis, transient audio processing, and saved reviews."""

import os
from collections.abc import Awaitable, Callable
from pathlib import Path
from threading import Lock
from typing import Annotated, BinaryIO
from uuid import UUID

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from app.agent import (
    AnalysisResponse,
    AnnotationFailed,
    AnnotationInvalid,
    AnnotationTimedOut,
    AnnotationUnavailable,
    AsUnitAnalysisRequest,
    AudioAnalysisRequest,
    TextAnalysisRequest,
    TextAnalysisResponse,
    suggest_as_units,
)
from app.database import (
    DatabaseUnavailable,
    SavedTranscript,
    TranscriptSaveRequest,
    get_transcript,
    save_transcript,
)
from app.prosody import BoundaryCue, extract_prosody
from app.retrieval import (
    AnswerResponse,
    EmbeddingUnavailable,
    QuestionRequest,
    RetrievalUnavailable,
    TranscriptNotFound,
)
from app.retrieval import (
    answer_question as answer_transcript_question,
)
from app.telemetry import configure_safe_telemetry
from app.transcription import (
    AudioTooLongError,
    InvalidAudioError,
    WordTiming,
    process_mp3,
)


def _api_docs_options(environment: str | None = None) -> dict[str, str | None]:
    """Return FastAPI docs routes enabled locally and disabled in production."""
    runtime_environment = (
        environment if environment is not None else os.environ.get("APP_ENV", "development")
    )
    production = runtime_environment == "production"
    return {
        "docs_url": None if production else "/docs",
        "redoc_url": None if production else "/redoc",
        "openapi_url": None if production else "/openapi.json",
    }


app = FastAPI(title="Automatic AS-unit Annotation Application", **_api_docs_options())
configure_safe_telemetry()
PAGE_FILE = Path(__file__).with_name("page.html")
_AUDIO_PROCESSING_LOCK = Lock()


class TranscriptionResponse(BaseModel):
    transcript: str
    words: list[WordTiming]
    boundary_cues: list[BoundaryCue]


@app.get("/", response_class=FileResponse)
def show_page() -> FileResponse:
    """Serve the transcription and review page with the existing text workflow."""
    return FileResponse(PAGE_FILE, media_type="text/html")


@app.post("/analyze", response_model=AnalysisResponse)
async def analyze_audio(
    audio: Annotated[UploadFile, File()],
) -> AnalysisResponse:
    """Preserve the original placeholder endpoint for the legacy workflow."""
    request = AudioAnalysisRequest(filename=audio.filename or "")

    # The request model defines the submitted filename; no audio data is used.
    _ = request

    return AnalysisResponse(
        transcript="[Placeholder transcript — transcription is not implemented.]",
        prosodic_features="[Placeholder prosody — no features extracted.]",
        as_unit_annotation=(
            "[Placeholder AS-unit annotation — no boundaries predicted.]"
        ),
    )


AnnotationRequest = TextAnalysisRequest | AsUnitAnalysisRequest
Annotator = Callable[[AnnotationRequest], Awaitable[TextAnalysisResponse]]


def get_annotator() -> Annotator:
    return suggest_as_units


@app.post("/analyze-text", response_model=TextAnalysisResponse)
async def analyze_text(
    request: TextAnalysisRequest,
    annotate: Annotated[Annotator, Depends(get_annotator)],
) -> TextAnalysisResponse:
    """Analyze synthetic text; keep all provider configuration server-side."""
    try:
        return await annotate(request)
    except AnnotationUnavailable:
        raise HTTPException(503, "Text analysis is not configured on the server.") from None
    except AnnotationTimedOut:
        raise HTTPException(504, "Text analysis timed out. Please try again.") from None
    except AnnotationInvalid:
        raise HTTPException(502, "The model could not return valid segmentation.") from None
    except AnnotationFailed:
        raise HTTPException(502, "Text analysis is temporarily unavailable.") from None


@app.post("/suggest-as-units", response_model=TextAnalysisResponse)
async def suggest_audio_as_units(
    request: AsUnitAnalysisRequest,
    annotate: Annotated[Annotator, Depends(get_annotator)],
) -> TextAnalysisResponse:
    """Suggest segments using aligned word timings and acoustic evidence."""
    try:
        return await annotate(request)
    except AnnotationUnavailable:
        raise HTTPException(503, "Text analysis is not configured on the server.") from None
    except AnnotationTimedOut:
        raise HTTPException(504, "Text analysis timed out. Please try again.") from None
    except AnnotationInvalid:
        raise HTTPException(502, "The model could not return valid segmentation.") from None
    except AnnotationFailed:
        raise HTTPException(502, "Text analysis is temporarily unavailable.") from None


def _analyze_uploaded_mp3(audio_source: bytes | BinaryIO) -> TranscriptionResponse:
    """Run one audio pipeline at a time to bound model and signal memory use."""
    with _AUDIO_PROCESSING_LOCK:
        samples, result = process_mp3(audio_source)
        cues = extract_prosody(samples, result.words)
        return TranscriptionResponse(
            transcript=result.transcript,
            words=result.words,
            boundary_cues=cues,
        )


@app.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe_audio(
    audio: Annotated[UploadFile, File()],
) -> TranscriptionResponse:
    """Transcribe and analyze an English MP3 without retaining its audio."""
    try:
        return await run_in_threadpool(_analyze_uploaded_mp3, audio.file)
    except AudioTooLongError:
        raise HTTPException(413, "Audio must be 120 seconds or shorter.") from None
    except InvalidAudioError:
        raise HTTPException(422, "The uploaded MP3 could not be analyzed.") from None
    except (OSError, RuntimeError, ValueError):
        raise HTTPException(502, "Audio analysis is temporarily unavailable.") from None


@app.post("/transcripts", status_code=201)
async def save_reviewed_transcript(
    request: TranscriptSaveRequest,
) -> dict[str, UUID]:
    """Persist transcript analysis and reviewed AS-unit segments in Neon."""
    try:
        return {"id": await run_in_threadpool(save_transcript, request)}
    except DatabaseUnavailable:
        raise HTTPException(503, "Transcript storage is temporarily unavailable.") from None


@app.get("/transcripts/{transcript_id}", response_model=SavedTranscript)
async def load_saved_transcript(transcript_id: UUID) -> SavedTranscript:
    """Reload linked transcript, timings, cues, and reviewed annotation."""
    try:
        record = await run_in_threadpool(get_transcript, transcript_id)
    except DatabaseUnavailable:
        raise HTTPException(503, "Transcript storage is temporarily unavailable.") from None
    if record is None:
        raise HTTPException(404, "Saved transcript was not found.")
    return record


@app.post("/transcripts/{transcript_id}/questions", response_model=AnswerResponse)
async def ask_transcript_question(
    transcript_id: UUID,
    request: QuestionRequest,
) -> AnswerResponse:
    """Answer using passages retrieved only from the selected saved transcript."""
    try:
        return await answer_transcript_question(transcript_id, request.question)
    except TranscriptNotFound:
        raise HTTPException(404, "Saved transcript was not found.") from None
    except (EmbeddingUnavailable, RetrievalUnavailable, DatabaseUnavailable):
        raise HTTPException(503, "Transcript question answering is temporarily unavailable.") from None
