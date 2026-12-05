import sqlite3
import unittest

from eon import core
from eon.store import MIGRATIONS, Store
from tests.helpers import StateCase


class TestStore(StateCase):
    def test_schema_version(self):
        self.assertEqual(self.store.schema_version(), MIGRATIONS[-1][0])

    def test_restart_persistence(self):
        self.store.event("test", "hello", {"a": 1})
        self.store.close()
        again = Store(self.dir)
        try:
            n = again.db.execute("SELECT COUNT(*) c FROM events").fetchone()["c"]
            self.assertEqual(n, 1)
            self.assertEqual(again.schema_version(), MIGRATIONS[-1][0])
        finally:
            again.close()
        self.store = Store(self.dir)  # so cleanup has something to close

    def test_migration_checksum_mismatch(self):
        self.store.db.execute("UPDATE meta SET value='bad' WHERE key='migration_1'")
        self.store.db.commit()
        self.store.close()
        with self.assertRaises(core.EonError):
            Store(self.dir)
        self.store = Store.__new__(Store)  # cleanup target
        self.store.db = sqlite3.connect(":memory:")

    def test_audit_chain_ok_then_tamper_detected(self):
        self.store.audit("t", "a", {"x": 1})
        self.store.audit("t", "b", {"x": 2})
        self.assertEqual(self.store.audit_verify(), (True, None))

    def test_audit_tamper_detected(self):
        self.store.audit("t", "a", {"x": 1})
        self.store.audit("t", "b", {"x": 2})
        self.store.db.execute("UPDATE audit SET detail_json='{\"x\": 99}' WHERE id=1")
        self.store.db.commit()
        ok, bad = self.store.audit_verify()
        self.assertFalse(ok)
        self.assertEqual(bad, 1)


if __name__ == "__main__":
    unittest.main()
