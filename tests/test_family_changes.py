# tests/test_family_changes.py checks the milestone 4 follow-up for gaps 10 and 12:
#   setup codes: a child with no login sets up their own login, on the SAME account (Budom's decisions)
#   stop managing: a parent removes their own link, only if the child stays reachable
#   remove a parent: a student removes a parent from their account
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re pulls codes and CSRF tokens out of pages.
import re

# sqlite3 checks database rules directly and reads results from the test database.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock.
from datetime import timedelta

# pathlib finds schema.sql for the database-rule tests.
from pathlib import Path

# patch replaces a function during one test.
from unittest.mock import patch

# check_password_hash confirms the child's own password was saved.
from werkzeug.security import check_password_hash

# The step 3 setup: Sam [1] student with a login (graduation year 2028), Tia [2] tutor, Dee [3] deactivated,
# Paula [4] parent, Maya [5] Paula's child with NO login, Dana [6] admin, José [7] student, Rob [8] parent.
# The clock is frozen at NOW. Every login password is PASSWORD.
from test_link_codes import CODE_PATTERN, LinkTestCase, escaped
from test_login import FAST_HASH, NOW, PASSWORD

from auth import hash_link_code, normalize_link_code
from app import (
    LAST_PARENT_ERROR,
    LINK_CODE_FORMAT_ERROR,
    MAX_SIGNUPS_PER_IP,
    PASSWORD_MISMATCH_ERROR,
    SETUP_CODE_WRONG_ERROR,
    SETUP_EMAIL_TAKEN_ERROR,
    SIGNUP_LIMIT_ERROR,
    app,
)

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"
UTC = "%Y-%m-%dT%H:%M:%SZ"

# Maya's own password, which passes every rule and is different from PASSWORD.
MAYA_PASSWORD = "Mayas-own-pass-4"


# ============================================================
# The login_setup_codes table
# ============================================================

class TestSetupCodeTable(unittest.TestCase):
    """[1] Sam, student with a login  [2] Paula, parent  [3] Maya, Paula's child, no login  [4] Rob, parent"""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())
        for role, first, email in [("student", "Sam", "sam@x.edu"), ("parent", "Paula", "paula@x.edu"),
                                   ("student", "Maya", None), ("parent", "Rob", "rob@x.edu")]:
            self.db.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, 'Test', ?, ?)",
                (role, first, email, "scrypt:x" if email else None),
            )
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (2, 3)")
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (2, 1)")
        self.counter = 0

    def tearDown(self):
        self.db.close()

    def add_code(self, student_id, created_by, status="active"):
        self.counter += 1
        self.db.execute(
            "INSERT INTO login_setup_codes (student_id, created_by, code_hash, status, expires_at) VALUES (?, ?, ?, ?, '2099-01-01T00:00:00Z')",
            (student_id, created_by, hash_link_code(f"SETUP{self.counter:03d}"), status),
        )

    def assertRejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def assertCannotCreate(self, student_id, created_by, status="active"):
        with self.assertRaises(sqlite3.IntegrityError):
            self.add_code(student_id, created_by, status)

    def test_a_linked_parent_can_make_one_for_a_child_with_no_login(self):
        self.add_code(3, 2)

    def test_nobody_else_can_make_one(self):
        for student_id, created_by in [(1, 2), (3, 4), (3, 3), (3, 1), (2, 2), (1, 1)]:
            with self.subTest(student=student_id, by=created_by):
                self.assertCannotCreate(student_id, created_by)

    def test_a_removed_parent_cannot_make_one(self):
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 3)")
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertCannotCreate(3, 4)

    def test_a_new_code_starts_active_and_only_one_is_active(self):
        self.assertCannotCreate(3, 2, status="used")
        self.add_code(3, 2)
        self.assertCannotCreate(3, 2)
        self.db.execute("UPDATE login_setup_codes SET status = 'cancelled'")
        self.add_code(3, 2)

    def test_used_needs_a_time_and_never_comes_back(self):
        self.add_code(3, 2)
        self.assertRejected("UPDATE login_setup_codes SET status = 'used'")
        self.assertRejected("UPDATE login_setup_codes SET used_at = '2026-12-01T10:00:00Z'")
        self.db.execute("UPDATE login_setup_codes SET status = 'used', used_at = '2026-12-01T10:00:00Z'")
        self.assertRejected("UPDATE login_setup_codes SET status = 'active', used_at = NULL")

    def test_details_are_fixed_and_rows_are_never_deleted(self):
        self.add_code(3, 2)
        for sql in ["UPDATE login_setup_codes SET student_id = 1", "UPDATE login_setup_codes SET created_by = 4",
                    f"UPDATE login_setup_codes SET code_hash = '{'c' * 64}'",
                    "UPDATE login_setup_codes SET expires_at = '2100-01-01T00:00:00Z'"]:
            with self.subTest(sql=sql):
                self.assertRejected(sql)
        self.assertRejected("DELETE FROM login_setup_codes")

    def test_bad_hashes_are_rejected(self):
        for bad in ["a" * 63, "A" * 64, "SETUP001", ""]:
            with self.subTest(code_hash=bad):
                self.assertRejected(
                    "INSERT INTO login_setup_codes (student_id, created_by, code_hash, expires_at) VALUES (3, 2, ?, '2099-01-01T00:00:00Z')",
                    (bad,),
                )


