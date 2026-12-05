"""Phase 5: the tutor agent, as a small LangGraph graph.

    START --route()--> hint | review | quiz | answer --> END

route() is plain rules (app/agent/router.py), so each message costs one
LLM call. Every node returns the reply text; review and quiz also record
an attempt, which feeds the weak-topic scores.
"""

from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from app import quota
from app.agent import prompts
from app.agent.router import problem_number, route
from app.db import repo
from app.db.database import Conn
from app.db.repo import Row
from app.llm.client import chat


class TutorState(TypedDict, total=False):
    conn: Any            # app.db.database.Conn (no checkpointer, so any object is fine)
    chat_id: int
    text: str            # the learner's message
    history: list[dict]  # recent turns, oldest first
    route: str
    reply: str


NO_LESSON = "Send /lesson first, so I know today's problems. Then ask for a hint or paste your code."

VERDICT_BADGE = {"solved": "✅ Solved!", "partial": "🟡 Almost there", "failed": "❌ Not yet"}
QUIZ_STATUS = {"correct": "solved", "partly": "partial", "wrong": "failed"}
QUIZ_BADGE = {"correct": "✅ Correct!", "partly": "🟡 Partly right", "wrong": "❌ Not quite"}


def parse_label(text: str, key: str, allowed: set[str]) -> tuple[str | None, str]:
    """Split 'KEY: value' off the first line. Returns (value or None, rest of text)."""
    first, _, rest = text.strip().partition("\n")
    name, sep, value = first.partition(":")
    value = value.strip().lower().rstrip(".")
    if sep and name.strip().upper() == key and value in allowed:
        return value, rest.strip()
    return None, text.strip()


def _ask(state: TutorState, *args, **kwargs) -> str:
    """Every AI call goes through here, so it counts toward the daily limits."""
    quota.charge(state["conn"], state["chat_id"])
    return chat(*args, **kwargs)


def _today(conn: Conn, chat_id: int) -> tuple[Row, str | None]:
    day_row = repo.get_today(conn, chat_id)
    return day_row, repo.get_lesson(conn, chat_id, day_row["day"])


def _pick_problem(conn: Conn, chat_id: int, text: str) -> int:
    """The problem named in the message, else the active one, else problem 1."""
    session = repo.get_session(conn, chat_id)
    named = problem_number(text)
    if named and named != session["active_problem"]:
        repo.set_active_problem(conn, chat_id, named)
        return named
    if session["active_problem"]:
        return session["active_problem"]
    repo.set_active_problem(conn, chat_id, 1)
    return 1


def hint_node(state: TutorState) -> TutorState:
    conn, chat_id = state["conn"], state["chat_id"]
    _, lesson = _today(conn, chat_id)
    if not lesson:
        return {"reply": NO_LESSON}
    problem = _pick_problem(conn, chat_id, state["text"])
    level = repo.add_hint(conn, chat_id)
    text = _ask(
        state,
        prompts.HINT.format(level=level, lesson=lesson, problem=problem),
        state["text"],
        max_tokens=800,
        history=state.get("history"),
    )
    switch = "" if problem_number(state["text"]) else "\n\n(Say 'hint for problem 2' to switch problems.)"
    return {"reply": f"💡 Hint {level} for problem {problem}:\n\n{text}{switch if level == 1 else ''}"}


def review_node(state: TutorState) -> TutorState:
    conn, chat_id = state["conn"], state["chat_id"]
    day_row, lesson = _today(conn, chat_id)
    if not lesson:
        # Still review it, but there's no problem to record an attempt against.
        text = _ask(
            state,
            prompts.REVIEW.format(problem="(unknown)", lesson="No lesson yet; review the code on its own."),
            state["text"],
            max_tokens=1500,
        )
        _, body = parse_label(text, "VERDICT", set(VERDICT_BADGE))
        return {"reply": body + "\n\nTip: send /lesson to get today's problems."}

    problem = _pick_problem(conn, chat_id, state["text"])
    hints = repo.get_session(conn, chat_id)["hints_used"]
    text = _ask(
        state,
        prompts.REVIEW.format(problem=problem, lesson=lesson),
        state["text"],
        max_tokens=1500,
        temperature=0.2,
    )
    verdict, body = parse_label(text, "VERDICT", set(VERDICT_BADGE))
    if verdict is None:
        return {"reply": body}  # couldn't read a verdict: show feedback, record nothing
    repo.record_attempt(conn, chat_id, day_row["day"], f"Problem {problem}", verdict, hints)
    repo.finish_problem(conn, chat_id)
    return {"reply": f"{VERDICT_BADGE[verdict]} (problem {problem})\n\n{body}"}


def quiz_node(state: TutorState) -> TutorState:
    conn, chat_id = state["conn"], state["chat_id"]
    day_row = repo.get_today(conn, chat_id)
    question = repo.get_session(conn, chat_id)["quiz_question"]
    text = _ask(state, prompts.QUIZ_GRADE.format(question=question), state["text"], max_tokens=800, temperature=0.2)
    result, body = parse_label(text, "RESULT", set(QUIZ_STATUS))
    repo.set_quiz(conn, chat_id, None)
    if result is None:
        return {"reply": body}
    repo.record_attempt(conn, chat_id, day_row["day"], f"Quiz: {question[:80]}", QUIZ_STATUS[result])
    return {"reply": f"{QUIZ_BADGE[result]}\n\n{body}"}


def answer_node(state: TutorState) -> TutorState:
    day_row = repo.get_today(state["conn"], state["chat_id"])
    text = _ask(
        state,
        prompts.ANSWER.format(day=day_row["day"], topic=day_row["topic"], focus=day_row["focus"]),
        state["text"],
        max_tokens=1500,
        history=state.get("history"),
    )
    return {"reply": text}


def _route(state: TutorState) -> str:
    quiz_open = bool(repo.get_session(state["conn"], state["chat_id"])["quiz_question"])
    return route(state["text"], quiz_open)


def build_graph():
    graph = StateGraph(TutorState)
    graph.add_node("hint", hint_node)
    graph.add_node("review", review_node)
    graph.add_node("quiz", quiz_node)
    graph.add_node("answer", answer_node)
    graph.add_conditional_edges(START, _route, ["hint", "review", "quiz", "answer"])
    for node in ("hint", "review", "quiz", "answer"):
        graph.add_edge(node, END)
    return graph.compile()


tutor = build_graph()
