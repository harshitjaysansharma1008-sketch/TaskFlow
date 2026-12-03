-- TaskFlow Migration 003: Per-user Groq API key and Mini List AI toggle
-- Run this in your Supabase SQL Editor.

ALTER TABLE users
    ADD COLUMN IF NOT EXISTS groq_api_key TEXT NOT NULL DEFAULT '',
    ADD COLUMN IF NOT EXISTS show_list_ai BOOLEAN NOT NULL DEFAULT FALSE;