# ============================================================
# Setup codes through the pages
# ============================================================

class SetupTestCase(LinkTestCase):

    def make_setup_code(self, client, student_id):
        response = client.post(f"/students/{student_id}/setup-code", data={"csrf_token": self.page_token(client)})
        found = CODE_PATTERN.search(response.get_data(as_text=True))
        return response, found.group(1) if found else None

    def set_up_login(self, code, email="maya@example.edu", password=MAYA_PASSWORD, confirm=None, client=None):
        client = client or app.test_client()
        token = self.page_token(client, "/signup/setup")
        response = client.post("/signup/setup", data={
            "csrf_token": token, "code": code, "email": email,
            "password": password, "confirm_password": password if confirm is None else confirm,
        })
        return response, client

    def maya(self):
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        try:
            return con.execute("SELECT * FROM users WHERE id = 5").fetchone()
        finally:
            con.close()

    def setup_status(self):
        return self.first_value("SELECT status FROM login_setup_codes ORDER BY id DESC LIMIT 1")

    def attempts(self, outcome):
        return self.db_value("SELECT count(*) FROM signup_attempts WHERE outcome = ?", (outcome,))

    def assertMayaUnchanged(self):
        self.assertIsNone(self.maya()["email"])
        self.assertIsNone(self.maya()["password_hash"])


class TestMakingSetupCodes(SetupTestCase):

    def test_paula_sees_the_button_for_maya(self):
        html = self.browser("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertRegex(html, r'<form[^>]*method="post"[^>]*action="/students/5/setup-code"')
        self.assertIn("Set up a login for Maya", html)

    def test_the_code_is_shown_once_and_only_its_scramble_is_stored(self):
        client = self.browser("paula@example.edu")
        response, code = self.make_setup_code(client, 5)
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(code)
        stored = self.db_value("SELECT code_hash FROM login_setup_codes")
        self.assertEqual(stored, hash_link_code(normalize_link_code(code)))
        self.assertNotIn(code, client.get("/account").get_data(as_text=True))
        self.assertEqual(self.db_value("SELECT expires_at FROM login_setup_codes"), (NOW + timedelta(hours=24)).strftime(UTC))

    def test_a_new_code_cancels_the_old_one(self):
        client = self.browser("paula@example.edu")
        _, first = self.make_setup_code(client, 5)
        _, second = self.make_setup_code(client, 5)
        self.assertEqual(self.db_value("SELECT count(*) FROM login_setup_codes WHERE status = 'active'"), 1)
        response, _ = self.set_up_login(first)
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.set_up_login(second)
        self.assertEqual(self.maya()["email"], "maya@example.edu")

    def test_nobody_else_can_make_one(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 1)")
        cases = [("rob@example.edu", 5), ("rob@example.edu", 1), ("sam@example.edu", 1), ("sam@example.edu", 5),
                 ("tia@example.edu", 5), ("admin@example.edu", 5), ("paula@example.edu", 999)]
        for email, student_id in cases:
            with self.subTest(email=email, student=student_id):
                self.assertEqual(self.make_setup_code(self.browser(email), student_id)[0].status_code, 404)
        self.assertEqual(self.db_value("SELECT count(*) FROM login_setup_codes"), 0)

    def test_get_and_missing_csrf_token_are_refused(self):
        client = self.browser("paula@example.edu")
        self.assertEqual(client.get("/students/5/setup-code").status_code, 405)
        self.assertEqual(client.post("/students/5/setup-code").status_code, 400)

    def test_cancelling(self):
        client = self.browser("paula@example.edu")
        _, code = self.make_setup_code(client, 5)
        client.post("/students/5/setup-code/cancel", data={"csrf_token": self.page_token(client)})
        self.assertEqual(self.setup_status(), "cancelled")
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), self.set_up_login(code)[0].get_data(as_text=True))

    def test_strangers_cannot_cancel(self):
        self.make_setup_code(self.browser("paula@example.edu"), 5)
        rob = self.browser("rob@example.edu")
        self.assertEqual(rob.post("/students/5/setup-code/cancel", data={"csrf_token": self.page_token(rob)}).status_code, 404)
        self.assertEqual(self.setup_status(), "active")


