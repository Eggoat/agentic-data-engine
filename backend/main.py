import os
import time
import uuid
from datetime import datetime
from typing import List, Tuple
import re

import pandas as pd
from fastapi import FastAPI, HTTPException, UploadFile, File, Body
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from dotenv import load_dotenv
import openai

from .db import get_ch_client
from .models import (
    ChatRequest,
    ChatResponse,
    Message,
    SessionsResponse,
    SessionInfo,
)

load_dotenv()

app = FastAPI(title="Agentic AI Session Studio")

# ----------------- CORS / STATIC / INDEX ----------------- #

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend")
app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


# ----------------- OPENAI CLIENT ----------------- #

def _get_client():
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set in environment")
    client = openai.OpenAI(api_key=api_key)
    return client


# ----------------- DATA AGENT HELPERS ----------------- #

def is_data_question(text: str) -> bool:
    """
    Use the LLM to decide whether this question should be answered
    using the uploaded_data table, or is just a general chat question.
    """
    client = _get_client()

    prompt = (
        "You are a classifier.\n"
        "The user has a table named 'uploaded_data' with columns: "
        "rank, company, country, annual_revenue_usd_billions.\n\n"
        "Your task: Decide whether the following user question requires "
        "using that table to answer.\n\n"
        "If the question is about companies, ranks, revenue, or countries "
        "in that dataset, answer exactly: DATA\n"
        "If it is a general question (jokes, definitions, programming, etc.), "
        "answer exactly: GENERAL\n\n"
        f"Question: {text}\n"
        "Answer with only one word: DATA or GENERAL."
    )

    resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        messages=[
            {"role": "system", "content": "You classify questions as DATA or GENERAL."},
            {"role": "user", "content": prompt},
        ],
    )

    label = (resp.choices[0].message.content or "").strip().upper()
    return "DATA" in label


def strip_sql_fences(s: str) -> str:
    """
    Remove ```sql ... ``` fences if the model adds them.
    """
    s = s.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*", "", s)
        s = re.sub(r"```$", "", s).strip()
    return s


def generate_sql_for_question(question: str) -> str:
    """
    Ask the LLM to generate a safe SELECT query over one of the uploaded tables,
    using the live schema from uploaded_datasets.
    """
    ch = get_ch_client()

    # Get list of uploaded datasets and their columns
    try:
        meta_res = ch.client.query(
            f"SELECT table_name, original_filename, columns "
            f"FROM {ch.database}.uploaded_datasets "
            f"ORDER BY uploaded_at DESC"
        )
        rows = meta_res.result_rows
    except Exception as e:
        # If metadata table doesn't exist yet, treat as no datasets
        rows = []
    
    if not rows:
        raise RuntimeError("No uploaded datasets are available for querying.")

    # Build schema description text for the LLM
    schema_lines = []
    for table_name, original_filename, cols in rows:
        col_list = ", ".join(cols)
        schema_lines.append(
            f"- Table {table_name} (from file '{original_filename}') "
            f"has columns: {col_list}"
        )

    schema_description = (
        "You have the following tables available in ClickHouse:\n"
        + "\n".join(schema_lines)
        + "\n\nSome columns may contain numbers stored as String. "
          "Use appropriate casts like toInt32() or toFloat64() when comparing or ordering numeric-looking columns."
    )

    client = _get_client()

    prompt = (
        "You are an assistant that generates ONLY ClickHouse SQL SELECT queries.\n"
        "Rules:\n"
        "- Use exactly ONE table in the query, choosing the one that best matches the question.\n"
        "- Use only the columns that exist in that table.\n"
        "- If you compare or sort numeric values stored as text, cast them with toInt32 / toFloat64.\n"
        "- NEVER modify or drop tables. ONLY use SELECT.\n"
        "- ALWAYS include a LIMIT 50 unless the user explicitly asks for all rows.\n"
        "- Output ONLY the SQL query, no explanation, no backticks.\n\n"
        + schema_description +
        f"\n\nUser question: {question}\n\n"
        "Now output the SQL query:"
    )

    resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        messages=[
            {
                "role": "system",
                "content": "You convert natural language questions into safe ClickHouse SQL SELECT queries over existing tables.",
            },
            {"role": "user", "content": prompt},
        ],
    )

    sql = resp.choices[0].message.content or ""
    sql = strip_sql_fences(sql).strip()

    # Extra safety: must SELECT from one of the known tables
    known_tables = [r[0].lower() for r in rows]
    sql_lower = sql.lower()

    if not sql_lower.startswith("select"):
        raise RuntimeError(f"Generated non-SELECT SQL: {sql}")

    if not any(f" {t} " in sql_lower or f" {t}\n" in sql_lower for t in known_tables):
        raise RuntimeError(f"Generated SQL does not reference a known table: {sql}")

    if "limit" not in sql_lower:
        sql += " LIMIT 50"

    return sql

