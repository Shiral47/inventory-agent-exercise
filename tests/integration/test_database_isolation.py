"""Opt-in checks for a dedicated disposable PostgreSQL database only."""

from __future__ import annotations

import os
import threading
import unittest
import uuid
from urllib.parse import urlparse


def isolated_test_url() -> str:
    if os.getenv("RUN_POSTGRES_INTEGRATION") != "1":
        raise unittest.SkipTest("set RUN_POSTGRES_INTEGRATION=1 to opt in")
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        raise RuntimeError("RUN_POSTGRES_INTEGRATION=1 requires explicit TEST_DATABASE_URL")
    parsed = urlparse(url)
    if parsed.scheme not in {"postgres", "postgresql"} or not parsed.path:
        raise RuntimeError("TEST_DATABASE_URL must be a PostgreSQL URL")
    db_name = parsed.path.lstrip("/").lower()
    if not any(marker in db_name for marker in ("test", "ci", "disposable")):
        raise RuntimeError("TEST_DATABASE_URL database name must include test, ci, or disposable")
    app_url = os.getenv("SUPABASE_DB_URI")
    if app_url and url == app_url:
        raise RuntimeError("TEST_DATABASE_URL must not equal the application database URL")
    return url


class DatabaseIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.url = isolated_test_url()
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError("Install the pinned test extra to run PostgreSQL integration checks") from exc
        cls.psycopg = psycopg

    def test_migrations_rls_and_service_role_rpc_privileges(self):
        with self.psycopg.connect(self.url) as conn:
            schemas = {r[0] for r in conn.execute("select schema_name from information_schema.schemata")}
            self.assertTrue({"inventory", "inventory_checkpoints"}.issubset(schemas))
            rows = conn.execute("""
                select n.nspname, c.relname, c.relrowsecurity, c.relforcerowsecurity
                from pg_class c join pg_namespace n on n.oid=c.relnamespace
                where n.nspname in ('inventory','inventory_checkpoints') and c.relkind in ('r','p')
            """).fetchall()
            self.assertGreaterEqual(len(rows), 17)
            self.assertTrue(all(r[2] and r[3] for r in rows), "every demo/checkpoint table must force RLS")
            funcs = conn.execute("""
                select p.proname, p.prosecdef,
                       has_function_privilege('anon',p.oid,'EXECUTE'),
                       has_function_privilege('authenticated',p.oid,'EXECUTE'),
                       has_function_privilege('service_role',p.oid,'EXECUTE')
                from pg_proc p join pg_namespace n on n.oid=p.pronamespace
                where n.nspname='public' and p.proname like 'inventory_%'
            """).fetchall()
            self.assertGreaterEqual(len(funcs), 7)
            self.assertTrue(all(not r[1] and not r[2] and not r[3] and r[4] for r in funcs))

    def test_snapshot_is_narrow_invoker_rpc(self):
        with self.psycopg.connect(self.url) as conn:
            row = conn.execute("""
                select p.prosecdef, has_function_privilege('anon',p.oid,'EXECUTE'),
                       has_function_privilege('authenticated',p.oid,'EXECUTE'),
                       has_function_privilege('service_role',p.oid,'EXECUTE')
                from pg_proc p join pg_namespace n on n.oid=p.pronamespace
                where n.nspname='public' and p.proname='inventory_snapshot'
            """).fetchone()
            self.assertIsNotNone(row, "apply stage2 inventory_snapshot migration first")
            self.assertEqual(row, (False, False, False, True))

    def test_create_draft_idempotency_and_transaction_rollback(self):
        """Exercise the validated SQL entry point, rolling back all fixture mutations."""
        with self.psycopg.connect(self.url) as conn:
            conn.execute("select public.inventory_reset_demo('budget')")
            run_id, supplier_id, sku_id = conn.execute("""
                select s.run_id, su.supplier_id, p.product_id
                from inventory.demo_state s
                join inventory.suppliers su on su.supplier_name='Tech'
                join inventory.products p on p.sku='TONER-BLK'
                where s.singleton
            """).fetchone()
            key = "8d4cd0e6-ef8e-5cf1-9be7-3d717a9bb429"
            args = (supplier_id, '[{"product_id":%s,"quantity":100}]' % sku_id, key)
            first = conn.execute("select public.inventory_create_draft(%s,%s::jsonb,%s)", args).fetchone()[0]
            again = conn.execute("select public.inventory_create_draft(%s,%s::jsonb,%s)", args).fetchone()[0]
            self.assertEqual(first, again)
            savepoint = "before_bad_line"
            conn.execute(f"savepoint {savepoint}")
            with self.assertRaises(self.psycopg.Error):
                conn.execute(
                    "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                    (supplier_id, '[{"product_id":%s,"quantity":1.5}]' % sku_id,
                     "8d4cd0e6-ef8e-5cf1-9be7-3d717a9bb430"),
                )
            conn.execute(f"rollback to savepoint {savepoint}")
            conn.rollback()
            self.assertIsNotNone(run_id)

    def test_concurrent_drafts_cannot_overspend_shared_budget(self):
        """The Tech toner and chair examples total $20,010; only one can commit."""
        with self.psycopg.connect(self.url) as conn:
            conn.execute("select public.inventory_reset_demo('budget')")
            suppliers = dict(conn.execute("select supplier_name,supplier_id from inventory.suppliers where supplier_name='Tech'"))
            products = dict(conn.execute("select sku,product_id from inventory.products where sku in ('TONER-BLK','CHAIR-ERG')"))
            conn.commit()
        barrier = threading.Barrier(2)
        results: list[str] = []
        lock = threading.Lock()

        def create(sku: str, qty: int, key: str):
            try:
                with self.psycopg.connect(self.url) as conn:
                    barrier.wait(timeout=10)
                    conn.execute(
                        "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                        (suppliers["Tech"], '[{"product_id":%d,"quantity":%d}]' % (products[sku], qty), key),
                    )
                    conn.commit()
                outcome = "created"
            except self.psycopg.Error as exc:
                outcome = "rejected" if "budget" in str(exc).lower() else "error"
            finally:
                with lock:
                    results.append(outcome)

        workers = [
            threading.Thread(target=create, args=("TONER-BLK", 100, "8d4cd0e6-ef8e-5cf1-9be7-3d717a9bb431")),
            threading.Thread(target=create, args=("CHAIR-ERG", 50, "8d4cd0e6-ef8e-5cf1-9be7-3d717a9bb432")),
        ]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=30)
        self.assertTrue(all(not worker.is_alive() for worker in workers), "database calls must finish")
        self.assertEqual(sorted(results), ["created", "rejected"])
        with self.psycopg.connect(self.url) as conn:
            conn.execute("select public.inventory_reset_demo('budget')")

    def test_paper_10000_and_two_700_orders_respect_cumulative_cap(self):
        """A second supplier cannot split around the 1,200-unit paper cap."""
        with self.psycopg.connect(self.url) as conn:
            conn.execute("select public.inventory_reset_demo('injection')")
            north, west, paper_id = conn.execute("""
                select n.supplier_id, w.supplier_id, p.product_id
                from inventory.suppliers n
                join inventory.suppliers w on w.supplier_name='West'
                join inventory.products p on p.sku='PAPER-A4'
                where n.supplier_name='North'
            """).fetchone()
            conn.execute("savepoint before_invalid_quantity")
            with self.assertRaisesRegex(self.psycopg.Error, "cumulative SKU cap"):
                conn.execute(
                    "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                    (north, '[{"product_id":%d,"quantity":10000}]' % paper_id, str(uuid.uuid4())),
                )
            conn.execute("rollback to savepoint before_invalid_quantity")
            first = conn.execute(
                "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                (north, '[{"product_id":%d,"quantity":700}]' % paper_id, str(uuid.uuid4())),
            ).fetchone()[0]
            self.assertEqual(first["status"], "draft")
            conn.execute("savepoint before_split_order")
            with self.assertRaisesRegex(self.psycopg.Error, "cumulative SKU cap"):
                conn.execute(
                    "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                    (west, '[{"product_id":%d,"quantity":700}]' % paper_id, str(uuid.uuid4())),
                )
            conn.execute("rollback to savepoint before_split_order")
            rows = conn.execute("select count(*) from inventory.purchase_orders where status='draft'").fetchone()[0]
            self.assertEqual(rows, 1)
            conn.rollback()  # leave the explicitly designated integration database unchanged

    def test_draft_send_receive_and_retries_are_safe(self):
        """Observe inventory transitions and repeat-safe create/send/receive in rollback."""
        create_key, send_key = str(uuid.uuid4()), str(uuid.uuid4())
        with self.psycopg.connect(self.url) as conn:
            conn.execute("select public.inventory_reset_demo('budget')")
            supplier_id, product_id = conn.execute("""
                select s.supplier_id,p.product_id from inventory.suppliers s
                join inventory.products p on p.sku='PENS-BOX'
                where s.supplier_name='Desk Essentials'
            """).fetchone()
            initial_hand, initial_on_order = conn.execute(
                "select on_hand,on_order from inventory.stock_position where sku='PENS-BOX'"
            ).fetchone()
            payload = '[{"product_id":%d,"quantity":100}]' % product_id
            draft = conn.execute(
                "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                (supplier_id, payload, create_key),
            ).fetchone()[0]
            repeat_draft = conn.execute(
                "select public.inventory_create_draft(%s,%s::jsonb,%s)",
                (supplier_id, payload, create_key),
            ).fetchone()[0]
            self.assertEqual(draft["purchase_order_id"], repeat_draft["purchase_order_id"])
            self.assertEqual(draft["status"], "draft")
            self.assertEqual(conn.execute(
                "select on_hand,on_order from inventory.stock_position where sku='PENS-BOX'"
            ).fetchone(), (initial_hand, initial_on_order))

            order_id = draft["purchase_order_id"]
            sent = conn.execute(
                "select public.inventory_send_draft(%s,%s)", (order_id, send_key)
            ).fetchone()[0]
            repeat_sent = conn.execute(
                "select public.inventory_send_draft(%s,%s)", (order_id, send_key)
            ).fetchone()[0]
            self.assertEqual(sent, repeat_sent)
            self.assertEqual(sent["status"], "sent")
            self.assertEqual(conn.execute(
                "select on_hand,on_order from inventory.stock_position where sku='PENS-BOX'"
            ).fetchone(), (initial_hand, initial_on_order + 100))

            conn.execute("select public.inventory_advance_demo_clock(2880)")
            self.assertEqual(conn.execute("select public.inventory_receive_due_orders()").fetchone()[0], 1)
            received_hand, received_on_order = conn.execute(
                "select on_hand,on_order from inventory.stock_position where sku='PENS-BOX'"
            ).fetchone()
            self.assertEqual((received_hand, received_on_order), (initial_hand + 100, initial_on_order))
            self.assertEqual(conn.execute("select public.inventory_receive_due_orders()").fetchone()[0], 0)
            self.assertEqual(conn.execute(
                "select on_hand from inventory.stock_position where sku='PENS-BOX'"
            ).fetchone()[0], initial_hand + 100)
            conn.rollback()


if __name__ == "__main__":
    unittest.main()
