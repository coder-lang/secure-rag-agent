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

## Capability map

Status: **Live** = runs on the request path today. **Present** = module exists in the repository but is not connected to the running service. **Planned** = not implemented.

| Capability | Status | How it is done | Where |
|---|---|---|---|
| PDF upload | Live | `POST /api/v1/upload`; size, page-count and PDF-header checks; original stored under `data/pdfs` | `app/api/upload_pdf.py`, `app/services/runtime_services.py`, `app/storage/local_pdf_storage.py` |
| PDF extraction | Live (text) | PyMuPDF opens the file and `PageExtractor` reads text per page; `TextCleaner` normalizes it | `app/ingestion/pdf_extractor.py`, `page_extractor.py`, `text_cleaner.py` |
| Heading and table extraction | Present | Layout, heading and table detectors and table-continuation logic exist but upload does not call them, so table columns can interleave in chunk text | `layout_extractor.py`, `heading_detector.py`, `table_extractor.py`, `table_chunker.py`, `table_continuation_detector.py` |
| Chunking | Live (fixed-size) | `TextChunker`, 500 characters with 50 overlap, per page | `app/ingestion/text_chunker.py` |
| Layout-aware, semantic and hierarchical chunking | Present | `HierarchicalChunker` and `SemanticChunker` are not wired into upload | `app/ingestion/hierarchical_chunker.py`, `semantic_chunker.py` |
| Embeddings | Live | Azure OpenAI embedding deployment (`text-embedding-ada-002`, 1536 dims), batched 64 chunks at a time | `app/ingestion/embedding_generator.py` |
| Vector database | Live | ChromaDB over `HttpClient`; one collection (`rag_documents_v1`); cosine search filtered to the caller's authorized chunk ids | `app/vector_db/` |
| Metadata database | Live | PostgreSQL JSONB tables: documents, versions, pages, chunks, permissions, users, conversations, messages, audit events, indexing jobs | `database/schema.sql`, `app/metadata_db/` |
| Document versioning | Live | An update creates a new version, marks the old version, its pages and chunks `superseded`, and removes the old vectors. Nothing is deleted from PostgreSQL | `RuntimeServices._do_update`, `document_versions` |
| Incremental indexing | Live | A changed PDF is re-chunked; chunks whose (content hash, embedding schema) match the previous version keep their stored embedding and are not sent to Azure again (`ChunkComparator`). Unchanged files are skipped by SHA-256 | `RuntimeServices._reusable_embeddings`, `app/indexing/chunk_comparator.py` |
| Granular deletion | Live | Document, page and chunk deletion mark PostgreSQL rows deleted and remove the vectors. Each needs update or delete permission on the document and no explicit deny | `delete_pdf.py`, `delete_page.py`, `delete_chunk.py`, `app/vector_db/vector_deletion.py` |
| Authentication | Live | Username/password with Argon2id, JWT access tokens (15 min) and rotated opaque refresh tokens; optional Entra ID | `app/authentication/`, `app/api/auth.py` |
| Authorization | Live | RBAC plus document, page and chunk ACLs with explicit deny; checked before search, after search and before saving the answer; default deny | `app/authorization/`, `app/services/authorization_service.py` |
| RAG chatbot with citations | Live | Retrieve authorized chunks, build context, generate with `gpt-4o`, return page-level citations | `app/rag/`, `app/services/secure_rag_service.py` |
| Conversational memory | Live | Per-user conversations in PostgreSQL; history is filtered to still-authorized sources, summarized, and used to rewrite follow-ups | `app/memory/` |
| NeMo Guardrails | Live | Fail-closed `LLMRails` self-check on input and output, after the built-in PII and prompt-injection checks; retrieval guardrail drops unauthorized chunks | `app/guardrails/`, `nemo_config/` |
| Observability | Live | OpenTelemetry spans exported over OTLP to Langfuse | `app/observability/` |
| Performance monitoring | Live | Spans carry latency, token usage, retrieval and verified counts, guardrail decisions and error type names | `llm_tracer.py`, `retrieval_tracer.py`, `error_tracker.py` |
| RAG evaluation | Live | Faithfulness, answer relevance, answer correctness, retrieval precision and recall, scored per question and posted to Langfuse | `app/evaluation/`, `scripts/run_evaluations.py` |
| Hallucination detection | Live (offline) | Unsupported-claim rate from the faithfulness judge; run by the evaluation script, not on every request | `hallucination_evaluator.py` |
| Audit logging | Live | `audit_events` rows for logins, token events, document actions and each chunk authorization check | `app/services/authorization_service.py`, `runtime_services.py` |
| Docker deployment | Live | Compose project with FastAPI (`rag-api`), PostgreSQL 16 and ChromaDB on a private bridge network; API bound to `127.0.0.1:8510` | `docker/compose.yaml`, `docker/Dockerfile` |
| Persistent storage | Live | Named Docker volumes for PostgreSQL and Chroma; PDFs bind-mounted from `data/pdfs` on the Ubuntu VM | `docker/compose.yaml` |
| Folder synchronization | Live | A background task rescans `data/pdfs` every `PDF_SYNC_INTERVAL_SECONDS` (default 15) with no restart: new file indexed, changed file versioned, removed file deleted, identical bytes never indexed twice. Polling is used because inotify does not reliably report host changes inside a Docker bind mount. Disable with `AUTO_INGEST_PDFS=false` | `app/main.py`, `RuntimeServices.sync_pdfs` |
| Store reconciliation | Live | PostgreSQL is authoritative: vectors with no active chunk are removed and active chunks with no vector are re-embedded from their stored text; runs on the first scan and every 20th | `RuntimeServices.reconcile` |
| Chunk management | Live | View, edit (re-embeds), delete, restore and reindex single chunks through the API and the Streamlit Documents page, with an audit row per change | `app/api/manage_chunks.py`, `RuntimeServices._modify_chunk`, `streamlit_app.py` |
| Cloud deployment | Planned | ACR then Azure Container Apps; notes only. `AzureBlobStorage` exists but is not wired | `deployment/acr`, `deployment/aca` |

