# Cloud Run deployment preparation

This repository prepares a gated deployment; it does not create Google Cloud resources or deploy the service. The `deploy` job in `.github/workflows/tests.yml` runs only after the CI job succeeds on `main`, only when the repository variable `CLOUD_RUN_DEPLOY_ENABLED` is `true`, and only after any approval configured on the GitHub `production` environment. The flag is unset by default. The job builds and pushes the image on a GitHub-hosted runner, so it does not use Cloud Build.

## Runtime configuration

The deployment uses the existing Neon database and course LLM Gateway:

- `DATABASE_URL` is a Secret Manager reference to the existing Neon connection string for the restricted runtime role.
- `LLM_API_TOKEN` and `EMBEDDING_API_TOKEN` reference the same Secret Manager secret containing the existing course gateway credential. No separate OpenAI account or key is needed.
- `LLM_API_GATEWAY` and `EMBEDDING_API_GATEWAY` use the same course gateway URL. `LLM_MODEL` is supplied as a repository variable; `EMBEDDING_MODEL` is `text-embedding-3-small`, confirmed by the local Docker check to return 1,536 dimensions.
- Cloud Logfire export is off in this minimal deployment (`LOGFIRE_SEND_TO_CLOUD=false`). The app does not need a Logfire secret to serve requests. If cloud app tracing is enabled later, store its token in Secret Manager and opt in deliberately.

The Cloud Run deployment settings are minimum practical resources for this application: 1 vCPU, 4 GiB memory, minimum instances 0, maximum instances 1, and request concurrency 1. The memory setting matches the project's 4 GB sequential audio-processing requirement. Cloud Run keeps the service at zero instances when idle.

The deployment does not grant public invocation. Cloud Run remains IAM-authenticated unless a project administrator separately chooses to allow unauthenticated access. The app is intended for synthetic or nonsensitive demonstration data and has no account-level transcript authorization.

## Required setup before enabling deployment

These are manual prerequisites. Do not paste secret values into GitHub variables, workflow files, commands that are recorded in shell history, or build logs.

1. Review and merge the pull request only when deployment is approved. Confirm a Google Cloud project and billing account, select a region, and enable only the required APIs: Cloud Run, Artifact Registry, Secret Manager, IAM Credentials, and Security Token Service.
2. Create or select an Artifact Registry Docker repository in the selected region. Use the same region for Cloud Run and Artifact Registry to avoid cross-region image transfer charges.
3. Configure GitHub Workload Identity Federation for this repository, restricted to the `main` branch. Do not create or store a service-account key. Use a dedicated deployment service account and grant only the permissions needed to deploy and publish: Cloud Run Developer on the project, Artifact Registry Writer on the one image repository, Service Account User on the runtime service account, and Service Usage Consumer on the project if required by the deploy commands. Bind the GitHub WIF principal to the deployment service account with Workload Identity User.
4. Create or select a dedicated Cloud Run runtime service account. Grant it Secret Manager Secret Accessor on only the course gateway credential secret and Neon runtime URL secret. Do not grant the runtime account deployment, schema, extension, or database migration privileges.
5. Store the existing course API key in one Secret Manager secret and the existing restricted-role Neon connection string in another. The workflow maps the course secret to both token environment variables. Do not put `DATABASE_MIGRATION_URL` in Cloud Run.
6. Verify the Neon runtime role has only the grants required by [live-verification.md](live-verification.md): schema usage; select/insert on transcript, timing, cue, and annotation tables; select/insert/delete on transcript chunks. The migration role alone applies numbered DDL migrations. The documented grants match the current runtime's SQL operations; live role grants still need to be checked in Neon.
7. Add these nonsecret GitHub repository variables:

   - `GCP_PROJECT_ID`
   - `GCP_REGION`
   - `ARTIFACT_REGISTRY_LOCATION`
   - `ARTIFACT_REGISTRY_REPOSITORY`
   - `CLOUD_RUN_SERVICE`
   - `CLOUD_RUN_RUNTIME_SERVICE_ACCOUNT`
   - `GCP_WORKLOAD_IDENTITY_PROVIDER`
   - `GCP_DEPLOY_SERVICE_ACCOUNT`
   - `COURSE_GATEWAY_URL`
   - `LLM_MODEL`
   - `COURSE_GATEWAY_SECRET_NAME`
   - `NEON_RUNTIME_DATABASE_SECRET_NAME`

8. Create the GitHub `production` environment and require a reviewer before its deployment job can run. Keep `CLOUD_RUN_DEPLOY_ENABLED` unset until the project, IAM, secrets, repository, and environment protections have all been reviewed. Setting it to `true` allows a successful CI run on `main` to request deployment; the production reviewer still approves each deployment.
9. After approval, enable the flag. The next push to `main` that passes CI will request deployment, subject to the production environment reviewer. Confirm the revision, Secret Manager references, instance limits, and restricted Neon role before using the service.

## Potential charges

Exact totals depend on region, request duration, existing billing-account free-tier consumption, image size, traffic, and network destinations. No Google Cloud resource or API was created or enabled while preparing this configuration.

- **Cloud Run:** request-based CPU and memory time, request count, and outbound internet data transfer can be billed. At 1 vCPU and 4 GiB, the `us-central1` free tier currently covers 180,000 vCPU-seconds, 360,000 GiB-seconds, and 2 million requests per billing account each month. The 4 GiB memory allotment is equivalent to 90,000 full-instance seconds (25 hours) before that free allowance is used up. After the free tier, the current `us-central1` rates are $0.000024 per active vCPU-second, $0.0000025 per active GiB-second, and $0.40 per million requests. Other regions differ. Minimum instances 0 avoids idle-instance compute charges; maximum instances 1 limits normal scaling but is not an absolute spend cap.
- **Artifact Registry:** image storage is free for the first 0.5 GiB per billing account; additional storage is currently about $0.10/GiB-month. Images retained for multiple revisions accumulate. Cross-region or internet image transfers may add charges. Keep the repository co-located with Cloud Run and remove stale images according to a reviewed retention policy.
- **Cloud Build:** this workflow does not use Cloud Build, so it should not incur Cloud Build build-minute charges. If builds are moved to Cloud Build later, the current default-pool `e2-standard-2` tier includes 2,500 build-minutes per billing account monthly, then lists $0.006 per minute; other machine types and network egress may cost more.
- **Secret Manager:** six active secret versions and 10,000 access operations per billing account per month are currently free. Beyond that, active versions cost $0.06 per version/location-month and access costs $0.03 per 10,000 operations. Reusing one course-key secret for both APIs avoids storing duplicate key material.
- **Cloud Logging:** the first 50 GiB of log ingestion per project per month is currently free; additional standard logs are $0.50/GiB. Retaining logs past the default 30 days can add $0.01/GiB-month.
- **Other costs:** Cloud Run egress to the external course gateway and Neon may be billed by Google Cloud. The external course gateway may use its existing course allocation or limits; this setup does not create an OpenAI account or key. GitHub-hosted runner usage is subject to the repository's GitHub Actions allowance and billing policy.

Google Cloud prices and free allowances can change. Check the selected region and current account usage in the [Cloud Run pricing page](https://cloud.google.com/run/pricing), [Artifact Registry pricing](https://cloud.google.com/artifact-registry/pricing), [Cloud Build pricing](https://cloud.google.com/build/pricing), [Secret Manager pricing](https://cloud.google.com/secret-manager/pricing), and [Cloud Logging pricing](https://cloud.google.com/logging#pricing) before enabling billing or deployment. Budget alerts are notifications, not hard spending caps; configure a spend cap where supported and monitor the service-level instance limit.
