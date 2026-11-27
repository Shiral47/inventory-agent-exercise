"""Model-free checkpoint restart test using only an explicit disposable TEST_DATABASE_URL."""

from __future__ import annotations

import uuid
import unittest
import os
from urllib.parse import urlparse


def isolated_test_url() -> str:
    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        raise unittest.SkipTest("set RUN_POSTGRES_INTEGRATION=1 to opt in")
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        raise RuntimeError("RUN_POSTGRES_INTEGRATION=1 requires explicit TEST_DATABASE_URL")
    parsed = urlparse(url)
    database = parsed.path.lstrip("/").lower()
    if parsed.scheme not in {"postgres", "postgresql"} or not any(x in database for x in ("test", "ci", "disposable")):
        raise RuntimeError("Use an explicitly named disposable PostgreSQL TEST_DATABASE_URL")
    app_url = os.getenv("SUPABASE_DB_URI")
    if app_url and url == app_url:
        raise RuntimeError("TEST_DATABASE_URL must not equal the application database URI")
    return url


class CheckpointReconnectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = isolated_test_url()
        try:
            import psycopg
            from langchain_core.messages import AIMessage
            from langchain_core.tools import StructuredTool
            from langgraph.checkpoint.postgres import PostgresSaver
        except ImportError as exc:
            raise RuntimeError("Install pinned agent and test packages for checkpoint integration tests") from exc
        cls.psycopg = psycopg
        cls.AIMessage = AIMessage
        cls.StructuredTool = StructuredTool
        cls.PostgresSaver = PostgresSaver

    def test_thread_restores_after_database_reconnect_without_model(self):
        from inventory_agent.stage3 import build_inventory_graph

        thread_id = f"reconnect-test-{uuid.uuid4()}"
        tools = [self.StructuredTool.from_function(
            func=(lambda: {"ok": True}), name=f"tool_{i}", description="Unused test tool.",
        ) for i in range(13)]

        class ScriptedModel:
            def __init__(self, verify_text):
                self.verify_text = verify_text

            def bind_tools(self, _tools, **_kwargs):
                return self

            def invoke(self, messages):
                joined = " ".join(str(message.content) for message in messages)
                if self.verify_text in joined:
                    return self_outer.AIMessage(content="Restored prior conversation.")
                return self_outer.AIMessage(content="Saved initial conversation.")

        self_outer = self
        with self.psycopg.connect(self.url, options="-c search_path=inventory_checkpoints,public") as conn:
            version = conn.execute("select max(v) from inventory_checkpoints.checkpoint_migrations").fetchone()[0]
            self.assertEqual(version, 9, "apply the frozen checkpoint migration before this test")
            first_graph = build_inventory_graph(
                ScriptedModel("nothing-to-match"), tools, self.PostgresSaver(conn)
            )
            first_graph.invoke(
                {"messages": [("user", "persist-this-integration-message")]},
                {"configurable": {"thread_id": thread_id}, "recursion_limit": 30},
            )

        try:
            with self.psycopg.connect(self.url, options="-c search_path=inventory_checkpoints,public") as conn:
                second_graph = build_inventory_graph(
                    ScriptedModel("persist-this-integration-message"), tools, self.PostgresSaver(conn)
                )
                result = second_graph.invoke(
                    {"messages": [("user", "continue-after-reconnect")]},
                    {"configurable": {"thread_id": thread_id}, "recursion_limit": 30},
                )
                self.assertEqual(result["messages"][-1].content, "Restored prior conversation.")
        finally:
            with self.psycopg.connect(self.url, options="-c search_path=inventory_checkpoints,public") as conn:
                conn.execute("delete from inventory_checkpoints.checkpoint_writes where thread_id=%s", (thread_id,))
                conn.execute("delete from inventory_checkpoints.checkpoint_blobs where thread_id=%s", (thread_id,))
                conn.execute("delete from inventory_checkpoints.checkpoints where thread_id=%s", (thread_id,))


if __name__ == "__main__":
    unittest.main()
