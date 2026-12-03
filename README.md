# TaskFlow

A Trello-inspired Kanban project management web application built with **Python, Flask, PostgreSQL (Supabase), Psycopg 3, SortableJS, and Gunicorn**, deployed on **Render**.

---

## Features

### 1. Project Boards & Role-Based Access Control
- **Public & Private Boards**: Anyone can browse and search public boards on the Dashboard without logging in.
- **Authentication**: Session-based Sign Up, Log In, and Log Out using Werkzeug password hashing (`generate_password_hash` / `check_password_hash`) and CSRF protection (`Flask-WTF`).
- **Board Settings**: Owners can configure board name, description, **Public / Private** visibility, and **Theme Color**.
- **Member Management**: Owners can invite registered users by email as:
  - `viewer` (read-only access)
  - `member` (full edit access for lists and cards)

### 2. Kanban Workflow & Transactional Drag-and-Drop
- **Lists**: Create, rename, delete, and reorder lists within a board.
- **Cards**: Create, edit, and delete cards within lists.
- **SortableJS + PostgreSQL Transactions**: Dragging cards between lists or reordering within a list uses `SELECT ... FOR UPDATE` row-level locking in PostgreSQL. If the server rejects a move, the frontend automatically reverts the card to its original DOM position.

### 3. Rich Cards
- **Image Attachments**: Upload an image file or paste directly from the clipboard (`Ctrl+V`) inside the card modal (stored as base64 data URLs in PostgreSQL for ephemeral-filesystem compatibility).
- **Card Settings (`⚙ Settings`)**: Customize card background **color**, **label**, and **due date**.

### 4. AI Features (Bring Your Own Groq API Key)
- **Per-User Profile Settings**: Logged-in users can save or clear their own **Groq API Key** (`openai/gpt-oss-120b`) and toggle the **Mini List AI (`✨`)** icon from the top-right profile menu.
- **AI Board Summary**: Summarizes what the board is about, key highlights, and suggested next steps.
- **Mini List AI Summary (`✨`)**: Summarizes a single list using its title, card titles, and descriptions.
- **Floating Board AI Chatbot (`💬 Ask AI`)**: Session-based RAG-style chat widget inside each board that answers questions using the board's lists, card titles, and descriptions as context.
- **Board Meta Data**: Always-available rule-based overview showing list card counts, labeled cards, due dates, and board insights without requiring an API key.

---

## Tech Stack

- **Backend**: Python, Flask, Flask-WTF (CSRF), Werkzeug Security
- **Database**: PostgreSQL (Supabase) with Psycopg 3 (`psycopg_pool`)
- **Frontend**: HTML5, CSS3, Vanilla JavaScript, SortableJS
- **AI Integration**: Groq Chat Completions API (`openai/gpt-oss-120b`)
- **Deployment**: Gunicorn on Render

---

## Project Structure

```text
TaskFlow/
├── app.py                              # Flask app factory, routes, auth, RBAC, AI endpoints
├── database_connectivity.py            # Psycopg 3 pool & all parameterized SQL queries
├── config.py                           # Environment configuration
├── requirements.txt                    # Python dependencies
├── Procfile                            # Gunicorn production start command
├── .env.example                        # Environment variable template
├── .gitignore
├── migrations/
│   ├── 001_initial_schema.sql          # boards, lists, cards tables + indexes
│   ├── 002_auth_and_enhancements.sql   # users, board_members, card colors/labels/images
│   └── 003_user_ai_settings.sql        # per-user groq_api_key & show_list_ai toggle
├── templates/
│   ├── base.html                       # Navbar, auth modal, profile settings modal, toasts
│   ├── index.html                      # Landing page
│   ├── dashboard.html                  # Board search, grid, create/settings modal
│   └── board.html                      # Kanban board, card/list modals, AI modal, chatbot
├── static/
│   ├── css/style.css                   # Custom responsive SaaS styling
│   └── js/
│       ├── dashboard.js                # Search, board CRUD, member management
│       └── board.js                    # SortableJS, card settings/images, AI & chatbot
└── tests/
    └── test_app.py                     # Pytest suite
```

---

## API Reference

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `POST` | `/api/auth/signup` | Create a new user account |
| `POST` | `/api/auth/login` | Log in and start a session |
| `POST` | `/api/auth/logout` | Log out |
| `PATCH` | `/api/auth/settings` | Save/clear Groq API key & list AI toggle |
| `GET` | `/api/boards?q=` | List/search visible boards |
| `POST` | `/api/boards` | Create a board (auth required) |
| `PATCH` | `/api/boards/<board_id>` | Update board settings (owner only) |
| `DELETE` | `/api/boards/<board_id>` | Delete a board (owner only) |
| `GET/POST/DELETE` | `/api/boards/<board_id>/members` | Manage board members (owner only) |
| `POST/PATCH/DELETE` | `/api/lists/...` | Create, rename, delete, or reorder lists |
| `POST/PATCH/DELETE` | `/api/cards/...` | Create, edit, or delete cards |
| `POST` | `/api/cards/<card_id>/move` | Transactionally move a card |
| `POST` | `/api/boards/<board_id>/metadata` | Rule-based board metadata overview |
| `POST` | `/api/boards/<board_id>/ai-summary` | Groq AI board summary |
| `POST` | `/api/lists/<list_id>/ai-summary` | Groq AI list summary |
| `POST` | `/api/boards/<board_id>/chat` | Board-context AI chatbot |

---

## Local Setup

1. **Clone the repository**:
   ```bash
   git clone https://github.com/<your-username>/TaskFlow.git
   cd TaskFlow
   ```
2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
3. **Run SQL migrations** in your Supabase SQL Editor in order:
   - `migrations/001_initial_schema.sql`
   - `migrations/002_auth_and_enhancements.sql`
   - `migrations/003_user_ai_settings.sql`
4. **Configure `.env`** (copy from `.env.example`):
   ```env
   SECRET_KEY=<generated-random-hex>
   FLASK_ENV=development
   DATABASE_URL=postgresql://postgres.<ref>:<url-encoded-password>@aws-0-<region>.pooler.supabase.com:6543/postgres?sslmode=require
   ```
5. **Run the app**:
   ```bash
   python app.py
   ```

---

## Testing

```bash
python -m pytest -v
```

---

## Deployment (Render)

1. Push the repository to GitHub.
2. Create a **New Web Service** on Render connected to the repo.
3. Set **Build Command**: `pip install -r requirements.txt`
4. Set **Start Command**: `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 120`
5. Add Environment Variables: `SECRET_KEY`, `DATABASE_URL`, `FLASK_ENV=production`.
