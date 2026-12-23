def healthcheck() -> dict[str, str]:
    """Return service readiness status for invalid schema fixture tests."""
    return {"status": "ok"}
