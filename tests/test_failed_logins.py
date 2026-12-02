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
# Every failure records which computer (ip) it came from; these tests use one fixed address.
INSERT_FAILURE = "INSERT INTO failed_logins (email, ip) VALUES (?, '203.0.113.7')"
INSERT_FAILURE_AT = "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, '203.0.113.7', ?, ?)"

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


# Times relative to the database's own clock. The delete rule uses the real clock (not a test clock),
# so old and recent rows are made with SQLite's strftime(..., 'now', ...).
AGO = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)"


class TestFailedLoginComputers(unittest.TestCase):
    """The ip column (milestone 4 follow-up) and the rule that only day-old rows can be deleted."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())

    def tearDown(self):
        self.db.close()

    def value(self, sql, params=()):
        return self.db.execute(sql, params).fetchone()[0]

    def assertRejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def add(self, email="maya@x.edu", ip="203.0.113.7", ago="-0 seconds"):
        self.db.execute(
            f"INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, {AGO}, {AGO})",
            (email, ip, ago, ago),
        )

    def test_real_addresses_and_unknown_are_recorded(self):
        for ip in ["203.0.113.7", "2001:db8:1:2::/64", "unknown", "x" * 64]:
            with self.subTest(ip=ip):
                self.add(ip=ip)
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 4)

    def test_every_failure_needs_an_address(self):
        # Without one, the per-computer limits would silently stop counting it.
        self.assertRejected("INSERT INTO failed_logins (email) VALUES ('maya@x.edu')")

    def test_bad_addresses_are_rejected(self):
        for bad in [None, "", "x" * 65, "1.2.3.4 ", "1.2\t3", "1.2\n3", "1.2\x003"]:
            with self.subTest(ip=repr(bad)):
                self.assertRejected("INSERT INTO failed_logins (email, ip) VALUES ('maya@x.edu', ?)", (bad,))

    def test_the_address_can_never_be_edited(self):
        # Changing it would move failures off one computer and end its lockout.
        self.add()
        self.assertRejected("UPDATE failed_logins SET ip = '198.51.100.1'")

    def test_rows_older_than_a_day_can_be_deleted(self):
        # The 30-day cleanup in app.py relies on this.
        self.add(ago="-2 days")
        self.add(ago="-31 days")
        self.db.execute(f"DELETE FROM failed_logins WHERE created_at < {AGO}", ("-1 day",))
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 0)

    def test_rows_under_a_day_old_can_never_be_deleted(self):
        # Deleting recent failures would quietly end a lockout.
        for ago in ["-0 seconds", "-15 minutes", "-23 hours"]:
            with self.subTest(ago=ago):
                self.add(ago=ago)
                self.assertRejected("DELETE FROM failed_logins")

    def test_one_recent_row_blocks_a_delete_that_includes_old_rows(self):
        # The whole statement is refused, so nothing at all is deleted.
        self.add(ago="-31 days")
        self.add(ago="-1 minute")
        self.assertRejected("DELETE FROM failed_logins")
        self.assertEqual(self.value("SELECT count(*) FROM failed_logins"), 2)

    def test_counting_by_computer_uses_an_index(self):
        sql = "EXPLAIN QUERY PLAN SELECT count(*) FROM failed_logins WHERE ip = ? AND created_at > ?"
        plan = " ".join(str(row) for row in self.db.execute(sql, ("1.2.3.4", "x")))
        self.assertIn("failed_logins_by_ip_and_time", plan)

    def test_cleanup_uses_an_index(self):
        sql = "EXPLAIN QUERY PLAN DELETE FROM failed_logins WHERE created_at < ?"
        plan = " ".join(str(row) for row in self.db.execute(sql, ("x",)))
        self.assertIn("failed_logins_by_time", plan)


class TestSignupAttempts(unittest.TestCase):
    """signup_attempts: what the sign-up limit counts. Same safety rules as failed_logins."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())

    def tearDown(self):
        self.db.close()

    def value(self, sql, params=()):
        return self.db.execute(sql, params).fetchone()[0]

    def assertRejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def add(self, outcome="created", ip="203.0.113.7", ago="-0 seconds"):
        self.db.execute(
            f"INSERT INTO signup_attempts (outcome, ip, created_at, updated_at) VALUES (?, ?, {AGO}, {AGO})",
            (outcome, ip, ago, ago),
        )

    def test_both_outcomes_are_recorded_with_a_utc_time(self):
        self.add("created")
        self.add("email_taken")
        self.assertEqual(self.value("SELECT count(*) FROM signup_attempts"), 2)
        self.assertRegex(self.value("SELECT created_at FROM signup_attempts LIMIT 1"),
                         r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

    def test_the_three_outcomes_are_allowed(self):
        # 'wrong_code' was added for setup codes typed on the child login setup page (step 4).
        for outcome in ["created", "email_taken", "wrong_code"]:
            with self.subTest(outcome=outcome):
                self.add(outcome)
        self.assertEqual(self.value("SELECT count(*) FROM signup_attempts"), 3)

    def test_only_the_three_outcomes_are_allowed(self):
        for bad in ["failed", "Created", "", None, "Wrong_code", "wrong code"]:
            with self.subTest(outcome=bad):
                self.assertRejected("INSERT INTO signup_attempts (outcome, ip) VALUES (?, '1.2.3.4')", (bad,))

    def test_bad_addresses_are_rejected(self):
        for bad in [None, "", "x" * 65, "1.2.3.4 ", "1.2\n3", "1.2\x003"]:
            with self.subTest(ip=repr(bad)):
                self.assertRejected("INSERT INTO signup_attempts (outcome, ip) VALUES ('created', ?)", (bad,))

    def test_bad_times_are_rejected(self):
        for bad in ["yesterday", "2026-12-01 10:00:00", ""]:
            with self.subTest(time=bad):
                self.assertRejected(
                    "INSERT INTO signup_attempts (outcome, ip, created_at, updated_at) VALUES ('created', '1.2.3.4', ?, ?)",
                    (bad, bad),
                )

    def test_never_edited(self):
        self.add()
        self.assertRejected("UPDATE signup_attempts SET created_at = '2000-01-01T00:00:00Z'")
        self.assertRejected("UPDATE signup_attempts SET ip = '198.51.100.1'")
        self.assertRejected("UPDATE signup_attempts SET outcome = 'email_taken'")

    def test_recent_rows_can_never_be_deleted(self):
        # Otherwise the hourly limit could be reset by deleting rows.
        self.add(ago="-59 minutes")
        self.assertRejected("DELETE FROM signup_attempts")

    def test_rows_older_than_a_day_can_be_deleted(self):
        self.add(ago="-31 days")
        self.db.execute("DELETE FROM signup_attempts")
        self.assertEqual(self.value("SELECT count(*) FROM signup_attempts"), 0)

    def test_no_email_or_account_is_stored(self):
        # The limit only needs the computer and the time, so nothing else is kept.
        columns = {row[1] for row in self.db.execute("PRAGMA table_info(signup_attempts)")}
        self.assertEqual(columns, {"id", "outcome", "ip", "created_at", "updated_at"})

    def test_counting_by_computer_uses_an_index(self):
        sql = "EXPLAIN QUERY PLAN SELECT count(*) FROM signup_attempts WHERE ip = ? AND created_at > ?"
        plan = " ".join(str(row) for row in self.db.execute(sql, ("1.2.3.4", "x")))
        self.assertIn("signup_attempts_by_ip_and_time", plan)

if __name__ == "__main__":
    unittest.main()
