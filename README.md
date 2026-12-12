# Secure RAG Chatbot

A modular, Docker-based RAG chatbot with incremental PDF indexing,
granular document access control, AI guardrails, and observability.

## Technology Stack

- Python + FastAPI
- Azure OpenAI
- ChromaDB HTTP Client
- PostgreSQL
- PyMuPDF + Docling
- NVIDIA NeMo Guardrails
- OpenTelemetry + Langfuse
- Docker + Docker Compose

## Architecture

The application runs on an Ubuntu VM using three containers:

1. FastAPI RAG application
2. ChromaDB server
3. PostgreSQL database

Original PDF files are stored on the Ubuntu VM filesystem.

ChromaDB and PostgreSQL use persistent Docker volumes.

## Features

- PDF upload and extraction
- Layout-aware hierarchical chunking
- Long-table preservation
- Incremental indexing
- Document versioning
- PDF, page, and chunk deletion
- RBAC and ABAC
- Metadata-filtered retrieval
- NeMo Guardrails
- AI observability
- RAG evaluation

## Project Structure

- app/models: Data entities
- app/ingestion: PDF processing
- app/indexing: Incremental indexing
- app/vector_db: ChromaDB integration
- app/metadata_db: PostgreSQL repositories
- app/authorization: Access control
- app/authentication: User authentication
- app/rag: Retrieval and answer generation
- app/guardrails: AI safety
- app/observability: Tracing and monitoring
- app/evaluation: Quality evaluation
- app/api: FastAPI endpoints
- docker: Container configuration
- database: PostgreSQL schema
- scripts: Initialization and evaluation utilities
- tests: Automated tests

## Development Status

Implementation and integration are in progress.

Do not expose the application publicly until authentication,
authorization, guardrails, and security tests are complete.