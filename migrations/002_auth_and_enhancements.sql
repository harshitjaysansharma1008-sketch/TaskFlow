-- TaskFlow Migration 002: Users, Board Visibility/Settings, Members, and Card Enhancements
-- Run this in your Supabase SQL Editor.

CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email VARCHAR(255) UNIQUE NOT NULL,
    name VARCHAR(120) NOT NULL DEFAULT '',
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE boards
    ADD COLUMN IF NOT EXISTS owner_id UUID REFERENCES users(id) ON DELETE SET NULL,
    ADD COLUMN IF NOT EXISTS is_public BOOLEAN NOT NULL DEFAULT TRUE,
    ADD COLUMN IF NOT EXISTS theme_color VARCHAR(20) NOT NULL DEFAULT '#4f46e5';

CREATE TABLE IF NOT EXISTS board_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    board_id UUID NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role VARCHAR(20) NOT NULL CHECK (role IN ('viewer', 'member')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (board_id, user_id)
);

ALTER TABLE cards
    ADD COLUMN IF NOT EXISTS color VARCHAR(20) NOT NULL DEFAULT '#ffffff',
    ADD COLUMN IF NOT EXISTS label VARCHAR(40) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS due_date VARCHAR(20) NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS image_data TEXT NOT NULL DEFAULT '';

CREATE INDEX IF NOT EXISTS idx_boards_public ON boards(is_public);
CREATE INDEX IF NOT EXISTS idx_boards_owner ON boards(owner_id);
CREATE INDEX IF NOT EXISTS idx_board_members_user ON board_members(user_id);
CREATE INDEX IF NOT EXISTS idx_board_members_board ON board_members(board_id);
