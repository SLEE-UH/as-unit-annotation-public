from collections.abc import Iterator
from io import BytesIO
from types import SimpleNamespace

import av
import numpy as np
import pytest

from app import transcription


class FakeWord:
    def __init__(self, word: str, start: float, end: float) -> None:
        self.word = word
        self.start = start
        self.end = end


class FakeSegment:
    def __init__(self) -> None:
        self.text = " Hello there."
        self.words = [FakeWord(" Hello", 0.1, 0.4), FakeWord(" there.", 0.41, 0.8)]


def model_with_segments(
    calls: list[dict[str, object]],
) -> SimpleNamespace:
    def transcribe(
        samples: np.ndarray,
        **kwargs: object,
    ) -> tuple[Iterator[FakeSegment], object]:
        calls.append(kwargs)
        return iter([FakeSegment()]), object()

    return SimpleNamespace(transcribe=transcribe)


def synthetic_mp3() -> bytes:
    buffer = BytesIO()
    with av.open(buffer, mode="w", format="mp3") as container:
        stream = container.add_stream("libmp3lame", rate=16_000)
        stream.layout = "mono"
        samples = np.sin(2 * np.pi * 220 * np.arange(16_000) / 16_000).astype(np.float32)
        frame = av.AudioFrame.from_ndarray(samples.reshape(1, -1), format="fltp", layout="mono")
        frame.sample_rate = 16_000
        for packet in stream.encode(frame):
            container.mux(packet)
        for packet in stream.encode(None):
            container.mux(packet)
    return buffer.getvalue()


def test_transcription_requests_english_word_timestamps(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(transcription, "get_whisper_model", lambda: model_with_segments(calls))

    result = transcription.transcribe_samples(np.zeros(16_000, dtype=np.float32))

    assert calls == [{"language": "en", "word_timestamps": True}]
    assert result.transcript == "Hello there."
    assert [(word.text, word.start, word.end) for word in result.words] == [
        (" Hello", 0.1, 0.4),
        (" there.", 0.41, 0.8),
    ]


def test_actual_synthetic_mp3_decodes_before_mocked_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(transcription, "get_whisper_model", lambda: model_with_segments(calls))

    samples, result = transcription.process_mp3(synthetic_mp3())

    assert samples.shape[0] >= 16_000
    assert result.transcript == "Hello there."
    assert calls == [{"language": "en", "word_timestamps": True}]


def test_audio_at_120_seconds_is_accepted_before_transcription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(transcription, "decode_mp3", lambda _: np.zeros(120 * 16_000, dtype=np.float32))
    monkeypatch.setattr(transcription, "get_whisper_model", lambda: model_with_segments(calls))

    _, result = transcription.process_mp3(b"synthetic-mp3")

    assert result.transcript == "Hello there."
    assert len(calls) == 1


def test_audio_over_120_seconds_is_rejected_before_whisper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_calls = 0

    def unexpected_model() -> None:
        nonlocal model_calls
        model_calls += 1
        raise AssertionError("Whisper must not run for oversized audio")

    monkeypatch.setattr(
        transcription,
        "decode_mp3",
        lambda _: np.zeros(120 * 16_000 + 1, dtype=np.float32),
    )
    monkeypatch.setattr(transcription, "get_whisper_model", unexpected_model)

    with pytest.raises(transcription.AudioTooLongError):
        transcription.process_mp3(b"synthetic-mp3")

    assert model_calls == 0


def test_empty_decoded_audio_is_rejected_before_whisper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(transcription, "decode_mp3", lambda _: np.array([], dtype=np.float32))
    monkeypatch.setattr(
        transcription,
        "get_whisper_model",
        lambda: (_ for _ in ()).throw(AssertionError("Whisper must not run")),
    )

    with pytest.raises(transcription.InvalidAudioError):
        transcription.process_mp3(b"invalid")