def answer_question_with_data(question: str, ch) -> Tuple[str, str]:
    """
    Natural language -> SQL -> ClickHouse -> natural language answer.
    Returns (final_answer, sql_used).
    """
    sql = generate_sql_for_question(question)

    try:
        result = ch.client.query(sql)
    except Exception as e:
        return (f"Error running SQL: {e}\n\n(While executing SQL: {sql})", sql)

    cols = result.column_names
    rows = result.result_rows

    # Build a small text table
    lines = []
    header = " | ".join(cols)
    sep = "-+-".join("-" * len(c) for c in cols)
    lines.append(header)
    lines.append(sep)
    for r in rows:
        lines.append(" | ".join(str(v) for v in r))

    table_text = "\n".join(lines) if rows else "(no rows returned)"

    # Explain via LLM
    client = _get_client()
    explain_prompt = (
        "You are a data analyst.\n"
        "Given a natural language question and a table of SQL results, "
        "answer the question concisely.\n\n"
        f"Question: {question}\n\n"
        f"Table:\n{table_text}\n\n"
        "Now answer the question in one or two sentences."
    )

    resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        messages=[
            {"role": "system", "content": "You explain query results to the user in plain language."},
            {"role": "user", "content": explain_prompt},
        ],
    )

    final_answer = resp.choices[0].message.content or ""
    return final_answer, sql


# ----------------- CHAT ENDPOINT ----------------- #

