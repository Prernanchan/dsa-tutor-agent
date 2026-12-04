"""Tutor agent tests. The LLM is faked, so these run offline and free."""

import pytest

from app import services
from app.agent import graph
from app.agent.router import looks_like_code, problem_number, route
from app.db import repo
from app.db.curriculum import seed_curriculum
from app.db.database import connect, init_db

CODE = """def num_islands(grid):
    count = 0
    for r in range(len(grid)):
        pass
    return count"""


@pytest.fixture
def conn(tmp_path):
    c = connect(tmp_path / "test.db")
    init_db(c)
    seed_curriculum(c)
    repo.get_or_create_learner(c, 42, "Prerna")
    yield c
    c.close()


@pytest.fixture
def llm(monkeypatch):
    """Replace the Groq call. Set llm.reply to choose what the 'model' says."""

    class Fake:
        reply = "ok"
        calls: list[dict] = []

    def fake_chat(system, user, max_tokens=4000, temperature=0.4, history=None):
        Fake.calls.append({"system": system, "user": user, "history": history})
        return Fake.reply

    Fake.calls = []
    monkeypatch.setattr(graph, "chat", fake_chat)
    return Fake


def with_lesson(conn):
    repo.save_lesson(conn, 42, 1, "PROBLEMS\n1) Count nodes\n2) Find degree\n3) Is connected")


# ---- router (pure rules) ----

def test_code_is_detected():
    assert looks_like_code(CODE)
    assert looks_like_code("```\nx = 1\n```")
    assert not looks_like_code("what is the difference between bfs and dfs?")
    assert not looks_like_code("if I use a queue, is it BFS?")


def test_problem_number():
    assert problem_number("hint for problem 2 please") == 2
    assert problem_number("stuck on q3") == 3
    assert problem_number("give me a hint") is None


def test_route_priorities():
    assert route(CODE, quiz_open=True) == "review"   # code wins even during a quiz
    assert route("a queue", quiz_open=True) == "quiz"
    assert route("I'm stuck, hint?", quiz_open=False) == "hint"
    assert route("why use a visited set?", quiz_open=False) == "answer"


def test_parse_label():
    assert graph.parse_label("VERDICT: Solved.\nnice", "VERDICT", {"solved"}) == ("solved", "nice")
    assert graph.parse_label("Looks good", "VERDICT", {"solved"}) == (None, "Looks good")


# ---- agent nodes ----

def test_hint_needs_a_lesson_first(conn, llm):
    reply = services.tutor_reply(conn, 42, "hint please")
    assert "/lesson" in reply
    assert llm.calls == []  # no LLM call wasted


def test_hints_count_up_and_review_records_them(conn, llm):
    with_lesson(conn)
    llm.reply = "Think about a queue."
    first = services.tutor_reply(conn, 42, "hint for problem 2")
    second = services.tutor_reply(conn, 42, "another hint")
    assert first.startswith("💡 Hint 1 for problem 2")
    assert second.startswith("💡 Hint 2 for problem 2")

    llm.reply = "VERDICT: solved\nClean BFS. O(V+E)."
    reply = services.tutor_reply(conn, 42, CODE)
    assert reply.startswith("✅ Solved! (problem 2)")

    attempt = conn.execute("SELECT * FROM attempts WHERE chat_id = 42").fetchone()
    assert (attempt["problem"], attempt["status"], attempt["hints_used"]) == ("Problem 2", "solved", 2)
    session = repo.get_session(conn, 42)
    assert session["active_problem"] is None and session["hints_used"] == 0


def test_review_without_verdict_records_nothing(conn, llm):
    with_lesson(conn)
    llm.reply = "Some feedback but no verdict line."
    assert services.tutor_reply(conn, 42, CODE) == "Some feedback but no verdict line."
    assert conn.execute("SELECT COUNT(*) FROM attempts").fetchone()[0] == 0


def test_quiz_answer_is_graded_and_recorded(conn, llm):
    repo.set_quiz(conn, 42, "Which data structure does BFS use?")
    llm.reply = "RESULT: wrong\nBFS uses a queue."
    reply = services.tutor_reply(conn, 42, "a stack")
    assert reply.startswith("❌ Not quite")
    assert repo.get_session(conn, 42)["quiz_question"] is None
    status = conn.execute("SELECT status FROM attempts").fetchone()["status"]
    assert status == "failed"


def test_questions_get_recent_history(conn, llm):
    llm.reply = "Because it avoids revisiting nodes."
    services.tutor_reply(conn, 42, "why a visited set?")
    services.tutor_reply(conn, 42, "and in DFS?")
    assert llm.calls[-1]["history"] == [
        {"role": "user", "content": "why a visited set?"},
        {"role": "assistant", "content": "Because it avoids revisiting nodes."},
    ]


def test_to_plain_strips_markdown():
    md = "## Idea\nUse **BFS** with a `deque`.\n* step one\n```python\nq = deque()\nq.append(1)\n```\nDone."
    assert services.to_plain(md) == (
        "Idea\nUse BFS with a deque.\n- step one\n    q = deque()\n    q.append(1)\n\nDone."
    )
