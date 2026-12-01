# Task 6 Evaluation Result Persistence Plan

> **For agentic workers:** Execute this Task 6 plan inline. Do not begin Task 7.

**Goal:** Persist privacy-safe evaluation checkpoints and final results, resume completed work without repeating provider calls, and generate randomized condition-blinded human-rating materials.

**Architecture:** Add a local-only artifact writer with one atomically replaced checkpoint JSON under `evals/results/`. Checkpoint identity is a SHA-256 fingerprint of the fixed data, local prompt examples, rules, judge rubric, model endpoint identity, and approved settings; raw credentials and source text are never copied to metadata. On completion, write aggregate/case results, shuffled rating materials, and a separate condition key.

**Tech Stack:** Existing Python 3.13 environment, JSON, `pathlib`, SHA-256, Pydantic Evals, existing `.venv`.

**Spec:** `docs/EVALUATIONS.md`, `docs/proposal.md`, and the approved Task 6 instructions.

## Global Constraints

- Preserve the fixed 15 cases, labels, projection, two conditions, model settings, scoring, failure handling, and judge rubric.
- Keep transcript, cues, references, model text, examples, credentials, and raw provider payloads out of Logfire.
- Keep published examples and generated result files excluded from Git and Docker build contexts.
- Tests use mocked model calls and the existing `.venv`; do not run live evaluation or send traces.
- Do not commit, push, merge, or start Task 7.

## Review Focus

- Interrupted runs must reuse saved annotation and judge outcomes and call providers only for incomplete case work.
- A checkpoint for a different dataset, local prompt file, endpoint, prompt, rubric, or settings must be rejected without overwriting it.
- Randomized rating records must contain no condition names or reference boundaries; the separate key must map every trial.
- Generated files must not serialize source examples, credentials, raw request/response payloads, or judge rationale.

### Task 6: Incremental Evaluation Artifacts and Blinded Ratings

**Files:** Create `evals/artifacts.py`; modify `evals/runner.py`, `.gitignore`, `.dockerignore`; test `tests/test_evaluation_persistence.py`.

**Interfaces:** `EvaluationArtifacts(output_dir, fingerprint, cases)` loads or initializes `checkpoint.json`, atomically records each annotation and judge outcome, and writes final `results.json`, `human_ratings_blinded.json`, and `condition_mapping.json`. The runner remains the only model-call orchestrator.

- [x] Add mocked tests for atomic checkpoints, fingerprint mismatch rejection, resuming without repeated annotation/judge calls, final pooled and case metrics, randomized blinded records with a separate condition key, and forbidden-content exclusion.
- [x] Run only the focused persistence tests with `.venv\Scripts\python.exe` and observe the expected failures.
- [x] Implement the artifact writer and runner checkpoints; exclude `evals/results/` from Git and Docker contexts.
- [x] Rerun focused mocked tests and inspect the final diff; no live model or telemetry calls.
