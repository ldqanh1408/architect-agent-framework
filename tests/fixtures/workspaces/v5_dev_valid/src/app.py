def healthcheck() -> dict[str, str]:
    """Return service readiness status for schema fixture tests."""
    return {"status": "ok"}
