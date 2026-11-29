"""Transient English MP3 decoding and faster-whisper transcription."""

from __future__ import annotations

from dataclasses import dataclass
from io import BytesIO
from typing import BinaryIO

import av
import numpy as np
from faster_whisper import WhisperModel  # type: ignore[import-untyped]  # Third-party package ships without stubs.

SAMPLE_RATE = 16_000
MAX_AUDIO_SECONDS = 120
_whisper_model: WhisperModel | None = None


class InvalidAudioError(Exception):
    """The upload is not a decodable English MP3 audio stream."""


class AudioTooLongError(Exception):
    """The decoded audio exceeds the two-minute limit."""


@dataclass(frozen=True)
class WordTiming:
    index: int
    text: str
    start: float
    end: float


@dataclass(frozen=True)
class TranscriptionResult:
    transcript: str
    words: list[WordTiming]


def get_whisper_model() -> WhisperModel:
    """Load and cache the small English model on CPU with int8 weights."""
    global _whisper_model
    if _whisper_model is None:
        _whisper_model = WhisperModel("base.en", device="cpu", compute_type="int8")
    return _whisper_model


def decode_mp3(audio_source: bytes | BinaryIO) -> np.ndarray:
    """Decode an MP3 to bounded samples without copying the upload into memory."""
    if isinstance(audio_source, bytes) and not audio_source:
        raise InvalidAudioError

    chunks: list[np.ndarray] = []
    sample_count = 0
    try:
        source: BytesIO | BinaryIO
        if isinstance(audio_source, bytes):
            source = BytesIO(audio_source)
        else:
            source = audio_source
            source.seek(0)
        with av.open(source, mode="r") as container:
            if not container.streams.audio:
                raise InvalidAudioError
            stream = container.streams.audio[0]
            if stream.codec_context.name not in {"mp3", "mp3float"}:
                raise InvalidAudioError
            resampler = av.AudioResampler(format="flt", layout="mono", rate=SAMPLE_RATE)
            for frame in container.decode(stream):
                sample_count = _append_resampled(
                    resampler.resample(frame), chunks, sample_count
                )
                if sample_count > MAX_AUDIO_SECONDS * SAMPLE_RATE:
                    raise AudioTooLongError
            sample_count = _append_resampled(
                resampler.resample(None), chunks, sample_count
            )
    except (AudioTooLongError, InvalidAudioError):
        raise
    except (av.error.FFmpegError, OSError, ValueError):
        raise InvalidAudioError from None

    if sample_count == 0:
        raise InvalidAudioError
    return np.concatenate(chunks).astype(np.float32, copy=False)


def _append_resampled(
    frames: list[av.AudioFrame],
    chunks: list[np.ndarray],
    sample_count: int,
) -> int:
    for frame in frames:
        samples = frame.to_ndarray().reshape(-1)
        sample_count += int(samples.size)
        if sample_count > MAX_AUDIO_SECONDS * SAMPLE_RATE:
            return sample_count
        chunks.append(np.asarray(samples, dtype=np.float32))
    return sample_count


def transcribe_samples(samples: np.ndarray) -> TranscriptionResult:
    """Transcribe 16 kHz mono samples and retain Whisper word timestamps."""
    segments, _ = get_whisper_model().transcribe(
        samples,
        language="en",
        word_timestamps=True,
    )
    transcript_parts: list[str] = []
    words: list[WordTiming] = []
    for segment in segments:
        if segment.text.strip():
            transcript_parts.append(segment.text.strip())
        for word in segment.words or []:
            if word.start is None or word.end is None:
                continue
            words.append(
                WordTiming(
                    index=len(words),
                    text=word.word,
                    start=float(word.start),
                    end=float(word.end),
                )
            )
    return TranscriptionResult(" ".join(transcript_parts), words)


def process_mp3(audio_source: bytes | BinaryIO) -> tuple[np.ndarray, TranscriptionResult]:
    """Validate/decode an upload before invoking Whisper; return samples for prosody."""
    samples = decode_mp3(audio_source)
    if samples.size == 0:
        raise InvalidAudioError
    if samples.size > MAX_AUDIO_SECONDS * SAMPLE_RATE:
        raise AudioTooLongError
    return samples, transcribe_samples(samples)
