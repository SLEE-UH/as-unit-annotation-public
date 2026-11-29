# Live Neon and provider verification

Task 4 is implemented with mocked database connections and mocked provider calls. Run live checks only after securely supplying the required credentials; automated tests must remain mocked and must not incur API charges.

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
- `LLM_API_TOKEN`, `LLM_API_GATEWAY`, `LLM_MODEL`: the external Pydantic AI configuration used to produce AS-unit suggestions and answers from retrieved passages. The gateway must implement the OpenAI Responses API; structured function-tool requests set reasoning effort to `none`.

Do not put credentials in this repository, `.env`, command output, test fixtures, or browser requests. Do not configure an embedding model downloaded or run locally. No credentials or service resources are included in this change.

The intended embedding provider/model has not yet been selected or verified live. The 1,536-dimension schema is an implementation constraint, not a confirmed match to a provider. Confirm the selected external model returns 1,536 values per input before live indexing; if it does not, resolve the dimension/schema change before using it.

The deployed application is a public demonstration intended for synthetic or non-sensitive data only. Transcript IDs select records; they are not user authentication or a user-specific access-control system. Do not use sensitive participant recordings, private research transcripts, or identifying annotations.

## Verification sequence

1. Securely set `DATABASE_MIGRATION_URL` in the setup shell and run `python -m app.migrations` once. Confirm it reports no error; the runner is idempotent and records applied migration filenames.
2. Apply the runtime-role grants above. In a separate application shell, set only `DATABASE_URL` and the embedding/LLM provider variables.
3. Start the app, save a short synthetic transcript, ask a question answerable from it, and verify each returned citation's transcript ID, chunk ID, character offsets, and excerpt against the saved text.
4. Ask a question unsupported by that transcript and verify the app returns its abstention with no source references. Change and save the transcript, then ask again against the new saved transcript ID to verify the edited version is embedded.
5. Confirm a database outage, missing provider configuration, and provider timeout produce safe messages without connection strings, credentials, transcript content, or raw provider errors.

## Verification status

Completed locally with synthetic data against the configured Neon database and external gateways:

- The selected LLM model was `gpt-6-luna`; the embedding model was `text-embedding-3-small`. The embedding model returned vectors accepted by the current 1,536-dimensional schema.
- Saved a synthetic transcript, asked a question supported by it, and received the answer “The kite landed beside a blue bench.” The returned source matched the saved transcript ID, character offsets, and exact excerpt.
- Asked “Who flew the kite?” against that same transcript. The application returned its insufficient-evidence abstention with no citations.
- Diagnosed the HTTP 400: `gpt-6-luna` does not support function tools with `reasoning_effort` on `/v1/chat/completions`. The integration now uses Pydantic AI's OpenAI Responses model with `openai_reasoning_effort="none"`, preserving structured function-tool output and validation. AS-unit suggestions and Q&A share this model configuration; the regression test exercises the structured AS-unit output and validation retry.

Pending live checks:

- Run and verify the explicit migration command with `DATABASE_MIGRATION_URL` in the setup environment.
- Verify safe behavior during a database outage, missing provider configuration, and provider timeout against live services.
- Verify the deployed Cloud Run service's Secret Manager bindings and request handling. The completed Q&A checks used the local application environment.

Automated tests remain synthetic and mocked; they make no live model requests. No participant data or private transcript was used. Live-check credentials were read from the environment only and were not written to files or logs.
