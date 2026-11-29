# Transcription, retrieval, and prosody design

## Goal and approved scope

Build the three requested workflows for English speech researchers: MP3 transcription with an editable transcript; transcript-based Q&A grounded in Neon pgvector results and source references; and AS-unit suggestions with acoustic evidence, human correction, and saved results. Reuse the Assignment 3 implementation and tests where applicable, plus the merged PR #3 AS-unit implementation. Preserve the current module boundaries. This design supersedes the text-only scope in the earlier approved design.

Uploaded audio is processed transiently and is never stored as a record. Store linked transcript, derived prosody, and annotation records in Neon PostgreSQL. Retain optional manually supplied prosodic cues. Do not add accounts or unrelated features.

## Constraints and privacy

- Run Python 3.13 on Windows for development and Linux in Cloud Run; use only dependencies with compatible wheels or documented builds on both.
- Transcribe English with faster-whisper `base.en`, CPU, `int8`; limit audio to two minutes. Whisper supplies transcript and word timestamps only.
- Resample/decode to 16 kHz mono for librosa. Run audio stages sequentially, keep Whisper lazy-loaded, and release temporary buffers/files promptly for the 4 GB development machine.
- Use librosa RMS-based silence detection and `librosa.pyin` F0/voicing. Never derive pause duration from Whisper timestamp gaps. Associate acoustic events with word boundaries using Whisper timestamps; absent, ambiguous, or edit-invalidated correspondence is `unknown`.
- No WavLM, PyTorch acoustic embeddings, Ollama, or other acoustic models.
- External LLM and embedding APIs are configured server-side. Pydantic AI handles AS-unit suggestions and Q&A. Preserve PR #3 structured output validation and exact transcript reconstruction.
- Use synthetic evaluation inputs and public project code only. Never check in private data, personal information, credentials, `.env`, `.sesskey`, caches, or uploaded audio.
- Use librosa under its ISC license and retain its required license/copyright notice. Keep the repository's existing project licensing status unchanged.

## AS-unit and sentence rules

Prompt instructions use the supplied Foster et al. (2000) definition: an AS-unit is one utterance composed of an independent clause or subclausal unit and any related subordinate clauses. Include independent subclausal units typical of speech. Coordinate verb phrases normally remain in the same AS-unit. The first phrase marked by falling or rising intonation followed by a pause of at least 500 ms is separate. A pause of at least 500 ms alone is not sufficient: use linguistic structure with available acoustic evidence and never invent cues.

Keep the supplied sentence-segmentation principle distinct: falling pitch on the word immediately before a conjunction, followed by a pause of at least 500 ms, together with a clear content shift in the second clause can mark separate sentences. Sentence boundaries do not automatically become AS-unit boundaries; apply the AS-unit definition independently. Segments must preserve all transcript text exactly.

## Approved acoustic operational settings

- Pause: librosa RMS analysis on 16 kHz mono audio using a **320-sample (20 ms) frame** and **160-sample (10 ms) hop**. A frame is silent when its RMS is at least **25 dB below the recording's maximum RMS**. Merge silent runs across sounding interruptions shorter than **100 ms** and discard silent runs shorter than **100 ms**. Measure pause duration from the resulting interval's start and end; the AS-unit rule separately tests whether it is at least 500 ms. Associate a pause only when Whisper timestamps identify one unique adjacent word pair; otherwise mark it unknown.
- Pitch: `librosa.pyin` F0 over the **300 ms ending at the Whisper word end**, sampled every **10 ms**, with a **75–500 Hz** search range. Require at least **five valid voiced frames overall**, with at least two in each of the first and last 100 ms comparison bands. Convert the medians of those two bands to semitones; classify falling at a change of **−2 semitones or less**, rising at **+2 semitones or more**, flat between those thresholds, and unknown when the frame-count/range/association requirements are unmet.
- If an edited transcript no longer has a unique word correspondence to the Whisper word sequence, affected word-boundary acoustic cues become unknown; do not move cues onto guessed words. Keep unchanged matched words' cues only where alignment is unambiguous.
- Edited-word alignment: tokenize the original and edited text into words, compare case-folded tokens after trimming surrounding punctuation, and retain only unique monotonic one-to-one matches. Inserted/deleted/changed words and repeated-word ties with multiple valid alignments lose their word cues; a pause cue survives only if the same two original words remain adjacent. Do not infer correspondence from proximity alone.

