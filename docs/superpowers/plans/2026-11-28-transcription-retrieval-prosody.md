# Transcription, Retrieval, and Prosody Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans after plan approval. Steps use checkbox syntax for tracking. Do not commit, push, create a PR, or merge without explicit authorization.

**Goal:** Extend the app to transcribe short English MP3s, answer transcript-grounded questions, and save human-reviewed AS-unit annotations with librosa-derived prosody.

**Architecture:** Retain FastAPI, PR #3 rules, and Assignment 3's modular services. Add sequential transient audio processing, Neon-backed retrieval/persistence, and versioned Pydantic Evals; deploy the same Python 3.13 app in Docker on Cloud Run.

**Tech Stack:** Python 3.13, FastAPI, Pydantic/Pydantic AI, faster-whisper `base.en` CPU/int8, librosa, Neon PostgreSQL/pgvector, external LLM/embedding APIs, Pydantic Evals, Logfire, Docker, GitHub Actions, Cloud Run, Secret Manager.

**Spec:** `docs/superpowers/specs/2026-11-28-transcription-retrieval-prosody-design.md`

**Current authorized increment:** implement Task 5, AS-unit acoustic guidance and the complete review flow, on the completed transcription/prosody, persistence, and Q&A work. Stop before Task 6; do not implement evaluation or deployment here.

## Global Constraints

- Preserve the three approved core features and current app boundaries; reuse Assignment 3 code/tests and PR #3 annotation implementation.
- English MP3 limit is 120 seconds; Whisper is for transcript and word timestamps only. Audio analysis uses librosa on 16 kHz mono, 10 ms RMS hop, 10 ms pyin step, 300 ms pre-boundary window, and at least five voiced F0 frames.
- Approved application settings (not Foster et al. thresholds): RMS frame 20 ms/hop 10 ms, silence 25 dB below maximum RMS, merge sounding interruptions under 100 ms and discard silence runs under 100 ms; pitch 75–500 Hz and ±2 semitone median change across first/last 100 ms bands.
- Process audio sequentially and transiently. Never store uploaded audio; never log/persist input payloads or secrets in logs.
- Preserve exact transcript reconstruction and PR #3 structured validation. Unknown or ambiguous acoustic information remains unknown. Sentence segmentation does not imply AS-unit segmentation.
- Run dev and CI on Python 3.13; verify package resolution/imports on Windows and Linux before finalizing pins.
- Use librosa under ISC; verify Python 3.13 Windows/Linux dependency compatibility and retain its license notice. Psycopg is LGPL-3.0-only; retain its separate third-party notice. Leave project licensing unchanged.
- Use at least 15 versioned synthetic eval cases, three separate prompting examples, deterministic checks, an LLM judge, human judgments, and Logfire inspection. Keep ordinary tests mocked; live calls require explicit authorization.
- Use Secret Manager for Cloud Run secrets. Never include personal data, credentials, `.env`, `.sesskey`, caches, participant data, or private research data.
- The acoustic settings and plan are approved. Do not install praat-parselmouth, WavLM, PyTorch acoustic models, or Ollama. After implementation run `uv run ruff check`, `uv run mypy`, and `uv run pytest`; make no commit unless later authorized.

## Review Focus

- Oversized or malformed MP3: reject before model/audio processing; test duration boundaries and cleanup in Task 1.
- Silence-only/low-volume audio or uncertain pitch: return unknown acoustic cues; test interval and voiced-frame boundaries in Task 2.
- Edited transcript with repeated or changed words: keep cues only on uniquely aligned words; mark affected cues unknown; test in Task 2.
- Conflicting linguistic and prosodic evidence: apply AS-unit criteria separately from sentence segmentation; test in Task 4.
- Unavailable external API/database and unsafe error text: return safe errors and persist no partial records; test in Task 3.

## Planned Files

