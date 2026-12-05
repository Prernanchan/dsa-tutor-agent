"""Phase 7-8 tests: nightly lessons, daily limits, reset and dashboard links."""

from datetime import datetime, timezone

import pytest

from app import config, quota, services
from app.db import repo

# 15:30 UTC = 21:00 in India (UTC+5:30)
NIGHT = datetime(2026, 12, 5, 15, 30, tzinfo=timezone.utc)
AFTERNOON = datetime(2026, 12, 5, 9, 0, tzinfo=timezone.utc)  # 14:30 India


@pytest.fixture
def conn(fresh_conn):
    repo.get_or_create_learner(fresh_conn, 42, "Prerna")
    return fresh_conn


@pytest.fixture
def fake_lessons(monkeypatch):
    monkeypatch.setattr(services, "generate_lesson", lambda day, topic, *a: f"lesson about {topic}")


# ---- /settime and nightly ----

def test_parse_settime():
    assert services.parse_settime(["21:00"]) == ("21:00", None)
    assert services.parse_settime(["9.05", "Europe/London"]) == ("09:05", "Europe/London")
    assert services.parse_settime(["off"]) == ("off", None)
    for bad in ([], ["25:00"], ["9pm"], ["21:00", "Mars/Base"]):
        with pytest.raises(ValueError):
            services.parse_settime(bad)


def test_settime_before_the_time_starts_today(conn):
    reply = services.set_lesson_time(conn, 42, ["21:00"], now=AFTERNOON)
    assert "starting today" in reply
    assert services.due_for_nightly(conn, AFTERNOON) == []
    assert services.due_for_nightly(conn, NIGHT) == [42]


def test_settime_after_the_time_starts_tomorrow(conn):
    reply = services.set_lesson_time(conn, 42, ["12:00"], now=NIGHT)
    assert "starting tomorrow" in reply
    assert services.due_for_nightly(conn, NIGHT) == []


def test_nightly_sends_once_and_moves_on_each_night(conn, fake_lessons):
    services.set_lesson_time(conn, 42, ["21:00"], now=AFTERNOON)

    first = services.nightly_lesson(conn, 42, NIGHT)
    assert "Day 1/28: Graph basics" in first and "lesson about Graph basics" in first
    assert services.due_for_nightly(conn, NIGHT) == []  # not twice the same night

    next_night = NIGHT.replace(day=6)
    assert services.due_for_nightly(conn, next_night) == [42]
    second = services.nightly_lesson(conn, 42, next_night)
    assert "Day 2/28: BFS" in second  # yesterday's lesson was delivered, so moved on


def test_nightly_respects_timezone(conn):
    services.set_lesson_time(conn, 42, ["21:00", "Europe/London"], now=AFTERNOON)
    assert services.due_for_nightly(conn, NIGHT) == []  # 15:30 in London
    assert services.due_for_nightly(conn, NIGHT.replace(hour=21, minute=5)) == [42]


def test_settime_off(conn):
    services.set_lesson_time(conn, 42, ["21:00"], now=AFTERNOON)
    services.set_lesson_time(conn, 42, ["off"])
    assert services.due_for_nightly(conn, NIGHT) == []


# ---- daily limits ----

def test_per_user_limit(conn, monkeypatch):
    monkeypatch.setattr(config, "DAILY_AI_LIMIT_PER_USER", 2)
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", set())
    quota.charge(conn, 42)
    quota.charge(conn, 42)
    with pytest.raises(quota.QuotaExceeded, match="today's 2 tutor replies"):
        quota.charge(conn, 42)
    quota.charge(conn, 42, per_user=False)  # nightly lessons still go out


def test_admin_has_no_personal_limit(conn, monkeypatch):
    monkeypatch.setattr(config, "DAILY_AI_LIMIT_PER_USER", 1)
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", {42})
    for _ in range(5):
        quota.charge(conn, 42)


def test_total_limit_applies_to_everyone(conn, monkeypatch):
    monkeypatch.setattr(config, "DAILY_AI_LIMIT_TOTAL", 3)
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", {42})
    for _ in range(3):
        quota.charge(conn, 42)
    with pytest.raises(quota.QuotaExceeded, match="everyone"):
        quota.charge(conn, 42)


def test_limit_stops_the_llm_call(conn, monkeypatch):
    from app.agent import graph

    monkeypatch.setattr(config, "DAILY_AI_LIMIT_PER_USER", 0)
    monkeypatch.setattr(config, "ADMIN_CHAT_IDS", set())
    called = []
    monkeypatch.setattr(graph, "chat", lambda *a, **k: called.append(1) or "x")
    with pytest.raises(quota.QuotaExceeded):
        services.tutor_reply(conn, 42, "what is a graph?")
    assert called == []


# ---- reset and dashboard ----

def test_reset_forgets_everything(conn):
    repo.record_attempt(conn, 42, 1, "Problem 1", "solved")
    repo.add_message(conn, 42, "user", "hi")
    repo.delete_learner(conn, 42)
    assert repo.get_learner(conn, 42) is None
    assert conn.execute("SELECT COUNT(*) AS n FROM attempts").fetchone()["n"] == 0


def test_dashboard_link_is_stable_until_rotated(conn):
    first = services.dashboard_url(conn, 42)
    assert first == services.dashboard_url(conn, 42)
    token = first.rsplit("/", 1)[1]
    assert repo.learner_by_token(conn, token)["chat_id"] == 42
    rotated = services.dashboard_url(conn, 42, rotate=True)
    assert rotated != first
    assert repo.learner_by_token(conn, token) is None
