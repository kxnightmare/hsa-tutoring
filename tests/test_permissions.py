# tests/test_permissions.py checks who may see which page and who may act for which student (milestone 4, step 5):
#   - login_required and role_required (the decorators)
#   - can_act_for (the check booking and dashboards will use)
#   - the 403 page, the /account page, and no-store caching for logged-in pages
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# os sets the SECRET_KEY before the app is imported, and builds the temporary database path.
import os

# re pulls the CSRF token out of a page's HTML.
import re

# sqlite3 sets up the test database and changes rows mid-test.
import sqlite3

# tempfile gives each test its own throwaway folder for the database file.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# patch temporarily replaces a function during one test (used to switch off one safety layer at a time).
from unittest.mock import patch

# urlsplit and parse_qs read the ?next= value back out of a redirect address, decoded.
from urllib.parse import parse_qs, urlsplit

# The app refuses to start without a SECRET_KEY. Tests use a harmless placeholder.
os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

# g is where the app keeps the logged-in user. Forbidden is the exception abort(403) raises.
from flask import g
from werkzeug.exceptions import Forbidden
from werkzeug.security import generate_password_hash

import db
from app import app, can_act_for, forbidden, login_required, role_required
from auth import is_safe_next

PASSWORD = "correct-horse-7!"
FAST_HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")

# Every account in the test world, by id. Children added by a parent have no email (no login).
SAM, KIM, PAULA, SOFIA, LIA, REX, CARL, TIA, DANA, DEE = range(1, 11)
STUDENTS = [SAM, KIM, SOFIA, LIA, REX, DEE]


