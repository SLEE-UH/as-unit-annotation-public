# Cloud Run deployment preparation

The deployment uses the instructor's Cloud Build approach. A Cloud Build trigger watches the repository's `main` branch, builds the committed Dockerfile using `cloudbuild.yaml`, explicitly pushes the commit-tagged image to Artifact Registry, then deploys that same tag to Cloud Run. No Cloud Build trigger or other cloud resource has been created by this change. The GitHub Actions deployment job remains explicitly disabled; GitHub Actions CI is unchanged.

## Runtime configuration

- Cloud Run uses the existing Neon database through `DATABASE_URL`, supplied from a Secret Manager secret containing only the restricted runtime-role connection string. Do not bind `DATABASE_MIGRATION_URL`.
- Create a separate course Gateway app key for this deployment. Restrict its model allowlist to `gpt-6-luna` for LLM requests and `text-embedding-3-small` for embeddings. Set its spending cap to **$5** and its rate limit to **20 requests per minute**. Store this key as one Secret Manager secret and bind it to both `LLM_API_TOKEN` and `EMBEDDING_API_TOKEN`; do not put it in Cloud Build substitutions or logs.
- Both gateway variables use the existing course Gateway URL. The selected embedding model has been locally verified to return 1,536 dimensions, matching the Neon `vector(1536)` schema.
- The service uses 1 vCPU, 4 GiB memory, minimum instances 0, maximum instances 1, and request concurrency 1. This supports the sequential CPU Whisper/librosa workload. `APP_ENV=production` disables `/docs`, `/redoc`, and `/openapi.json`; local development defaults to interactive docs enabled.
- The Cloud Run command does not set or change invocation IAM policy, so automatic redeployments preserve the service's existing public/private access setting. The command does not grant public access. A new Cloud Run service is private by default; verify its IAM policy before first use. The app has no per-user transcript authorization and is for synthetic or nonsensitive demonstration data only.
- Cloud Logfire export stays off (`LOGFIRE_SEND_TO_CLOUD=false`) unless separately configured.

## Setup before enabling a Cloud Build trigger

Do not create the following resources or enable billing until deployment is approved. Keep secret values out of Git, substitutions, command history, and build logs.

1. Select a Google Cloud project and region. Enable Cloud Build, Cloud Run, Artifact Registry, Secret Manager, and Cloud Logging APIs. Create or select a Docker Artifact Registry repository in the same region as Cloud Run.
2. Create a dedicated Cloud Run runtime service account. Grant it Secret Manager Secret Accessor only on the course Gateway app-key secret and Neon runtime URL secret.
3. Configure a dedicated Cloud Build trigger service account. Grant it Cloud Run Developer for the service/project, Artifact Registry Writer on only the target repository, and Service Account User on the runtime service account. Grant Service Usage Consumer only if required for deployment. Do not grant this build identity database credentials or database privileges.
4. Create the two Secret Manager secrets and add their values using the approved secure console flow: the new restricted course Gateway app key and the existing Neon restricted runtime connection string. Do not make a copy of the migration-role URL.
5. Connect the source repository to Cloud Build and create a trigger for `main` using `cloudbuild.yaml`. Set these nonsecret user substitutions on the trigger:

   - `_CLOUD_RUN_REGION`
   - `_AR_LOCATION`
   - `_AR_REPOSITORY`
   - `_CLOUD_RUN_SERVICE`
   - `_CLOUD_RUN_RUNTIME_SERVICE_ACCOUNT`
   - `_COURSE_GATEWAY_URL`
   - `_COURSE_GATEWAY_SECRET_NAME`
   - `_NEON_RUNTIME_DATABASE_SECRET_NAME`

   Set the trigger to use the dedicated Cloud Build service account. A successful build from `main` will publish and deploy the same commit SHA image.
6. Verify the Neon runtime role has only the documented table grants in [live-verification.md](live-verification.md). The code uses no sequences or updates. The schema owner/migration role alone runs migrations and DDL.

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

Check current pricing for the selected region and billing account before enabling the trigger. No cloud resources, APIs, builds, or deployments were created or run as part of this preparation.
