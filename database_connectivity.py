"""Database access layer for TaskFlow's Flask application.

The request flow is: browser actions reach Flask routes in ``app.py``, those
routes call the functions below, and these functions read or update PostgreSQL.
The tables are created by the SQL files in ``migrations/``. Keeping SQL here
lets the route layer focus on request validation and application behavior.

Each public function represents a database operation and returns records as
dictionaries (individually or in a list), or ``None``/``bool`` when appropriate.
Connections come from a shared pool, and each connection context commits
successful work or rolls it back if an error occurs.
"""

from contextlib import contextmanager
from typing import Any, Dict, List, Optional
import uuid

from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool: Optional[ConnectionPool] = None


def init_pool(database_url: str) -> None:
    """Initialize the global Psycopg 3 connection pool."""
    global _pool
    if not database_url:
        raise ValueError("DATABASE_URL environment variable is not set.")
    if _pool is None:
        # Reuse a bounded set of database connections instead of opening one
        # new PostgreSQL connection for every request.
        _pool = ConnectionPool(
            conninfo=database_url,
            min_size=1,
            max_size=10,
            kwargs={"row_factory": dict_row, "prepare_threshold": None},
            open=True,
        )


def close_pool() -> None:
    """Close the global connection pool if open."""
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


@contextmanager
def get_db_connection(database_url: Optional[str] = None):
    """Yield a pooled PostgreSQL connection with automatic commit/rollback."""
    if _pool is None:
        if not database_url:
            raise RuntimeError("Database pool is not initialized and no DATABASE_URL provided.")
        init_pool(database_url)
    assert _pool is not None
    # This context is the transaction boundary shared by the operations below.
    with _pool.connection() as conn:
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise


def health_check(database_url: str) -> bool:
    """Verify PostgreSQL connectivity."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 AS ok;")
            row = cur.fetchone()
            return bool(row and row.get("ok") == 1)


# ---------------------------------------------------------------------------
# Users
# ---------------------------------------------------------------------------

def create_user(database_url: str, email: str, name: str, password_hash: str) -> Dict[str, Any]:
    """Create a new user account."""
    query = """
        INSERT INTO users (email, name, password_hash)
        VALUES (%s, %s, %s)
        RETURNING id, email, name, created_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (email.lower(), name, password_hash))
            return cur.fetchone()


def get_user_by_email(database_url: str, email: str) -> Optional[Dict[str, Any]]:
    """Fetch a user by email (including password_hash for verification)."""
    query = "SELECT id, email, name, password_hash, created_at FROM users WHERE email = %s;"
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (email.lower(),))
            return cur.fetchone()


