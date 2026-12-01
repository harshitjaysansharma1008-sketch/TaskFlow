import uuid
from unittest.mock import patch

import pytest

from app import create_app


@pytest.fixture()
def client():
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "DATABASE_URL": "postgresql://user:pass@localhost:5432/taskflow_test",
    })
    with app.test_client() as c:
        yield c


def test_landing_page(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"TaskFlow" in resp.data


def test_dashboard_empty(client):
    with patch("database_connectivity.get_all_boards", return_value=[]):
        resp = client.get("/dashboard")
    assert resp.status_code == 200
    assert b"No boards yet" in resp.data


def test_board_view_invalid_uuid_returns_404(client):
    resp = client.get("/boards/not-a-uuid")
    assert resp.status_code == 404


def test_board_view_valid(client):
    bid = uuid.uuid4()
    mock_board = {
        "id": bid,
        "name": "Sprint 1",
        "description": "Initial sprint",
        "lists": [],
    }
    with patch("database_connectivity.get_board_with_lists_and_cards", return_value=mock_board):
        resp = client.get(f"/boards/{bid}")
    assert resp.status_code == 200
    assert b"Sprint 1" in resp.data


def test_create_board_validation_and_success(client):
    bad = client.post("/api/boards", json={"name": "   "})
    assert bad.status_code == 400

    bid = uuid.uuid4()
    with patch(
        "database_connectivity.create_board",
        return_value={"id": bid, "name": "Roadmap", "description": "Q1"},
    ):
        ok = client.post("/api/boards", json={"name": "Roadmap", "description": "Q1"})
    assert ok.status_code == 201
    assert ok.get_json()["board"]["name"] == "Roadmap"


def test_move_card_validation_and_success(client):
    cid = uuid.uuid4()
    lid = uuid.uuid4()

    bad_pos = client.post(f"/api/cards/{cid}/move", json={"dest_list_id": str(lid), "position": -1})
    assert bad_pos.status_code == 400

    with patch(
        "database_connectivity.move_card",
        return_value={"id": cid, "list_id": lid, "title": "Task", "description": "", "position": 0},
    ):
        ok = client.post(f"/api/cards/{cid}/move", json={"dest_list_id": str(lid), "position": 0})
    assert ok.status_code == 200
    assert ok.get_json()["card"]["position"] == 0


def test_ai_summary_rule_based_fallback(client):
    bid = uuid.uuid4()
    mock_board = {
        "id": bid,
        "name": "Launch",
        "description": "",
        "lists": [
            {"id": uuid.uuid4(), "title": "To Do", "cards": [{"title": "Write docs", "description": ""}]},
            {"id": uuid.uuid4(), "title": "In Progress", "cards": [{"title": "Build API", "description": "Flask"}]},
            {"id": uuid.uuid4(), "title": "Done", "cards": [{"title": "Setup repo", "description": "Git"}]},
        ],
    }
    with patch("database_connectivity.get_board_with_lists_and_cards", return_value=mock_board):
        resp = client.post(f"/api/boards/{bid}/ai-summary")
    assert resp.status_code == 200
    summary = resp.get_json()["summary"]
    assert summary["source"] == "rule-based"
    assert summary["progress_percent"] == 33
    assert len(summary["completed_tasks"]) == 1
    assert len(summary["in_progress_tasks"]) == 1
    assert len(summary["pending_tasks"]) == 1


def test_csrf_protection_enforced():
    app = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": True,
        "DATABASE_URL": "postgresql://user:pass@localhost:5432/taskflow_test",
    })
    with app.test_client() as c:
        resp = c.post("/api/boards", json={"name": "Blocked"})
        assert resp.status_code == 400
