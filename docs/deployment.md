# Cloud Run deployment preparation

The application is deployed by the existing Google Console-managed Cloud Build trigger in project `ics603-as-unit-annotation`. The trigger watches `main` and uses inline YAML stored in Cloud Build Console to build and push the commit-tagged image, then deploy that same tag to Cloud Run. Its target service is `as-unit-annotation` in `us-central1`. The Console's inline YAML is authoritative; changing the checked-in `cloudbuild.yaml` alone does not update the active trigger. Do not create a duplicate trigger. The GitHub Actions deployment job remains explicitly disabled; GitHub Actions CI is unchanged.

## Runtime configuration

- Cloud Run uses the existing Neon database through `DATABASE_URL`, supplied from a Secret Manager secret containing only the restricted runtime-role connection string. Do not bind `DATABASE_MIGRATION_URL`.
- The course Gateway app `as-unit-annotation-cloud-run` uses an app key restricted to `gpt-6-luna` for LLM requests and `text-embedding-3-small` for embeddings, with a **$5 spending cap** and a **20 requests per minute** limit. The key is supplied through Secret Manager to both `LLM_API_TOKEN` and `EMBEDDING_API_TOKEN`; never put its value in Cloud Build substitutions or logs.
- Both gateway variables use the existing course Gateway URL. The selected embedding model has been locally verified to return 1,536 dimensions, matching the Neon `vector(1536)` schema.
- The service uses 1 vCPU, 4 GiB memory, minimum instances 0, maximum instances 1, and request concurrency 1. This supports the sequential CPU Whisper/librosa workload. `APP_ENV=production` disables `/docs`, `/redoc`, and `/openapi.json`; local development defaults to interactive docs enabled.
- The Cloud Run command does not set or change invocation IAM policy, so automatic redeployments preserve the service's existing public/private access setting. The command does not grant public access. A new Cloud Run service is private by default; verify its IAM policy before first use. The app has no per-user transcript authorization and is for synthetic or nonsensitive demonstration data only.
- Production Logfire export is enabled with `LOGFIRE_SEND_TO_CLOUD=true`. `LOGFIRE_TOKEN` is supplied by Secret Manager secret `logfire-token`; do not expose its value.

## User-confirmed production verification (2026-12-13)

The following are user-confirmed observations from production, not automated test results. They were not re-run for this documentation update:

- Cloud Run redeployment succeeded, and the service's maximum instances remains 1.
- Logfire received successful production requests: `POST /transcribe` (200), `POST /suggest-as-units` (200), `POST /transcripts` (201), and `POST /transcripts/{id}/questions` (200).
- The user reopened saved transcripts and annotations successfully.
- Production `/docs`, `/redoc`, and `/openapi.json` each returned 404.
- The course Gateway app `as-unit-annotation-cloud-run` has a $5 spending cap, a 20 requests/minute limit, and an allowlist containing `gpt-6-luna` and `text-embedding-3-small`.

## Existing Cloud Build trigger

Review or update the existing trigger in Google Cloud Console under **Cloud Build → Triggers**. It is configured for the repository's `main` branch with inline YAML, not a repository YAML configuration path. Confirm the active project is `ics603-as-unit-annotation` before editing. Keep secret values out of substitutions and build logs; pass secrets to Cloud Run through Secret Manager bindings only.

The inline configuration and its trigger retain these eight nonsecret user substitutions:

- `_CLOUD_RUN_REGION` = `us-central1`
- `_AR_LOCATION`
- `_AR_REPOSITORY`
- `_CLOUD_RUN_SERVICE` = `as-unit-annotation`
- `_CLOUD_RUN_RUNTIME_SERVICE_ACCOUNT`
- `_COURSE_GATEWAY_URL`
- `_COURSE_GATEWAY_SECRET_NAME`
- `_NEON_RUNTIME_DATABASE_SECRET_NAME`

Confirm the trigger uses the established Cloud Build service account and runtime service account, Artifact Registry repository, and Secret Manager bindings. The deployment must keep 1 vCPU, 4 GiB memory, minimum instances 0, maximum instances 1, and concurrency 1. The inline `gcloud run deploy` step must not set invocation IAM policy: omit both `--allow-unauthenticated` and `--no-allow-unauthenticated`, preserving the existing service policy. On first deployment, Cloud Run's default is private; verify that policy in the Console before any separately authorized change. See [live-verification.md](live-verification.md) for the Neon runtime grants; only the schema-owner migration role runs DDL.

## Neon permissions: documented grants and live verification

