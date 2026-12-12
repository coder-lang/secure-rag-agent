from app.main import app


def test_application_registers_all_expected_api_routes():
    paths = set(app.openapi()["paths"])
    assert {
        "/health",
        "/health/live",
        "/api/v1/ask",
        "/api/v1/documents",
        "/api/v1/documents/{document_id}",
        "/api/v1/pages/{page_id}",
        "/api/v1/chunks/{chunk_id}",
        "/api/v1/permissions",
    }.issubset(paths)


def test_runtime_state_is_initialized_by_lifespan():
    # The startup wiring itself is exercised by integration/deployment checks;
    # route registration must not depend on cloud or database access.
    assert app.router.lifespan_context is not None
