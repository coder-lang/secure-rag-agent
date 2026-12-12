# Secure RAG Chatbot

FastAPI application code for a protected RAG service using Azure OpenAI, Entra ID, PostgreSQL, and ChromaDB. The project includes PDF and indexing components, authorization logic, guardrail modules, and observability adapters.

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
4. Configure Azure OpenAI chat and embedding deployments. Confirm the API version and deployment names match the resource. Configure an Entra app registration for this API, its audience, and delegated scope.
5. Review `docker/compose.yaml`, storage paths, VM disk capacity, backup plan, and firewall/reverse proxy policy. The API port is bound to loopback (`127.0.0.1:8510`); use a separately managed TLS reverse proxy if remote access is required. Do not publish PostgreSQL or ChromaDB ports.
   Ensure `data/pdfs` exists and is writable by container UID `10001`. For a new empty path, create it with that owner; inspect existing files and permissions before changing ownership.
6. Validate Compose interpolation and build the image without starting services:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml config --quiet
   docker compose --env-file .env -f docker/compose.yaml build rag-api
   ```
7. After you review the configuration, start the services manually with your chosen maintenance window and backup/restore plan. Then initialize the schema and Chroma collection using the project scripts from the application container. Review scripts before executing them; the SQL uses additive `CREATE TABLE/INDEX IF NOT EXISTS` statements and does not remove rows.
8. Provision identities explicitly. For example, grant upload rights only to a user who is permitted to ingest documents:

   ```bash
   docker compose --env-file .env -f docker/compose.yaml run --rm rag-api python scripts/provision_user.py --entra-object-id <OBJECT_ID> --entra-tenant-id <TENANT_ID> --username <USERNAME> --email <EMAIL> --allow-upload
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

If you prefer to run the unit suite without installing Python packages on the VM, build the isolated test stage (this executes pytest during image build and does not start containers):

```bash
docker build --target test -f docker/Dockerfile -t secure-rag-chatbot-tests .
```

The Compose `build` command creates an image but does not start a container. Tests requiring cloud credentials or live PostgreSQL/ChromaDB should be run in a dedicated test environment.

The default image installs the active API/runtime dependencies. `requirements-extras.txt` contains the optional Docling, NeMo Guardrails, and RAGAS stacks; install those separately only when using the associated integrations. NeMo pulls a large PyTorch dependency tree and should not be included blindly in a VM image.

## Project map

- `app/api`, `app/authentication`, `app/authorization`: HTTP routes and identity/access logic
- `app/ingestion`, `app/indexing`, `app/vector_db`: PDF processing and retrieval storage
- `app/metadata_db`, `app/memory`: PostgreSQL repositories and conversations
- `app/rag`, `app/guardrails`, `app/observability`: answer orchestration, safety checks, telemetry
- `database/schema.sql`, `scripts`: initial database and vector collection setup
- `docker`: image and Compose topology
- `tests`: unit-level behavior tests
