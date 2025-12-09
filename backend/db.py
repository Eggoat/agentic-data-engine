import os
from functools import lru_cache
from typing import Any, Dict, List

from clickhouse_connect import get_client


class ClickHouseClient:
    def __init__(self) -> None:
        host = os.getenv("CLICKHOUSE_HOST", "localhost")
        port = int(os.getenv("CLICKHOUSE_PORT", "8123"))
        username = os.getenv("CLICKHOUSE_USERNAME", "default")
        password = os.getenv("CLICKHOUSE_PASSWORD", "") or None
        database = os.getenv("CLICKHOUSE_DATABASE", "agentic_ai")

        self.client = get_client(
            host=host,
            port=port,
            username=username,
            password=password,
            database=database,
        )
        self.database = database
        self._ensure_schema()

    def command(self, sql: str):
        return self.client.command(sql)

    def execute(self, sql: str):
        return self.client.command(sql)


    def _ensure_schema(self) -> None:
        # Create DB and table if not exist
        self.client.command(f"CREATE DATABASE IF NOT EXISTS {self.database}")

        self.client.command(f"""                CREATE TABLE IF NOT EXISTS {self.database}.agent_events (
                event_time      DateTime DEFAULT now(),
                session_id      String,
                role            String,
                message         String,
                model           String,
                tokens          Int32,
                latency_ms      Int32,
                meta            JSON
            ) ENGINE = MergeTree()
            ORDER BY (session_id, event_time)
        """)

    def insert_events(self, rows: List[Dict[str, Any]]) -> None:
        if not rows:
            return
        # Convert dicts to ordered lists
        columns = [
            "event_time",
            "session_id",
            "role",
            "message",
            "model",
            "tokens",
            "latency_ms",
            "meta",
        ]
        data = [[row.get(col) for col in columns] for row in rows]

        self.client.insert(
            f"{self.database}.agent_events",
            data,
            column_names=columns,
        )

        def _ensure_schema(self) -> None:
        # Create DB and table if not exist
            self.client.command(f"CREATE DATABASE IF NOT EXISTS {self.database}")

            self.client.command(f"""
            CREATE TABLE IF NOT EXISTS {self.database}.agent_events (
                event_time      DateTime DEFAULT now(),
                session_id      String,
                role            String,
                message         String,
                model           String,
                tokens          Int32,
                latency_ms      Int32,
                meta            JSON
            ) ENGINE = MergeTree()
            ORDER BY (session_id, event_time)
        """)

        # 🔹 New: registry of uploaded datasets
            self.client.command(f"""
            CREATE TABLE IF NOT EXISTS {self.database}.uploaded_datasets (
                uploaded_at       DateTime DEFAULT now(),
                table_name        String,
                original_filename String,
                columns           Array(String)
            ) ENGINE = MergeTree()
            ORDER BY (uploaded_at, table_name)
        """)


    def list_sessions(self, limit: int = 50) -> List[Dict[str, Any]]:
        query = f"""            SELECT
          session_id,
          min(event_time) AS first_event,
          max(event_time) AS last_event,
          count() AS message_count
        FROM {self.database}.agent_events
        GROUP BY session_id
        ORDER BY last_event DESC
        LIMIT %(limit)s
        """
        result = self.client.query(query, parameters={"limit": limit})
        cols = result.column_names
        return [dict(zip(cols, row)) for row in result.result_rows]

    def get_session_events(self, session_id: str) -> List[Dict[str, Any]]:
        query = f"""            SELECT event_time, session_id, role, message, model, tokens, latency_ms, meta
        FROM {self.database}.agent_events
        WHERE session_id = %(session_id)s
        ORDER BY event_time ASC
        """
        result = self.client.query(query, parameters={"session_id": session_id})
        cols = result.column_names
        return [dict(zip(cols, row)) for row in result.result_rows]


@lru_cache(maxsize=1)
def get_ch_client() -> ClickHouseClient:
    return ClickHouseClient()
