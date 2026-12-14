# Instructions for coding agents

This project is an Automatic AS-unit Annotation Application for linguists and speech researchers. It will transcribe spontaneous English speech and suggest AS-unit boundaries informed by transcript and prosody. The complete, authoritative project proposal is in `docs/proposal.md`; do not substitute a generic speech-to-text proposal.

## Layout
- `app/main.py`: FastAPI routes, page delivery, request/response handling. Keep business rules out of this file.
- `app/page.html`: upload, editable transcript, source-grounded Q&A, AS-unit review, save, and reopen interface.
- `app/transcription.py`: lazy faster-whisper `base.en` CPU/int8 transcription, in-memory 120-second MP3 validation, and word timestamps; never retain uploaded audio.
- `app/prosody.py`: 16 kHz mono librosa RMS silence and `pyin` F0 extraction, word-boundary association, and unknown-cue behavior after invalid transcript edits.
- `app/database.py` and `database/migrations/`: Neon PostgreSQL runtime persistence and numbered schema changes; runtime connections never apply DDL, and no audio records are stored.
- `app/migrations.py`: explicit schema migration runner using a separate migration-role connection.
- `app/retrieval.py`: transcript chunking, external embeddings, selected-transcript pgvector retrieval, and verifiable source references.
- `app/agent.py`: Pydantic AI schemas, server-only model configuration, structured AS-unit suggestions and source-grounded Q&A, bounded validation retries and safe failures.
- `app/rules.py`: plain Python rules, exact segment reconstruction, Unicode UI boundary offsets, and deterministic annotation rules, without FastAPI or LLM imports.
- `tests/`: preserved skeleton tests and synthetic rule/API/agent/audio/prosody/database tests; `conftest.py` blocks real model requests.
- `evals/`: versioned synthetic Pydantic Evals cases, separate local-only three-shot examples, deterministic evaluators, LLM-judge rubric, human comparisons, and `evals/recovery.py` for approval-gated retries of the fixed v2 failed-case set into separate recovery artifacts. `evals/artifacts.py` writes atomic resumable checkpoints plus final results and randomized blinded ratings under Git/Docker-ignored `evals/results/`. Logfire captures trace structure/case IDs/scores only.
- Root/deployment: `Dockerfile`, `.dockerignore`, `cloudbuild.yaml` for Cloud Build deployment, GitHub Actions CI with its deployment job disabled, and `docs/deployment.md` for Cloud Run/Secret Manager setup.
- `.agents/skills/`: pinned upstream Superpowers skills; a workshop custom skill will be separate work.
- Split modules by responsibility when necessary, and update this layout to describe the resulting structure.

## Spec

- Treat `docs/proposal.md` as the authoritative specification. Keep its appropriate existing sections aligned with approved design decisions; do not append dated change logs.
- Identify conflicts between the proposal, approved design, code, and instructions before building; resolve scope with the user before dependent implementation.

## Deployment

- Google Cloud project: `ics603-as-unit-annotation`; Cloud Run region: `us-central1`; service: `as-unit-annotation`.
- Deployment uses the existing Google Console-managed Cloud Build trigger with inline YAML. See [docs/deployment.md](docs/deployment.md); do not assume `cloudbuild.yaml` edits update the Console trigger.
- Before any cloud command, confirm the active project and intended service. Do not create resources, enable APIs or billing, run builds/deployments, or change IAM, secrets, or spending limits without explicit user authorization.
- Never retrieve, print, copy, or log secret values. Use Secret Manager references. Keep the existing Cloud Run public/private access policy on redeployments; do not grant public access or add unauthenticated-invocation flags without separate approval. Verify the first deployment is private before any authorized access-policy change.
- Preserve restricted Neon runtime permissions. Never bind or use the migration-role connection string in Cloud Run.

## Superpowers

- Superpowers v7.0.1 is installed in `.agents/skills/`; provenance and license are recorded there. Load `using-superpowers` when starting work, then relevant workflow skills.
- Use the existing isolated cloud checkout; do not create a worktree unless explicitly requested. Explicit user permissions and privacy requirements take precedence over skill defaults.
- The text-suggestions design and implementation plan are approved; the workshop custom skill remains separate work. No commit or publication is authorized by feature implementation approval.

## PR diagrams

- When preparing or reviewing a PR, or explaining its changed feature flow, automatically load `.agents/skills/pr-diagram/SKILL.md` without requiring the user to name it. Ground the small Mermaid diagram in the PR diff and head code, not only the current checkout or PR description.
- Skill use produces a read-only response; it does not authorize posting, editing, committing, pushing, or creating a PR.

## Privacy

- Use only public repository content and synthetic test data. Never add real participant recordings, transcripts, annotations, identifying metadata, private datasets, personal identifying information, personal email addresses, or credentials. Preserve existing anonymization.
- The public application is for synthetic or non-sensitive demonstration data only. Transcript IDs select records; they are not user authentication. Do not imply per-user authorization or use sensitive participant/research data.
- Before every commit, verify both effective author and committer use the verified account GitHub no-reply identity; check environment overrides without displaying values. Preserve existing history.
- Inspect proposed code, documentation, configuration, generated files, logs, and Git metadata for privacy risks. Report only affected files and issue status, never sensitive values.
- Commit only when explicitly authorized. Push, PR creation, merges, and GitHub Actions changes require explicit user approval; never merge automatically.

