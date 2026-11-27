"""Safety guard for opt-in PostgreSQL integration tests."""
import os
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
        self.assertNotEqual(uri, os.getenv("SUPABASE_DB_URI"), "Refusing application database URI")

    @unittest.skipUnless(os.getenv("RUN_POSTGRES_INTEGRATION") == "1", "opt-in integration test")
    def test_inventory_migration_is_installed(self):
        if psycopg is None:
            self.fail("Install psycopg to run PostgreSQL integration tests")
        uri = os.environ["TEST_DATABASE_URL"]
        with psycopg.connect(uri, connect_timeout=5) as conn:
            row = conn.execute("select to_regclass('inventory.items'), to_regprocedure('inventory.create_purchase_order(bigint,jsonb,numeric,timestamptz)')").fetchone()
        self.assertEqual(row[0], "inventory.items")
        self.assertIsNotNone(row[1], "Apply the exercise inventory migration before integration tests")


if __name__ == "__main__":
    unittest.main()