@app.post("/api/chat", response_model=ChatResponse)
async def chat(req: ChatRequest) -> ChatResponse:
    ch = get_ch_client()

    session_id = req.session_id or f"sess-{uuid.uuid4().hex[:8]}"
    user_message = req.message.strip()
    if not user_message:
        raise HTTPException(status_code=400, detail="Message cannot be empty")

    now = datetime.utcnow().replace(microsecond=0)

    user_row = {
        "event_time": now,
        "session_id": session_id,
        "role": "user",
        "message": user_message,
        "model": "user",
        "tokens": 0,
        "latency_ms": 0,
        "meta": {"type": "user"},
    }

    # 1) Data-question path (uses uploaded_data table)
    if is_data_question(user_message):
        try:
            answer, sql_used = answer_question_with_data(user_message, ch)
            assistant_reply = answer
            model_used = "data-agent"
            latency_ms = 0
            total_tokens = 0
            meta = {"type": "assistant", "mode": "data", "sql": sql_used}
        except Exception as e:
            assistant_reply = f"Sorry, I could not answer from the data. Error: {e}"
            model_used = "data-agent"
            latency_ms = 0
            total_tokens = 0
            meta = {"type": "assistant", "mode": "data_error"}

        assistant_row = {
            "event_time": now,
            "session_id": session_id,
            "role": "assistant",
            "message": assistant_reply,
            "model": model_used,
            "tokens": total_tokens,
            "latency_ms": latency_ms,
            "meta": meta,
        }

        ch.insert_events([user_row, assistant_row])

        updated_events = ch.get_session_events(session_id)
        messages = [
            Message(
                role=e["role"],
                content=e["message"],
                event_time=e["event_time"].isoformat(),
            )
            for e in updated_events
        ]
        return ChatResponse(session_id=session_id, messages=messages)

    # 2) Normal LLM chat path
    events = ch.get_session_events(session_id)
    history: List[dict] = [
        {"role": e["role"], "content": e["message"]} for e in events
    ]
    history.append({"role": "user", "content": user_message})

    client = _get_client()
    start = time.perf_counter()
    try:
        resp = client.chat.completions.create(
            model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
            messages=history,
        )
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(e))

    latency_ms = int((time.perf_counter() - start) * 1000)
    choice = resp.choices[0]
    assistant_reply = choice.message.content or ""
    model_used = resp.model or os.getenv("OPENAI_MODEL", "gpt-4.1-mini")
    usage = resp.usage
    total_tokens = getattr(usage, "total_tokens", 0) if usage else 0

    assistant_row = {
        "event_time": now,
        "session_id": session_id,
        "role": "assistant",
        "message": assistant_reply,
        "model": model_used,
        "tokens": total_tokens,
        "latency_ms": latency_ms,
        "meta": {"type": "assistant", "mode": "llm"},
    }

    ch.insert_events([user_row, assistant_row])

    updated_events = ch.get_session_events(session_id)
    messages = [
        Message(
            role=e["role"],
            content=e["message"],
            event_time=e["event_time"].isoformat(),
        )
        for e in updated_events
    ]
    return ChatResponse(session_id=session_id, messages=messages)


# ----------------- SESSIONS ENDPOINTS (FIX 404) ----------------- #

@app.get("/api/sessions", response_model=SessionsResponse)
async def list_sessions() -> SessionsResponse:
    ch = get_ch_client()
    sessions_raw = ch.list_sessions(limit=50)

    sessions = [
        SessionInfo(
            session_id=s["session_id"],
            first_event=str(s["first_event"]),
            last_event=str(s["last_event"]),
            message_count=s["message_count"],
        )
        for s in sessions_raw
    ]
    return SessionsResponse(sessions=sessions)


@app.get("/api/session/{session_id}", response_model=ChatResponse)
async def get_session(session_id: str) -> ChatResponse:
    ch = get_ch_client()
    events = ch.get_session_events(session_id)
    if not events:
        raise HTTPException(status_code=404, detail="Session not found")

    messages = [
        Message(
            role=e["role"],
            content=e["message"],
            event_time=e["event_time"].isoformat(),
        )
        for e in events
    ]
    return ChatResponse(session_id=session_id, messages=messages)


# ----------------- CSV UPLOAD & UTILITIES ----------------- #

