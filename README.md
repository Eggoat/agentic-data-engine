# Agentic AI Session Studio (ClickHouse + LLM demo)

This is a minimal end-to-end project that shows how to use **ClickHouse** with an
**agentic AI / LLM application**.

It includes:

- ✅ FastAPI backend with:
  - `/api/chat` – chat with an LLM agent
  - Automatic logging of every message (user + assistant) into ClickHouse
  - Simple analytics endpoints for sessions and message stats
- ✅ Vanilla HTML/JS frontend (no build step) served by FastAPI
- ✅ One ClickHouse table: `agent_events` to store all interactions

You can:
- Chat with the LLM via the browser
- See the list of sessions
- Reload a previous session from ClickHouse
- Inspect how agent telemetry is stored

## 1. Prerequisites

- Python 3.10+
- A running ClickHouse server (local Docker or native install)

Example (Docker):

```bash
docker run -d --name ch       -p 8123:8123 -p 9000:9000       clickhouse/clickhouse-server:latest
```

## 2. Setup

```bash
cd agentic-clickhouse-agentstudio

# 1) Create virtualenv (optional but recommended)
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# 2) Install dependencies
pip install -r requirements.txt

# 3) Create .env
cp .env.example .env
# edit .env and put your real OPENAI_API_KEY and ClickHouse creds
```

## 3. Run the backend (serves API + frontend)

```bash
uvicorn backend.main:app --reload
```

Then open: http://localhost:8000 in your browser.

The app will:

- Ensure the ClickHouse database and `agent_events` table exist
- Serve the frontend from `/`
- Handle chat via `/api/chat`
- Expose analytics via `/api/sessions` and `/api/session/{id}`

## 4. ClickHouse schema

On startup the backend runs:

```sql
CREATE DATABASE IF NOT EXISTS agentic_ai;

CREATE TABLE IF NOT EXISTS agentic_ai.agent_events (
    event_time      DateTime DEFAULT now(),
    session_id      String,
    role            String,          -- "user" or "assistant"
    message         String,
    model           String,
    tokens          Int32,
    latency_ms      Int32,
    meta            JSON
) ENGINE = MergeTree()
ORDER BY (session_id, event_time);
```

## 5. Main flow

- Frontend sends `POST /api/chat` with:
  ```json
  {
    "session_id": "auto-or-user-provided",
    "message": "Hello agent!"
  }
  ```
- Backend:
  - Calls OpenAI chat completions API
  - Logs both user and assistant messages into ClickHouse
  - Returns the assistant reply + updated conversation

## 6. Notes

- This is deliberately simple so you can extend it:
  - Add tools (e.g., web search, database lookup) and log each tool call as rows
  - Add evaluations / RAG chunks stored per session
  - Add Grafana dashboards directly on top of ClickHouse

## 7. Quick test without frontend

```bash
curl -X POST http://localhost:8000/api/chat \
  -H "Content-Type: application/json" \
  -d '{"session_id":"test-1","message":"Hello! Who are you?"}'
```

You should see a JSON response with the assistant reply. Then you can
inspect ClickHouse:

```bash
clickhouse-client -q "SELECT * FROM agentic_ai.agent_events LIMIT 10 FORMAT Vertical"
```
