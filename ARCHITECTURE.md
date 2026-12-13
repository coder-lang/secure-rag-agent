# Architecture and deployment notes

## Intended topology

```text
Client (username/password or Entra ID)
      |
      | bearer token (JWT)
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
- `AUTH_PROVIDER` selects exactly one token validator per request. Provider failures are never a reason to try another validator. Entra accepts only its configured RS256 issuer/audience/tenant/scope tokens; custom accepts only application-issued HS256 access tokens with its own issuer, audience, type, and purpose claims.
- Provider identities map through `auth_identities` to one canonical `users.user_id`. Matching names or email addresses never link identities. Linking requires an operator to verify the Entra object ID and run an explicit linking utility.

## Persistence model

`database/schema.sql` creates repository-backed JSONB tables and relational keys with idempotent create statements. `scripts/initialize_database.py` executes that schema. `scripts/create_collections.py` creates the configured Chroma collection if it does not exist. Collection creation is non-destructive; do not use any collection deletion utility against production data.

Username/password accounts live in `custom_credentials` (login name and Argon2id hash). The API bootstraps the first `admin` at startup under an advisory lock, and grants it `UPLOAD` only.

`scripts/provision_user.py` registers an Entra identity after the schema exists. It grants no global capabilities by default. Add `--allow-upload` only for a user who may upload documents, and `--global-permission-manager` only for a trusted ACL administrator. Roles must already exist; role creation is intentionally an administrative operation.

The schema initializer is an initial-install utility, not a migration framework. Back up the database before any future schema change. Preserve all three data stores together: PostgreSQL, ChromaDB, and `data/pdfs`. Test restoration in an isolated environment. Avoid `docker compose down -v`, which removes the named volumes.

Migrations in `database/migrations/` are tracked in `schema_migrations` and applied by `scripts/initialize_database.py` after the base schema. `0002_hybrid_auth.sql` adds the identity tables. `0003_username_auth.sql` renames `custom_credentials.email_normalized` to `username_normalized`; it keeps all rows. The `account_tokens` and `auth_action_limits` tables from the former email flow are no longer read or written and are left in place.

## Environment and secrets

Copy `.env.example` to `.env`, replace every placeholder, restrict file permissions (for example `chmod 600 .env`), and keep it out of source control and image layers. Do not paste `.env` contents into logs or support tickets. Use a high-entropy alphanumeric PostgreSQL password if placing it directly into the URL; otherwise URL-encode it correctly.

Configure these Azure-side values before serving traffic:

- Azure OpenAI resource endpoint, API version, chat deployment, embedding deployment, and key (prefer managed identity if the SDK integration is later upgraded to support it).
- Entra tenant ID, API audience, and delegated scope. Ensure the client requests a v2 access token for this API and that its `scp` claim includes the configured scope.
- Outbound VM network access to Entra JWKS, Azure OpenAI, and any configured telemetry service.

For `AUTH_PROVIDER=custom` (default), set a random `JWT_SECRET_KEY` of at least 32 bytes, keep `JWT_ALGORITHM=HS256`, and set `INITIAL_ADMIN_USERNAME` / `INITIAL_ADMIN_PASSWORD` for the first start. No mail server is involved. Access tokens last 15 minutes by default; opaque refresh tokens are rotated and stored only as hashes. A password change or admin reset revokes refresh tokens, but access tokens already issued to other sessions remain valid until they expire. Deactivation takes effect immediately.

Account roles are shared across providers. `admin` or `user_admin` is required to create users, reset passwords, activate or deactivate accounts, and assign roles; treat both as fully trusted. Administrators cannot deactivate themselves or drop their own admin role. New users receive no roles and no permissions, except `UPLOAD` when created with `allow_upload`.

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
4. Start `rag-api`, which creates the initial administrator, then create users through the admin API (Entra: use the provisioning CLI). Grant `UPLOAD` only where needed. The uploader receives document-scoped read/update/delete/permission-management rights for documents they create. Do not add broad allow rules.
5. The application checks PostgreSQL schema, Chroma connectivity, and collection presence before serving. PDF extraction/embedding currently runs synchronously within the request, so set the reverse proxy timeout and VM capacity appropriately; a durable queue/worker is recommended before high-volume use.
6. Monitor health, resource usage, database/Chroma backups, token costs, and telemetry export failures.

## Deployment readiness check (2026-12-13)

The unit and PostgreSQL integration tests pass (36). A local end-to-end run against disposable PostgreSQL and ChromaDB, with a stub in place of Azure OpenAI, covered login, upload, retrieval with citations, and permission isolation between users. Real Azure OpenAI calls and Entra sign-in were not exercised.

## Remaining production hardening

The service routes are now composed at startup and use the runtime service layer. These items still need attention before treating the project as production-grade:

- There is no API to create roles or list users, or to grant `UPLOAD` to an existing user; these remain operator-managed. Migrations are forward-only.
- Login throttling is keyed by username and client address. Behind a reverse proxy all clients share one address unless forwarded headers are configured; add proxy-level rate limiting.
- Uploads are synchronously indexed. Cross-store cleanup is best-effort if ChromaDB is unavailable during a compensating delete; PostgreSQL authorization state remains fail-closed, but orphaned vectors may need maintenance.
- Information-level permissions are rejected until the project has an information catalog/classification workflow. Current ingested chunks receive the conservative `restricted` label and uploader-scoped ACLs.
- The Langfuse client wrapper is optional but is not connected to request/LLM spans. OpenTelemetry export works only when an OTLP endpoint is configured; prompt/content capture policy still requires review.
- NeMo, Docling, and RAGAS remain optional dependencies in `requirements-extras.txt`. Without NeMo enabled, built-in PII and prompt-injection checks run, but those checks are heuristic and are not a substitute for a full guardrail evaluation. For NeMo, install the extras and set `ENABLE_NEMO_GUARDRAILS=true`.
- Run the unit and end-to-end authorization suite against disposable PostgreSQL/ChromaDB instances before exposing the service. Never run test cleanup against production volumes.

Treat production exposure as gated on end-to-end tests and an authorization/security review confirming fail-closed behavior.
