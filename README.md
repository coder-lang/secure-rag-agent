# Secure RAG Chatbot

FastAPI application code for a protected RAG service using Azure OpenAI, PostgreSQL, and ChromaDB. Authentication is selected with `AUTH_PROVIDER`: username/password with JWT (`custom`, default) or Microsoft Entra ID (`entra`). Both providers resolve to the same internal PostgreSQL user and authorization service.

> **Deployment gate:** API services are now wired, but the project still needs end-to-end authorization tests and production hardening before public exposure. Review [Remaining production hardening](ARCHITECTURE.md#remaining-production-hardening), especially synchronous indexing, optional NeMo setup, and limited information-level ACL support.

See [ARCHITECTURE.md](ARCHITECTURE.md) for component boundaries, deployment topology, operational steps, and implementation limitations.

## Deployment to an Azure Ubuntu VM

These steps prepare deployment artifacts. They do not provision Azure resources or run the service for you.

1. Install Docker Engine and the Docker Compose plugin on your Ubuntu VM. Restrict SSH and host firewall access to your administration network.
2. Clone/copy this project to the VM. Keep `.env` private; it is ignored by Git and the Docker build context.
3. Create the local environment file and edit every placeholder:

   ```bash
   cp .env.example .env
   ```

   Use a fresh, random, alphanumeric PostgreSQL password and put the same value in `POSTGRES_PASSWORD` and the password portion of `DATABASE_URL`. Alphanumeric avoids URL escaping ambiguity. Never commit or share `.env`.
4. Configure Azure OpenAI chat and embedding deployments. Confirm the API version and deployment names match the resource. For `AUTH_PROVIDER=custom`, set `JWT_SECRET_KEY` (`openssl rand -hex 32`), `INITIAL_ADMIN_USERNAME`, and `INITIAL_ADMIN_PASSWORD` (12-128 characters). For `AUTH_PROVIDER=entra`, configure an Entra app registration for this API, its audience, and delegated scope.
5. Review `docker/compose.yaml`, storage paths, VM disk capacity, backup plan, and firewall/reverse proxy policy. The API port is bound to loopback (`127.0.0.1:8510`); use a separately managed TLS reverse proxy if remote access is required. Do not publish PostgreSQL or ChromaDB ports.
   Ensure `data/pdfs` exists and is writable by container UID `10001`. For a new empty path, create it with that owner; inspect existing files and permissions before changing ownership.
6. Validate Compose interpolation and build the image without starting services:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml config --quiet
   docker compose --env-file .env -f docker/compose.yaml build rag-api
   ```
7. After you review the configuration, start the services manually with your chosen maintenance window and backup/restore plan. Then initialize the schema and Chroma collection using the project scripts from the application container. Review scripts before executing them; the SQL uses additive `CREATE TABLE/INDEX IF NOT EXISTS` statements and does not remove rows.
8. With `AUTH_PROVIDER=custom`, the API creates the initial administrator at startup (see [Authentication](#authentication)). With `entra`, provision identities explicitly:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml run --rm rag-api python scripts/provision_user.py --entra-object-id <OBJECT_ID> --entra-tenant-id <TENANT_ID> --username <USERNAME> --allow-upload
   ```

   Add `--global-permission-manager` only for a trusted ACL administrator. The tool grants no global permissions unless those flags are supplied.

### Persistence and backups

- PostgreSQL is stored in the named `postgres_data` volume.
- ChromaDB is stored in the named `chroma_data` volume.
- Source PDFs are stored under `./data/pdfs` on the VM and bind-mounted into the API container.
- Back up PostgreSQL, ChromaDB, and PDFs together. Test restore into an isolated environment. Never use `docker compose down -v` on a deployment: it deletes named volumes.

### Configuration

`.env.example` documents supported variables. OTLP export and Langfuse are optional; telemetry export is disabled unless `OTEL_EXPORTER_OTLP_ENDPOINT` is configured. Console trace output is disabled by default. Treat traces and Langfuse records as sensitive because prompt and document data can contain confidential information.

### Validation

From the repository root:

```bash
python3 -m pip install -r requirements-test.txt
python3 -m compileall -q app scripts tests
python3 -m pytest -q
docker compose --env-file .env -f docker/compose.yaml config --quiet
docker compose --env-file .env -f docker/compose.yaml build rag-api
```

`tests/test_username_auth.py` runs only when `TEST_DATABASE_URL` points to a disposable PostgreSQL database (never production); otherwise it is skipped.

If you prefer to run the unit suite without installing Python packages on the VM, build the isolated test stage (this executes pytest during image build and does not start containers):

```bash
docker build --target test -f docker/Dockerfile -t secure-rag-chatbot-tests .
```

The Compose `build` command creates an image but does not start a container. Tests requiring cloud credentials or live PostgreSQL/ChromaDB should be run in a dedicated test environment.

The default image installs the active API/runtime dependencies. `requirements-extras.txt` contains the optional Docling, NeMo Guardrails, and RAGAS stacks; install those separately only when using the associated integrations. NeMo pulls a large PyTorch dependency tree and should not be included blindly in a VM image.

## Authentication

`AUTH_PROVIDER` selects exactly one token validator; a rejected token is never retried against the other. Entra checks RS256 signature, tenant, issuer, audience, expiry, and delegated scope. Username/password tokens are HS256 with their own issuer, audience, token type, and `token_use` claim. No email or SMTP service is used.

### Initial administrator

At startup, if no user holds the `admin` role, the API creates one from `INITIAL_ADMIN_USERNAME` and `INITIAL_ADMIN_PASSWORD`. It fails to start if they are needed but missing or invalid. Once an admin exists the values are ignored: changing them does not reset a password. Sign in, change the password, then remove both values from `.env` and recreate the container.

The initial admin can upload documents and manage users. It has no access to other users' documents.

### Endpoints (under `/api/v1/auth`)

| Method and path | Purpose |
| --- | --- |
| `POST /login` | `{"username", "password"}` returns access and refresh tokens |
| `POST /refresh` | Rotate a refresh token |
| `POST /logout` | Revoke the current access token and a refresh token |
| `POST /password/change` | Change your own password |
| `POST /admin/users` | Create a user: `{"username", "password", "allow_upload"}` |
| `PUT /admin/users/{user_id}/password` | Set a new password for a user: `{"new_password"}` |
| `PUT /admin/users/{user_id}/active` | Activate or deactivate: `{"active"}` |
| `PUT /admin/users/{user_id}/roles` | Assign existing roles: `{"role_ids"}` |

The `/admin` endpoints need the `admin` or `user_admin` role. There is no self-registration and no self-service password recovery: an administrator resets forgotten passwords. Keep a second administrator, because a lone administrator who forgets the password cannot be recovered through the API.

```bash
read -rs -p "Password: " PW; echo
printf '{"username":"%s","password":"%s"}' "<USERNAME>" "$PW" |
  curl -s http://127.0.0.1:8510/api/v1/auth/login -H 'Content-Type: application/json' --data-binary @-
```

Send the returned `access_token` as `Authorization: Bearer <token>`. (The snippet assumes the password contains no `"` or `\`.)

Usernames are case-insensitive: 3-100 letters, digits, `.`, `_`, or `-`. Passwords are stored as Argon2id hashes and refresh tokens as SHA-256 hashes. Ten failed logins for a username from one client address block it for 15 minutes.

### Upgrading from email login

`scripts/initialize_database.py` applies `database/migrations/0003_username_auth.sql`, which renames the login column without deleting rows. Existing custom accounts keep their password and sign in with their former email address as the username. Accounts that were never activated stay inactive until an administrator activates them. Earlier releases cannot read the renamed column, so back up first.

To link one person to both providers, verify the identity out of band and use `scripts/link_entra_identity.py` or `scripts/link_custom_identity.py --user-id <ID> --username <NAME>` (prompts for the password).

## Project map

- `app/api`, `app/authentication`, `app/authorization`: HTTP routes and identity/access logic
- `app/ingestion`, `app/indexing`, `app/vector_db`: PDF processing and retrieval storage
- `app/metadata_db`, `app/memory`: PostgreSQL repositories and conversations
- `app/rag`, `app/guardrails`, `app/observability`: answer orchestration, safety checks, telemetry
- `database/schema.sql`, `scripts`: initial database and vector collection setup
- `docker`: image and Compose topology
- `tests`: unit-level behavior tests