def get_user_by_id(database_url: str, user_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """Fetch a user by UUID (without password_hash)."""
    query = """
        SELECT id, email, name, groq_api_key, show_list_ai, created_at
        FROM users
        WHERE id = %s;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (user_id,))
            return cur.fetchone()


def update_user_ai_settings(
    database_url: str,
    user_id: uuid.UUID,
    groq_api_key: Optional[str],
    show_list_ai: bool,
) -> Optional[Dict[str, Any]]:
    """Update a user's Groq API key (if provided) and list AI icon preference."""
    if groq_api_key is None:
        query = """
            UPDATE users
            SET show_list_ai = %s
            WHERE id = %s
            RETURNING id, email, name, groq_api_key, show_list_ai, created_at;
        """
        params = (show_list_ai, user_id)
    else:
        query = """
            UPDATE users
            SET groq_api_key = %s, show_list_ai = %s
            WHERE id = %s
            RETURNING id, email, name, groq_api_key, show_list_ai, created_at;
        """
        params = (groq_api_key, show_list_ai, user_id)

    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchone()


# ---------------------------------------------------------------------------
# Boards & Permissions
# ---------------------------------------------------------------------------

def get_visible_boards(
    database_url: str,
    user_id: Optional[uuid.UUID] = None,
    search_query: str = "",
) -> List[Dict[str, Any]]:
    """Return public boards plus any private boards the user owns or is a member of."""
    like_pattern = f"%{search_query.strip()}%"
    if user_id is not None:
        # Signed-in users can see public boards and private boards they own or
        # belong to; the CASE expression also reports their effective role.
        query = """
            SELECT
                b.id,
                b.name,
                b.description,
                b.owner_id,
                b.is_public,
                b.theme_color,
                b.created_at,
                b.updated_at,
                COUNT(DISTINCT l.id) AS list_count,
                COUNT(DISTINCT c.id) AS card_count,
                CASE
                    WHEN b.owner_id = %s THEN 'owner'
                    WHEN bm.role IS NOT NULL THEN bm.role
                    WHEN b.is_public THEN 'viewer'
                    ELSE NULL
                END AS user_role
            FROM boards b
            LEFT JOIN lists l ON l.board_id = b.id
            LEFT JOIN cards c ON c.list_id = l.id
            LEFT JOIN board_members bm ON bm.board_id = b.id AND bm.user_id = %s
            WHERE (b.is_public = TRUE OR b.owner_id = %s OR bm.user_id IS NOT NULL)
              AND (%s = '%%' OR b.name ILIKE %s OR b.description ILIKE %s)
            GROUP BY b.id, bm.role
            ORDER BY b.updated_at DESC, b.created_at DESC;
        """
        params = (user_id, user_id, user_id, like_pattern, like_pattern, like_pattern)
    else:
        # Anonymous visitors only see public boards and are treated as viewers.
        query = """
            SELECT
                b.id,
                b.name,
                b.description,
                b.owner_id,
                b.is_public,
                b.theme_color,
                b.created_at,
                b.updated_at,
                COUNT(DISTINCT l.id) AS list_count,
                COUNT(DISTINCT c.id) AS card_count,
                'viewer' AS user_role
            FROM boards b
            LEFT JOIN lists l ON l.board_id = b.id
            LEFT JOIN cards c ON c.list_id = l.id
            WHERE b.is_public = TRUE
              AND (%s = '%%' OR b.name ILIKE %s OR b.description ILIKE %s)
            GROUP BY b.id
            ORDER BY b.updated_at DESC, b.created_at DESC;
        """
        params = (like_pattern, like_pattern, like_pattern)

    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return list(cur.fetchall())


def get_board_access(
    database_url: str,
    board_id: uuid.UUID,
    user_id: Optional[uuid.UUID] = None,
) -> Optional[str]:
    """Return 'owner', 'member', 'viewer', or None if board is missing or inaccessible."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, owner_id, is_public FROM boards WHERE id = %s;",
                (board_id,),
            )
            board = cur.fetchone()
            if not board:
                return None
            # Ownership takes precedence over membership; public visibility is
            # the fallback access level when the user has no explicit role.
            if user_id and board["owner_id"] == user_id:
                return "owner"
            if user_id:
                cur.execute(
                    "SELECT role FROM board_members WHERE board_id = %s AND user_id = %s;",
                    (board_id, user_id),
                )
                member = cur.fetchone()
                if member:
                    return member["role"]
            if board["is_public"]:
                return "viewer"
            return None


def get_board_by_id(database_url: str, board_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """Return a single board by UUID, or None if not found."""
    query = """
        SELECT id, name, description, owner_id, is_public, theme_color, created_at, updated_at
        FROM boards
        WHERE id = %s;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (board_id,))
            return cur.fetchone()


def get_board_with_lists_and_cards(database_url: str, board_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """Return a board with its ordered lists and ordered cards nested inside."""
    board = get_board_by_id(database_url, board_id)
    if not board:
        return None

    lists_query = """
        SELECT id, board_id, title, position, created_at, updated_at
        FROM lists
        WHERE board_id = %s
        ORDER BY position ASC, created_at ASC;
    """
    cards_query = """
        SELECT c.id, c.list_id, c.title, c.description, c.position,
               c.color, c.label, c.due_date, c.image_data,
               c.created_at, c.updated_at
        FROM cards c
        INNER JOIN lists l ON l.id = c.list_id
        WHERE l.board_id = %s
        ORDER BY c.position ASC, c.created_at ASC;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(lists_query, (board_id,))
            lists_rows = list(cur.fetchall())
            cur.execute(cards_query, (board_id,))
            cards_rows = list(cur.fetchall())

    # The database stores lists and cards as related rows. Grouping the cards
    # here gives the caller one board object with cards nested under each list.
    cards_by_list: Dict[uuid.UUID, List[Dict[str, Any]]] = {}
    for card in cards_rows:
        cards_by_list.setdefault(card["list_id"], []).append(card)

    for lst in lists_rows:
        lst["cards"] = cards_by_list.get(lst["id"], [])

    board["lists"] = lists_rows
    return board


def create_board(
    database_url: str,
    name: str,
    description: str = "",
    owner_id: Optional[uuid.UUID] = None,
    is_public: bool = True,
    theme_color: str = "#4f46e5",
) -> Dict[str, Any]:
    """Create a new board and return it."""
    query = """
        INSERT INTO boards (name, description, owner_id, is_public, theme_color)
        VALUES (%s, %s, %s, %s, %s)
        RETURNING id, name, description, owner_id, is_public, theme_color, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (name, description, owner_id, is_public, theme_color))
            return cur.fetchone()