@app.post("/api/upload")
async def upload_csv(file: UploadFile = File(...)):
    import re, os

    try:
        df = pd.read_csv(file.file)

        if df.empty:
            return {"error": "CSV is empty"}

        ch = get_ch_client()

        # --- 🔧 Derive table name from filename ---
        filename = file.filename or "uploaded"
        base_name, _ = os.path.splitext(filename)
        table_name = base_name.lower()
        table_name = re.sub(r"[^a-z0-9_]", "_", table_name)  # only a-z0-9_
        table_name = table_name.strip("_")
        if not table_name:
            table_name = "tbl_" + uuid.uuid4().hex[:8]
        if table_name[0].isdigit():
            table_name = "t_" + table_name  # avoid leading digit

        # --- 🧹 Clean column names ---
        sanitized = []
        rename_map = {}
        for col in df.columns:
            clean = (
                col.lower()
                .replace(" ", "_")
                .replace("(", "")
                .replace(")", "")
                .replace("/", "_")
                .replace("-", "_")
            )
            rename_map[col] = clean
            sanitized.append(clean)

        df = df.rename(columns=rename_map)

        # --- 🧱 (Re)create table for THIS CSV only ---
        # If you want "append on reupload" instead of overwrite, remove the DROP.
        ch.client.command(f"DROP TABLE IF EXISTS {table_name}")

        columns_sql = ",\n".join([f"{col} String" for col in sanitized])

        ch.client.command(f"""
            CREATE TABLE {table_name} (
                {columns_sql}
            )
            ENGINE = MergeTree()
            ORDER BY tuple()
        """)

        # --- 🔄 Convert all values to strings ---
        df = df.fillna("").astype(str)

        # --- 📥 Insert as list-of-lists ---
        rows = df[sanitized].values.tolist()

        ch.client.insert(
            table_name,
            rows,
            column_names=sanitized,
        )

        # --- 🗂 ENSURE metadata table exists, then register dataset ---
        db_name = ch.database  # from ClickHouseClient
        ch.client.command(f"""
            CREATE TABLE IF NOT EXISTS {db_name}.uploaded_datasets (
                uploaded_at       DateTime DEFAULT now(),
                table_name        String,
                original_filename String,
                columns           Array(String)
            )
            ENGINE = MergeTree()
            ORDER BY (uploaded_at, table_name)
        """)

        ch.client.insert(
            f"{db_name}.uploaded_datasets",
            [[table_name, filename, sanitized]],
            column_names=["table_name", "original_filename", "columns"],
        )

        return {
            "status": "success",
            "rows": len(rows),
            "table": table_name,
            "columns": sanitized,
        }

    except Exception as e:
        return {"error": str(e)}

@app.post("/api/query_csv")
async def query_csv(payload: dict = Body(...)):
    """
    Utility endpoint: given a 'prompt', generate SQL over uploaded_data via LLM
    and return raw rows + SQL. More low-level than /api/chat.
    """
    prompt = payload.get("prompt", "").strip()
    if not prompt:
        raise HTTPException(status_code=400, detail="prompt is required")

    ch = get_ch_client()

    # Get schema of uploaded_data
    schema_res = ch.client.query("DESCRIBE TABLE uploaded_data")
    schema = schema_res.result_rows
    schema_text_lines = []
    for row in schema:
        # DESCRIBE TABLE returns: name, type, default_type, default_expression
        name, type_, *_ = row
        schema_text_lines.append(f"{name} {type_}")
    schema_text = "\n".join(schema_text_lines)

    client = _get_client()
    sql_resp = client.chat.completions.create(
        model=os.getenv("OPENAI_MODEL", "gpt-4.1-mini"),
        messages=[
            {
                "role": "system",
                "content": "You are an expert data analyst. Generate only a ClickHouse SQL query.",
            },
            {
                "role": "user",
                "content": f"Table schema:\n{schema_text}\n\nUser question: {prompt}",
            },
        ],
    )

    sql = sql_resp.choices[0].message.content.strip()
    sql = strip_sql_fences(sql)

    try:
        result = ch.client.query(sql)
        rows = result.result_rows
        cols = result.column_names
    except Exception as e:
        return {"error": f"SQL failed: {e}", "sql": sql}

    return {"sql": sql, "columns": cols, "rows": rows}


@app.get("/api/csv_page")
async def csv_page(offset: int = 0, limit: int = 100):
    """
    Simple paging endpoint to inspect uploaded_data rows from the UI.
    """
    ch = get_ch_client()
    result = ch.client.query(
        f"SELECT * FROM uploaded_data LIMIT {limit} OFFSET {offset}"
    )
    return {
        "columns": result.column_names,
        "rows": result.result_rows,
    }

@app.delete("/api/session/{session_id}")
async def delete_session(session_id: str):
    """
    Delete all events for a given session_id from ClickHouse.
    """
    ch = get_ch_client()

    # ClickHouse async delete
    ch.client.command(
        f"""
        ALTER TABLE {ch.database}.agent_events
        DELETE WHERE session_id = %(sid)s
        """,
        parameters={"sid": session_id},
    )

    return {"status": "ok", "session_id": session_id}
