"""Lesson logic tests. The LLM call is faked, so these run offline and free."""

import pytest

from app import services
from app.db import repo
from app.db.curriculum import seed_curriculum
from app.db.database import connect, init_db
from app.llm.lesson import build_prompt


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    init_db(c)
    seed_curriculum(c)
    repo.get_or_create_learner(c, 42, "Prerna")
    yield c
    c.close()


def test_prompt_mentions_weak_topics_only_when_present():
    assert "weak at: BFS" in build_prompt(3, "DFS", "f", "easy", ["BFS"])
    assert "weak at" not in build_prompt(3, "DFS", "f", "easy", [])


def test_lesson_is_generated_once_then_reused(conn, monkeypatch):
    calls = []

    def fake_generate(day, topic, focus, difficulty, weak):
        calls.append(topic)
        return f"lesson about {topic}"

    monkeypatch.setattr(services, "generate_lesson", fake_generate)

    row, text = services.todays_lesson(conn, 42)
    assert (row["day"], text) == (1, "lesson about Graph basics")
    services.todays_lesson(conn, 42)
    assert calls == ["Graph basics"]  # second call used the saved lesson


def test_split_message_respects_limit():
    text = "\n".join("x" * 50 for _ in range(200))  # ~10k chars
    parts = services.split_message(text, limit=4000)
    assert all(len(p) <= 4000 for p in parts)
    assert "".join(parts) == text