def update_board(
    database_url: str,
    board_id: uuid.UUID,
    name: str,
    description: Optional[str] = None,
    is_public: Optional[bool] = None,
    theme_color: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update a board's name, description, visibility, or theme color."""
    # Only supplied optional fields are updated; SQL values remain parameters
    # so their contents are not interpolated into the query.
    fields = ["name = %s", "updated_at = NOW()"]
    params: List[Any] = [name]
    if description is not None:
        fields.append("description = %s")
        params.append(description)
    if is_public is not None:
        fields.append("is_public = %s")
        params.append(is_public)
    if theme_color is not None:
        fields.append("theme_color = %s")
        params.append(theme_color)

    params.append(board_id)
    query = f"""
        UPDATE boards
        SET {', '.join(fields)}
        WHERE id = %s
        RETURNING id, name, description, owner_id, is_public, theme_color, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, tuple(params))
            return cur.fetchone()


def delete_board(database_url: str, board_id: uuid.UUID) -> bool:
    """Delete a board by UUID. Returns True if a row was deleted."""
    query = "DELETE FROM boards WHERE id = %s RETURNING id;"
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (board_id,))
            return cur.fetchone() is not None


def get_board_members(database_url: str, board_id: uuid.UUID) -> List[Dict[str, Any]]:
    """List all members (viewers/editors) of a board."""
    query = """
        SELECT u.id AS user_id, u.email, u.name, bm.role, bm.created_at
        FROM board_members bm
        INNER JOIN users u ON u.id = bm.user_id
        WHERE bm.board_id = %s
        ORDER BY bm.created_at ASC;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (board_id,))
            return list(cur.fetchall())


def add_board_member_by_email(
    database_url: str,
    board_id: uuid.UUID,
    email: str,
    role: str,
) -> Optional[Dict[str, Any]]:
    """Add or update a board member by their registered email. Returns None if user not found."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, email, name FROM users WHERE email = %s;", (email.lower(),))
            user = cur.fetchone()
            if not user:
                return None
            # A user can appear only once per board, so a repeat invite changes
            # their role instead of creating a duplicate membership row.
            cur.execute(
                """
                INSERT INTO board_members (board_id, user_id, role)
                VALUES (%s, %s, %s)
                ON CONFLICT (board_id, user_id)
                DO UPDATE SET role = EXCLUDED.role
                RETURNING role;
                """,
                (board_id, user["id"], role),
            )
            return {
                "user_id": user["id"],
                "email": user["email"],
                "name": user["name"],
                "role": role,
            }


def remove_board_member(database_url: str, board_id: uuid.UUID, user_id: uuid.UUID) -> bool:
    """Remove a member from a board."""
    query = "DELETE FROM board_members WHERE board_id = %s AND user_id = %s RETURNING id;"
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (board_id, user_id))
            return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

def get_list_board_id(database_url: str, list_id: uuid.UUID) -> Optional[uuid.UUID]:
    """Return the board_id for a given list_id."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT board_id FROM lists WHERE id = %s;", (list_id,))
            row = cur.fetchone()
            return row["board_id"] if row else None


def get_list_with_cards(database_url: str, list_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """Return a single list and its ordered cards."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, board_id, title, position FROM lists WHERE id = %s;",
                (list_id,),
            )
            lst = cur.fetchone()
            if not lst:
                return None
            cur.execute(
                """
                SELECT id, title, description, position, label, due_date
                FROM cards
                WHERE list_id = %s
                ORDER BY position ASC, created_at ASC;
                """,
                (list_id,),
            )
            lst["cards"] = list(cur.fetchall())
            return lst


def get_card_board_id(database_url: str, card_id: uuid.UUID) -> Optional[uuid.UUID]:
    """Return the board_id for a given card_id."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT l.board_id
                FROM cards c
                INNER JOIN lists l ON l.id = c.list_id
                WHERE c.id = %s;
                """,
                (card_id,),
            )
            row = cur.fetchone()
            return row["board_id"] if row else None


def create_list(database_url: str, board_id: uuid.UUID, title: str) -> Optional[Dict[str, Any]]:
    """Create a new list at the end of a board. Returns None if board does not exist."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM boards WHERE id = %s;", (board_id,))
            if cur.fetchone() is None:
                return None

            # Positions are zero-based; append after the current last list.
            cur.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM lists WHERE board_id = %s;",
                (board_id,),
            )
            next_pos = cur.fetchone()["next_pos"]

            cur.execute(
                """
                INSERT INTO lists (board_id, title, position)
                VALUES (%s, %s, %s)
                RETURNING id, board_id, title, position, created_at, updated_at;
                """,
                (board_id, title, next_pos),
            )
            created = cur.fetchone()
            cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (board_id,))
            return created