- Modify `app/main.py` for request wiring only; retain `app/agent.py` and `app/rules.py` responsibilities from PR #3.
- Adapt Assignment 3 transcription code into `app/transcription.py`; add `app/prosody.py`, `app/retrieval.py`, and `app/database.py` for separate service responsibilities.
- Modify `app/page.html` for the three feature flows.
- Add focused tests under `tests/`; add `evals/cases/v1.jsonl`, `evals/prompt_examples_v1.json`, and `evals/run.py`.
- Modify `docs/proposal.md`, `AGENTS.md`, `pyproject.toml`, and `uv.lock`; add database SQL migration, `Dockerfile`, and `.github/workflows/` deployment/CI configuration.

### Task 1: Whisper transcription and duration validation (implemented)

**Interfaces:** `TranscriptionResult(transcript: str, words: list[WordTiming])`; `WordTiming(index: int, text: str, start: float, end: float)` (seconds). Validate actual decoded duration and MP3 input before inference. Resolve compatible versions for Python 3.13 Windows/Linux, including faster-whisper/PyAV, librosa/Numba, pgvector, psycopg, Pydantic Evals, and Logfire.

- [x] Add synthetic/fake-decoder tests for the 120-second boundary, over-limit rejection before Whisper, and malformed audio safe failure. Processing uses in-memory decoding, so there are no temporary audio files.
- [x] Adapt Assignment 3 lazy `base.en` CPU/int8 transcription to request `word_timestamps=True` and return `TranscriptionResult`; do not retain audio.
- [x] Wire an upload route and minimal page interaction to return editable transcript text, word timings, and safe validation failures.
- [x] Resolve Python 3.13 Windows dependencies for faster-whisper/PyAV and librosa; Linux Cloud Run compatibility is based on published platform metadata and remains for GitHub Actions verification.

### Task 2: Librosa prosody and edited-word alignment (implemented)

**Interfaces:** `WordCue(word_index: int, pause_duration_ms: int | None, pitch_direction: Literal["falling", "rising", "flat", "unknown"])`; `extract_prosody(audio_16khz_mono: NDArray[np.float32], words: list[WordTiming]) -> list[WordCue]`; `align_edited_words(original_words: list[WordTiming], edited_text: str) -> list[AlignedWordCue]`. RMS silence uses 320-sample frames/160-sample hops, 25 dB relative threshold, merges sounding interruptions under 100 ms, and discards silent runs under 100 ms. `pyin` uses 10 ms hops and 75-500 Hz. `pause_duration_ms=None` or `pitch_direction="unknown"` represents unavailable/ambiguous evidence. Align case-folded word tokens after trimming surrounding punctuation; only unique monotonic one-to-one matches retain word cues. A pause cue survives only when the same two original words remain adjacent after editing.

- [x] Add synthetic waveform tests for RMS pause intervals, endpoint-based duration, falling pitch, pause association, and unknown cues after ambiguous edits.
- [x] Implement librosa RMS silence detection and `pyin` F0 using the approved operational settings; serialize cues without retaining waveform/audio.
- [x] Test transcript edits with insertions and repeated words; retain cues only for uniquely aligned words and same-adjacent-pair boundaries.
- [x] Wire the sequential 16 kHz mono decode/resample and librosa extraction into the upload flow; audio remains in memory only for the response.
- [x] Run focused transcription/prosody tests and the combined suite; the final complete suite passed.

### Task 3: Neon schema and linked persistence (implemented)

**Interfaces:** `POST /transcripts` validates and saves original/edited transcript text, linked word timestamps and word-pair prosodic cues, and exact reviewed segments. `GET /transcripts/{id}` reloads those records by UUID. Uploaded audio is not accepted by either persistence operation.

- [x] Add mocked database tests for record linkage, edited-boundary cue invalidation, segment reconstruction validation, and audio never being stored.
- [x] Implement the minimum idempotent PostgreSQL schema and atomic linked persistence; return records through the reload API after a new connection is opened.
- [x] Sanitize database configuration and operation failures; do not expose connection strings or provider details.

