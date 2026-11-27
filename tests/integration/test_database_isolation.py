"""Opt-in checks for the stage-one Supabase inventory schema.

These tests only connect to TEST_DATABASE_URL and require an isolated database.
The order-validation SQL uses an internal PostgreSQL subtransaction that rolls
back every reset, draft, send, clock change, and receipt made during its checks.
"""
import os
from pathlib import Path
import unittest
from urllib.parse import urlparse

try:
    import psycopg
except ImportError:  # Unit-only installs need not include the integration driver.
    psycopg = None


class DatabaseIsolationTests(unittest.TestCase):
    @unittest.skipUnless(os.getenv("RUN_POSTGRES_INTEGRATION") == "1", "opt-in integration test")
    def test_requires_isolated_test_database(self):
        uri = os.getenv("TEST_DATABASE_URL")
        self.assertTrue(uri, "Set TEST_DATABASE_URL to a disposable isolated database")
        parsed = urlparse(uri)
        self.assertIn(parsed.scheme, {"postgres", "postgresql"})
        database = (parsed.path or "").strip("/").lower()
        self.assertTrue(database and ("test" in database or "ci" in database),
                        "Database name must clearly identify an isolated test/CI database")
        app_uri = os.getenv("SUPABASE_DB_URI")
        self.assertNotEqual(uri, app_uri, "Refusing application database URI")
        if app_uri:
            app = urlparse(app_uri)
            self.assertNotEqual(
                (parsed.hostname, parsed.port, parsed.path),
                (app.hostname, app.port, app.path),
                "Refusing to run integration tests against the application database",
            )

    @unittest.skipUnless(os.getenv("RUN_POSTGRES_INTEGRATION") == "1", "opt-in integration test")
    def test_inventory_migration_is_installed(self):
        if psycopg is None:
            self.fail("Install psycopg to run PostgreSQL integration tests")
        uri = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(uri, connect_timeout=5) as conn:
            tables = (
                "suppliers", "products", "supplier_products", "price_breaks", "stock",
                "sku_caps", "demo_scenarios", "demo_state", "sales_history",
                "supplier_messages", "purchase_orders", "po_lines", "agent_decisions",
            )
            missing = [name for name in tables if conn.execute(
                "select to_regclass(%s)", (f"inventory.{name}",)
            ).fetchone()[0] is None]
            self.assertFalse(missing, f"Stage-one tables are missing: {missing}")
            self.assertIsNotNone(conn.execute(
                "select to_regprocedure('public.inventory_create_draft(bigint,jsonb,uuid)')"
            ).fetchone()[0], "Apply the stage-one inventory migration first")
            self.assertIsNotNone(conn.execute(
                "select to_regprocedure('public.inventory_reset_demo(text)')"
            ).fetchone()[0], "Stage-one reset function is missing")

    @unittest.skipUnless(os.getenv("RUN_POSTGRES_INTEGRATION") == "1", "opt-in integration test")
    def test_rls_is_enabled_and_forced_for_demo_tables(self):
        if psycopg is None:
            self.fail("Install psycopg to run PostgreSQL integration tests")
        uri = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(uri, connect_timeout=5) as conn:
            rows = conn.execute(
                "select relname, relrowsecurity, relforcerowsecurity "
                "from pg_class c join pg_namespace n on n.oid=c.relnamespace "
                "where n.nspname='inventory' and c.relkind='r'"
            ).fetchall()
            self.assertEqual(len(rows), 13, "Expected all 13 stage-one demo tables")
            self.assertTrue(all(enabled and forced for _, enabled, forced in rows),
                            "Every inventory demo table must enable and force RLS")
            self.assertFalse(conn.execute(
                "select has_table_privilege('anon','inventory.products','select')"
            ).fetchone()[0])
            self.assertFalse(conn.execute(
                "select has_table_privilege('authenticated','inventory.products','select')"
            ).fetchone()[0])
            checkpoint_rows = conn.execute(
                "select relname, relrowsecurity, relforcerowsecurity "
                "from pg_class c join pg_namespace n on n.oid=c.relnamespace "
                "where n.nspname='inventory_checkpoints' and c.relkind='r'"
            ).fetchall()
            self.assertEqual(len(checkpoint_rows), 4, "Expected four PostgresSaver tables")
            self.assertTrue(all(enabled for _, enabled, _ in checkpoint_rows),
                            "Checkpoint tables must enable RLS")
            self.assertFalse(conn.execute(
                "select has_table_privilege('anon','inventory_checkpoints.checkpoints','select')"
            ).fetchone()[0])
            version = conn.execute(
                "select max(v) from inventory_checkpoints.checkpoint_migrations"
            ).fetchone()[0]
            self.assertEqual(version, 8, "Expected frozen checkpoint-postgres 3.2.1 DDL")

            rpc_rows = conn.execute(
                "select p.prosecdef, "
                "has_function_privilege('anon',p.oid,'execute'), "
                "has_function_privilege('authenticated',p.oid,'execute'), "
                "has_function_privilege('service_role',p.oid,'execute') "
                "from pg_proc p join pg_namespace n on n.oid=p.pronamespace "
                "where n.nspname='public' and p.proname in "
                "('inventory_reset_demo','inventory_advance_demo_clock','inventory_create_draft',"
                "'inventory_send_draft','inventory_receive_due_orders','inventory_record_agent_decision')"
            ).fetchall()
            self.assertEqual(len(rpc_rows), 6, "Expected six narrow inventory RPCs")
            self.assertTrue(all(not definer and not anon and not authenticated and service
                                for definer, anon, authenticated, service in rpc_rows),
                            "RPCs must be security-invoker and executable only by service_role")

    @unittest.skipUnless(os.getenv("RUN_POSTGRES_INTEGRATION") == "1", "opt-in integration test")
    def test_fixture_counts_and_rollback_order_validation(self):
        if psycopg is None:
            self.fail("Install psycopg to run PostgreSQL integration tests")
        uri = os.environ["TEST_DATABASE_URL"]
        validation_sql = Path(__file__).resolve().parents[2] / "supabase" / "drafts" / "stage1_validation.sql"
        with psycopg.connect(uri, connect_timeout=5) as conn:
            before = conn.execute(
                "select run_id,scenario_key from inventory.demo_state where singleton"
            ).fetchone()
            counts = conn.execute(
                "select (select count(*) from inventory.suppliers), "
                "(select count(*) from inventory.products), "
                "(select count(*) from inventory.sales_history), "
                "(select count(*) from inventory.supplier_messages)"
            ).fetchone()
            self.assertEqual(counts, (4, 12, 2160, 5))
            conn.execute(validation_sql.read_text(encoding="utf-8"))
            conn.rollback()
            after = conn.execute(
                "select run_id,scenario_key from inventory.demo_state where singleton"
            ).fetchone()
            self.assertEqual(after, before, "Rollback validation must leave demo state unchanged")


if __name__ == "__main__":
    unittest.main()
