# Dessert Groove

Storefront and owner workspace for Dessert Groove. The public Next.js site keeps its existing design; catalogue, orders, approvals, and assistant data come from a FastAPI + SQLAlchemy backend.

## What is included

- Live public catalogue served from SQLite instead of the hardcoded menu, with the static menu kept as an offline fallback.
- Owner login at `/admin/login` using an opaque HttpOnly session cookie and Argon2 password hashing.
- Admin dashboard, editable product grid, order management, payments, and agent approval inbox.
- Order agent that turns pasted WhatsApp messages into **pending proposals**. Only the owner can approve a proposal into a confirmed order.
- Optional Gemini tool-calling integration. Without `GEMINI_API_KEY`, a deterministic parser still creates reviewable proposals.
- Business summary and grounded marketing draft agents with no invented revenue or prices.

## Run locally

### 1. Backend

```powershell
cd backend
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item ..\.env.example ..\.env -Force
uvicorn app.main:app --reload --port 8000
```

The database and 63 seeded catalogue products are created automatically on first start. Default owner credentials are read from `.env`:

```text
owner@dessertgroove.local / change-me-now
```

Change `ADMIN_EMAIL`, `ADMIN_PASSWORD`, and `SESSION_SECRET` before deploying.

### 2. Frontend

```powershell
npm install
npm run dev
```

Open <http://localhost:3000>. The Next.js rewrite sends `/backend/*` to the FastAPI server at `BACKEND_URL` (default `http://127.0.0.1:8000`). The owner workspace is at <http://localhost:3000/admin>.

### 3. Tests

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -q
```

## Key environment variables

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | SQLite locally; PostgreSQL in deployment. |
| `BACKEND_URL` | FastAPI origin used by the Next.js server and rewrite. |
| `ADMIN_EMAIL`, `ADMIN_PASSWORD` | Bootstrap owner account. |
| `SESSION_SECRET` | Replace in deployed environments. |
| `GEMINI_API_KEY`, `GEMINI_MODEL` | Optional LLM access for the assistant. |
| `MEDIA_DIR` | Uploaded product images. Served through `/backend/media`. |

## Safety boundaries

- The database is the source of truth; the storefront reads catalogue data from the API.
- Order totals are recalculated server-side from current product prices. Client-sent prices are ignored for catalogue items.
- Custom items require an explicit owner-entered price. The agent never invents one.
- The assistant can only call registered backend tool functions; it never executes SQL.
- Agent-created orders are proposals until an authenticated owner approves them.
- Prices are stored as integer paise and exposed as whole rupees.
