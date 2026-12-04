"""Run with:  python -m pytest"""

import pytest

from app.db import repo
from app.db.curriculum import TOTAL_DAYS, seed_curriculum
from app.db.database import connect, init_db


@pytest.fixture
def conn(tmp_path):
    """A fresh database in a temp folder for each test (never touches data/)."""
    c = connect(tmp_path / "test.db")
    init_db(c)
    seed_curriculum(c)
    yield c
    c.close()


def test_curriculum_has_28_days_starting_with_graphs(conn):
    rows = conn.execute("SELECT day, topic FROM curriculum ORDER BY day").fetchall()
    assert len(rows) == TOTAL_DAYS == 28
    assert rows[0]["topic"] == "Graph basics"


def test_seeding_twice_does_not_duplicate(conn):
    seed_curriculum(conn)
    assert conn.execute("SELECT COUNT(*) FROM curriculum").fetchone()[0] == 28


def test_new_learner_starts_on_day_1(conn):
    learner = repo.get_or_create_learner(conn, 42, "Prerna")
    assert learner["current_day"] == 1
    assert repo.get_today(conn, 42)["topic"] == "Graph basics"


def test_advance_day_stops_at_last_day(conn):
    repo.get_or_create_learner(conn, 42)
    for _ in range(40):
        day = repo.advance_day(conn, 42)
    assert day == 28


def test_weak_topics(conn):
    repo.get_or_create_learner(conn, 42)
    # BFS (day 2): failed twice -> weak
    repo.record_attempt(conn, 42, 2, "Rotting oranges", "failed", hints_used=3)
    repo.record_attempt(conn, 42, 2, "Word ladder", "partial", hints_used=2)
    # DFS (day 3): solved without hints -> not weak
    repo.record_attempt(conn, 42, 3, "Path exists", "solved", hints_used=0)

    weak = repo.weak_topics(conn, 42)
    assert [row["topic"] for row in weak] == ["BFS"]


def test_invalid_status_is_rejected(conn):
    repo.get_or_create_learner(conn, 42)
    with pytest.raises(Exception):
        repo.record_attempt(conn, 42, 1, "x", "maybe")
