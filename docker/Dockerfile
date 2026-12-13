FROM python:3.11-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
# Lets `python scripts/<name>.py` import the application package.
ENV PYTHONPATH=/app

WORKDIR /app

# Install runtime libraries required by PDF/image processing.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libgl1 \
       libglib2.0-0 \
       libgomp1 \
       ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# Install Python dependencies
COPY requirements.txt .

RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/
COPY database/ ./database/
COPY scripts/ ./scripts/

# Copy NeMo Guardrails configuration
COPY nemo_config/ ./nemo_config/

# Catch syntax/import-independent source compilation errors at build time.
RUN python -m compileall -q app scripts

# Create application storage directory
RUN mkdir -p /app/data/pdfs \
    && chmod 750 /app/data/pdfs

# Create a non-root application user
RUN useradd --create-home --uid 10001 raguser \
    && chown -R raguser:raguser /app

USER raguser

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# Build this target to execute the unit suite in an isolated image build.
# Compose targets `runtime`; this stage is never included in the deployment image.
FROM runtime AS test
USER root
ENV DATABASE_URL=postgresql+psycopg://test:test@127.0.0.1:5432/test
COPY requirements-test.txt .
RUN pip install --no-cache-dir -r requirements-test.txt
COPY tests/ ./tests/
RUN python -m pytest -q