### Task 4: Transcript Q&A with pgvector (implemented)

- [x] Add mocked embedding/retrieval tests for transcript chunk ranges, nearest relevant chunks, source-reference identity, empty retrieval, stale-index refresh, and provider/database failure behavior.
- [x] Implement Neon pgvector access and an external embedding API adapter with server-only configuration; adapt Assignment 3's external chat/provider pattern without attachments, model catalog, pricing, or unrelated UI.
- [x] Generate Pydantic AI answers from retrieved passages only and validate citations against returned chunk IDs; expose transcript ID, chunk ID, character offsets, and exact excerpt in the interface.
- [x] Scope every retrieval query to the selected, existing transcript. Replace stale chunks transactionally only after all embeddings succeed; sanitize missing evidence and provider/database failures.
- [x] Separate numbered schema migration execution (`DATABASE_MIGRATION_URL`) from runtime persistence/retrieval (`DATABASE_URL`); document least-privilege runtime grants and live verification in `docs/live-verification.md`.
- [x] Integrate transcript Q&A into the existing browser page and verify the endpoint with mocked services.

### Task 5: AS-unit acoustic guidance and complete review flow (implemented)

- [x] Add mocked-agent tests for supplied AS-unit principles, exact text reconstruction, use of associated pause/pitch only, no invented cues, and distinct sentence vs AS-unit boundaries; LLM judges content shift from text but sentence segmentation does not force AS-unit boundaries.
- [x] Extend PR #3 structured prompt/input to include word-linked acoustic cues and optional manual cues; preserve existing validation/retry bounds and Unicode UI positions.
- [x] Add UI/API tests for transcript editing invalidating affected cues, human correction, saved/reloaded results, Q&A source references, and safe provider failures.
- [x] Wire the minimal upload → edit → Q&A/AS-unit review → save result flow through FastAPI while keeping business logic out of `main.py`.

### Task 6: Versioned Pydantic Evals and Logfire (later increment)

- [ ] Create at least 15 versioned synthetic cases and human boundary judgments; keep the three prompting examples in a separate file and assert no example case appears in the eval dataset.
- [ ] Define baseline (rules, zero examples) and candidate (same rules, three examples) conditions with identical model, acoustic inputs, and settings.
- [ ] Add deterministic exact-reconstruction/boundary evaluators and a rubric-based LLM judge; compare both conditions with human judgments using Pydantic Evals.
- [ ] Instrument app/evaluation spans with Logfire using content and binary capture disabled and no raw HTTP body capture; send only trace structure, case IDs, and scores. Verify traces omit transcript/audio/cues, model text, credentials, and raw provider errors; use mocked requests for CI.

### Task 7: Deployment requirements (later increment; proposal alignment complete)

- [x] Update the existing proposal sections to specify transcription, the approved librosa method/settings, supplied AS-unit and separate sentence principles, persistence without audio, and exactly the three acceptance criteria in the design. Remove outdated text-only/future-work contradictions without adding a change log.
- [x] Update `AGENTS.md` module layout, privacy constraints, mandatory technologies, test policy, and commands to match the approved design.
- [ ] Build a lean Docker image without `.env`, `.sesskey`, caches, recordings, or a bundled model; configure Cloud Run CPU/memory, runtime model download, and Secret Manager environment binding.
- [ ] Add GitHub Actions for Python 3.13 lint/type/tests and Linux container build, with mocked external services and no secrets/live API calls.
- [ ] Run required checks and inspect repository diff/config/generated files for sensitive data before reporting results; do not commit, push, create a PR, or merge.

## Handoff

The Whisper/librosa, linked persistence, transcript Q&A, and AS-unit review increments are implemented and locally verified with synthetic inputs and mocked providers/database. Live Q&A was verified using a synthetic transcript; the live AS-unit structured call, migration/outage checks, Pydantic Evals/Logfire, and deployment remain pending. Stop here before Task 6.
