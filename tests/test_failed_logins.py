# tests/test_failed_logins.py checks the failed_logins table in schema.sql (milestone 4 rate limiting).
# The lockout itself (5 failures in 15 minutes) is tested with the login page. These tests check that
# the table records failures safely and can never be edited to undo a lockout.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# sqlite3 is Python's built-in database library (the same one the website uses).
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# pathlib finds schema.sql no matter which folder the tests are run from.
from pathlib import Path

# schema.sql lives one folder up from this file (tests/ -> project folder).
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# Reusable SQL. The ? marks are placeholders that sqlite3 fills in safely.
INSERT_FAILURE = "INSERT INTO failed_logins (email) VALUES (?)"
INSERT_FAILURE_AT = "INSERT INTO failed_logins (email, created_at, updated_at) VALUES (?, ?, ?)"

# The count the login page will run: one email's failures newer than a cutoff time.
COUNT_RECENT = "SELECT count(*) FROM failed_logins WHERE email = ? AND created_at > ?"


class TestFailedLogins(unittest.TestCase):

    def setUp(self):
        # A brand-new in-memory database for each test, built from the real schema.
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())

    def tearDown(self):
        self.db.close()

    def value(self, sql, params=()):
        """Run a query and return the first column of the first row."""
        return self.db.execute(sql, params).fetchone()[0]

    def assertRejected(self, sql, params=()):
        """The database must refuse this statement."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def test_failure_is_recorded_with_a_utc_time(self):
        self.db.execute(INSERT_FAILURE, ("maya@x.edu",))
        created_at = self.value("SELECT created_at FROM failed_logins")
        self.assertRegex(created_at, r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_email_with_no_account_is_still_recorded(self):
        # No foreign key on purpose: the lockout must work the same for emails that have no account.
        self.db.execute(INSERT_FAILURE, ("nobody-has-this@x.edu",))
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 1)

    def test_odd_but_harmless_text_is_recorded(self):
        # Whatever was typed is recorded, even if it is not a real email shape (it is never shown anywhere).
        for typed in ["notanemail", "a", "' OR 1=1 --", "<script>", "=cmd()", "josé@x.edu"]:
            with self.subTest(typed=typed):
                self.db.execute(INSERT_FAILURE, (typed,))
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 6)

    def test_dangerous_or_huge_text_is_rejected(self):
        for bad in ["", "a\x00b", "a\nb", "a\rb", "a\tb", "x" * 255, None]:
            with self.subTest(email=repr(bad)):
                self.assertRejected(INSERT_FAILURE, (bad,))

    def test_email_at_the_length_limit_is_fine(self):
        self.db.execute(INSERT_FAILURE, ("x" * 254,))
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 1)

    def test_bad_times_are_rejected(self):
        for bad in ["yesterday", "2026-12-01 10:00:00", "2026-13-01T00:00:00Z", ""]:
            with self.subTest(time=bad):
                self.assertRejected(INSERT_FAILURE_AT, ("a@x.edu", bad, bad))

    def test_failures_can_never_be_edited(self):
        # Changing a time or an email would quietly undo a lockout.
        self.db.execute(INSERT_FAILURE, ("maya@x.edu",))
        self.assertRejected("UPDATE failed_logins SET created_at = '2000-01-01T00:00:00Z'")
        self.assertRejected("UPDATE failed_logins SET email = 'other@x.edu'")

    def test_failures_are_never_deleted(self):
        self.db.execute(INSERT_FAILURE, ("maya@x.edu",))
        self.assertRejected("DELETE FROM failed_logins")

    def test_counting_only_sees_recent_failures_for_that_email(self):
        # UTC times in this exact format sort correctly as plain text (year first, then month, and so on),
        # so "created_at > cutoff" works with a simple text comparison.
        rows = [
            ("maya@x.edu", "2026-12-01T09:44:59Z"),  # older than the cutoff: not counted
            ("maya@x.edu", "2026-12-01T09:45:00Z"),  # exactly at the cutoff: not counted (> not >=)
            ("maya@x.edu", "2026-12-01T09:45:01Z"),  # counted
            ("maya@x.edu", "2026-12-01T09:59:59Z"),  # counted
            ("noah@x.edu", "2026-12-01T09:50:00Z"),  # a different email: not counted
        ]
        for email, when in rows:
            self.db.execute(INSERT_FAILURE_AT, (email, when, when))
        self.assertEqual(self.value(COUNT_RECENT, ("maya@x.edu", "2026-12-01T09:45:00Z")), 2)

    def test_counting_ignores_capital_letters(self):
        # Emails are normalized in Python first, and COLLATE NOCASE is a second layer for A to Z.
        self.db.execute(INSERT_FAILURE_AT, ("maya@x.edu", "2026-12-01T10:00:00Z", "2026-12-01T10:00:00Z"))
        self.assertEqual(self.value(COUNT_RECENT, ("MAYA@X.EDU", "2026-12-01T09:45:00Z")), 1)

    def test_counting_uses_the_index(self):
        # EXPLAIN QUERY PLAN shows how SQLite will run a query. It must use the index,
        # not read the whole table, because this check runs on every login.
        plan = " ".join(str(row) for row in self.db.execute("EXPLAIN QUERY PLAN " + COUNT_RECENT, ("a@x.edu", "x")))
        self.assertIn("failed_logins_by_email_and_time", plan)


if __name__ == "__main__":
    unittest.main()
