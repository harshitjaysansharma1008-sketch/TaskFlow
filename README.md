# TaskFlow

A Trello-inspired Kanban project management web application built with **Python, Flask, PostgreSQL (Supabase), Psycopg 3, SortableJS, and Gunicorn**, deployed on **Render**.

## Features

- **Public & Private Boards**: Anyone can browse and search public boards. Creating boards requires an account (session-based auth with hashed passwords).
- **Role-Based Access Control**: Board owners can set boards to Public or Private, customize theme colors, and invite users by email as `viewer` (read-only) or `member` (edit rights).
- **Kanban Workflow**: Create, rename, delete, and reorder lists; create, edit, and delete cards.
- **Transactional Drag & Drop**: Powered by SortableJS with PostgreSQL row-level locking (`FOR UPDATE`) and automatic frontend rollback on failure.
- **Rich Cards**: Card color swatches, labels, due dates, and image attachments (upload or `Ctrl+V` clipboard paste).
- **AI Board Summary**: Generates progress percentage, completed/in-progress/pending breakdown, bottleneck detection, and suggested priorities (uses Gemini API if `GEMINI_API_KEY` is set, with a built-in rule-based fallback).

## Tech Stack

- **Backend**: Python, Flask, Flask-WTF (CSRF), Werkzeug Security
- **Database**: PostgreSQL (Supabase) with Psycopg 3 (`psycopg_pool`)
- **Frontend**: HTML5, CSS3, Vanilla JavaScript, SortableJS
- **Deployment**: Gunicorn on Render

## Local Setup

1. Clone the repository and enter the directory:
   ```bash
   git clone https://github.com/<your-username>/TaskFlow.git
   cd TaskFlow
   ```
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Run the SQL migrations in your Supabase SQL Editor:
   - `migrations/001_initial_schema.sql`
   - `migrations/002_auth_and_enhancements.sql`
4. Create `.env` from `.env.example` and fill in `SECRET_KEY` and `DATABASE_URL`.
5. Start the app:
   ```bash
   python app.py
   ```

## Testing

```bash
python -m pytest -v
```
