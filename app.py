import json
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Optional, Tuple

from flask import Flask, abort, jsonify, render_template, request
from flask_wtf.csrf import CSRFError, CSRFProtect

from config import Config
import database_connectivity as db

csrf = CSRFProtect()


def _parse_uuid(value: Any) -> Optional[uuid.UUID]:
    """Safely parse a UUID string, returning None if invalid."""
    if isinstance(value, uuid.UUID):
        return value
    if not isinstance(value, str):
        return None
    try:
        return uuid.UUID(value.strip())
    except (ValueError, AttributeError):
        return None


def _clean_str(value: Any, max_len: int) -> str:
    """Normalize and truncate a string input."""
    if not isinstance(value, str):
        return ""
    return value.strip()[:max_len]


def _serialize_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Convert UUID and datetime fields to JSON-safe strings."""
    out: Dict[str, Any] = {}
    for k, v in record.items():
        if isinstance(v, uuid.UUID):
            out[k] = str(v)
        elif hasattr(v, "isoformat"):
            out[k] = v.isoformat()
        elif isinstance(v, list):
            out[k] = [_serialize_record(item) if isinstance(item, dict) else item for item in v]
        else:
            out[k] = v
    return out


def _classify_list(title: str) -> str:
    """Classify a Kanban list title into completed, in_progress, or pending."""
    t = title.lower()
    if any(k in t for k in ("done", "complete", "completed", "finished", "shipped", "closed", "resolved")):
        return "completed"
    if any(k in t for k in ("progress", "doing", "active", "working", "review", "testing", "qa", "blocked")):
        return "in_progress"
    return "pending"


def _build_rule_based_summary(board: Dict[str, Any]) -> Dict[str, Any]:
    """Generate a structured, deterministic board summary when no AI API key is configured."""
    lists = board.get("lists", [])
    completed_tasks: List[str] = []
    in_progress_tasks: List[str] = []
    pending_tasks: List[str] = []
    bottlenecks: List[str] = []
    priorities: List[str] = []

    total_cards = 0
    no_desc_count = 0

    for lst in lists:
        cards = lst.get("cards", [])
        total_cards += len(cards)
        bucket = _classify_list(lst["title"])

        for card in cards:
            label = f"{card['title']} ({lst['title']})"
            if not (card.get("description") or "").strip():
                no_desc_count += 1
            if bucket == "completed":
                completed_tasks.append(label)
            elif bucket == "in_progress":
                in_progress_tasks.append(label)
            else:
                pending_tasks.append(label)

        if bucket == "in_progress" and len(cards) >= 4:
            bottlenecks.append(
                f"'{lst['title']}' has {len(cards)} active items — consider limiting work-in-progress."
            )
        if "blocked" in lst["title"].lower() and len(cards) > 0:
            bottlenecks.append(f"{len(cards)} task(s) are sitting in '{lst['title']}'.")

    if total_cards == 0:
        progress_pct = 0
        overall = (
            f"Board '{board['name']}' has {len(lists)} list(s) and no cards yet. "
            "Add tasks to begin tracking progress."
        )
    else:
        progress_pct = round((len(completed_tasks) / total_cards) * 100)
        overall = (
            f"Board '{board['name']}' is {progress_pct}% complete "
            f"({len(completed_tasks)} of {total_cards} tasks completed across {len(lists)} lists)."
        )

    if no_desc_count > 0 and total_cards > 0:
        bottlenecks.append(f"{no_desc_count} card(s) lack descriptions, which may slow down handoffs.")
    if len(in_progress_tasks) == 0 and len(pending_tasks) > 0:
        bottlenecks.append("No tasks are currently in progress while pending tasks are waiting.")
    if not bottlenecks and total_cards > 0:
        bottlenecks.append("No major workflow bottlenecks detected.")

    if in_progress_tasks:
        priorities.append(f"Finish active work: {in_progress_tasks[0]}")
    if pending_tasks:
        priorities.append(f"Pull next pending task: {pending_tasks[0]}")
    if no_desc_count > 0:
        priorities.append("Add clear acceptance criteria to cards missing descriptions.")
    if not priorities:
        priorities.append("Create initial lists and cards to kick off execution.")

    return {
        "source": "rule-based",
        "source_label": "Rule-Based Analysis (No AI API key configured)",
        "progress_percent": progress_pct,
        "overall_progress": overall,
        "completed_tasks": completed_tasks[:8],
        "in_progress_tasks": in_progress_tasks[:8],
        "pending_tasks": pending_tasks[:8],
        "bottlenecks": bottlenecks[:5],
        "suggested_priorities": priorities[:5],
    }


def _generate_gemini_summary(board: Dict[str, Any], api_key: str) -> Optional[Dict[str, Any]]:
    """Call Gemini free-tier API to generate a structured board summary."""
    compact_lists = [
        {
            "title": lst["title"],
            "cards": [
                {"title": c["title"], "description": (c.get("description") or "")[:160]}
                for c in lst.get("cards", [])
            ],
        }
        for lst in board.get("lists", [])
    ]

    prompt = (
        "You are a project management assistant. Analyze this Kanban board and return ONLY valid JSON "
        "with keys: progress_percent (integer 0-100), overall_progress (string), "
        "completed_tasks (array of strings), in_progress_tasks (array of strings), "
        "pending_tasks (array of strings), bottlenecks (array of strings), "
        "suggested_priorities (array of strings).\n\n"
        f"Board Name: {board['name']}\n"
        f"Board Description: {board.get('description', '')}\n"
        f"Lists and Cards: {json.dumps(compact_lists)}"
    )

    url = (
        "https://generativelanguage.googleapis.com/v1beta/models/"
        f"gemini-2.0-flash:generateContent?key={api_key}"
    )
    payload = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "temperature": 0.3},
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["candidates"][0]["content"]["parts"][0]["text"]
        parsed = json.loads(text)
        parsed["source"] = "gemini-ai"
        parsed["source_label"] = "Gemini AI"
        return parsed
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, TimeoutError):
        return None


def create_app(test_config: Optional[Dict[str, Any]] = None) -> Flask:
    """Create and configure the Flask application."""
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)

    def db_url() -> str:
        return app.config.get("DATABASE_URL", "")

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(CSRFError)
    def handle_csrf_error(e: CSRFError):
        if request.path.startswith("/api/"):
            return jsonify({"error": "CSRF token missing or invalid."}), 400
        return render_template("index.html", error="Session expired. Please refresh and try again."), 400

    @app.errorhandler(404)
    def handle_not_found(_e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("index.html"), 404

    @app.errorhandler(500)
    def handle_server_error(_e):
        if request.path.startswith("/api/"):
            return jsonify({"error": "An unexpected server error occurred."}), 500
        return "Internal Server Error", 500

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/dashboard")
    def dashboard():
        boards = [_serialize_record(b) for b in db.get_all_boards(db_url())]
        return render_template("dashboard.html", boards=boards)

    @app.get("/boards/<board_id>")
    def board_view(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            abort(404)
        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            abort(404)
        return render_template("board.html", board=_serialize_record(board))

    @app.get("/health")
    def health():
        try:
            ok = db.health_check(db_url())
            return jsonify({"status": "ok" if ok else "degraded"}), 200 if ok else 503
        except Exception:
            return jsonify({"status": "error"}), 503

    # ------------------------------------------------------------------
    # Board API
    # ------------------------------------------------------------------
    @app.get("/api/boards")
    def api_list_boards():
        boards = [_serialize_record(b) for b in db.get_all_boards(db_url())]
        return jsonify({"boards": boards})

    @app.post("/api/boards")
    def api_create_board():
        data = request.get_json(silent=True) or {}
        name = _clean_str(data.get("name"), 120)
        description = _clean_str(data.get("description", ""), 1000)
        if not name:
            return jsonify({"error": "Board name is required."}), 400
        board = db.create_board(db_url(), name, description)
        return jsonify({"board": _serialize_record(board)}), 201

    @app.patch("/api/boards/<board_id>")
    def api_update_board(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        data = request.get_json(silent=True) or {}
        name = _clean_str(data.get("name"), 120)
        if not name:
            return jsonify({"error": "Board name is required."}), 400
        description = (
            _clean_str(data["description"], 1000) if "description" in data else None
        )
        board = db.update_board(db_url(), parsed_id, name, description)
        if not board:
            return jsonify({"error": "Board not found."}), 404
        return jsonify({"board": _serialize_record(board)})

    @app.delete("/api/boards/<board_id>")
    def api_delete_board(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        if not db.delete_board(db_url(), parsed_id):
            return jsonify({"error": "Board not found."}), 404
        return jsonify({"deleted": True})

    # ------------------------------------------------------------------
    # List API
    # ------------------------------------------------------------------
    @app.post("/api/boards/<board_id>/lists")
    def api_create_list(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 120)
        if not title:
            return jsonify({"error": "List title is required."}), 400
        lst = db.create_list(db_url(), parsed_id, title)
        if not lst:
            return jsonify({"error": "Board not found."}), 404
        lst["cards"] = []
        return jsonify({"list": _serialize_record(lst)}), 201

    @app.patch("/api/lists/<list_id>")
    def api_update_list(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 120)
        if not title:
            return jsonify({"error": "List title is required."}), 400
        lst = db.update_list(db_url(), parsed_id, title)
        if not lst:
            return jsonify({"error": "List not found."}), 404
        return jsonify({"list": _serialize_record(lst)})

    @app.delete("/api/lists/<list_id>")
    def api_delete_list(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        if not db.delete_list(db_url(), parsed_id):
            return jsonify({"error": "List not found."}), 404
        return jsonify({"deleted": True})

    @app.post("/api/lists/<list_id>/reorder")
    def api_reorder_list(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        data = request.get_json(silent=True) or {}
        position = data.get("position")
        if not isinstance(position, int) or position < 0:
            return jsonify({"error": "Position must be a non-negative integer."}), 400
        lst = db.reorder_list(db_url(), parsed_id, position)
        if not lst:
            return jsonify({"error": "List not found."}), 404
        return jsonify({"list": _serialize_record(lst)})

    # ------------------------------------------------------------------
    # Card API
    # ------------------------------------------------------------------
    @app.post("/api/lists/<list_id>/cards")
    def api_create_card(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 200)
        description = _clean_str(data.get("description", ""), 4000)
        if not title:
            return jsonify({"error": "Card title is required."}), 400
        card = db.create_card(db_url(), parsed_id, title, description)
        if not card:
            return jsonify({"error": "List not found."}), 404
        return jsonify({"card": _serialize_record(card)}), 201

    @app.patch("/api/cards/<card_id>")
    def api_update_card(card_id: str):
        parsed_id = _parse_uuid(card_id)
        if not parsed_id:
            return jsonify({"error": "Invalid card ID."}), 400
        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 200)
        description = _clean_str(data.get("description", ""), 4000)
        if not title:
            return jsonify({"error": "Card title is required."}), 400
        card = db.update_card(db_url(), parsed_id, title, description)
        if not card:
            return jsonify({"error": "Card not found."}), 404
        return jsonify({"card": _serialize_record(card)})

    @app.delete("/api/cards/<card_id>")
    def api_delete_card(card_id: str):
        parsed_id = _parse_uuid(card_id)
        if not parsed_id:
            return jsonify({"error": "Invalid card ID."}), 400
        if not db.delete_card(db_url(), parsed_id):
            return jsonify({"error": "Card not found."}), 404
        return jsonify({"deleted": True})

    @app.post("/api/cards/<card_id>/move")
    def api_move_card(card_id: str):
        parsed_card_id = _parse_uuid(card_id)
        if not parsed_card_id:
            return jsonify({"error": "Invalid card ID."}), 400

        data = request.get_json(silent=True) or {}
        dest_list_id = _parse_uuid(data.get("dest_list_id"))
        position = data.get("position")

        if not dest_list_id:
            return jsonify({"error": "Valid destination list ID is required."}), 400
        if not isinstance(position, int) or position < 0:
            return jsonify({"error": "Position must be a non-negative integer."}), 400

        try:
            card = db.move_card(db_url(), parsed_card_id, dest_list_id, position)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not card:
            return jsonify({"error": "Card or destination list not found."}), 404
        return jsonify({"card": _serialize_record(card)})

    # ------------------------------------------------------------------
    # AI Board Summary API
    # ------------------------------------------------------------------
    @app.post("/api/boards/<board_id>/ai-summary")
    def api_board_ai_summary(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400

        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            return jsonify({"error": "Board not found."}), 404

        api_key = app.config.get("GEMINI_API_KEY", "")
        summary = None
        if api_key:
            summary = _generate_gemini_summary(board, api_key)
        if summary is None:
            summary = _build_rule_based_summary(board)

        return jsonify({"summary": summary})

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