class TestSettingUpALogin(SetupTestCase):

    def test_the_sign_up_page_links_to_it(self):
        self.assertIn('href="/signup/setup"', app.test_client().get("/signup").get_data(as_text=True))

    def test_the_student_sign_up_form_links_to_it_before_the_form(self):
        # A student who skips the first page still sees the setup code option, above the boxes they would fill in.
        html = app.test_client().get("/signup/student").get_data(as_text=True)
        self.assertIn('href="/signup/setup"', html)
        self.assertLess(html.index('href="/signup/setup"'), html.index("<form"))

    def test_the_student_sign_up_form_still_links_to_it_after_a_mistake(self):
        # The form is shown again with errors after a bad try; the setup code option must not disappear then.
        client = app.test_client()
        response = client.post("/signup/student", data={"csrf_token": self.page_token(client, "/signup/student")})
        # 400 means the form came back with error messages (nothing was saved).
        self.assertEqual(response.status_code, 400)
        self.assertIn('href="/signup/setup"', response.get_data(as_text=True))

    def test_maya_gets_her_own_login_on_the_same_account(self):
        users_before = self.db_value("SELECT count(*) FROM users")
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        response, client = self.set_up_login(code)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/account")
        # Same row, same id: nothing was copied, so every session and package stays hers.
        self.assertEqual(self.db_value("SELECT count(*) FROM users"), users_before)
        self.assertEqual(self.maya()["email"], "maya@example.edu")
        self.assertTrue(check_password_hash(self.maya()["password_hash"], MAYA_PASSWORD))
        self.assertEqual(self.setup_status(), "used")
        self.assertEqual(self.db_value("SELECT used_at FROM login_setup_codes"), NOW.strftime(UTC))
        # Maya is logged in, and welcomed.
        self.assertEqual(self.logged_in_id(client), 5)
        self.assertIn("Welcome, Maya.", client.get("/account").get_data(as_text=True))

    def test_maya_can_log_in_with_her_own_password(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.set_up_login(code)
        client = app.test_client()
        self.login("maya@example.edu", MAYA_PASSWORD, client=client)
        self.assertEqual(self.logged_in_id(client), 5)

    def test_paula_stays_linked_and_never_learns_the_password(self):
        paula = self.browser("paula@example.edu")
        _, code = self.make_setup_code(paula, 5)
        self.set_up_login(code)
        self.assertEqual(self.link_status(4, 5), "active")
        html = paula.get("/account").get_data(as_text=True)
        self.assertIn("Maya Rivera", html)
        self.assertNotIn(MAYA_PASSWORD, html)
        # Maya now has a login, so the setup and invite buttons are gone for her.
        self.assertNotIn("Set up a login for Maya", html)
        self.assertNotIn("Invite another parent", html)
        # Maya sees Paula under Parents and guardians.
        _, maya = self.set_up_login_client_for_maya()
        self.assertIn("Paula Rivera", maya.get("/account").get_data(as_text=True))

    def set_up_login_client_for_maya(self):
        client = app.test_client()
        self.login("maya@example.edu", MAYA_PASSWORD, client=client)
        return None, client

    def test_it_counts_toward_the_sign_up_limit(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.set_up_login(code)
        self.assertEqual(self.attempts("created"), 1)

    def test_how_the_code_is_typed_does_not_matter(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.set_up_login(" " + code.lower().replace("-", " "), email="  MAYA@Example.EDU ")
        self.assertEqual(self.maya()["email"], "maya@example.edu")

    def test_logged_in_people_are_sent_away(self):
        response = self.browser("sam@example.edu").get("/signup/setup")
        self.assertEqual(response.status_code, 302)

    def test_a_code_works_only_once(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.set_up_login(code)
        response, _ = self.set_up_login(code, email="other@example.edu")
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.maya()["email"], "maya@example.edu")

    def test_parent_cannot_make_one_after_the_child_has_a_login(self):
        paula = self.browser("paula@example.edu")
        _, code = self.make_setup_code(paula, 5)
        self.set_up_login(code)
        self.assertEqual(self.make_setup_code(paula, 5)[0].status_code, 404)


class TestSetupRefused(SetupTestCase):

    def test_a_wrong_code_is_counted_and_says_nothing_about_the_email(self):
        # Even a taken email gets only the code message, so this page cannot find out which emails exist.
        response, _ = self.set_up_login("AAAA-AABA", email="sam@example.edu")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), html)
        self.assertNotIn(escaped(SETUP_EMAIL_TAKEN_ERROR), html)
        self.assertEqual(self.attempts("wrong_code"), 1)
        self.assertEqual(self.attempts("email_taken"), 0)

    def test_typos_are_not_counted(self):
        for typo in ["", "abc", "K7QM-4XR0"]:
            with self.subTest(typo=typo):
                response, _ = self.set_up_login(typo)
                self.assertIn(LINK_CODE_FORMAT_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.db_value("SELECT count(*) FROM signup_attempts"), 0)

    def test_an_expired_code_does_not_work(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        with patch("app.utc_now", return_value=NOW + timedelta(hours=24)):
            response, _ = self.set_up_login(code)
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertMayaUnchanged()

    def test_a_code_from_a_removed_parent_does_not_work(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 5)")
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 5")
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), self.set_up_login(code)[0].get_data(as_text=True))
        self.assertMayaUnchanged()

    def test_a_deactivated_child_cannot_set_up_a_login(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 5")
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), self.set_up_login(code)[0].get_data(as_text=True))
        self.assertMayaUnchanged()

    def test_a_taken_email_points_to_hsa_and_keeps_the_code(self):
        # The other account may be a duplicate of Maya (the TutorOcean problem), which only HSA can combine.
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        response, _ = self.set_up_login(code, email="SAM@example.edu")
        self.assertIn(escaped(SETUP_EMAIL_TAKEN_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.attempts("email_taken"), 1)
        self.assertMayaUnchanged()
        self.assertEqual(self.setup_status(), "active")

    def test_password_rules_and_matching_apply(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        for password in ["short-1", "NoDigitsHere!", "NoSymbols12345"]:
            with self.subTest(password=password):
                self.assertEqual(self.set_up_login(code, password=password)[0].status_code, 400)
        response, _ = self.set_up_login(code, confirm=MAYA_PASSWORD + "x")
        self.assertIn(escaped(PASSWORD_MISMATCH_ERROR), response.get_data(as_text=True))
        self.assertMayaUnchanged()
        self.assertEqual(self.setup_status(), "active")

    def test_bad_emails_are_refused(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        for email in ["", "not-an-email", "a@b", "a b@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.set_up_login(code, email=email)[0].status_code, 400)
        self.assertMayaUnchanged()

    def test_passwords_are_never_sent_back(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        response, _ = self.set_up_login(code, confirm="Something-else-9")
        html = response.get_data(as_text=True)
        self.assertNotIn(MAYA_PASSWORD, html)
        self.assertNotIn("Something-else-9", html)

    def test_the_sign_up_limit_blocks_before_anything_is_checked(self):
        text = NOW.strftime(UTC)
        con = sqlite3.connect(app.config["DATABASE"])
        con.executemany(
            "INSERT INTO signup_attempts (outcome, ip, created_at, updated_at) VALUES ('wrong_code', '127.0.0.1', ?, ?)",
            [(text, text)] * MAX_SIGNUPS_PER_IP,
        )
        con.commit()
        con.close()
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        with patch("app.find_usable_setup_code") as finder:
            response, _ = self.set_up_login(code)
        finder.assert_not_called()
        self.assertEqual(response.status_code, 429)
        self.assertIn(SIGNUP_LIMIT_ERROR, response.get_data(as_text=True))
        self.assertMayaUnchanged()

    def test_two_submits_at_once_only_one_wins(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        real_finder = __import__("app").find_usable_setup_code
        stale = {}

        def slow_finder(normalized):
            row = real_finder(normalized)
            if row is not None:
                stale["row"] = row
            return stale.get("row")

        with patch("app.find_usable_setup_code", side_effect=slow_finder):
            self.set_up_login(code)
            response, _ = self.set_up_login(code, email="second@example.edu")
        self.assertIn(escaped(SETUP_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.maya()["email"], "maya@example.edu")

    def test_email_taken_at_the_last_moment_gets_the_friendly_message(self):
        # The email check says "free", then someone takes it before the save, so the database's UNIQUE rule refuses.
        # The page must say "taken", count it toward the sign-up limit, and change nothing.
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        with patch("app.email_is_taken", side_effect=[False, True]):
            response, client = self.set_up_login(code, email="sam@example.edu")
        self.assertEqual(response.status_code, 400)
        self.assertIn(escaped(SETUP_EMAIL_TAKEN_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.attempts("email_taken"), 1)
        self.assertMayaUnchanged()
        self.assertEqual(self.setup_status(), "active")  # the code was not used up
        self.assertIsNone(self.logged_in_id(client))

    def test_any_other_database_refusal_is_a_plain_500_and_changes_nothing(self):
        # If the database refuses for a reason the page did not expect, it must not pretend the email was taken.
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        with patch("app.email_is_taken", return_value=False):
            response, _ = self.set_up_login(code, email="sam@example.edu")
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("IntegrityError", response.get_data(as_text=True))
        self.assertMayaUnchanged()
        self.assertEqual(self.setup_status(), "active")

    def test_csrf_token_is_required(self):
        _, code = self.make_setup_code(self.browser("paula@example.edu"), 5)
        response = app.test_client().post("/signup/setup", data={
            "code": code, "email": "maya@example.edu", "password": MAYA_PASSWORD, "confirm_password": MAYA_PASSWORD,
        })
        self.assertEqual(response.status_code, 400)
        self.assertMayaUnchanged()


# ============================================================
# Removing links
# ============================================================

class UnlinkTestCase(LinkTestCase):

    def confirm(self, client, path):
        return client.post(path, data={"csrf_token": self.page_token(client, path)})


class TestStopManaging(UnlinkTestCase):

    def test_account_has_the_link(self):
        html = self.browser("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertIn('href="/students/5/stop-managing"', html)

    def test_the_only_parent_of_a_child_with_no_login_cannot_leave(self):
        paula = self.browser("paula@example.edu")
        page = paula.get("/students/5/stop-managing").get_data(as_text=True)
        self.assertIn(escaped(LAST_PARENT_ERROR), page)
        self.assertNotIn('<button type="submit">Stop managing</button>', page)
        response = self.confirm(paula, "/students/5/stop-managing")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.link_status(4, 5), "active")

    def test_with_a_second_parent_paula_can_leave(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 5)")
        # Maya gets a profile, so her welcome page really loads for Paula before the link ends.
        self.run_sql("INSERT INTO student_profiles (user_id, graduation_year) VALUES (5, 2031)")
        paula = self.browser("paula@example.edu")
        self.assertEqual(paula.get("/students/5/welcome").status_code, 200)
        page = paula.get("/students/5/stop-managing").get_data(as_text=True)
        self.assertIn("Stop managing Maya Rivera?", page)
        self.assertIn('<button type="submit">Stop managing</button>', page)
        self.assertEqual(self.link_status(4, 5), "active")  # the confirm page changes nothing
        response = self.confirm(paula, "/students/5/stop-managing")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.link_status(4, 5), "removed")
        self.assertEqual(self.link_status(8, 5), "active")
        # Access ends at once: Maya is gone from Account, and her pages are a 404 for Paula.
        account = paula.get("/account").get_data(as_text=True)
        self.assertIn("Stopped managing Maya.", account)
        self.assertNotIn("Maya Rivera", account)
        self.assertEqual(paula.get("/students/5/welcome").status_code, 404)

    def test_a_child_with_a_login_can_always_be_left(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 1)")
        rob = self.browser("rob@example.edu")
        self.confirm(rob, "/students/1/stop-managing")
        self.assertEqual(self.link_status(8, 1), "removed")

    def test_the_database_still_protects_the_last_parent(self):
        # Even if the Python check were wrong (or the other parent left a moment earlier), nothing breaks.
        paula = self.browser("paula@example.edu")
        with patch("app.can_stop_managing", return_value=True):
            response = self.confirm(paula, "/students/5/stop-managing")
        self.assertEqual(response.status_code, 400)
        self.assertIn(escaped(LAST_PARENT_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.link_status(4, 5), "active")

    def test_strangers_get_a_404(self):
        for email, student_id in [("rob@example.edu", 5), ("paula@example.edu", 1), ("paula@example.edu", 999)]:
            with self.subTest(email=email, student=student_id):
                self.assertEqual(self.browser(email).get(f"/students/{student_id}/stop-managing").status_code, 404)

    def test_only_parents_can_use_it(self):
        for email in ["sam@example.edu", "tia@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/5/stop-managing").status_code, 403)

    def test_logged_out_and_missing_csrf_are_refused(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 5)")
        self.assertEqual(app.test_client().get("/students/5/stop-managing").status_code, 302)
        self.assertEqual(self.browser("paula@example.edu").post("/students/5/stop-managing").status_code, 400)
        self.assertEqual(self.link_status(4, 5), "active")


class TestStudentRemovesAParent(UnlinkTestCase):

    def setUp(self):
        super().setUp()
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 1)")  # Rob manages Sam

    def test_account_has_a_remove_link_per_parent(self):
        html = self.browser("sam@example.edu").get("/account").get_data(as_text=True)
        self.assertIn('href="/account/parents/8/remove"', html)

    def test_removing_a_parent(self):
        sam = self.browser("sam@example.edu")
        page = sam.get("/account/parents/8/remove").get_data(as_text=True)
        self.assertIn("Remove Rob Lee?", page)
        self.assertEqual(self.link_status(8, 1), "active")  # the confirm page changes nothing
        response = self.confirm(sam, "/account/parents/8/remove")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.link_status(8, 1), "removed")
        self.assertIn("Removed Rob Lee.", sam.get("/account").get_data(as_text=True))
        # Rob loses Sam on his next click.
        self.assertNotIn("Sam Lee", self.browser("rob@example.edu").get("/account").get_data(as_text=True))

    def test_only_this_students_link_ends(self):
        # Rob also manages José. Sam removing Rob must not cut Rob off from José.
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 7)")
        self.confirm(self.browser("sam@example.edu"), "/account/parents/8/remove")
        self.assertEqual(self.link_status(8, 1), "removed")
        self.assertEqual(self.link_status(8, 7), "active")

    def test_a_parent_stopping_only_ends_that_one_child(self):
        # The same idea for Stop managing: Paula leaving Maya keeps her link to José.
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 7)")
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 5)")
        self.confirm(self.browser("paula@example.edu"), "/students/5/stop-managing")
        self.assertEqual(self.link_status(4, 5), "removed")
        self.assertEqual(self.link_status(4, 7), "active")

    def test_the_student_keeps_everything(self):
        self.confirm(self.browser("sam@example.edu"), "/account/parents/8/remove")
        self.assertEqual(self.db_value("SELECT email FROM users WHERE id = 1"), "sam@example.edu")
        self.assertEqual(self.db_value("SELECT graduation_year FROM student_profiles WHERE user_id = 1"), 2028)

    def test_only_linked_parents_can_be_removed(self):
        sam = self.browser("sam@example.edu")
        for parent_id in [4, 999, 1, 2]:
            with self.subTest(parent=parent_id):
                self.assertEqual(sam.get(f"/account/parents/{parent_id}/remove").status_code, 404)
        self.confirm(sam, "/account/parents/8/remove")
        self.assertEqual(sam.get("/account/parents/8/remove").status_code, 404)  # already removed

    def test_another_student_cannot_remove_robs_link_to_sam(self):
        jose = self.browser("josé@example.edu")
        self.assertEqual(jose.get("/account/parents/8/remove").status_code, 404)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_only_students_can_use_it(self):
        for email in ["rob@example.edu", "tia@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/account/parents/8/remove").status_code, 403)

    def test_missing_csrf_is_refused(self):
        self.assertEqual(self.browser("sam@example.edu").post("/account/parents/8/remove").status_code, 400)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_relinking_after_removal_needs_a_new_code(self):
        sam = self.browser("sam@example.edu")
        self.confirm(sam, "/account/parents/8/remove")
        _, code = self.make_code(sam, 1)
        self.link_with(self.browser("rob@example.edu"), code)
        self.assertEqual(self.link_status(8, 1), "active")


if __name__ == "__main__":
    unittest.main()
