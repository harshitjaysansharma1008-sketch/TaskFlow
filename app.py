"""Flask application and HTTP API for TaskFlow.

This module is the application/controller layer: it configures Flask, validates
browser and API input, manages login sessions and CSRF protection, enforces
board permissions, renders templates, and delegates database operations to
``database_connectivity.py``.
"""

import json
import re
import urllib.error
import urllib.request
import uuid
from typing import Any, Dict, List, Optional

from flask import Flask, abort, g, jsonify, render_template, request, session
from flask_wtf.csrf import CSRFError, CSRFProtect
from werkzeug.security import check_password_hash, generate_password_hash

from config import Config
import database_connectivity as db

csrf = CSRFProtect()

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_MAX_IMAGE_CHARS = 2_000_000  # ~1.5MB binary image in base64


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


def _clean_color(value: Any, default: str = "#ffffff") -> str:
    """Validate a 6-digit hex color string."""
    if isinstance(value, str) and _HEX_COLOR_RE.match(value.strip()):
        return value.strip().lower()
    return default


def _clean_image_data(value: Any) -> Optional[str]:
    """Validate base64 image data URLs; return None if not provided."""
    if value is None:
        return None
    if not isinstance(value, str):
        return ""
    v = value.strip()
    if v == "":
        return ""
    if v.startswith("data:image/") and len(v) <= _MAX_IMAGE_CHARS:
        return v
    raise ValueError("Invalid or oversized image (max ~1.5MB).")


def _serialize_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """Convert UUID and datetime fields to JSON-safe strings."""
    # Browser templates and JSON responses cannot use UUID/datetime objects
    # directly, so convert nested database records into strings first.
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


def _build_rule_based_summary(board: Dict[str, Any]) -> Dict[str, Any]:
    """Generate a structured board metadata overview without assuming fixed list statuses."""
    lists = board.get("lists", [])
    list_breakdown: List[str] = []
    cards_with_due_dates: List[str] = []
    cards_with_labels: List[str] = []
    insights: List[str] = []

    total_cards = 0
    no_desc_count = 0

    for lst in lists:
        cards = lst.get("cards", [])
        total_cards += len(cards)
        list_breakdown.append(f"{lst['title']}: {len(cards)} card(s)")

        for card in cards:
            if not (card.get("description") or "").strip():
                no_desc_count += 1
            if (card.get("due_date") or "").strip():
                cards_with_due_dates.append(f"{card['title']} (Due: {card['due_date']})")
            if (card.get("label") or "").strip():
                cards_with_labels.append(f"{card['title']} [{card['label']}]")

    overall = (
        f"Board '{board['name']}' has {len(lists)} list(s) and {total_cards} total card(s)."
    )

    if total_cards == 0:
        insights.append("No cards yet — add cards to your lists to start organizing.")
    else:
        if no_desc_count > 0:
            insights.append(f"{no_desc_count} card(s) have no description.")
        if not cards_with_due_dates:
            insights.append("No due dates set on any cards.")
        if not insights:
            insights.append("All cards have descriptions.")

    return {
        "source": "rule-based",
        "source_label": "Board Meta Data",
        "overall_summary": overall,
        "lists_overview": list_breakdown[:8],
        "labeled_cards": cards_with_labels[:8],
        "due_dates": cards_with_due_dates[:8],
        "insights": insights[:5],
        "totals": [f"Total lists: {len(lists)}", f"Total cards: {total_cards}"],
    }


