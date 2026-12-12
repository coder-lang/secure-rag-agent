# Architecture and deployment notes

## Intended topology

```text
Entra ID client
      |
      | bearer token (delegated API scope)
      v
FastAPI container --- PostgreSQL (authoritative identity, metadata, and ACLs)
      |                         |
      +--- Azure OpenAI         +--- named Docker volume
      +--- ChromaDB (vectors) ------ named Docker volume
      +--- local PDF bind mount
      +--- optional OTLP / Langfuse exporters
```

Compose keeps PostgreSQL and ChromaDB on an internal bridge network. Only the API is published, bound to host loopback. Put a separately administered TLS reverse proxy in front if clients need remote access. The proxy/firewall must preserve bearer authentication and enforce request timeouts/body limits.

## Trust boundaries

- Entra access tokens are checked for signature, issuer, audience, tenant, expiry, and delegated scope.
- PostgreSQL is intended to be the source of truth for users, active content, and authorization. Vector metadata must never grant access by itself.
- ChromaDB and PostgreSQL are private service-network dependencies, not public endpoints.
- Uploaded PDFs and telemetry may contain sensitive data. Protect the host disk, backups, logs, and observability destinations accordingly.
- A PDF suffix and header check is only an initial filter. Keep parser libraries patched and enforce upload limits at the reverse proxy and application layers.

## Persistence model

`database/schema.sql` creates repository-backed JSONB tables and relational keys with idempotent create statements. `scripts/initialize_database.py` executes that schema. `scripts/create_collections.py` creates the configured Chroma collection if it does not exist. Collection creation is non-destructive; do not use any collection deletion utility against production data.

`scripts/provision_user.py` registers an Entra identity after the schema exists. It grants no global capabilities by default. Add `--allow-upload` only for a user who may upload documents, and `--global-permission-manager` only for a trusted ACL administrator. Roles must already exist; role creation is intentionally an administrative operation.

The schema initializer is an initial-install utility, not a migration framework. Back up the database before any future schema change. Preserve all three data stores together: PostgreSQL, ChromaDB, and `data/pdfs`. Test restoration in an isolated environment. Avoid `docker compose down -v`, which removes the named volumes.

## Environment and secrets

Copy `.env.example` to `.env`, replace every placeholder, restrict file permissions (for example `chmod 600 .env`), and keep it out of source control and image layers. Do not paste `.env` contents into logs or support tickets. Use a high-entropy alphanumeric PostgreSQL password if placing it directly into the URL; otherwise URL-encode it correctly.

Configure these Azure-side values before serving traffic:

- Azure OpenAI resource endpoint, API version, chat deployment, embedding deployment, and key (prefer managed identity if the SDK integration is later upgraded to support it).
- Entra tenant ID, API audience, and delegated scope. Ensure the client requests a v2 access token for this API and that its `scp` claim includes the configured scope.
- Outbound VM network access to Entra JWKS, Azure OpenAI, and any configured telemetry service.

## Manual deployment sequence

Run commands from the repository root on the VM. These are instructions for the operator; no VM or service is provisioned by this project documentation.

1. Review the Compose file, `.env`, Ubuntu firewall, disk capacity, and restore procedure. Keep PostgreSQL/ChromaDB ports private. Configure a TLS reverse proxy independently if needed.
2. Validate and build without starting containers:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml config --quiet
   docker compose --env-file .env -f docker/compose.yaml build rag-api
   ```
3. Create the bind-mount directory with write permission for container UID 10001. If the directory already contains PDFs, preserve them and adjust ownership/permissions deliberately rather than recreating it. Take a database/filesystem backup before first deployment or any upgrade. Start dependencies during your maintenance window, then initialize schema/collection:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml up -d postgres chromadb
   docker compose --env-file .env -f docker/compose.yaml run --rm rag-api python scripts/initialize_database.py
   docker compose --env-file .env -f docker/compose.yaml run --rm rag-api python scripts/create_collections.py
   ```
4. Provision each user using the CLI described above. Configure explicit `UPLOAD` permission only where needed. The uploader receives document-scoped read/update/delete/permission-management rights for documents they create. Do not add a default administrator or broad allow rule.
5. The application checks PostgreSQL schema, Chroma connectivity, and collection presence before serving. PDF extraction/embedding currently runs synchronously within the request, so set the reverse proxy timeout and VM capacity appropriately; a durable queue/worker is recommended before high-volume use.
6. Monitor health, resource usage, database/Chroma backups, token costs, and telemetry export failures.

## Deployment readiness check (2026-12-12)

The local deployment artifacts currently pass `docker compose ... config --quiet`,
the `rag-api` image build, and the isolated unit suite (9 tests). These checks do
not start services or verify connectivity to Azure, PostgreSQL, or ChromaDB.

Deployment is still blocked by placeholder Azure/Entra settings in the local
`.env`: replace `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_DEPLOYMENT`,
`AZURE_OPENAI_EMBEDDING_DEPLOYMENT`, `ENTRA_TENANT_ID`, and
`ENTRA_API_AUDIENCE` with values for the target environment. No `secure-rag`
containers were running during this check. After configuring those values, run
the manual deployment sequence and verify startup and authorization against
disposable PostgreSQL/ChromaDB instances before exposing the API.

## Remaining production hardening

The service routes are now composed at startup and use the runtime service layer. These items still need attention before treating the project as production-grade:

- `scripts/provision_user.py` supports user registration and explicit bootstrap capabilities, but role authoring and ongoing administration remain operator-managed. The SQL schema is an initial schema, not a versioned migration framework.
- Uploads are synchronously indexed. Cross-store cleanup is best-effort if ChromaDB is unavailable during a compensating delete; PostgreSQL authorization state remains fail-closed, but orphaned vectors may need maintenance.
- Information-level permissions are rejected until the project has an information catalog/classification workflow. Current ingested chunks receive the conservative `restricted` label and uploader-scoped ACLs.
- The Langfuse client wrapper is optional but is not connected to request/LLM spans. OpenTelemetry export works only when an OTLP endpoint is configured; prompt/content capture policy still requires review.
- NeMo, Docling, and RAGAS remain optional dependencies in `requirements-extras.txt`. Without NeMo enabled, built-in PII and prompt-injection checks run, but those checks are heuristic and are not a substitute for a full guardrail evaluation. For NeMo, install the extras and set `ENABLE_NEMO_GUARDRAILS=true`.
- Run the unit and end-to-end authorization suite against disposable PostgreSQL/ChromaDB instances before exposing the service. Never run test cleanup against production volumes.

Treat production exposure as gated on end-to-end tests and an authorization/security review confirming fail-closed behavior.