These are operational settings for this application, not thresholds established by Foster et al. (2000) or validated language-specific measurements. Librosa and Praat do not necessarily produce identical acoustic measurements. Ambiguous or unavailable acoustic evidence remains unknown.

## Architecture and reusable code

- `app/main.py`: FastAPI composition and routes; keep business logic in services.
- `app/transcription.py`: adapt Assignment 3 `transcript_chat/transcription.py`; enforce duration, request Whisper word timestamps, and return text plus word timings. Decode in memory and lazy-load Whisper; never persist audio.
- `app/prosody.py`: decode/resample to 16 kHz mono, librosa RMS silence intervals, pyin F0/voicing classification, and timestamp-to-word association.
- `app/retrieval.py`: external embedding calls, pgvector query, and source reference formatting.
- `app/database.py` and `database/migrations/`: Psycopg connection, Neon schema, and linked transcript/timing/prosody/annotation persistence. Psycopg is LGPL-3.0-only; its third-party notice does not change the project license.
- `app/agent.py`: retain PR #3 schemas, segment reconstruction validation, bounded safe failures, and AS-unit behavior; add Pydantic AI Q&A grounded in retrieved passages.
- `app/rules.py`: retain the current plain AS-unit reconstruction and Unicode UI offset functions; add pure rules for supplied AS-unit decisions only where deterministic.
- `app/page.html`: minimal UI for upload/transcript editing, referenced Q&A, acoustic cue status, AS-unit review, corrections, and saved result status.
- `evals/`: versioned synthetic evaluation cases (at least 15), three separately stored prompt examples, deterministic boundary evaluators, human reference judgments, and an LLM-judge rubric.
- Root/deployment: `pyproject.toml`/`uv.lock`, Dockerfile, `.github/workflows/`, and Cloud Run/Secret Manager configuration.

Reuse Assignment 3's lazy faster-whisper CPU/int8 loader, temporary MP3 cleanup, and relevant validation/UI tests. Its current transcription returns only text and does not request word timestamps, so extend that behavior. Adapt its Pydantic AI adapter/rules selectively for transcript Q&A; do not carry over unrelated attachment, model catalog, pricing, or frontend features. Keep PR #3 AS-unit logic and tests intact.

Q&A is scoped to the selected saved transcript. Embed chunks from that edited transcript and return references using the transcript identifier plus character offsets/chunk index; do not introduce an external document corpus or attachment ingestion. For the supplied sentence principle, the LLM may judge the linguistic “clear content shift” from transcript text, but that sentence decision remains separate from AS-unit boundaries and cannot create missing acoustic evidence.

The current persistence increment uses `database/migrations/001_initial.sql` and `/transcripts` save/load routes. It stores original and edited text, linked Whisper word timings, word-pair prosodic cues, and one reviewed segmentation per transcript. The server validates exact segment reconstruction and marks cues unknown when edits break their unique word or adjacent-pair correspondence. Uploaded audio is never part of a request to the persistence API or a database record.

## Evaluation

Use the same model, temperature/settings, transcript, word timings, prosodic cues, and tool configuration in both conditions. Baseline prompt has the approved AS-unit rules with no demonstrations. Candidate prompt has identical rules plus exactly three annotated examples in a file separate from the evaluation cases. Maintain at least 15 versioned synthetic cases, deterministic checks for exact reconstruction and reference boundaries, an LLM-judge rubric for linguistically ambiguous decisions, and comparison with human judgments. Use Pydantic Evals and Logfire traces/inspection. Configure Pydantic AI instrumentation with content and binary capture disabled; Logfire receives trace structure, case IDs, and scores only, never transcript/audio/cues/model text. Do not enable raw HTTP request/response capture. No real provider calls in ordinary unit tests; live evaluations require explicit authorization and configured secrets.

## Exactly three acceptance criteria

1. Given a valid English MP3 of up to 120 seconds, the application produces an editable transcript, word timestamps, librosa-derived prosodic cues, and reviewable AS-unit suggestions that preserve the analyzed transcript content.
2. Given a saved transcript, the application retrieves relevant passages using pgvector, provides a source-grounded answer, and allows the user to reopen the transcript and corrected AS-unit annotation after an application restart.
3. Given an MP3 longer than 120 seconds, the application rejects it before Whisper and prosodic analysis, displays a clear error, and creates no saved records.
