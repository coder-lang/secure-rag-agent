"""Start the whole application from a virtualenv with one command.

    python start.py

Reads all settings and credentials from .env, starts PostgreSQL and ChromaDB
(ready-made images; no application image is built), prepares the schema and
collection, then serves the API on http://127.0.0.1:8510. Safe to rerun: no
data is deleted.
"""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "scripts"))

from run_local import prepare_environment  # noqa: E402

REQUIRED = (
    "DATABASE_URL", "POSTGRES_PASSWORD", "JWT_SECRET_KEY",
    "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_VERSION",
    "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_EMBEDDING_DEPLOYMENT",
)
COMPOSE = (
    "docker", "compose", "--env-file", ".env",
    "-f", "docker/compose.yaml", "-f", "docker/compose.local.yaml",
)


def step(message: str) -> None:
    print(f"==> {message}", flush=True)


def run_script(name: str, attempts: int = 15) -> None:
    """Run a setup script, retrying while a new database is still starting."""
    command = [sys.executable, str(ROOT / "scripts" / "run_local.py"),
               str(ROOT / "scripts" / name)]
    for attempt in range(1, attempts + 1):
        result = subprocess.run(command, capture_output=True, text=True)
        if result.returncode == 0:
            return
        if attempt < attempts:
            time.sleep(2)
    sys.exit(f"{name} failed:\n{result.stderr[-2000:]}")


def admin_exists() -> bool:
    from sqlalchemy import create_engine, text

    engine = create_engine(os.environ["DATABASE_URL"])
    try:
        with engine.connect() as db:
            return db.execute(text(
                "SELECT 1 FROM user_roles ur JOIN roles r USING(role_id) "
                "WHERE lower(r.payload->>'role_name')='admin' LIMIT 1"
            )).first() is not None
    finally:
        engine.dispose()


def main() -> None:
    if not (ROOT / ".env").is_file():
        sys.exit(".env not found: copy .env.example to .env and fill it in")
    prepare_environment()

    missing = [name for name in REQUIRED if not os.getenv(name)]
    if missing:
        sys.exit("Missing in .env: " + ", ".join(missing))
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", 8510)) == 0:
            sys.exit("Port 8510 is already in use. Is the app already running?")

    step("Starting PostgreSQL and ChromaDB")
    subprocess.run([*COMPOSE, "up", "-d", "--wait", "postgres", "chromadb"],
                   cwd=ROOT, check=True)

    step("Preparing the database schema")
    run_script("initialize_database.py")
    step("Preparing the vector collection")
    run_script("create_collections.py")

    # Fail with a readable message instead of a startup traceback.
    if os.getenv("AUTH_PROVIDER", "custom") == "custom" and not admin_exists():
        password = os.getenv("INITIAL_ADMIN_PASSWORD", "")
        if not os.getenv("INITIAL_ADMIN_USERNAME") or not 12 <= len(password) <= 128:
            sys.exit("Set INITIAL_ADMIN_USERNAME and an INITIAL_ADMIN_PASSWORD "
                     "of 12-128 characters in .env")

    step("Starting the API on http://127.0.0.1:8510 (Ctrl+C to stop)")
    os.execv(sys.executable, [sys.executable, str(ROOT / "scripts" / "run_local.py")])


if __name__ == "__main__":
    main()
