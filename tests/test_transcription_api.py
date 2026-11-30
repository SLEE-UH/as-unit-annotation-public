import numpy as np
import pytest
from fastapi.testclient import TestClient

from app import main
from app.prosody import BoundaryCue
from app.transcription import (
    AudioTooLongError,
    InvalidAudioError,
    TranscriptionResult,
    WordTiming,
)


@pytest.fixture
def client() -> TestClient:
    return TestClient(main.app)


def test_transcribe_returns_editable_text_words_and_acoustic_cues(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = TranscriptionResult(
        transcript="Hello there.",
        words=[
            WordTiming(index=0, text=" Hello", start=0.1, end=0.4),
            WordTiming(index=1, text=" there.", start=0.5, end=0.8),
        ],
    )
    monkeypatch.setattr(main, "process_mp3", lambda _: (np.zeros(10, dtype=np.float32), result))
    monkeypatch.setattr(
        main,
        "extract_prosody",
        lambda _samples, _words: [
            BoundaryCue(
                left_word_index=0,
                right_word_index=1,
                pause_duration_ms=600,
                pitch_direction="falling",
            )
        ],
    )

    response = client.post(
        "/transcribe",
        files={"audio": ("synthetic.mp3", b"synthetic", "audio/mpeg")},
    )

    assert response.status_code == 200
    assert response.json() == {
        "transcript": "Hello there.",
        "words": [
            {"index": 0, "text": " Hello", "start": 0.1, "end": 0.4},
            {"index": 1, "text": " there.", "start": 0.5, "end": 0.8},
        ],
        "boundary_cues": [
            {
                "left_word_index": 0,
                "right_word_index": 1,
                "pause_duration_ms": 600,
                "pitch_direction": "falling",
            }
        ],
    }


def test_transcribe_passes_spooled_upload_to_worker_without_reading_all_bytes(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    received: list[object] = []
    result = main.TranscriptionResponse(transcript="hi", words=[], boundary_cues=[])

    def analyze(source: object) -> main.TranscriptionResponse:
        received.append(source)
        return result

    monkeypatch.setattr(main, "_analyze_uploaded_mp3", analyze)

    response = client.post(
        "/transcribe",
        files={"audio": ("synthetic.mp3", b"synthetic", "audio/mpeg")},
    )

    assert response.status_code == 200
    assert received and not isinstance(received[0], bytes)
    assert callable(getattr(received[0], "read", None))


def test_transcribe_rejects_oversized_audio_before_prosody(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "process_mp3", lambda _: (_ for _ in ()).throw(AudioTooLongError()))
    monkeypatch.setattr(
        main,
        "extract_prosody",
        lambda *_: (_ for _ in ()).throw(AssertionError("Prosody must not run")),
    )

    response = client.post(
        "/transcribe",
        files={"audio": ("synthetic.mp3", b"synthetic", "audio/mpeg")},
    )

    assert response.status_code == 413
    assert response.json() == {"detail": "Audio must be 120 seconds or shorter."}


def test_transcribe_returns_safe_error_for_invalid_audio(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(main, "process_mp3", lambda _: (_ for _ in ()).throw(InvalidAudioError()))

    response = client.post(
        "/transcribe",
        files={"audio": ("invalid.mp3", b"not audio", "audio/mpeg")},
    )

    assert response.status_code == 422
    assert response.json() == {"detail": "The uploaded MP3 could not be analyzed."}


def test_audio_upload_page_has_editable_transcript_control(client: TestClient) -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert '<textarea id="audio-transcript"' in response.text
    assert 'id="reviewed-text"' in response.text
    assert 'id="reviewed-segments"' not in response.text
    assert 'id="save-transcript"' in response.text
    assert 'id="reopen-transcript"' in response.text