The grants in `live-verification.md` satisfy the permissions required by the current SQL: schema `USAGE`; `SELECT, INSERT` on `transcripts`, `word_timestamps`, `prosodic_cues`, and `as_unit_annotations`; and `SELECT, INSERT, DELETE` on `transcript_chunks`. The runtime code generates UUIDs, performs no `UPDATE`, and performs no DDL. This is the intended least-privilege table access.

The repository cannot confirm the live Neon role's effective permissions. In Neon SQL Editor, as an administrator, substitute the actual runtime role name below and check that it is not a superuser, role creator, database creator, replication role, or RLS bypass role; check for unexpected memberships, object ownership, and additional grants. `has_*_privilege` returns effective access including inherited roles:

```sql
SELECT rolname, rolsuper, rolcreaterole, rolcreatedb, rolreplication, rolbypassrls
FROM pg_roles
WHERE rolname = 'as_unit_runtime';

SELECT parent.rolname AS inherited_role
FROM pg_auth_members AS membership
JOIN pg_roles AS child ON child.oid = membership.member
JOIN pg_roles AS parent ON parent.oid = membership.roleid
WHERE child.rolname = 'as_unit_runtime';

SELECT
  has_schema_privilege('as_unit_runtime', 'public', 'USAGE') AS schema_usage,
  has_schema_privilege('as_unit_runtime', 'public', 'CREATE') AS schema_create,
  has_database_privilege('as_unit_runtime', current_database(), 'CREATE') AS database_create,
  has_table_privilege('as_unit_runtime', 'transcripts', 'SELECT') AS transcript_select,
  has_table_privilege('as_unit_runtime', 'transcripts', 'INSERT') AS transcript_insert,
  has_table_privilege('as_unit_runtime', 'transcripts', 'UPDATE') AS transcript_update,
  has_table_privilege('as_unit_runtime', 'transcript_chunks', 'DELETE') AS chunks_delete,
  has_table_privilege('as_unit_runtime', 'transcript_chunks', 'TRUNCATE') AS chunks_truncate;

SELECT datname, pg_get_userbyid(datdba) AS database_owner
FROM pg_database
WHERE datname = current_database();

SELECT relation.relname, pg_get_userbyid(relation.relowner) AS table_owner
FROM pg_class AS relation
JOIN pg_namespace AS namespace ON namespace.oid = relation.relnamespace
WHERE namespace.nspname = 'public'
  AND relation.relname IN (
    'transcripts', 'word_timestamps', 'prosodic_cues',
    'as_unit_annotations', 'transcript_chunks'
  );
```

Repeat the table-privilege check for all five application tables, verifying required access and absence of `UPDATE`, `TRUNCATE`, `REFERENCES`, and `TRIGGER` unless separately justified. Check that the runtime role owns neither the database nor application tables and has no unexpected default privileges. A database administrator must run these checks; do not send role passwords or connection strings in reports.

## Potential charges

- **Cloud Build:** the default `e2-standard-2` pool includes 2,500 build-minutes per billing account per month; additional build time is $0.006/minute. Build network egress may also cost money. [Cloud Build pricing](https://cloud.google.com/build/pricing)
- **Cloud Run:** request-based CPU, memory, and requests can be billed, along with egress. In `us-central1`, the monthly request-based free tier is 180,000 vCPU-seconds, 360,000 GiB-seconds, and 2 million requests. At 4 GiB, the memory allowance covers 25 full-instance hours if unused elsewhere. Rates and allowances depend on region and account usage. Minimum instances 0 avoids idle-instance compute charges; maximum 1 is not a hard spending cap. [Cloud Run pricing](https://cloud.google.com/run/pricing)
- **Artifact Registry:** the first 0.5 GiB per billing account is free; additional storage is about $0.10/GiB-month. Retained image versions and data transfer can add cost. [Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing)
- **Secret Manager:** six active versions and 10,000 accesses per billing account each month are free; beyond that, active versions and accesses are charged. [Secret Manager pricing](https://cloud.google.com/secret-manager/pricing)
- **Cloud Logging:** ingestion beyond the free monthly allowance and extended retention may be charged. The course Gateway's $5 cap bounds its configured app-key spend if the provider enforces it as a hard cap; confirm the setting in its admin interface.
- **Neon and GitHub:** charges, if any, follow the existing Neon plan and GitHub/Cloud Build source connection terms. No separate OpenAI account or payment is required.

Check current pricing for the selected region and billing account before allowing trigger builds to run. Documentation changes do not create resources or execute builds or deployments.