## Commands
```bash
uv run fastapi dev app/main.py
uv run ruff check
uv run mypy
uv run pytest
```

## Rules
- Current approved scope: English MP3 transcription and editing; transcript-based Q&A using external embeddings and Neon pgvector; AS-unit suggestions with librosa-derived and optional manual cues, human correction, and saved linked records. Do not store uploaded audio. Do not add accounts or unrelated features.
- Use faster-whisper `base.en`, CPU, `int8`, with a 120-second audio limit and word timestamps. Whisper is for transcription/timestamps only. Use librosa RMS analysis for pauses and `pyin` for F0; process sequentially for 4 GB RAM.
- Librosa operational settings (not Foster et al. thresholds): 16 kHz mono; RMS 320-sample frames/160-sample hops, threshold 25 dB below maximum RMS, merge sounding interruptions under 100 ms and discard silent runs under 100 ms; `pyin` pitch 75-500 Hz at 10 ms over the 300 ms before word end. Require five valid voiced frames overall and two in each end 100 ms band. Falling/rising thresholds are -2/+2 semitones; all ambiguous or unavailable cues are unknown. Librosa and Praat need not produce identical measurements.
- Librosa is ISC licensed; preserve its notice. Psycopg is a separate LGPL-3.0-only dependency; preserve its license notice as a third-party notice and do not apply it to the project. Keep the project's current licensing status unchanged. Use Python 3.13-compatible dependencies on Windows and Linux. Do not install praat-parselmouth, WavLM, PyTorch acoustic models, or Ollama.
- Retain acoustic cues after transcript edits only where correspondence remains valid. Pause cues must still belong to the same adjacent word boundary. Preserve original transcript content during AS-unit segmentation.
- Keep the sentence-segmentation principle separate from the Foster et al. AS-unit definition; sentence boundaries do not automatically imply AS-unit boundaries. A 500 ms pause alone is not an AS-unit boundary.
- Evaluation is mandatory: at least 15 versioned synthetic Pydantic Evals cases; deterministic boundary checks; LLM judge; human comparison; zero-shot vs three-shot with identical model/acoustic/settings; three prompt examples separate from eval cases. Use Logfire with content and binary capture off and no raw HTTP body capture.
- Original character offsets are Unicode UI positions only, not research word-level boundary measures. Review edits never recalculate original AI positions; label this clearly. Never invent missing prosodic evidence.
- Real AI calls require explicit authorization for a live demonstration; automated tests always block real model requests and use mocks. Do not log or persist input text, cues, outputs, credentials, or raw provider errors.
- Tests must not make real model requests or incur API charges. Later use Pydantic AI `TestModel` with `override_allow_model_requests(False)` where relevant.
- Read `LLM_API_TOKEN`, `LLM_API_GATEWAY`, and `LLM_MODEL` only from the environment when needed. Never put secrets in source files or commit `.env`.
- Read `EMBEDDING_API_TOKEN`, `EMBEDDING_API_GATEWAY`, and `EMBEDDING_MODEL` only from the environment when needed. Embeddings use an external OpenAI-compatible API and must have 1,536 dimensions. Never use local embedding models.
- Treat 1,536 dimensions as the current schema constraint, not a provider compatibility claim; live verification must confirm the selected model returns that dimension.
- Use `DATABASE_MIGRATION_URL` only for the explicit `python -m app.migrations` setup command. Cloud Run request handling uses only the restricted `DATABASE_URL` runtime role; do not grant that role schema, extension, or DDL privileges.
- Q&A requires a saved transcript ID, validates that the record exists, and includes that transcript ID in every chunk index/search operation. The app has no account layer; the ID selects the requested record.
- Do not use actual human-participant research recordings. Project audio must be self-recorded and nonsensitive as the proposal specifies.
- Do not store original uploaded audio as a persistent record; the proposal limits retained records to transcript, prosody and annotations.
- Run `uv run ruff check`, `uv run mypy`, and `uv run pytest` after changes and report actual outcomes. Do not report success if any check failed.
- Do not weaken checks merely to pass: no increasing complexity limits, no blanket ignores, and no skipped tests without a justified reason.
- Use the proposal's actual rules and acceptance criteria; do not invent stricter requirements.
- Keep automated test mappings for all three acceptance criteria in `docs/proposal.md`; record manual browser evidence separately in `docs/live-verification.md`.
- Prosody regression coverage includes unchanged repeated-word cue preservation (`tests/test_prosody.py::test_unchanged_repeated_word_sequence_preserves_cues_by_original_indices`). Correction coverage includes save/reopen (`tests/test_as_unit_review_api.py::test_human_corrected_segments_save_and_reopen`) and client-side invalid-edit rejection without a second persistence request (`tests/browser_text_review.py`).
## Changes

- Never commit to main. Make each change on its own branch and open a pull request with gh pr create. The description has a ## Summary (what changed and why, citing docs/proposal.md) and a ## Test plan checklist (checked items were run; unchecked items are left for the reviewer).
- After pushing, run gh pr checks --watch and report the result.
- Never merge a pull request. The person merges after reviewing it.
