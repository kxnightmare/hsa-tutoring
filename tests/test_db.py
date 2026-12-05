# tests/test_db.py checks db.py: the helper that opens the database for the website.
# Every test uses a temporary database file, so the real tutoring.db is never touched.
#
# Run with the rest of the tests from the project folder:
#   venv/bin/python -m unittest discover tests

# os sets environment variables before the app loads.
import os

# sqlite3 is needed to recognize database errors.
import sqlite3

# tempfile makes throwaway files that are cleaned up automatically.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# app.py refuses to start without a SECRET_KEY. On a computer without a .env file (like a fresh clone),
# give it a harmless test value. setdefault does nothing if a real key is already set.
os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

# Import the app and the db helper (app.py and db.py in the project folder).
# These come after the SECRET_KEY line on purpose, because app.py checks for the key as soon as it loads.
import db
from app import app

# Same fake-but-correctly-shaped password hash the schema tests use.
FAKE_HASH = "scrypt:32768:8:1$fakesalt$fakehash"
INSERT_USER = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)"


class DbTestCase(unittest.TestCase):
    def setUp(self):
        # Make a temporary folder and point the app's database at a file inside it.
        self.tmp = tempfile.TemporaryDirectory()
        self.real_db_path = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.tmp.name, "test.db")

        # Build the tables in the temporary database.
        # app_context() pretends a request is happening, which get_db() needs.
        with app.app_context():
            db.init_db()

    def tearDown(self):
        # Put the real path back and delete the temporary folder.
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()


class TestGetDb(DbTestCase):
    def test_foreign_keys_are_on(self):
        # The whole reason db.py exists: foreign keys must be enforced on every connection.
        with app.app_context():
            self.assertEqual(db.get_db().execute("PRAGMA foreign_keys").fetchone()[0], 1)

    def test_same_connection_within_one_request(self):
        with app.app_context():
            self.assertIs(db.get_db(), db.get_db())

    def test_connection_is_closed_after_request(self):
        with app.app_context():
            conn = db.get_db()
        # Using a closed connection raises ProgrammingError, which proves close_db ran.
        with self.assertRaises(sqlite3.ProgrammingError):
            conn.execute("SELECT 1")

    def test_each_request_gets_a_fresh_connection(self):
        with app.app_context():
            first = db.get_db()
        with app.app_context():
            second = db.get_db()
        self.assertIsNot(first, second)

    def test_tests_never_touch_the_real_database(self):
        with app.app_context():
            self.assertNotEqual(app.config["DATABASE"], self.real_db_path)


class TestQueryAndExecute(DbTestCase):
    def test_execute_returns_new_id_and_saves(self):
        with app.app_context():
            new_id = db.execute(INSERT_USER, ("student", "Sam", "S", "sam@x.edu", FAKE_HASH))
        self.assertEqual(new_id, 1)
        # A brand-new request must still see the row, which proves commit() happened.
        with app.app_context():
            row = db.query("SELECT email FROM users WHERE id = ?", (new_id,), one=True)
        self.assertEqual(row["email"], "sam@x.edu")

    def test_rows_can_be_read_by_column_name(self):
        with app.app_context():
            db.execute(INSERT_USER, ("student", "Sam", "S", "sam@x.edu", FAKE_HASH))
            row = db.query("SELECT first_name, role FROM users", one=True)
            self.assertEqual((row["first_name"], row["role"]), ("Sam", "student"))

    def test_one_returns_none_when_nothing_matches(self):
        with app.app_context():
            self.assertIsNone(db.query("SELECT * FROM users WHERE id = ?", (999,), one=True))

    def test_query_without_one_returns_a_list(self):
        with app.app_context():
            self.assertEqual(db.query("SELECT * FROM users"), [])

    def test_params_must_be_tuple_or_list(self):
        # The classic mistake: (email) without a trailing comma is just a string, not a tuple.
        with app.app_context():
            with self.assertRaises(TypeError):
                db.query("SELECT * FROM users WHERE email = ?", "sam@x.edu")
            with self.assertRaises(TypeError):
                db.execute("UPDATE users SET status = ? WHERE id = 1", "inactive")

    def test_schema_rules_still_apply_through_helpers(self):
        # The database rules must hold when going through db.py, not just in raw sqlite3.
        with app.app_context():
            db.execute(INSERT_USER, ("student", "Sam", "S", "sam@x.edu", FAKE_HASH))
            with self.assertRaises(sqlite3.Error):
                db.execute("DELETE FROM users WHERE id = ?", (1,))
            with self.assertRaises(sqlite3.Error):
                db.execute(INSERT_USER, ("student", "A", "B", "sam@x.edu", FAKE_HASH))  # duplicate email

    def test_foreign_key_enforced_through_helpers(self):
        # Turn the role trigger's job off by making the user a tutor, then point at a missing user:
        # only the foreign key can catch an id that does not exist when updating user_id.
        with app.app_context():
            tutor_id = db.execute(INSERT_USER, ("tutor", "Tia", "T", "tia@x.edu", FAKE_HASH))
            db.execute("INSERT INTO tutor_profiles (user_id) VALUES (?)", (tutor_id,))
            with self.assertRaises(sqlite3.Error):
                db.execute("UPDATE tutor_profiles SET user_id = ? WHERE user_id = ?", (999, tutor_id))

    def test_login_bypass_payload_finds_nobody(self):
        # The SQL injection trick from the schema tests, this time through the real helper.
        with app.app_context():
            db.execute(INSERT_USER, ("student", "Sam", "S", "sam@x.edu", FAKE_HASH))
            rows = db.query("SELECT * FROM users WHERE email = ?", ("nobody@x.edu' OR '1'='1",))
            self.assertEqual(rows, [])

    def test_unicode_round_trip(self):
        # Accents and emoji must come back exactly as they went in.
        with app.app_context():
            db.execute(INSERT_USER, ("student", "José 🎓", "Núñez", "jose@x.edu", FAKE_HASH))
            row = db.query("SELECT first_name, last_name FROM users", one=True)
            self.assertEqual((row["first_name"], row["last_name"]), ("José 🎓", "Núñez"))

    def test_failed_insert_leaves_nothing_behind(self):
        # A rejected row must not be half-saved.
        with app.app_context():
            with self.assertRaises(sqlite3.Error):
                db.execute(INSERT_USER, ("student", "", "B", "a@x.edu", FAKE_HASH))
        with app.app_context():
            self.assertEqual(db.query("SELECT count(*) AS n FROM users", one=True)["n"], 0)