## Request flow (`POST /api/v1/ask`)

Everything runs inside one `rag.ask` span.

1. Verify the bearer token and resolve the internal user.
2. Input guardrails: built-in PII and prompt-injection checks, then NeMo input rail. A block returns `status: blocked` with a fixed reason code.
3. Compute the user's authorized chunk ids from PostgreSQL.
4. Load or create the conversation and rewrite follow-up questions using a summary of authorized history.
5. Embed the question and search ChromaDB restricted to the authorized ids (`top_k` 1 to 20, default 5).
6. Re-check authorization, run the retrieval guardrail, and verify chunks against PostgreSQL (active version, not deleted).
7. Build the context and generate the answer.
8. Output guardrails: PII check and NeMo output rail.
9. Build citations, re-verify the sources, save the turn, and return the answer.

## Evaluation

`scripts/run_evaluations.py --cases FILE` runs each question through the same `SecureRAGService` as the user would hit, as one authorized user, with a stub memory so no conversation is written. Azure OpenAI is the judge.

| Score | Computed from | Notes |
|---|---|---|
| `faithfulness` | Share of the answer's claims that quote support from the retrieved context | A pure refusal makes no claims and scores 1.0 |
| `hallucination` | 1 minus faithfulness | Higher is worse |
| `answer_relevance` | Judge: does the answer address the question | Independent of truth |
| `answer_correctness` | Judge compared with a verified reference answer | The only truth standard |
| `retrieval_precision`, `retrieval_recall` | Retrieved chunk ids against chunks containing the case's evidence text | Skipped when a case has no evidence |

Judge replies are parsed strictly; a malformed reply is retried once, and a metric that still fails is omitted and reported, never scored as zero. Each question is its own trace (root span `rag.evaluation`) and its scores are posted to that trace through the Langfuse public API. Case files (questions, reference answers, evidence quotes) stay on the VM and are supplied on stdin. Langfuse receives only numeric scores plus `case_id`, `run_id`, `top_k` and the judge deployment.

## Observability

Spans carry counts, latencies, token usage, fixed reason codes and exception type names. They never carry questions, answers, document text or credentials. Trace layout: `rag.ask` contains the authorization, guardrail, memory, retrieval (`llm.embedding`, `rag.vector_search`), answer (`llm.generate`) and save stages. Export needs `OTEL_EXPORTER_OTLP_ENDPOINT` and `OTEL_EXPORTER_OTLP_HEADERS`; without them spans go to the console only if `OTEL_TRACES_CONSOLE=true`.

## Rebuilding from scratch

Deleting the PostgreSQL and ChromaDB volumes (or the images and volumes together) removes every document, chunk, vector, user and conversation record. The PDFs in `data/pdfs` are a bind mount, so they survive, but they are not an index: the database and vector store must be rebuilt from them. Symptom of skipping this: login works, questions are answered with "could not find sufficient information", and ChromaDB reports 0 vectors.

Two things must be true after a fresh deployment:

1. **`data/pdfs` is writable by the API container.** The container runs as UID 10001, so a folder owned by your login user rejects uploads with `403 Permission denied`. Set it once, non-recursively, leaving existing files alone:

   ```bash
   docker run --rm --user 0 --entrypoint sh -v "$PWD/data/pdfs:/p" secure-rag-chatbot:v1 \
       -c 'chown 10001:1000 /p && chmod 2775 /p'
   ```

   (or `sudo chown 10001:$(id -g) data/pdfs && sudo chmod 2775 data/pdfs`). Group write keeps your own login able to add files. At startup the API logs an error if the folder is not writable.
