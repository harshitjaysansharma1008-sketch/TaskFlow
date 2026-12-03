
-- ============================================================
-- TASKFLOW - COMPLETE INITIAL DATABASE SCHEMA
-- PostgreSQL / Supabase
-- ============================================================

-- 1. EXTENSIONS
CREATE EXTENSION IF NOT EXISTS "pgcrypto";


-- ============================================================
-- 2. USERS
-- ============================================================

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(120) NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- 3. BOARDS
-- ============================================================

CREATE TABLE IF NOT EXISTS boards (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',

    owner_id UUID REFERENCES users(id) ON DELETE SET NULL,

    is_public BOOLEAN NOT NULL DEFAULT TRUE,
    theme_color VARCHAR(20) NOT NULL DEFAULT '#4f46e5',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- 4. BOARD MEMBERS
-- ============================================================

CREATE TABLE IF NOT EXISTS board_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    board_id UUID NOT NULL
        REFERENCES boards(id) ON DELETE CASCADE,

    user_id UUID NOT NULL
        REFERENCES users(id) ON DELETE CASCADE,

    role VARCHAR(20) NOT NULL
        CHECK (role IN ('viewer', 'member')),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (board_id, user_id)
);


-- ============================================================
-- 5. LISTS
-- ============================================================

CREATE TABLE IF NOT EXISTS lists (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    board_id UUID NOT NULL
        REFERENCES boards(id) ON DELETE CASCADE,

    title VARCHAR(120) NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- 6. CARDS
-- ============================================================

CREATE TABLE IF NOT EXISTS cards (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),

    list_id UUID NOT NULL
        REFERENCES lists(id) ON DELETE CASCADE,

    title VARCHAR(200) NOT NULL,
    description TEXT NOT NULL DEFAULT '',

    position INTEGER NOT NULL DEFAULT 0,

    color VARCHAR(20) NOT NULL DEFAULT '#ffffff',
    label VARCHAR(40) NOT NULL DEFAULT '',
    due_date VARCHAR(20) NOT NULL DEFAULT '',
    image_data TEXT NOT NULL DEFAULT '',

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);


-- ============================================================
-- 7. INDEXES
-- ============================================================

-- Board indexes
CREATE INDEX IF NOT EXISTS idx_boards_public
    ON boards(is_public);

CREATE INDEX IF NOT EXISTS idx_boards_owner
    ON boards(owner_id);

-- List indexes
CREATE INDEX IF NOT EXISTS idx_lists_board_position
    ON lists(board_id, position);

-- Card indexes
CREATE INDEX IF NOT EXISTS idx_cards_list_position
    ON cards(list_id, position);

-- Board member indexes
CREATE INDEX IF NOT EXISTS idx_board_members_user
    ON board_members(user_id);

CREATE INDEX IF NOT EXISTS idx_board_members_board
    ON board_members(board_id);