class TestInitDbCommand(DbTestCase):
    def test_flask_init_db_command(self):
        # test_cli_runner runs "flask init-db" as if typed in Terminal, without opening one.
        with app.app_context():
            db.execute(INSERT_USER, ("student", "Sam", "S", "sam@x.edu", FAKE_HASH))
        result = app.test_cli_runner().invoke(args=["init-db"])
        self.assertIn("Database rebuilt", result.output)
        # Rebuilding erases data, so the user added above must be gone.
        with app.app_context():
            self.assertEqual(db.query("SELECT count(*) AS n FROM users", one=True)["n"], 0)


class TestHomePageStillWorks(DbTestCase):
    def test_home_page_loads(self):
        # Adding db.py must not break the existing home page.
        response = app.test_client().get("/")
        self.assertEqual(response.status_code, 200)



class TestTransaction(DbTestCase):
    """db.transaction(): several writes saved together, or not at all (milestone 4)."""

    def count_users(self):
        return db.query("SELECT count(*) AS n FROM users", one=True)["n"]

    def test_all_writes_are_saved_together(self):
        with app.app_context():
            with db.transaction() as con:
                user_id = con.execute(INSERT_USER, ("student", "A", "B", "a@x.edu", FAKE_HASH)).lastrowid
                con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, 2030)", (user_id,))
        # A brand-new connection (a new app context) proves the rows really reached the file.
        with app.app_context():
            self.assertEqual(self.count_users(), 1)
            self.assertEqual(db.query("SELECT count(*) AS n FROM student_profiles", one=True)["n"], 1)

    def test_a_refused_write_undoes_the_earlier_ones(self):
        with app.app_context():
            with self.assertRaises(sqlite3.IntegrityError):
                with db.transaction() as con:
                    user_id = con.execute(INSERT_USER, ("student", "A", "B", "a@x.edu", FAKE_HASH)).lastrowid
                    con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, 99999)", (user_id,))
            self.assertEqual(self.count_users(), 0)
        with app.app_context():
            self.assertEqual(self.count_users(), 0)

    def test_a_python_error_inside_also_undoes_everything(self):
        with app.app_context():
            with self.assertRaises(ZeroDivisionError):
                with db.transaction() as con:
                    con.execute(INSERT_USER, ("student", "A", "B", "a@x.edu", FAKE_HASH))
                    1 / 0
            self.assertEqual(self.count_users(), 0)

    def test_connection_is_usable_after_a_rollback(self):
        with app.app_context():
            with self.assertRaises(sqlite3.IntegrityError):
                with db.transaction() as con:
                    con.execute(INSERT_USER, ("nobody", "A", "B", "a@x.edu", FAKE_HASH))
            db.execute(INSERT_USER, ("student", "A", "B", "a@x.edu", FAKE_HASH))
            self.assertEqual(self.count_users(), 1)

    def test_a_transaction_inside_a_transaction_is_refused(self):
        # Nesting would quietly fold one change into another, so it is refused outright.
        with app.app_context():
            with self.assertRaises(RuntimeError):
                with db.transaction() as con:
                    con.execute(INSERT_USER, ("student", "A", "B", "a@x.edu", FAKE_HASH))
                    with db.transaction():
                        pass
            self.assertEqual(self.count_users(), 0)


if __name__ == "__main__":
    unittest.main()
