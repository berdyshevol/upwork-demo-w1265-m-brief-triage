import os

import pytest

TEST_DB = os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@localhost:55432/brief_triage_test")


@pytest.fixture()
def client(monkeypatch):
    """API client on the test database with no visitor data. Needs a Postgres (docker compose up db, or TEST_DATABASE_URL)."""
    import psycopg
    from fastapi.testclient import TestClient

    from app import db
    from app.main import app

    monkeypatch.setenv("DATABASE_URL", TEST_DB)
    monkeypatch.setenv("DEMO_HANDLE_SECRET", "test-only-signing-secret-0123456789")
    monkeypatch.setenv("COOKIE_SECURE", "0")
    monkeypatch.delenv("DEMO_LLM_URL", raising=False)
    db._schema_ready = False
    with db.connect() as c, c.transaction():
        c.execute("delete from workspaces")  # cascades to briefs, reviews, runs
        c.execute("delete from usage_events")
        c.execute("delete from byok_leases")
        db.seed_projects(c)
    with TestClient(app) as tc:
        tc.get("/api/session").raise_for_status()
        yield tc
