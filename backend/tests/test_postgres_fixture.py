import pytest


def test_pg_fixture_skips_without_test_postgres_url(request, monkeypatch):
    monkeypatch.delenv("TEST_POSTGRES_URL", raising=False)
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://must-not-be-used/db")

    with pytest.raises(pytest.skip.Exception, match="TEST_POSTGRES_URL"):
        request.getfixturevalue("pg")
