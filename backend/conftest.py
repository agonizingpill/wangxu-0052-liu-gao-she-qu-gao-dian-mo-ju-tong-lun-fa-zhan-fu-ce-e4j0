"""Test environment: point the app at the local Postgres and seed catalog/users.

Tests exercise the domain services directly against a real PostgreSQL (the same
schema and SQL dialect the container stack uses). If no database is reachable the
suite skips instead of failing in a DB-less checkout.
"""
import os

os.environ.setdefault("DATABASE_URL", "postgresql://wangxu:wangxu-local-only@127.0.0.1:18131/wangxu")
os.environ.setdefault("REDIS_URL", "redis://127.0.0.1:6379/0")
os.environ.setdefault("PROJECT_ID", "wangxu-0052")
os.environ.setdefault("JWT_SECRET", "local-demo-change-this-jwt-key-at-deployment")
os.environ.setdefault("SEED_DEMO", "false")

import pytest
import psycopg


@pytest.fixture(scope="session")
def pg():
    try:
        probe = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=3)
        probe.close()
    except Exception as exc:  # pragma: no cover - environment dependent
        pytest.skip(f"PostgreSQL not reachable at {os.environ['DATABASE_URL']}: {exc}")
    from core.bootstrap import migrate
    migrate()
    from scripts.seed_demo import demo
    demo()
    return os.environ["DATABASE_URL"]
