"""Shared test setup.

Tests use a fresh SQLite file by default. To run the same tests on
PostgreSQL, set TEST_DATABASE_URL (it must be a throwaway database:
every table is dropped before each test).
"""

import os

import pytest

from app.db.curriculum import seed_curriculum
from app.db.database import connect, init_db

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")
TABLES = ["usage", "messages", "sessions", "lessons", "attempts", "progress", "curriculum"]


@pytest.fixture
def fresh_conn(tmp_path):
    """A brand-new, seeded database for one test."""
    if TEST_DATABASE_URL:
        c = connect(TEST_DATABASE_URL)
        for table in TABLES:
            c.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
        c.commit()
    else:
        c = connect(tmp_path / "test.db")
    init_db(c)
    seed_curriculum(c)
    yield c
    c.close()