def _generate_groq_summary(board: Dict[str, Any], api_key: str) -> Optional[Dict[str, Any]]:
    """Call Groq free-tier API to generate a structured board summary."""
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
        "You are a helpful project assistant. Summarize what this Kanban board is about and what is inside it. "
        "Return ONLY valid JSON with keys: "
        "overview (string, 2-3 sentences explaining what the board is about), "
        "highlights (array of strings, key items or themes across the lists), "
        "suggestions (array of strings, helpful next steps or observations).\n\n"
        f"Board Name: {board['name']}\n"
        f"Board Description: {board.get('description', '')}\n"
        f"Lists and Cards: {json.dumps(compact_lists)}"
    )

    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = json.dumps({
        "model": "openai/gpt-oss-120b",
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_object"},
        "temperature": 0.3,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "TaskFlow/1.0",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        text = body["choices"][0]["message"]["content"]
        parsed = json.loads(text)
        parsed["source"] = "groq-ai"
        parsed["source_label"] = "Groq AI"
        return parsed
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, TimeoutError):
        return None


def _generate_groq_list_summary(lst: Dict[str, Any], api_key: str) -> Optional[Dict[str, Any]]:
    """Call Groq API to summarize a single list using its title, card titles, and descriptions."""
    compact_cards = [
        {"title": c["title"], "description": (c.get("description") or "")[:300]}
        for c in lst.get("cards", [])
    ]
    system_msg = (
        "You are a concise project management assistant. Summarize the given Kanban list "
        "and return ONLY valid JSON with keys: overview (string), key_items (array of strings), "
        "and suggested_next_step (string)."
    )
    user_msg = f"List Title: {lst['title']}\nCards: {json.dumps(compact_cards)}"

    url = "https://api.groq.com/openai/v1/chat/completions"
    payload = json.dumps({
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": system_msg},
            {"role": "user", "content": user_msg},
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0.3,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "TaskFlow/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        parsed = json.loads(body["choices"][0]["message"]["content"])
        parsed["list_title"] = lst["title"]
        parsed["source_label"] = "Groq AI (List Summary)"
        return parsed
    except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, TimeoutError):
        return None


def create_app(test_config: Optional[Dict[str, Any]] = None) -> Flask:
    """Create and configure the Flask application."""
    # The application factory allows tests or alternate deployments to override
    # configuration (for example, disabling CSRF and using a test database).
    app = Flask(__name__)
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    csrf.init_app(app)

    def db_url() -> str:
        return app.config.get("DATABASE_URL", "")

    @app.before_request
    def load_logged_in_user():
        # Restore the user associated with the secure Flask session for every
        # request and expose it through the request-local `g` object.
        user_id = _parse_uuid(session.get("user_id"))
        if user_id is None:
            g.user = None
        else:
            try:
                user = db.get_user_by_id(db_url(), user_id)
                g.user = _serialize_record(user) if user else None
            except Exception:
                g.user = None

    @app.context_processor
    def inject_user():
        # Make the currently logged-in user available to every Jinja template.
        return {"current_user": getattr(g, "user", None)}

    def current_user_uuid() -> Optional[uuid.UUID]:
        if getattr(g, "user", None):
            return _parse_uuid(g.user["id"])
        return None

    # ------------------------------------------------------------------
    # Error Handlers
    # ------------------------------------------------------------------
    @app.errorhandler(CSRFError)
    def handle_csrf_error(_e: CSRFError):
        # API clients receive JSON errors; browser page requests receive HTML.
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
    # Auth API
    # ------------------------------------------------------------------
    @app.post("/api/auth/signup")
    def api_signup():
        data = request.get_json(silent=True) or {}
        email = _clean_str(data.get("email"), 255).lower()
        name = _clean_str(data.get("name"), 120) or email.split("@")[0]
        password = data.get("password") or ""

        if not _EMAIL_RE.match(email):
            return jsonify({"error": "Please enter a valid email address."}), 400
        if not isinstance(password, str) or len(password) < 6:
            return jsonify({"error": "Password must be at least 6 characters."}), 400

        if db.get_user_by_email(db_url(), email):
            return jsonify({"error": "An account with this email already exists."}), 409

        # Werkzeug hashes the password before it reaches PostgreSQL; the plain
        # password is never stored.
        user = db.create_user(db_url(), email, name, generate_password_hash(password))
        session["user_id"] = str(user["id"])
        return jsonify({"user": _serialize_record(user)}), 201

    @app.post("/api/auth/login")
    def api_login():
        data = request.get_json(silent=True) or {}
        email = _clean_str(data.get("email"), 255).lower()
        password = data.get("password") or ""

        user = db.get_user_by_email(db_url(), email) if email else None
        if not user or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid email or password."}), 401

        # The login session stores only the user UUID, not the password or hash.
        session["user_id"] = str(user["id"])
        user_safe = {k: v for k, v in user.items() if k != "password_hash"}
        return jsonify({"user": _serialize_record(user_safe)})

    @app.post("/api/auth/logout")
    def api_logout():
        session.pop("user_id", None)
        return jsonify({"logged_out": True})

    @app.patch("/api/auth/settings")
    def api_update_user_settings():
        uid = current_user_uuid()
        if not uid:
            return jsonify({"error": "Please log in to update settings."}), 401
        data = request.get_json(silent=True) or {}
        show_list_ai = bool(data.get("show_list_ai", False))
        raw_key = data.get("groq_api_key")
        groq_key = _clean_str(raw_key, 255) if raw_key is not None else None
        updated = db.update_user_ai_settings(db_url(), uid, groq_key, show_list_ai)
        if not updated:
            return jsonify({"error": "User not found."}), 404
        return jsonify({
            "has_groq_key": bool(updated.get("groq_api_key")),
            "show_list_ai": bool(updated.get("show_list_ai")),
        })

    # ------------------------------------------------------------------
    # Page Routes
    # ------------------------------------------------------------------
    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/dashboard")
    def dashboard():
        q = _clean_str(request.args.get("q", ""), 120)
        # The database applies public/private board visibility and search filtering.
        boards = [_serialize_record(b) for b in db.get_visible_boards(db_url(), current_user_uuid(), q)]
        return render_template("dashboard.html", boards=boards, search_query=q)

    @app.get("/boards/<board_id>")
    def board_view(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            abort(404)
        # Resolve the effective role before loading the board: owner, member,
        # viewer, or no access. This is also checked again by mutating APIs.
        role = db.get_board_access(db_url(), parsed_id, current_user_uuid())
        if not role:
            abort(404)
        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            abort(404)
        return render_template(
            "board.html",
            board=_serialize_record(board),
            user_role=role,
            has_ai_key=bool(g.user and g.user.get("groq_api_key")),
            show_list_ai=bool(g.user and g.user.get("show_list_ai")),
        )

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
        q = _clean_str(request.args.get("q", ""), 120)
        boards = [_serialize_record(b) for b in db.get_visible_boards(db_url(), current_user_uuid(), q)]
        return jsonify({"boards": boards})

    @app.post("/api/boards")
    def api_create_board():
        uid = current_user_uuid()
        if not uid:
            return jsonify({"error": "Please log in or sign up to create a board."}), 401

        data = request.get_json(silent=True) or {}
        name = _clean_str(data.get("name"), 120)
        description = _clean_str(data.get("description", ""), 1000)
        is_public = bool(data.get("is_public", True))
        theme_color = _clean_color(data.get("theme_color"), "#4f46e5")

        if not name:
            return jsonify({"error": "Board name is required."}), 400
        board = db.create_board(db_url(), name, description, uid, is_public, theme_color)
        # Add presentation fields that are derived by the UI/API but are not
        # persisted columns in the newly created board row.
        board["user_role"] = "owner"
        board["list_count"] = 0
        board["card_count"] = 0
        return jsonify({"board": _serialize_record(board)}), 201

    @app.patch("/api/boards/<board_id>")
    def api_update_board(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        role = db.get_board_access(db_url(), parsed_id, current_user_uuid())
        if role != "owner":
            return jsonify({"error": "Only the board owner can update board settings."}), 403

        data = request.get_json(silent=True) or {}
        name = _clean_str(data.get("name"), 120)
        if not name:
            return jsonify({"error": "Board name is required."}), 400
        description = _clean_str(data["description"], 1000) if "description" in data else None
        is_public = bool(data["is_public"]) if "is_public" in data else None
        theme_color = _clean_color(data["theme_color"], "#4f46e5") if "theme_color" in data else None

        board = db.update_board(db_url(), parsed_id, name, description, is_public, theme_color)
        if not board:
            return jsonify({"error": "Board not found."}), 404
        return jsonify({"board": _serialize_record(board)})

    @app.delete("/api/boards/<board_id>")
    def api_delete_board(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        role = db.get_board_access(db_url(), parsed_id, current_user_uuid())
        if role != "owner":
            return jsonify({"error": "Only the board owner can delete this board."}), 403
        if not db.delete_board(db_url(), parsed_id):
            return jsonify({"error": "Board not found."}), 404
        return jsonify({"deleted": True})

    # ------------------------------------------------------------------
    # Board Members API
    # ------------------------------------------------------------------
    @app.get("/api/boards/<board_id>/members")
    def api_get_board_members(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        role = db.get_board_access(db_url(), parsed_id, current_user_uuid())
        if role != "owner":
            return jsonify({"error": "Only the board owner can view members."}), 403
        members = [_serialize_record(m) for m in db.get_board_members(db_url(), parsed_id)]
        return jsonify({"members": members})

    @app.post("/api/boards/<board_id>/members")
    def api_add_board_member(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        role = db.get_board_access(db_url(), parsed_id, current_user_uuid())
        if role != "owner":
            return jsonify({"error": "Only the board owner can manage members."}), 403

        data = request.get_json(silent=True) or {}
        email = _clean_str(data.get("email"), 255).lower()
        member_role = data.get("role", "viewer")
        if not _EMAIL_RE.match(email):
            return jsonify({"error": "Valid email address is required."}), 400
        if member_role not in ("viewer", "member"):
            return jsonify({"error": "Role must be 'viewer' or 'member'."}), 400

        added = db.add_board_member_by_email(db_url(), parsed_id, email, member_role)
        if not added:
            return jsonify({"error": "No registered user found with that email."}), 404
        return jsonify({"member": _serialize_record(added)}), 201

    @app.delete("/api/boards/<board_id>/members/<user_id>")
    def api_remove_board_member(board_id: str, user_id: str):
        parsed_board_id = _parse_uuid(board_id)
        parsed_user_id = _parse_uuid(user_id)
        if not parsed_board_id or not parsed_user_id:
            return jsonify({"error": "Invalid ID."}), 400
        role = db.get_board_access(db_url(), parsed_board_id, current_user_uuid())
        if role != "owner":
            return jsonify({"error": "Only the board owner can remove members."}), 403
        db.remove_board_member(db_url(), parsed_board_id, parsed_user_id)
        return jsonify({"deleted": True})

    # ------------------------------------------------------------------
    # List API (requires owner or member)
    # ------------------------------------------------------------------
    def _can_edit_board(board_id: uuid.UUID) -> bool:
        # Members and owners may change board content; viewers and unauthenticated
        # users may only read boards they are allowed to access.
        return db.get_board_access(db_url(), board_id, current_user_uuid()) in ("owner", "member")

    @app.post("/api/boards/<board_id>/lists")
    def api_create_list(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        if not _can_edit_board(parsed_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403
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
        board_id = db.get_list_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "List not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403
        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 120)
        if not title:
            return jsonify({"error": "List title is required."}), 400
        lst = db.update_list(db_url(), parsed_id, title)
        return jsonify({"list": _serialize_record(lst)})

    @app.delete("/api/lists/<list_id>")
    def api_delete_list(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        board_id = db.get_list_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "List not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403
        db.delete_list(db_url(), parsed_id)
        return jsonify({"deleted": True})

    @app.post("/api/lists/<list_id>/reorder")
    def api_reorder_list(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        board_id = db.get_list_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "List not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403
        data = request.get_json(silent=True) or {}
        position = data.get("position")
        if not isinstance(position, int) or position < 0:
            return jsonify({"error": "Position must be a non-negative integer."}), 400
        lst = db.reorder_list(db_url(), parsed_id, position)
        return jsonify({"list": _serialize_record(lst)})

    # ------------------------------------------------------------------
    # Card API (requires owner or member)
    # ------------------------------------------------------------------
    @app.post("/api/lists/<list_id>/cards")
    def api_create_card(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        board_id = db.get_list_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "List not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403

        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 200)
        description = _clean_str(data.get("description", ""), 4000)
        color = _clean_color(data.get("color"), "#ffffff")
        label = _clean_str(data.get("label", ""), 40)
        due_date = _clean_str(data.get("due_date", ""), 20)
        try:
            # Card images are embedded as validated data URLs instead of being
            # uploaded to a separate object-storage service.
            image_data = _clean_image_data(data.get("image_data", "")) or ""
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not title:
            return jsonify({"error": "Card title is required."}), 400
        card = db.create_card(db_url(), parsed_id, title, description, color, label, due_date, image_data)
        return jsonify({"card": _serialize_record(card)}), 201

    @app.patch("/api/cards/<card_id>")
    def api_update_card(card_id: str):
        parsed_id = _parse_uuid(card_id)
        if not parsed_id:
            return jsonify({"error": "Invalid card ID."}), 400
        board_id = db.get_card_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "Card not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403

        data = request.get_json(silent=True) or {}
        title = _clean_str(data.get("title"), 200)
        description = _clean_str(data.get("description", ""), 4000)
        color = _clean_color(data.get("color"), "#ffffff")
        label = _clean_str(data.get("label", ""), 40)
        due_date = _clean_str(data.get("due_date", ""), 20)
        try:
            image_data = _clean_image_data(data.get("image_data"))
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not title:
            return jsonify({"error": "Card title is required."}), 400
        card = db.update_card(db_url(), parsed_id, title, description, color, label, due_date, image_data)
        return jsonify({"card": _serialize_record(card)})

    @app.delete("/api/cards/<card_id>")
    def api_delete_card(card_id: str):
        parsed_id = _parse_uuid(card_id)
        if not parsed_id:
            return jsonify({"error": "Invalid card ID."}), 400
        board_id = db.get_card_board_id(db_url(), parsed_id)
        if not board_id:
            return jsonify({"error": "Card not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403
        db.delete_card(db_url(), parsed_id)
        return jsonify({"deleted": True})

    @app.post("/api/cards/<card_id>/move")
    def api_move_card(card_id: str):
        parsed_card_id = _parse_uuid(card_id)
        if not parsed_card_id:
            return jsonify({"error": "Invalid card ID."}), 400
        board_id = db.get_card_board_id(db_url(), parsed_card_id)
        if not board_id:
            return jsonify({"error": "Card not found."}), 404
        if not _can_edit_board(board_id):
            return jsonify({"error": "You do not have edit access to this board."}), 403

        data = request.get_json(silent=True) or {}
        dest_list_id = _parse_uuid(data.get("dest_list_id"))
        position = data.get("position")

        if not dest_list_id:
            return jsonify({"error": "Valid destination list ID is required."}), 400
        if not isinstance(position, int) or position < 0:
            return jsonify({"error": "Position must be a non-negative integer."}), 400

        try:
            # The database also verifies that the destination list belongs to
            # the same board, preventing cards from crossing board boundaries.
            card = db.move_card(db_url(), parsed_card_id, dest_list_id, position)
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        if not card:
            return jsonify({"error": "Card or destination list not found."}), 404
        return jsonify({"card": _serialize_record(card)})

    # ------------------------------------------------------------------
    # Board Meta Data & AI Summary APIs
    # ------------------------------------------------------------------
    @app.post("/api/boards/<board_id>/metadata")
    def api_board_metadata(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        if not db.get_board_access(db_url(), parsed_id, current_user_uuid()):
            return jsonify({"error": "Board not found."}), 404
        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            return jsonify({"error": "Board not found."}), 404
        return jsonify({"summary": _build_rule_based_summary(board)})

    @app.post("/api/boards/<board_id>/ai-summary")
    def api_board_ai_summary(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        if not db.get_board_access(db_url(), parsed_id, current_user_uuid()):
            return jsonify({"error": "Board not found."}), 404

        api_key = (g.user or {}).get("groq_api_key", "").strip()
        if not api_key:
            return jsonify({"error": "Enter your Groq API key in Profile Settings (top-right) to enable AI Summary."}), 400

        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            return jsonify({"error": "Board not found."}), 404

        summary = _generate_groq_summary(board, api_key)
        if summary is None:
            return jsonify({"error": "Groq API request failed. Please check your API key in Profile Settings."}), 502

        return jsonify({"summary": summary})

    @app.post("/api/lists/<list_id>/ai-summary")
    def api_list_ai_summary(list_id: str):
        parsed_id = _parse_uuid(list_id)
        if not parsed_id:
            return jsonify({"error": "Invalid list ID."}), 400
        board_id = db.get_list_board_id(db_url(), parsed_id)
        if not board_id or not db.get_board_access(db_url(), board_id, current_user_uuid()):
            return jsonify({"error": "List not found."}), 404

        api_key = (g.user or {}).get("groq_api_key", "").strip()
        if not api_key:
            return jsonify({"error": "Enter your Groq API key in Profile Settings (top-right) to enable AI Summary."}), 400

        lst = db.get_list_with_cards(db_url(), parsed_id)
        if not lst:
            return jsonify({"error": "List not found."}), 404

        summary = _generate_groq_list_summary(lst, api_key)
        if summary is None:
            return jsonify({"error": "Groq API request failed. Please check your API key in Profile Settings."}), 502

        return jsonify({"summary": summary})

    @app.post("/api/boards/<board_id>/chat")
    def api_board_chat(board_id: str):
        parsed_id = _parse_uuid(board_id)
        if not parsed_id:
            return jsonify({"error": "Invalid board ID."}), 400
        if not db.get_board_access(db_url(), parsed_id, current_user_uuid()):
            return jsonify({"error": "Board not found."}), 404

        api_key = (g.user or {}).get("groq_api_key", "").strip()
        if not api_key:
            return jsonify({"error": "Enter your Groq API key in Profile Settings (top-right) to use the chatbot."}), 400

        data = request.get_json(silent=True) or {}
        question = _clean_str(data.get("question"), 1000)
        if not question:
            return jsonify({"error": "Please enter a question."}), 400

        board = db.get_board_with_lists_and_cards(db_url(), parsed_id)
        if not board:
            return jsonify({"error": "Board not found."}), 404

        board_context = {
            "board_name": board["name"],
            "board_description": board.get("description", ""),
            "lists": [
                {
                    "title": lst["title"],
                    "cards": [
                        {
                            "title": c["title"],
                            "description": (c.get("description") or "")[:300],
                            "label": c.get("label", ""),
                            "due_date": c.get("due_date", ""),
                        }
                        for c in lst.get("cards", [])
                    ],
                }
                for lst in board.get("lists", [])
            ],
        }

        system_msg = (
            "You are a helpful AI assistant embedded inside a Trello-style Kanban board. "
            "Use the board data provided below as your context to answer the user's question concisely and accurately."
        )
        user_msg = f"DATA:\n{json.dumps(board_context)}\n\nQUESTION:\n{question}"

        payload = json.dumps({
            "model": "openai/gpt-oss-120b",
            "messages": [
                {"role": "system", "content": system_msg},
                {"role": "user", "content": user_msg},
            ],
            "temperature": 0.4,
        }).encode("utf-8")

        req = urllib.request.Request(
            "https://api.groq.com/openai/v1/chat/completions",
            data=payload,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
                "User-Agent": "TaskFlow/1.0",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                body = json.loads(resp.read().decode("utf-8"))
            answer = body["choices"][0]["message"]["content"]
            return jsonify({"answer": answer})
        except (urllib.error.URLError, KeyError, IndexError, json.JSONDecodeError, TimeoutError):
            return jsonify({"error": "Groq API request failed. Please check your API key."}), 502

    return app


app = create_app()

if __name__ == "__main__":
    # The development server is used by local runs; production uses Gunicorn
    # as defined in Procfile.
    app.run(debug=True)
