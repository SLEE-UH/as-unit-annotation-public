"""Synthetic API tests for audio-grounded AS-unit review and correction."""

from uuid import UUID

from fastapi.testclient import TestClient

from app import agent, main
from app.database import SavedTranscript, TranscriptSaveRequest
from app.prosody import BoundaryCue
from app.transcription import WordTiming

TRANSCRIPT = "We packed the toys, then they went home."
TRANSCRIPT_ID = UUID("3b05e0c2-7610-46fb-8410-edeb6f1576f0")


def transcript_payload() -> dict:
    tokens = TRANSCRIPT.split()
    return {
        "original_transcript": TRANSCRIPT,
        "transcript": TRANSCRIPT,
        "words": [
            {"index": index, "text": token, "start": index * 0.2, "end": (index + 1) * 0.2}
            for index, token in enumerate(tokens)
        ],
        "boundary_cues": [
            {
                "left_word_index": 3,
                "right_word_index": 4,
                "pause_duration_ms": 600,
                "pitch_direction": "falling",
            }
        ],
        "manual_prosodic_cues": "A synthetic topic shift after toys.",
    }


def test_audio_annotation_api_passes_acoustic_evidence_and_returns_unicode_offsets(monkeypatch):
    async def annotate(request):
        assert isinstance(request, agent.AsUnitAnalysisRequest)
        assert request.boundary_cues[0].pause_duration_ms == 600
        return agent.TextAnalysisResponse(
            transcript=request.transcript,
            segments=["We packed the toys, ", "then they went home."],
            boundary_positions=[20],
            prosody_status="acoustic_and_user_supplied",
        )

    monkeypatch.setattr(main, "suggest_as_units", annotate)
    response = TestClient(main.app).post("/suggest-as-units", json=transcript_payload())

    assert response.status_code == 200
    assert response.json() == {
        "transcript": TRANSCRIPT,
        "segments": ["We packed the toys, ", "then they went home."],
        "boundary_positions": [20],
        "prosody_status": "acoustic_and_user_supplied",
    }


def test_human_corrected_segments_save_and_reopen(monkeypatch):
    request = TranscriptSaveRequest(
        original_transcript=TRANSCRIPT,
        edited_transcript=TRANSCRIPT,
        words=[
            WordTiming(index=i, text=token, start=i * 0.2, end=(i + 1) * 0.2)
            for i, token in enumerate(TRANSCRIPT.split())
        ],
        boundary_cues=[
            BoundaryCue(
                left_word_index=3,
                right_word_index=4,
                pause_duration_ms=600,
                pitch_direction="falling",
            )
        ],
        # Human correction removes the proposed split after review.
        reviewed_segments=[TRANSCRIPT],
    )
    saved = SavedTranscript(
        id=TRANSCRIPT_ID,
        original_transcript=TRANSCRIPT,
        edited_transcript=TRANSCRIPT,
        words=request.words,
        boundary_cues=request.boundary_cues,
        reviewed_segments=request.reviewed_segments,
    )
    saved_requests = []

    def save(value):
        saved_requests.append(value)
        return TRANSCRIPT_ID

    monkeypatch.setattr(main, "save_transcript", save)
    monkeypatch.setattr(main, "get_transcript", lambda _record_id: saved)
    client = TestClient(main.app)

    created = client.post("/transcripts", json=request.model_dump(mode="json"))
    reopened = client.get(f"/transcripts/{TRANSCRIPT_ID}")

    model_suggestion = ["We packed the toys, ", "then they went home."]
    assert model_suggestion != request.reviewed_segments
    assert saved_requests[0].reviewed_segments == [TRANSCRIPT]
    assert created.status_code == 201
    assert reopened.status_code == 200
    assert reopened.json()["reviewed_segments"] == [TRANSCRIPT]


def test_audio_review_page_exposes_suggest_correct_save_and_reopen_controls():
    response = TestClient(main.app).get("/")

    assert response.status_code == 200
    page = response.text
    assert 'id="upload-section"' in page
    assert 'id="transcript-section"' in page
    assert 'id="suggestions-section"' in page
    assert 'id="review-section"' in page
    assert 'id="qa-section"' in page
    assert page.count("<section") == 5
    assert page.index('id="upload-section"') < page.index('id="transcript-section"')
    assert page.index('id="transcript-section"') < page.index('id="suggestions-section"')
    assert page.index('id="suggestions-section"') < page.index('id="review-section"')
    assert page.index('id="review-section"') < page.index('id="qa-section"')
    assert 'id="suggest-audio-as-units"' in page
    assert "fetch('/suggest-as-units'" in response.text
    assert 'id="reviewed-text"' in page
    assert 'id="reviewed-segments"' not in page
    assert 'id="save-transcript"' in response.text
    assert 'id="reopen-transcript"' in response.text
    assert 'id="text-form"' not in page
    assert '<details' in page
    assert "Whisper word timestamps" in page
    assert "Librosa acoustic evidence" in page
    assert "Optional manual prosodic notes" in page
    assert "Unicode boundary positions" in page
    assert "AI-suggested AS-units" in page
    assert "escapeBoundaryText" in page
    assert "parseBoundaryText" in page
    assert "reconstruct the transcript exactly" in page
