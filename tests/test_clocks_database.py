"""The same rule about two clocks (test_clocks.py), with the ledger in PostgreSQL. While it waits, PostgreSQL itself has nothing open from the app."""

from __future__ import annotations

import contextlib
import unittest

from tests import test_batch_database, test_clocks


class InPostgres(test_clocks.Rule, test_batch_database.InTheDatabase):
    def test_no_transaction_is_open_while_it_waits(self):
        found = []

        def look():
            with contextlib.closing(self.server.admin(self.access.database)) as conn:
                found.append(conn.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() AND pid <> pg_backend_pid() AND xact_start IS NOT NULL").fetchone()[0])
                found.append(conn.execute("SELECT count(*) FROM pg_locks WHERE pid <> pg_backend_pid() AND database = (SELECT oid FROM pg_database WHERE datname = current_database())").fetchone()[0])
        for how in self.HOW:
            with self.subTest(how):
                found.clear()
                self.meanwhile(how, look, self.done(how))
                self.assertEqual(found, [0, 0])


for _name in [n for n in dir(test_batch_database.InTheDatabase) if n.startswith("test_")]:
    setattr(InPostgres, _name, None)                         # they run in their own module

if __name__ == "__main__":
    unittest.main()