class PermissionTestCase(unittest.TestCase):
    """
    The test world:
      [1] Sam    student, active, own login, class of 2029
      [2] Kim    student, active, own login. Paula WAS linked to Kim, but that link is now removed.
      [3] Paula  parent of Sofia and Lia (active links)
      [4] Sofia  Paula's child, no login, class of 2032
      [5] Lia    Paula's child, no login, DEACTIVATED
      [6] Rex    Carl's child, no login (another family)
      [7] Carl   parent of Rex
      [8] Tia    tutor
      [9] Dana   admin
      [10] Dee   student, own login, DEACTIVATED
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.real_db_path = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.tmp.name, "test.db")
        with app.app_context():
            db.init_db()

        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        users = [
            ("student", "Sam", "Lee", "sam@example.edu", FAST_HASH, "active"),
            ("student", "Kim", "Rivera", "kim@example.edu", FAST_HASH, "active"),
            ("parent", "Paula", "Rivera", "paula@example.edu", FAST_HASH, "active"),
            ("student", "Sofia", "Rivera", None, None, "active"),
            ("student", "Lia", "Rivera", None, None, "deactivated"),
            ("student", "Rex", "Stone", None, None, "active"),
            ("parent", "Carl", "Stone", "carl@example.edu", FAST_HASH, "active"),
            ("tutor", "Tia", "Ng", "tia@example.edu", FAST_HASH, "active"),
            ("admin", "Dana", "Admin", "admin@example.edu", FAST_HASH, "active"),
            ("student", "Dee", "Park", "dee@example.edu", FAST_HASH, "deactivated"),
        ]
        for role, first, last, email, password_hash, status in users:
            con.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash, status) VALUES (?, ?, ?, ?, ?, ?)",
                (role, first, last, email, password_hash, status),
            )
        for parent, child in [(PAULA, SOFIA), (PAULA, LIA), (CARL, REX), (PAULA, KIM)]:
            con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (parent, child))
        con.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = ? AND student_id = ?", (PAULA, KIM))
        con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, 2029)", (SAM,))
        con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, 2032)", (SOFIA,))
        con.commit()
        con.close()

        self.client = app.test_client()

    def tearDown(self):
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()

    # --- helpers ---

    def run_sql(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute(sql, params)
        con.commit()
        con.close()

    def login(self, email, client=None):
        """Log in through the real login form and return the client."""
        client = client or self.client
        html = client.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        response = client.post("/login", data={"csrf_token": token, "email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 302, f"login failed for {email}")
        return client

    def acts(self, actor_id, student_id):
        """Ask can_act_for as if actor_id were logged in (None means nobody is logged in)."""
        with app.test_request_context("/"):
            g.user = None
            if actor_id is not None:
                g.user = db.query("SELECT id, role, first_name FROM users WHERE id = ?", (actor_id,), one=True)
            return can_act_for(student_id)


class TestCanActFor(PermissionTestCase):

    def test_the_full_who_can_act_for_whom_table(self):
        # For each logged-in person: exactly which of the six students they may act for.
        expected = {
            None: [],                                      # logged out: nobody
            SAM: [SAM],                                    # a student: only themselves
            KIM: [KIM],
            PAULA: [SOFIA],                                # a parent: active links to active children only
            CARL: [REX],
            TIA: [],                                       # a tutor: no students (separate check later)
            DANA: [SAM, KIM, SOFIA, LIA, REX, DEE],        # an admin: every student, even deactivated ones
        }
        for actor, allowed in expected.items():
            for student in STUDENTS:
                with self.subTest(actor=actor, student=student):
                    self.assertEqual(self.acts(actor, student), student in allowed)

    def test_parent_cannot_act_for_another_familys_child(self):
        self.assertFalse(self.acts(PAULA, REX))
        self.assertFalse(self.acts(CARL, SOFIA))

    def test_removed_link_gives_no_access(self):
        self.assertFalse(self.acts(PAULA, KIM))

    def test_link_removed_mid_session_takes_effect_immediately(self):
        self.assertTrue(self.acts(CARL, REX))
        # Rex has no login, so his only link cannot be removed. Give Rex a second parent first.
        self.run_sql("INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Ann', 'Stone', 'ann@example.edu', ?)", (FAST_HASH,))
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (11, ?)", (REX,))
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = ? AND student_id = ?", (CARL, REX))
        self.assertFalse(self.acts(CARL, REX))
        self.assertTrue(self.acts(11, REX))

    def test_deactivated_child_blocks_the_parent_but_not_an_admin(self):
        self.assertFalse(self.acts(PAULA, LIA))
        self.assertTrue(self.acts(DANA, LIA))

    def test_child_deactivated_mid_session_takes_effect_immediately(self):
        self.assertTrue(self.acts(PAULA, SOFIA))
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = ?", (SOFIA,))
        self.assertFalse(self.acts(PAULA, SOFIA))

    def test_inactive_child_is_still_allowed(self):
        # Inactive means taking a break, so the parent can still manage that child.
        self.run_sql("UPDATE users SET status = 'inactive' WHERE id = ?", (SOFIA,))
        self.assertTrue(self.acts(PAULA, SOFIA))

    def test_nobody_acts_for_non_students(self):
        # Parents, tutors, and admins are not students, so not even an admin "acts for" them this way.
        for actor in [SAM, PAULA, TIA, DANA]:
            for target in [PAULA, CARL, TIA, DANA]:
                with self.subTest(actor=actor, target=target):
                    self.assertFalse(self.acts(actor, target))

    def test_parent_cannot_act_for_themselves_as_a_student(self):
        self.assertFalse(self.acts(PAULA, PAULA))

    def test_missing_and_junk_ids_are_refused_without_crashing(self):
        for junk in [999, 0, -1, 2**63, 2**70, "4", "4 OR 1=1", 4.0, True, None, [4], {"id": 4}]:
            with self.subTest(student_id=repr(junk)):
                self.assertFalse(self.acts(DANA, junk))  # even an admin, who can act for anyone real

    def test_student_cannot_act_for_a_sibling(self):
        # Kim and Sofia share a last name, which means nothing: only links count.
        self.assertFalse(self.acts(KIM, SOFIA))


class TestDecorators(PermissionTestCase):

    def call(self, decorated, actor_id, path="/somewhere", method="GET", raw_path=None):
        """Run a decorated page function as if actor_id were logged in, and return what it gives back.

        raw_path sets the path exactly as a browser could send it, without the test tool tidying it up.
        """
        overrides = {"PATH_INFO": raw_path} if raw_path else {}
        with app.test_request_context(path, method=method, environ_overrides=overrides):
            g.user = None
            if actor_id is not None:
                g.user = db.query("SELECT id, role, first_name FROM users WHERE id = ?", (actor_id,), one=True)
            return decorated()

    def page(self):
        return "the real page"

    def test_login_required_lets_logged_in_people_through(self):
        for actor in [SAM, PAULA, TIA, DANA]:
            with self.subTest(actor=actor):
                self.assertEqual(self.call(login_required(self.page), actor), "the real page")

    def test_login_required_sends_logged_out_visitors_to_login_with_next(self):
        response = self.call(login_required(self.page), None, path="/account?tab=2")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login?next=/account?tab%3D2")

    def test_login_required_does_not_remember_a_form_submission(self):
        response = self.call(login_required(self.page), None, path="/account", method="POST")
        self.assertEqual(response.headers["Location"], "/login")

    def test_login_required_never_builds_an_unsafe_next(self):
        # A request whose path itself starts with "//" must not become ?next=//evil.example/x.
        # (Passing "//evil.example/x" as a normal path would be read as a website name by the test tool,
        # so the raw path is set directly.)
        # Werkzeug already squashes a leading "//" into "/", so the next page becomes a (missing) page on
        # this site, which is harmless. What must never happen is a next that points to another site.
        # The next value is decoded before checking (in the address, a backslash appears as %5C).
        for raw in ["//evil.example/x", "///evil.example", "/\\evil.example", "/\t/evil.example", "/x\\y"]:
            with self.subTest(path=repr(raw)):
                location = self.call(login_required(self.page), None, raw_path=raw).headers["Location"]
                next_values = parse_qs(urlsplit(location).query).get("next", [])
                for next_value in next_values:
                    self.assertTrue(is_safe_next(next_value), f"unsafe next {next_value!r} in {location}")

    def test_role_required_allows_listed_roles(self):
        only_admins = role_required("admin")(self.page)
        self.assertEqual(self.call(only_admins, DANA), "the real page")
        staff = role_required("tutor", "admin")(self.page)
        self.assertEqual(self.call(staff, TIA), "the real page")
        self.assertEqual(self.call(staff, DANA), "the real page")

    def test_role_required_refuses_other_roles_with_403(self):
        only_admins = role_required("admin")(self.page)
        for actor in [SAM, PAULA, TIA]:
            with self.subTest(actor=actor):
                with self.assertRaises(Forbidden):
                    self.call(only_admins, actor)

    def test_role_required_sends_logged_out_visitors_to_login_not_403(self):
        response = self.call(role_required("admin")(self.page), None, path="/admin")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login?next=/admin")

    def test_role_names_must_match_exactly(self):
        # "Admin" with a capital is not "admin". A typo in a decorator must lock people out, not let them in.
        with self.assertRaises(Forbidden):
            self.call(role_required("Admin")(self.page), DANA)

    def test_role_required_with_no_roles_lets_nobody_in(self):
        with self.assertRaises(Forbidden):
            self.call(role_required()(self.page), DANA)

    def test_wrapped_pages_keep_their_names(self):
        # url_for finds pages by function name, so the wrappers must keep the original name.
        def secret_page():
            return "x"
        self.assertEqual(login_required(secret_page).__name__, "secret_page")
        self.assertEqual(role_required("admin")(secret_page).__name__, "secret_page")

    def test_flask_uses_the_403_page_for_a_real_403(self):
        # Goes through Flask's own error handling, so this fails if the 403 page is not registered.
        with app.test_request_context("/"):
            g.user = None
            response = app.make_response(app.handle_user_exception(Forbidden()))
        self.assertEqual(response.status_code, 403)
        self.assertIn("No access", response.get_data(as_text=True))

    def test_403_page_is_friendly_and_reveals_nothing(self):
        with app.test_request_context("/"):
            g.user = None
            html, status = forbidden(None)
        self.assertEqual(status, 403)
        self.assertIn("No access", html)
        for detail in ["admin", "role", "Forbidden", "Traceback"]:
            with self.subTest(detail=detail):
                self.assertNotIn(detail, html)


class TestAccountPage(PermissionTestCase):

    def test_logged_out_visitor_is_sent_to_login_and_back(self):
        response = self.client.get("/account")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login?next=/account")
        html = self.client.get(response.headers["Location"]).get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        after = self.client.post("/login", data={"csrf_token": token, "email": "sam@example.edu",
                                                 "password": PASSWORD, "next": "/account"})
        self.assertEqual(after.headers["Location"], "/account")

    def test_student_sees_their_own_details(self):
        html = self.login("sam@example.edu").get("/account").get_data(as_text=True)
        for text in ["Sam Lee", "sam@example.edu", "Student", "2029"]:
            with self.subTest(text=text):
                self.assertIn(text, html)
        self.assertNotIn("Children", html)

    def test_parent_sees_only_children_they_can_act_for(self):
        html = self.login("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertIn("Parent or guardian", html)
        self.assertIn("Sofia Rivera", html)
        self.assertIn("Class of 2032", html)
        self.assertNotIn("Lia", html)    # deactivated child
        self.assertNotIn("Kim", html)    # removed link
        self.assertNotIn("Rex", html)    # another family's child

    def test_removed_links_are_left_out_even_without_can_act_for(self):
        # The account page has two layers: the SQL only picks ACTIVE links, then can_act_for checks each child.
        # Switching can_act_for off here proves the SQL layer works on its own.
        with patch("app.can_act_for", return_value=True):
            html = self.login("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertIn("Sofia", html)
        self.assertNotIn("Kim", html)  # removed link

    def test_parent_with_no_children_sees_a_friendly_note(self):
        self.run_sql("INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Ann', 'Ito', 'ann@example.edu', ?)", (FAST_HASH,))
        html = self.login("ann@example.edu").get("/account").get_data(as_text=True)
        self.assertIn("No children added yet.", html)

    def test_tutor_and_admin_pages_work(self):
        for email, label in [("tia@example.edu", "Tutor"), ("admin@example.edu", "Admin")]:
            with self.subTest(email=email):
                html = self.login(email, client=app.test_client()).get("/account").get_data(as_text=True)
                self.assertIn(label, html)

    def test_page_never_shows_a_password_hash_or_other_people(self):
        html = self.login("sam@example.edu").get("/account").get_data(as_text=True)
        # The CSRF token is random letters, which once in a few thousand pages happen to spell "Dee".
        # Blanking just the token values keeps every real part of the page checked.
        html = re.sub(r'name="csrf_token" value="[^"]*"', 'name="csrf_token" value=""', html)
        for secret in ["pbkdf2", "scrypt", "kim@example.edu", "paula@example.edu", "Dee"]:
            with self.subTest(secret=secret):
                self.assertNotIn(secret, html)

    def test_names_are_escaped(self):
        self.run_sql("UPDATE users SET first_name = '<b>Sam</b>' WHERE id = ?", (SAM,))
        html = self.login("sam@example.edu").get("/account").get_data(as_text=True)
        self.assertNotIn("<b>Sam</b>", html)
        self.assertIn("&lt;b&gt;Sam&lt;/b&gt;", html)

    def test_deactivated_mid_session_is_sent_back_to_login(self):
        self.login("sam@example.edu")
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = ?", (SAM,))
        response = self.client.get("/account")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].startswith("/login"))

    def test_account_page_only_accepts_get(self):
        self.login("sam@example.edu")
        html = self.client.get("/").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        self.assertEqual(self.client.post("/account", data={"csrf_token": token}).status_code, 405)

    def test_nav_has_an_account_link_only_when_logged_in(self):
        self.assertNotIn('href="/account"', self.client.get("/").get_data(as_text=True))
        self.login("sam@example.edu")
        self.assertIn('href="/account"', self.client.get("/").get_data(as_text=True))


class TestNoCaching(PermissionTestCase):

    def test_logged_in_pages_are_not_stored_by_the_browser(self):
        self.login("sam@example.edu")
        for path in ["/account", "/", "/tutors"]:
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).headers.get("Cache-Control"), "no-store")

    def test_logged_out_pages_are_left_alone(self):
        for path in ["/", "/tutors", "/login"]:
            with self.subTest(path=path):
                self.assertIsNone(self.client.get(path).headers.get("Cache-Control"))


if __name__ == "__main__":
    unittest.main()
