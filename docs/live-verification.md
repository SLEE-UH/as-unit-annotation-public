# Live Neon and provider verification

Tasks 4 and 5 use mocked database connections and mocked provider calls in automated tests. Live checks below use only the explicitly approved synthetic transcript. Automated tests must remain mocked and must not incur API charges.

## Neon roles and migrations

Use two Neon roles with separate connection strings:

- A schema owner/migration role runs `python -m app.migrations` with `DATABASE_MIGRATION_URL`. This role can create the existing tables, install the `vector` extension, and apply numbered SQL migrations. Run migrations as a deliberate deployment/setup step, not from the application process.
- A restricted runtime role supplies `DATABASE_URL` to the app. Grant it only the table operations the application needs. After creating the role in Neon, run the following as the schema owner, substituting the actual runtime role identifier if it differs:

```sql
GRANT USAGE ON SCHEMA public TO as_unit_runtime;
GRANT SELECT, INSERT ON transcripts, word_timestamps, prosodic_cues,
  as_unit_annotations TO as_unit_runtime;
GRANT SELECT, INSERT, DELETE ON transcript_chunks TO as_unit_runtime;
```

The runtime role does not need schema creation, extension installation, or table alteration privileges. `DATABASE_MIGRATION_URL` is not used by request handling and should not be bound to the Cloud Run service.

## Runtime provider configuration

Configure these environment variables in a private shell for local verification, or bind their values from Secret Manager when configuring Cloud Run:

- `DATABASE_URL`: restricted Neon runtime connection string.
- `EMBEDDING_API_TOKEN`, `EMBEDDING_API_GATEWAY`, `EMBEDDING_MODEL`: an OpenAI-compatible external embedding service. The configured model must return exactly 1,536 finite numeric dimensions per input; the schema uses `vector(1536)`.
- `LLM_API_TOKEN`, `LLM_API_GATEWAY`, `LLM_MODEL`: the external Pydantic AI configuration used for AS-unit suggestions and answers from retrieved passages. The gateway must implement the OpenAI Responses API; structured function-tool requests set reasoning effort to `none`.

Do not put credentials in this repository, `.env`, command output, test fixtures, or browser requests. Do not configure a local embedding model. The public application is intended for synthetic or non-sensitive data only. Transcript IDs select records; they are not user authentication or a user-specific access-control system.

## Verification sequence

1. Securely set `DATABASE_MIGRATION_URL` in the setup shell and run `python -m app.migrations` once. Confirm it reports no error; the runner is idempotent and records applied migration filenames.
2. Apply the runtime-role grants above. In a separate application shell, set only `DATABASE_URL` and the embedding/LLM provider variables.
3. Save a short synthetic transcript, ask a question answerable from it, and verify the returned citation's transcript ID, character offsets, and exact excerpt against the saved text.
4. Ask an unsupported question against the same transcript and verify the application's abstention has no source references.
5. For a live AS-unit check, request structured suggestions for synthetic transcript text with linked timestamps and cues; verify exact reconstruction and the returned UI boundary positions.
6. Confirm a database outage, missing provider configuration, and provider timeout produce safe messages without connection strings, credentials, transcript content, or raw provider errors.

## Verification status

### Acceptance-criteria regression evidence

The authoritative acceptance criteria and their automated test links are recorded in `docs/proposal.md` §16. In addition:

- Unchanged transcript with repeated words retains cues at their original indices: `tests/test_prosody.py::test_unchanged_repeated_word_sequence_preserves_cues_by_original_indices` (automated synthetic unit test).
- Human correction is persisted and returned on reopen: `tests/test_as_unit_review_api.py::test_human_corrected_segments_save_and_reopen` and `tests/test_database.py::test_save_and_reload_api_uses_persistent_repository_contract` (automated API/database tests using mocks).
- An invalid correction is rejected before another save request and the earlier saved record remains unchanged: the assertions are present in `tests/browser_text_review.py` (Playwright check against synthetic mocked HTTP responses; not run here because Playwright is unavailable in `.venv`); API validation is covered by `tests/test_database.py::test_save_api_rejects_segments_that_do_not_reconstruct_transcript`.

These automated results are distinct from live browser verification against the local application and Neon. The transcript, Q&A, abstention, upload, suggestions, persistence, and refresh checks listed below were manually reported as completed; no live browser correction-save/reopen or invalid-correction preservation result is recorded until that specific flow is run. Executing `.venv\\Scripts\\python.exe tests\\browser_text_review.py` failed before starting because Playwright is not installed in `.venv`. Dependencies were not installed.

### Completed live verification

- Selected LLM: `gpt-6-luna`. Selected embedding model: `text-embedding-3-small`. The embedding model returned vectors accepted by the existing 1,536-dimensional schema during live indexing.
- Saved a synthetic transcript, asked a supported question, and received the answer `The kite landed beside a blue bench.` The returned source matched the saved transcript ID, offsets, and excerpt.
- The live insufficient-evidence check against the existing synthetic transcript already passed during PR #7 verification: the application returned its abstention with no citations. This result was preserved; no additional live request was made for Task 5.
- The HTTP 400 root cause was that `gpt-6-luna` does not support function tools with `reasoning_effort` through `/v1/chat/completions`. The compatibility fix constructs Pydantic AI's OpenAI Responses model and sets `openai_reasoning_effort="none"`, retaining structured function-tool output and validation.
- Q&A and AS-unit annotation both call the shared `configured_model()` factory. Focused mocked regression coverage exercises AS-unit structured output, exact reconstruction, and the bounded validation retry. This confirms the AS-unit agent uses the same Responses configuration in code; no live AS-unit request has been made.
- Local verification on 2026-11-29: `.venv\\Scripts\\ruff.exe check` passed, `.venv\\Scripts\\mypy.exe` passed, and `.venv\\Scripts\\pytest.exe` passed all 108 tests. Pytest reported one cache-write permission warning. Automated model/database tests use synthetic data and mocks and make no live provider requests.

### Pending live verification

- Run and verify the explicit migration command with `DATABASE_MIGRATION_URL` in the setup environment.
- Verify the AS-unit structured-output call against the live gateway with synthetic transcript, timings, and cues.
- Verify safe behavior during a live database outage, missing provider configuration, and provider timeout.
- Verify the deployed Cloud Run service's Secret Manager bindings and request handling. The completed Q&A checks used the local application environment.

Live-check credentials are read from the environment only and are not written to files or logs. No participant data or private transcript is used. Automated tests remain synthetic and mocked and make no live model requests.
