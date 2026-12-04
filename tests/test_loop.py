"""Learning-loop tests: quiz, finishing a day, progress and weak topics."""

import pytest

from app import services
from app.db import repo
from app.db.curriculum import TOTAL_DAYS, seed_curriculum
from app.db.database import connect, init_db, session
from app.llm import client


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    init_db(c)
    seed_curriculum(c)
    repo.get_or_create_learner(c, 42, "Prerna")
    yield c
    c.close()


def test_session_helper_closes_the_connection(tmp_path):
    with session(tmp_path / "s.db") as c:
        init_db(c)
    with pytest.raises(Exception):
        c.execute("SELECT 1")  # closed


def test_quiz_is_stored_until_answered(conn, monkeypatch):
    monkeypatch.setattr(client, "chat", lambda *a, **k: "What does BFS use to track the frontier?")
    question = services.start_quiz(conn, 42)
    assert question == "What does BFS use to track the frontier?"
    assert repo.get_session(conn, 42)["quiz_question"] == question


def test_finish_day_moves_on_and_clears_state(conn):
    repo.set_active_problem(conn, 42, 2)
    repo.set_quiz(conn, 42, "open question")
    finished, row = services.finish_day(conn, 42)
    assert (finished, row["day"]) == (False, 2)
    s = repo.get_session(conn, 42)
    assert s["active_problem"] is None and s["quiz_question"] is None


def test_finish_day_on_last_day_says_finished(conn):
    for _ in range(TOTAL_DAYS - 1):
        services.finish_day(conn, 42)
    finished, row = services.finish_day(conn, 42)
    assert finished and row["day"] == TOTAL_DAYS


def test_progress_before_and_after_attempts(conn):
    assert "No attempts yet" in services.progress_text(conn, 42)
    repo.record_attempt(conn, 42, 1, "Problem 1", "solved", 1)
    repo.record_attempt(conn, 42, 1, "Problem 2", "failed", 2)
    text = services.progress_text(conn, 42)
    assert "Day 1/28" in text
    assert "Attempts: 2 (1 solved, 0 partial, 1 not yet)" in text
    assert "Solve rate: 50%" in text and "Hints used: 3" in text


def test_weak_text(conn):
    assert "No weak topics" in services.weak_text(conn, 42)
    repo.record_attempt(conn, 42, 2, "Problem 1", "failed", 3)
    assert "BFS: 0% solved" in services.weak_text(conn, 42)