2. **The PDFs are indexed.** Place source PDFs directly in `data/pdfs` (not in the UUID subfolders, which are the application's own copies). The folder synchronizer indexes each one that is not already indexed within one scan interval and logs `PDF sync: {...}`; it never duplicates a document, and it keeps running, so later additions, changes and removals need no restart. Uploading through the API (`POST /api/v1/documents`, or `python rag.py upload FILE`) does the same for a single file. The synchronizer needs the initial admin account (`INITIAL_ADMIN_USERNAME`), makes Azure embedding calls, and a failure (for example a rate limit) is logged by type only and retried on the next start.

Order for a clean rebuild: start PostgreSQL and ChromaDB, run `scripts/initialize_database.py` and `scripts/create_collections.py`, fix the folder permission above, start `rag-api`, then check `docker logs` for the auto-indexing line and ChromaDB's vector count. User accounts other than the initial admin, permission grants, and conversation history are not recoverable from the PDFs and must be recreated or restored from a backup.

## Folder synchronization and chunk management

**Scan rules** (`sync_pdfs`, files directly in `data/pdfs`, matched by SHA-256 and filename):

| Situation | Result |
|---|---|
| New file | Indexed as a document owned by the initial admin, marked `source: folder` |
| Same bytes already indexed (any name, or an API upload) | Skipped; the API reports `duplicate` for a user who can read the existing copy |
| Same name, different bytes | New version; unchanged chunks reuse embeddings |
| File missing | Document deleted only after two consecutive scans, so a brief mount problem or an in-place rewrite does not delete it. An unreadable folder never deletes |
| File still being written (modified in the last 3 s) or changed while read | Left for the next scan |
| File that cannot be indexed | Nothing is stored; after 3 attempts it is skipped until the file changes |
| Document deleted through the API, file unchanged | Not re-indexed; renaming or changing the file indexes it again |

Only documents with `source: folder` are updated or deleted by the scanner; API uploads are never touched. Uploads, updates, chunk edits and reconciliation share one lock, so run a single API replica. Failures are logged by error type only.

**Chunk rules** (all need update permission on the document and no explicit deny on the chunk; viewing deleted chunks also needs it):

- **Edit** embeds the new text first, writes the vector, then commits PostgreSQL with the audit row; if the commit fails the previous vector is restored. Text is limited to 10,000 characters.
- **Restore** brings a deleted chunk back (re-embedding it); **Reindex** re-embeds an active chunk from its stored text.
- **Deleted chunks stay deleted.** When a changed file produces a new version, any new chunk with the same text on the same page as a deleted chunk (including chunks of a deleted page) is stored as `deleted`: never embedded or retrieved, still visible to editors, and restorable.
- **Edits belong to a version.** If the source PDF later changes, the new version is built from the file, so an edited chunk reverts to the file's text unless the file is changed to match.
- Audit actions: `chunk_update`, `chunk_restore`, `chunk_reindex`, `chunk_delete`. Spans: `rag.sync.*`, `rag.chunk.*` carry counts only, never filenames or text.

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

The schema initializer is an initial-install utility, not a migration framework. Back up the database before any future schema change. Preserve all three data stores together: PostgreSQL, ChromaDB, and `data/pdfs`. Test restoration in an isolated environment. Avoid `docker compose down -v`, which removes the named volumes; if it has been run, follow "Rebuilding from scratch".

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
- OpenTelemetry spans are connected to requests, retrieval, LLM calls and guardrails and export to Langfuse when an OTLP endpoint is configured. The `LangfuseClient` wrapper and `CostTracker` are not used. Prompt and content capture is deliberately off.
- NeMo Guardrails is enabled with `ENABLE_NEMO_GUARDRAILS=true` (default in Compose); it fails closed and the gateway's rate limit can surface as `GUARDRAIL_RATE_LIMITED`. Docling and RAGAS remain optional in `requirements-extras.txt`. The built-in PII and prompt-injection checks are heuristic.
- Retrieval recall is limited by fixed-size chunking and flat PDF text: tables interleave and some facts (for example the EMD amount) rank outside the top results. Wiring the layout-aware chunkers is the main quality lever.
- Run the unit and end-to-end authorization suite against disposable PostgreSQL/ChromaDB instances before exposing the service. Never run test cleanup against production volumes.

Treat production exposure as gated on end-to-end tests and an authorization/security review confirming fail-closed behavior.
