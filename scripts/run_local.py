"""Run the API, or a project script, from a host virtualenv.

    python scripts/run_local.py                                  # start the API
    python scripts/run_local.py --reload                         # restart on edits
    python scripts/run_local.py scripts/initialize_database.py   # run a script

Start the databases first:
    docker compose --env-file .env -f docker/compose.yaml \
        -f docker/compose.local.yaml up -d postgres chromadb
"""

import os
import runpy
import sys
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def prepare_environment() -> None:
    """Load .env and point it at the databases' loopback ports."""
    # .env wins over variables already exported in the terminal, which would
    # otherwise keep an outdated value in use after .env has been corrected.
    load_dotenv(ROOT / ".env", override=True)

    # .env names the Compose services; from the host they are on loopback.
    url = urlsplit(os.environ["DATABASE_URL"])
    if url.hostname == "postgres":
        credentials = url.netloc.rpartition("@")[0]
        os.environ["DATABASE_URL"] = urlunsplit(
            url._replace(netloc=f"{credentials}@127.0.0.1:55432")
        )
    if os.getenv("CHROMA_HOST", "chromadb") == "chromadb":
        os.environ["CHROMA_HOST"] = "127.0.0.1"
        os.environ["CHROMA_PORT"] = "8001"
    if os.getenv("PDF_STORAGE_PATH", "/app/data/pdfs") == "/app/data/pdfs":
        os.environ["PDF_STORAGE_PATH"] = str(ROOT / "data" / "pdfs")


def main() -> None:
    prepare_environment()

    args = sys.argv[1:]
    reload = args == ["--reload"]
    script = Path(args[0]).resolve() if args and not reload else None
    sys.path.insert(0, str(ROOT))
    # The reload worker is a new process and needs to find the package too.
    os.environ["PYTHONPATH"] = str(ROOT)
    # chromadb rejects the app's variables if it finds .env in the working
    # directory, so run from a directory that has none.
    (ROOT / "data").mkdir(exist_ok=True)
    os.chdir(ROOT / "data")

    if script:
        sys.argv = sys.argv[1:]
        runpy.run_path(str(script), run_name="__main__")
    else:
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=8510, reload=reload,
                    reload_dirs=[str(ROOT / "app")] if reload else None)


if __name__ == "__main__":
    main()