def update_list(database_url: str, list_id: uuid.UUID, title: str) -> Optional[Dict[str, Any]]:
    """Rename a list. Returns updated list or None."""
    query = """
        UPDATE lists
        SET title = %s, updated_at = NOW()
        WHERE id = %s
        RETURNING id, board_id, title, position, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (title, list_id))
            updated = cur.fetchone()
            if updated:
                cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (updated["board_id"],))
            return updated


def delete_list(database_url: str, list_id: uuid.UUID) -> bool:
    """Delete a list and compact remaining list positions."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM lists WHERE id = %s RETURNING board_id, position;",
                (list_id,),
            )
            deleted = cur.fetchone()
            if not deleted:
                return False

            # Close the gap left by the removed list so positions stay ordered.
            cur.execute(
                """
                UPDATE lists
                SET position = position - 1, updated_at = NOW()
                WHERE board_id = %s AND position > %s;
                """,
                (deleted["board_id"], deleted["position"]),
            )
            cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (deleted["board_id"],))
            return True


def reorder_list(database_url: str, list_id: uuid.UUID, new_position: int) -> Optional[Dict[str, Any]]:
    """Move a list to a new 0-based position within its board transactionally."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, board_id, position FROM lists WHERE id = %s FOR UPDATE;",
                (list_id,),
            )
            # Lock the row so concurrent reorders don't act on stale positions.
            lst = cur.fetchone()
            if not lst:
                return None

            board_id = lst["board_id"]
            old_pos = lst["position"]

            cur.execute("SELECT COUNT(*) AS cnt FROM lists WHERE board_id = %s;", (board_id,))
            total = cur.fetchone()["cnt"]
            # Clamp drag/drop positions to the valid range for this board.
            target_pos = max(0, min(new_position, total - 1))

            if target_pos != old_pos:
                if target_pos < old_pos:
                    # Moving earlier shifts the lists in between one slot later.
                    cur.execute(
                        """
                        UPDATE lists
                        SET position = position + 1, updated_at = NOW()
                        WHERE board_id = %s AND position >= %s AND position < %s;
                        """,
                        (board_id, target_pos, old_pos),
                    )
                else:
                    # Moving later shifts the lists in between one slot earlier.
                    cur.execute(
                        """
                        UPDATE lists
                        SET position = position - 1, updated_at = NOW()
                        WHERE board_id = %s AND position > %s AND position <= %s;
                        """,
                        (board_id, old_pos, target_pos),
                    )

                cur.execute(
                    "UPDATE lists SET position = %s, updated_at = NOW() WHERE id = %s;",
                    (target_pos, list_id),
                )
                cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (board_id,))

            cur.execute(
                "SELECT id, board_id, title, position, created_at, updated_at FROM lists WHERE id = %s;",
                (list_id,),
            )
            return cur.fetchone()


# ---------------------------------------------------------------------------
# Cards
# ---------------------------------------------------------------------------

def create_card(
    database_url: str,
    list_id: uuid.UUID,
    title: str,
    description: str = "",
    color: str = "#ffffff",
    label: str = "",
    due_date: str = "",
    image_data: str = "",
) -> Optional[Dict[str, Any]]:
    """Create a new card at the end of a list. Returns None if list does not exist."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, board_id FROM lists WHERE id = %s;", (list_id,))
            lst = cur.fetchone()
            if lst is None:
                return None

            # Add the new card after the last card in this list.
            cur.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM cards WHERE list_id = %s;",
                (list_id,),
            )
            next_pos = cur.fetchone()["next_pos"]

            cur.execute(
                """
                INSERT INTO cards (list_id, title, description, position, color, label, due_date, image_data)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id, list_id, title, description, position, color, label, due_date, image_data, created_at, updated_at;
                """,
                (list_id, title, description, next_pos, color, label, due_date, image_data),
            )
            created = cur.fetchone()
            cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (lst["board_id"],))
            return created


