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
# Boards
# ---------------------------------------------------------------------------

def get_all_boards(database_url: str) -> List[Dict[str, Any]]:
    """Return all boards ordered by most recently updated, with list/card counts."""
    query = """
        SELECT
            b.id,
            b.name,
            b.description,
            b.created_at,
            b.updated_at,
            COUNT(DISTINCT l.id) AS list_count,
            COUNT(c.id) AS card_count
        FROM boards b
        LEFT JOIN lists l ON l.board_id = b.id
        LEFT JOIN cards c ON c.list_id = l.id
        GROUP BY b.id
        ORDER BY b.updated_at DESC, b.created_at DESC;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query)
            return list(cur.fetchall())


def get_board_by_id(database_url: str, board_id: uuid.UUID) -> Optional[Dict[str, Any]]:
    """Return a single board by UUID, or None if not found."""
    query = """
        SELECT id, name, description, created_at, updated_at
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
        SELECT c.id, c.list_id, c.title, c.description, c.position, c.created_at, c.updated_at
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

    cards_by_list: Dict[uuid.UUID, List[Dict[str, Any]]] = {}
    for card in cards_rows:
        cards_by_list.setdefault(card["list_id"], []).append(card)

    for lst in lists_rows:
        lst["cards"] = cards_by_list.get(lst["id"], [])

    board["lists"] = lists_rows
    return board


def create_board(database_url: str, name: str, description: str = "") -> Dict[str, Any]:
    """Create a new board and return it."""
    query = """
        INSERT INTO boards (name, description)
        VALUES (%s, %s)
        RETURNING id, name, description, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (name, description))
            return cur.fetchone()


def update_board(
    database_url: str,
    board_id: uuid.UUID,
    name: str,
    description: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Rename or update a board. Returns updated board or None."""
    if description is None:
        query = """
            UPDATE boards
            SET name = %s, updated_at = NOW()
            WHERE id = %s
            RETURNING id, name, description, created_at, updated_at;
        """
        params = (name, board_id)
    else:
        query = """
            UPDATE boards
            SET name = %s, description = %s, updated_at = NOW()
            WHERE id = %s
            RETURNING id, name, description, created_at, updated_at;
        """
        params = (name, description, board_id)

    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, params)
            return cur.fetchone()


def delete_board(database_url: str, board_id: uuid.UUID) -> bool:
    """Delete a board by UUID. Returns True if a row was deleted."""
    query = "DELETE FROM boards WHERE id = %s RETURNING id;"
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (board_id,))
            return cur.fetchone() is not None


# ---------------------------------------------------------------------------
# Lists
# ---------------------------------------------------------------------------

def create_list(database_url: str, board_id: uuid.UUID, title: str) -> Optional[Dict[str, Any]]:
    """Create a new list at the end of a board. Returns None if board does not exist."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM boards WHERE id = %s;", (board_id,))
            if cur.fetchone() is None:
                return None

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
            lst = cur.fetchone()
            if not lst:
                return None

            board_id = lst["board_id"]
            old_pos = lst["position"]

            cur.execute("SELECT COUNT(*) AS cnt FROM lists WHERE board_id = %s;", (board_id,))
            total = cur.fetchone()["cnt"]
            target_pos = max(0, min(new_position, total - 1))

            if target_pos != old_pos:
                if target_pos < old_pos:
                    cur.execute(
                        """
                        UPDATE lists
                        SET position = position + 1, updated_at = NOW()
                        WHERE board_id = %s AND position >= %s AND position < %s;
                        """,
                        (board_id, target_pos, old_pos),
                    )
                else:
                    cur.execute(
                        """
                        UPDATE lists
                        SET position = position - 1, updated_at = NOW()
                        WHERE board_id = %s AND position > %s AND position <= %s;
                        """,
                        (board_id, old_pos, target_pos),
                    )

                cur.execute(
                    """
                    UPDATE lists
                    SET position = %s, updated_at = NOW()
                    WHERE id = %s;
                    """,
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
) -> Optional[Dict[str, Any]]:
    """Create a new card at the end of a list. Returns None if list does not exist."""
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, board_id FROM lists WHERE id = %s;", (list_id,))
            lst = cur.fetchone()
            if lst is None:
                return None

            cur.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 AS next_pos FROM cards WHERE list_id = %s;",
                (list_id,),
            )
            next_pos = cur.fetchone()["next_pos"]

            cur.execute(
                """
                INSERT INTO cards (list_id, title, description, position)
                VALUES (%s, %s, %s, %s)
                RETURNING id, list_id, title, description, position, created_at, updated_at;
                """,
                (list_id, title, description, next_pos),
            )
            created = cur.fetchone()
            cur.execute("UPDATE boards SET updated_at = NOW() WHERE id = %s;", (lst["board_id"],))
            return created


def update_card(
    database_url: str,
    card_id: uuid.UUID,
    title: str,
    description: str,
) -> Optional[Dict[str, Any]]:
    """Update a card's title and description."""
    query = """
        UPDATE cards
        SET title = %s, description = %s, updated_at = NOW()
        WHERE id = %s
        RETURNING id, list_id, title, description, position, created_at, updated_at;
    """
    with get_db_connection(database_url) as conn:
        with conn.cursor() as cur:
            cur.execute(query, (title, description, card_id))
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
                # Remove from source list
                cur.execute(
                    """
                    UPDATE cards
                    SET position = position - 1, updated_at = NOW()
                    WHERE list_id = %s AND position > %s;
                    """,
                    (src_list_id, old_pos),
                )

                # Clamp target position in destination list
                cur.execute("SELECT COUNT(*) AS cnt FROM cards WHERE list_id = %s;", (dest_list_id,))
                dest_count = cur.fetchone()["cnt"]
                target_pos = max(0, min(new_position, dest_count))

                # Make room in destination list
                cur.execute(
                    """
                    UPDATE cards
                    SET position = position + 1, updated_at = NOW()
                    WHERE list_id = %s AND position >= %s;
                    """,
                    (dest_list_id, target_pos),
                )

                # Move card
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
                "SELECT id, list_id, title, description, position, created_at, updated_at FROM cards WHERE id = %s;",
                (card_id,),
            )
            return cur.fetchone()
