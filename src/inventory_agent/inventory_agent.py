"""Shared LangGraph agent runtime used by the notebook and Gradio UI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from .config import create_supabase_client, load_secret
from .service import InventoryService
from .stage3 import build_inventory_graph, validate_tool_calling
from .tools import create_model_tools


@dataclass
class AgentRuntime:
    client: Any
    db_conn: Any
    checkpointer: Any
    model: Any
    tools: list[Any]
    graph: Any
    service: InventoryService


def new_thread_id() -> str:
    """Create a fresh LangGraph checkpoint thread identifier."""
    return str(uuid4())


def turn_config(thread_id: str) -> dict[str, Any]:
    """Return the same recursion-limited checkpoint config for every surface."""
    if not isinstance(thread_id, str) or not thread_id.strip() or len(thread_id) > 128:
        raise ValueError("thread_id must be a non-empty string of at most 128 characters")
    return {"configurable": {"thread_id": thread_id}, "recursion_limit": 30}


def run_turn(runtime: AgentRuntime, prompt: str, thread_id: str) -> dict[str, Any]:
    """Run one user turn on the shared graph and durable checkpointer."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError("prompt must not be empty")
    return runtime.graph.invoke({"messages": [("user", prompt)]}, turn_config(thread_id))


def restore_messages(runtime: AgentRuntime, thread_id: str) -> list[Any]:
    """Restore checkpointed LangChain messages, or an empty list for a new thread."""
    state = runtime.graph.get_state(turn_config(thread_id))
    values = getattr(state, "values", {}) or {}
    return list(values.get("messages", []))


def _database_uri() -> tuple[str, str]:
    uri = load_secret("SUPABASE_DB_URI")
    parsed = urlparse(uri)
    sslmode = parse_qs(parsed.query).get("sslmode", [None])[0]
    if parsed.scheme not in ("postgres", "postgresql") or parsed.port != 5432:
        raise RuntimeError("SUPABASE_DB_URI must be a PostgreSQL session-pooler URL on port 5432")
    if sslmode is not None and sslmode not in ("require", "verify-ca", "verify-full"):
        raise RuntimeError("SUPABASE_DB_URI must use SSL")
    return uri, sslmode or "require"


def open_agent() -> AgentRuntime:
    """Open the existing Supabase/checkpoint/model stack from runtime secrets."""
    from langchain_openai import ChatOpenAI
    from langgraph.checkpoint.postgres import PostgresSaver
    from psycopg import connect

    model_name = load_secret("OPENAI_MODEL")
    api_key = load_secret("OPENAI_API_KEY")
    database_uri, sslmode = _database_uri()
    client = create_supabase_client()
    db_conn = connect(
        database_uri, connect_timeout=15, sslmode=sslmode,
        options="-c search_path=inventory_checkpoints,public",
    )
    try:
        db_conn.autocommit = True
        with db_conn.cursor() as cursor:
            cursor.execute("select max(v) from inventory_checkpoints.checkpoint_migrations")
            version = cursor.fetchone()[0]
            if version != 9:
                raise RuntimeError(
                    f"Checkpoint schema version mismatch: expected 9, found {version!r}"
                )
            cursor.execute(
                "select table_name from information_schema.tables "
                "where table_schema='inventory_checkpoints' and table_name in "
                "('checkpoints','checkpoint_blobs','checkpoint_writes','checkpoint_migrations')"
            )
            tables = {row[0] for row in cursor.fetchall()}
            if tables != {"checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"}:
                raise RuntimeError("Required inventory_checkpoints tables are missing")
        checkpointer = PostgresSaver(db_conn)
        service = InventoryService(client)
        tools = create_model_tools(service)
        model = ChatOpenAI(
            model=model_name, api_key=api_key, use_responses_api=True,
            timeout=30, max_retries=2,
        )
        validate_tool_calling(model, tools)
        graph = build_inventory_graph(model, tools, checkpointer=checkpointer)
        return AgentRuntime(client, db_conn, checkpointer, model, tools, graph, service)
    except Exception:
        db_conn.close()
        raise
