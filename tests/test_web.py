"""Web app tests: pages render, dashboards are private, the webhook is locked.

The Telegram bot is not started here (TestClient without `with` skips startup).
"""

import pytest
from fastapi.testclient import TestClient

from app import config, services
from app.db import database, repo
from app.web import server
from tests.conftest import TEST_DATABASE_URL


@pytest.fixture
def conn(fresh_conn, tmp_path, monkeypatch):
    repo.get_or_create_learner(fresh_conn, 42, "Prerna")
    fresh_conn.commit()
    # The server opens its own connection per request (in a worker thread),
    # pointed at the same test database.
    target = TEST_DATABASE_URL or tmp_path / "test.db"
    monkeypatch.setattr(server, "session", lambda *a, **k: database.session(target))
    return fresh_conn


@pytest.fixture
def client(conn):
    return TestClient(server.app)


def test_health(client):
    assert client.get("/health").json() == {"ok": True}


def test_landing_page(client):
    page = client.get("/")
    assert page.status_code == 200
    assert "A DSA tutor that lives in your Telegram" in page.text
    assert "https://t.me/Prerna_dsa_tutor_bot" in page.text
    assert "Dijkstra" in page.text  # the 28-day plan is listed
    assert "1 learner so far" in page.text


def test_dashboard_shows_progress_and_is_private(client, conn):
    repo.record_attempt(conn, 42, 1, "Problem 1", "solved", 1)
    repo.record_attempt(conn, 42, 2, "Problem 2", "failed", 3)
    services.finish_day(conn, 42)
    token = repo.dashboard_token(conn, 42)

    page = client.get(f"/u/{token}")
    assert page.status_code == 200
    html = page.text
    assert "Hi Prerna" in html
    assert "Day 2 of 28" in html
    assert "50%" in html                   # solve rate
    assert "BFS" in html and "⚠ weak" in html
    assert "✅ Solved" in html               # recent attempts table
    assert page.headers["Cache-Control"] == "no-store"
    assert "noindex" in page.headers["X-Robots-Tag"]


def test_empty_dashboard(client, conn):
    page = client.get(f"/u/{repo.dashboard_token(conn, 42)}")
    assert page.status_code == 200
    assert "No attempts yet" in page.text


def test_unknown_dashboard_link_is_404(client):
    page = client.get("/u/not-a-real-token")
    assert page.status_code == 404
    assert "doesn't work" in page.text


def test_webhook_rejects_wrong_secret(client, monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_SECRET", "right-secret")
    assert client.post("/telegram/wrong", json={}).status_code == 403
    no_header = client.post("/telegram/right-secret", json={})
    assert no_header.status_code == 403


def test_webhook_disabled_without_secret(client, monkeypatch):
    monkeypatch.setattr(config, "WEBHOOK_SECRET", "")
    assert client.post("/telegram/", json={}).status_code in (403, 404, 405)