def update_card(
    database_url: str,
    card_id: uuid.UUID,
    title: str,
    description: str,
    color: str = "#ffffff",
    label: str = "",
    due_date: str = "",
    image_data: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Update a card's title, description, and optional settings/image."""
    fields = [
        "title = %s",
        "description = %s",
        "color = %s",
        "label = %s",
        "due_date = %s",
        "updated_at = NOW()",
    ]
    params: List[Any] = [title, description, color, label, due_date]
    if image_data is not None:
        fields.append("image_data = %s")
        params.append(image_data)
    params.append(card_id)

    query = f"""
        UPDATE cards
        SET {', '.join(fields)}
        WHERE id = %s
        RETURNING id, list_id, title, description, position, color, label, due_date, image_data, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, tuple(params))
            updated = cur.fetchone()
            if updated:
                cur.execute(
                    """
                    UPDATE boards SET updated_at = NOW()
                    WHERE id = (SELECT board_id FROM lists WHERE id = %s);
                    """,
                    (updated["list_id"],),
                )
            return updated


def delete_card(database_url: str, card_id: uuid.UUID) -> bool:
    """Delete a card and compact remaining card positions in its list."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "DELETE FROM cards WHERE id = %s RETURNING list_id, position;",
                (card_id,),
            )
            deleted = cur.fetchone()
            if not deleted:
                return False

            # Keep the remaining cards' zero-based positions contiguous.
            cur.execute(
                """
                UPDATE cards
                SET position = position - 1, updated_at = NOW()
                WHERE list_id = %s AND position > %s;
                """,
                (deleted["list_id"], deleted["position"]),
            )
            cur.execute(
                """
                UPDATE boards SET updated_at = NOW()
                WHERE id = (SELECT board_id FROM lists WHERE id = %s);
                """,
                (deleted["list_id"],),
            )
            return True


def move_card(
    database_url: str,
    card_id: uuid.UUID,
    dest_list_id: uuid.UUID,
    new_position: int,
) -> Optional[Dict[str, Any]]:
    """
    Move a card to dest_list_id at new_position (0-based) transactionally.
    Validates that both the card and destination list exist and belong to the same board.
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            # Lock the card and destination list while computing new positions.
            cur.execute(
                """
                SELECT c.id, c.list_id, c.position, l.board_id
                FROM cards c
                INNER JOIN lists l ON l.id = c.list_id
                WHERE c.id = %s
                FOR UPDATE OF c;
                """,
                (card_id,),
            )
            card = cur.fetchone()
            if not card:
                return None

            cur.execute(
                "SELECT id, board_id FROM lists WHERE id = %s FOR UPDATE;",
                (dest_list_id,),
            )
            dest_list = cur.fetchone()
            if not dest_list:
                return None

            if card["board_id"] != dest_list["board_id"]:
                raise ValueError("Cannot move card to a list on a different board.")

            src_list_id = card["list_id"]
            old_pos = card["position"]

            if src_list_id == dest_list_id:
                # Reordering within one list shifts only the cards crossed.
                cur.execute("SELECT COUNT(*) AS cnt FROM cards WHERE list_id = %s;", (src_list_id,))
                total = cur.fetchone()["cnt"]
                target_pos = max(0, min(new_position, total - 1))

                if target_pos != old_pos:
                    if target_pos < old_pos:
                        cur.execute(
                            """
                            UPDATE cards
                            SET position = position + 1, updated_at = NOW()
                            WHERE list_id = %s AND position >= %s AND position < %s;
                            """,
                            (src_list_id, target_pos, old_pos),
                        )
                    else:
                        cur.execute(
                            """
                            UPDATE cards
                            SET position = position - 1, updated_at = NOW()
                            WHERE list_id = %s AND position > %s AND position <= %s;
                            """,
                            (src_list_id, old_pos, target_pos),
                        )

                    cur.execute(
                        "UPDATE cards SET position = %s, updated_at = NOW() WHERE id = %s;",
                        (target_pos, card_id),
                    )
            else:
                # Moving between lists closes the source gap, opens a slot in
                # the destination, then updates the card's list and position.
                cur.execute(
                    """
                    UPDATE cards
                    SET position = position - 1, updated_at = NOW()
                    WHERE list_id = %s AND position > %s;
                    """,
                    (src_list_id, old_pos),
                )

                cur.execute("SELECT COUNT(*) AS cnt FROM cards WHERE list_id = %s;", (dest_list_id,))
                dest_count = cur.fetchone()["cnt"]
                target_pos = max(0, min(new_position, dest_count))

                cur.execute(
                    """
                    UPDATE cards
                    SET position = position + 1, updated_at = NOW()
                    WHERE list_id = %s AND position >= %s;
                    """,
                    (dest_list_id, target_pos),
                )

                cur.execute(
                    """
                    UPDATE cards
                    SET list_id = %s, position = %s, updated_at = NOW()
                    WHERE id = %s;
                    """,
                    (dest_list_id, target_pos, card_id),
                )

            cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (card["board_id"],))
            cur.execute(
                """
                SELECT id, list_id, title, description, position, color, label, due_date, image_data, created_at, updated_at
                FROM cards WHERE id = %s;
                """,
                (card_id,),
            )
            return cur.fetchone()
