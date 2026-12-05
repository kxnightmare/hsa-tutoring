# tests/test_signup.py checks the sign-up pages (milestone 4, step 6):
#   /signup, /signup/student, /signup/parent
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# os sets the SECRET_KEY before the app is imported, and builds the temporary database path.
import os

# re pulls the CSRF token out of a page's HTML.
import re

# sqlite3 sets up the test database and reads what sign-up saved.
import sqlite3

# tempfile gives each test its own throwaway folder for the database file.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# datetime builds fixed "now" times, so the graduation years on offer are the same every run.
from datetime import datetime, timezone

# patch temporarily replaces a function during one test.
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

from werkzeug.security import check_password_hash, generate_password_hash

import db
from app import (
    EMAIL_TAKEN_ERROR,
    GRADUATION_YEAR_ERROR,
    PARENT_CONTACT_ERROR,
    PARENT_EMAIL_SAME_ERROR,
    PASSWORD_MISMATCH_ERROR,
    app,
)

GOOD_PASSWORD = "Correct-horse-7"
FAST_HASH = generate_password_hash("Existing-pass-1", method="pbkdf2:sha256:1000")

# A fixed "now": December 1, 2026, so the offered graduation years are 2026 to 2039.
NOW = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)


class SignupTestCase(unittest.TestCase):
    """
    Each test starts with a fresh database holding:
      [1] Sam    a student, sam@example.edu
      [2] Paula  a parent, paula@example.edu
      [3] Maya   Paula's child, no login
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.real_db_path = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.tmp.name, "test.db")
        with app.app_context():
            db.init_db()
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        con.execute("INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('student', 'Sam', 'Lee', 'sam@example.edu', ?)", (FAST_HASH,))
        con.execute("INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Paula', 'Rivera', 'paula@example.edu', ?)", (FAST_HASH,))
        con.execute("INSERT INTO users (role, first_name, last_name) VALUES ('student', 'Maya', 'Rivera')")
        con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (2, 3)")
        con.commit()
        con.close()

        # Freeze the clock for every test, so the year range is always 2026 to 2039.
        clock = patch("app.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

        self.client = app.test_client()

    def tearDown(self):
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()

    # --- helpers ---

    def token(self, path):
        html = self.client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def student_form(self, **changes):
        """A complete, valid student form. Pass field=value to change or add fields, or field=None to leave one out."""
        form = {
            "first_name": "Ella",
            "last_name": "Brooks",
            "email": "ella@example.edu",
            "password": GOOD_PASSWORD,
            "confirm_password": GOOD_PASSWORD,
            "graduation_year": "2029",
            "parent_first_name": "",
            "parent_last_name": "",
            "parent_email": "",
        }
        form.update(changes)
        return {key: value for key, value in form.items() if value is not None}

    def parent_form(self, **changes):
        form = {
            "first_name": "Rosa",
            "last_name": "Martinez",
            "email": "rosa@example.edu",
            "password": GOOD_PASSWORD,
            "confirm_password": GOOD_PASSWORD,
        }
        form.update(changes)
        return {key: value for key, value in form.items() if value is not None}

    def post(self, path, form):
        data = dict(form)
        data["csrf_token"] = self.token(path)
        return self.client.post(path, data=data)

    def rows(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def user_count(self):
        return self.rows("SELECT count(*) AS n FROM users")[0]["n"]

    def logged_in_id(self):
        with self.client.session_transaction() as sess:
            return sess.get("user_id")

    def assertRefused(self, response, message=None):
        """The form was refused (400), nothing was saved, nobody is logged in, and the message (if given) shows."""
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.user_count(), 3)
        self.assertIsNone(self.logged_in_id())
        if message:
            # Jinja escapes apostrophes as &#39;, so the message is compared in its escaped form.
            self.assertIn(message.replace("'", "&#39;"), response.get_data(as_text=True))


class TestChoicePage(SignupTestCase):

    def test_choice_page_links_to_both_forms(self):
        html = self.client.get("/signup").get_data(as_text=True)
        self.assertIn('href="/signup/student"', html)
        self.assertIn('href="/signup/parent"', html)

    def test_nav_and_login_page_link_to_sign_up_when_logged_out(self):
        self.assertIn('href="/signup"', self.client.get("/").get_data(as_text=True))
        self.assertIn('href="/signup"', self.client.get("/login").get_data(as_text=True))

    def test_logged_in_visitors_are_sent_on_from_every_sign_up_page(self):
        self.post("/signup/student", self.student_form())
        for path in ["/signup", "/signup/student", "/signup/parent"]:
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/dashboard")
        self.assertNotIn('href="/signup"', self.client.get("/").get_data(as_text=True))

    def test_logged_in_visitor_cannot_post_a_second_account(self):
        self.post("/signup/student", self.student_form())
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/").get_data(as_text=True)).group(1)
        data = self.student_form(email="second@example.edu")
        data["csrf_token"] = token
        self.client.post("/signup/student", data=data)
        self.assertEqual(self.rows("SELECT count(*) AS n FROM users WHERE email = 'second@example.edu'")[0]["n"], 0)


class TestStudentSignupWorks(SignupTestCase):

    def test_new_student_is_saved_logged_in_and_sent_to_the_welcome_step(self):
        # Step 7 changed this on purpose: sign-up now goes to the welcome questions (was /tutors in step 6).
        response = self.post("/signup/student", self.student_form())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/welcome")
        user = self.rows("SELECT * FROM users WHERE email = 'ella@example.edu'")[0]
        self.assertEqual((user["role"], user["first_name"], user["last_name"], user["status"]), ("student", "Ella", "Brooks", "active"))
        self.assertEqual(self.logged_in_id(), user["id"])
        self.assertIn("Hi, Ella", self.client.get("/").get_data(as_text=True))

    def test_password_is_stored_only_as_a_hash(self):
        self.post("/signup/student", self.student_form())
        stored = self.rows("SELECT password_hash FROM users WHERE email = 'ella@example.edu'")[0]["password_hash"]
        self.assertNotIn(GOOD_PASSWORD, stored)
        self.assertTrue(stored.startswith("scrypt:"))  # werkzeug's strong default, not the fast test setting
        self.assertTrue(check_password_hash(stored, GOOD_PASSWORD))

    def test_profile_is_saved_with_no_parent(self):
        self.post("/signup/student", self.student_form())
        profile = self.rows("SELECT * FROM student_profiles JOIN users ON users.id = student_profiles.user_id WHERE email = 'ella@example.edu'")[0]
        self.assertEqual(profile["graduation_year"], 2029)
        self.assertIsNone(profile["parent_first_name"])
        self.assertIsNone(profile["parent_email"])

    def test_profile_is_saved_with_a_parent_contact(self):
        self.post("/signup/student", self.student_form(parent_first_name=" Grace ", parent_last_name="Brooks", parent_email=" Grace@Example.EDU "))
        profile = self.rows("SELECT * FROM student_profiles")[0]
        self.assertEqual((profile["parent_first_name"], profile["parent_last_name"], profile["parent_email"]),
                         ("Grace", "Brooks", "grace@example.edu"))

    def test_names_and_email_are_cleaned_up(self):
        self.post("/signup/student", self.student_form(first_name="  Ella ", last_name=" Brooks", email="  ELLA@Example.edu "))
        user = self.rows("SELECT first_name, last_name, email FROM users WHERE id = 4")[0]
        self.assertEqual(tuple(user), ("Ella", "Brooks", "ella@example.edu"))

    def test_real_world_names_are_accepted(self):
        for i, (first, last) in enumerate([("Mary-Kate", "O'Neil"), ("José", "Nguyễn"), ("李", "华"), ("Jean Paul", "de la Cruz")]):
            with self.subTest(name=f"{first} {last}"):
                client = app.test_client()
                self.client = client
                response = self.post("/signup/student", self.student_form(first_name=first, last_name=last, email=f"n{i}@example.edu"))
                self.assertEqual(response.status_code, 302)

    def test_new_account_can_log_out_and_log_back_in(self):
        self.post("/signup/student", self.student_form())
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/").get_data(as_text=True)).group(1)
        self.client.post("/logout", data={"csrf_token": token})
        self.assertIsNone(self.logged_in_id())
        response = self.client.post("/login", data={"csrf_token": self.token("/login"), "email": "Ella@Example.edu", "password": GOOD_PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.logged_in_id(), 4)

    def test_sign_up_records_last_login_and_ends_with_the_browser(self):
        response = self.post("/signup/student", self.student_form())
        self.assertNotIn("Expires=", response.headers.get("Set-Cookie", ""))
        self.assertEqual(self.rows("SELECT last_login FROM users WHERE id = 4")[0]["last_login"], "2026-12-01T15:00:00Z")

    def test_planted_session_values_do_not_survive_sign_up(self):
        with self.client.session_transaction() as sess:
            sess["planted"] = "by an attacker"
        self.post("/signup/student", self.student_form())
        with self.client.session_transaction() as sess:
            self.assertNotIn("planted", sess)

    def test_extra_form_fields_cannot_choose_the_role_or_status(self):
        # Someone could add role=admin to the form by hand. The route never reads it.
        self.post("/signup/student", self.student_form(role="admin", status="active", user_id="1", is_admin="1"))
        user = self.rows("SELECT role, status FROM users WHERE id = 4")[0]
        self.assertEqual(tuple(user), ("student", "active"))

    def test_email_used_only_as_a_parent_contact_is_still_free(self):
        # parent_email is a contact, not a login, so that address can still sign up for its own account.
        self.post("/signup/student", self.student_form(parent_first_name="Grace", parent_last_name="Brooks", parent_email="grace@example.edu"))
        self.client = app.test_client()
        response = self.post("/signup/parent", self.parent_form(email="grace@example.edu"))
        self.assertEqual(response.status_code, 302)


class TestGraduationYear(SignupTestCase):

    def test_first_and_last_offered_years_work(self):
        for i, year in enumerate(["2026", "2039"]):
            with self.subTest(year=year):
                self.client = app.test_client()
                response = self.post("/signup/student", self.student_form(email=f"y{i}@example.edu", graduation_year=year))
                self.assertEqual(response.status_code, 302)

    def test_years_outside_the_range_are_refused(self):
        for year in ["2025", "2040", "1999", "3000", "0", "-2030"]:
            with self.subTest(year=year):
                self.assertRefused(self.post("/signup/student", self.student_form(graduation_year=year)), GRADUATION_YEAR_ERROR)

    def test_junk_years_are_refused(self):
        for year in ["", "abc", "2030.0", "20 30", "2030; DROP TABLE users", "1e3", None]:
            with self.subTest(year=year):
                self.assertRefused(self.post("/signup/student", self.student_form(graduation_year=year)), GRADUATION_YEAR_ERROR)

    def test_spaces_around_a_year_are_fine(self):
        self.assertEqual(self.post("/signup/student", self.student_form(graduation_year=" 2030 ")).status_code, 302)

    def test_dropdown_offers_exactly_this_year_to_13_ahead(self):
        html = self.client.get("/signup/student").get_data(as_text=True)
        offered = [int(year) for year in re.findall(r'<option value="(\d{4})"', html)]
        self.assertEqual(offered, list(range(2026, 2040)))

    def test_range_moves_forward_on_its_own(self):
        with patch("app.utc_now", return_value=datetime(2027, 9, 1, 12, 0, tzinfo=timezone.utc)):
            self.assertRefused(self.post("/signup/student", self.student_form(graduation_year="2026")), GRADUATION_YEAR_ERROR)
            self.assertEqual(self.post("/signup/student", self.student_form(graduation_year="2040")).status_code, 302)

    def test_new_years_eve_evening_in_boston_is_still_the_old_year(self):
        # 3 AM UTC on January 1 is still 10 PM on December 31 in Boston, so 2026 must still be offered.
        with patch("app.utc_now", return_value=datetime(2027, 1, 1, 3, 0, tzinfo=timezone.utc)):
            self.assertEqual(self.post("/signup/student", self.student_form(graduation_year="2026")).status_code, 302)

    def test_chosen_year_stays_selected_after_a_failed_try(self):
        html = self.post("/signup/student", self.student_form(graduation_year="2033", password="short")).get_data(as_text=True)
        self.assertIn('<option value="2033" selected>', html)


class TestStudentSignupRefused(SignupTestCase):

    def test_each_missing_field_is_refused(self):
        for field in ["first_name", "last_name", "email", "password", "confirm_password", "graduation_year"]:
            with self.subTest(field=field):
                self.assertRefused(self.post("/signup/student", self.student_form(**{field: ""})))
                self.assertRefused(self.post("/signup/student", self.student_form(**{field: None})))  # field missing entirely

    def test_blank_names_are_refused(self):
        self.assertRefused(self.post("/signup/student", self.student_form(first_name="   ")), "Enter a first name.")

    def test_password_rules(self):
        cases = {
            "abc1!": "Password must be at least 10 characters.",
            "abcdefghij!": "Password needs at least one number.",
            "abcdefghij1": "Password needs at least one symbol, like ! or #.",
            "abc def gh 1": "Password needs at least one symbol, like ! or #.",
            "x" * 999 + "1!": "Password can be at most 1000 characters.",
        }
        for password, message in cases.items():
            with self.subTest(password=password[:20]):
                form = self.student_form(password=password, confirm_password=password)
                self.assertRefused(self.post("/signup/student", form), message)

    def test_every_password_problem_shows_at_once(self):
        html = self.post("/signup/student", self.student_form(password="abc", confirm_password="abc")).get_data(as_text=True)
        for message in ["at least 10 characters", "at least one number", "at least one symbol"]:
            self.assertIn(message, html)

    def test_passwords_must_match(self):
        form = self.student_form(confirm_password=GOOD_PASSWORD + "x")
        self.assertRefused(self.post("/signup/student", form), PASSWORD_MISMATCH_ERROR)

    def test_password_case_matters_for_matching(self):
        form = self.student_form(confirm_password=GOOD_PASSWORD.upper())
        self.assertRefused(self.post("/signup/student", form), PASSWORD_MISMATCH_ERROR)

    def test_bad_emails_are_refused(self):
        for email in ["ella", "ella@", "@example.edu", "ella@example", "ella@@example.edu", "el la@example.edu", "x" * 250 + "@example.edu"]:
            with self.subTest(email=email[:30]):
                self.assertRefused(self.post("/signup/student", self.student_form(email=email)))

    def test_taken_email_is_refused_however_it_is_typed(self):
        for email in ["sam@example.edu", "SAM@example.edu", "  Sam@Example.EDU ", "paula@example.edu"]:
            with self.subTest(email=email):
                response = self.post("/signup/student", self.student_form(email=email))
                self.assertRefused(response, EMAIL_TAKEN_ERROR)
                self.assertIn('href="/login"', response.get_data(as_text=True))

    def test_bad_names_are_refused(self):
        for name in ["=HYPERLINK(1)", "+1", "@cmd", "x" * 101, "Ella\tB", "Ella\nB", "El\x00la"]:
            with self.subTest(name=repr(name[:20])):
                self.assertRefused(self.post("/signup/student", self.student_form(first_name=name)))
                self.assertRefused(self.post("/signup/student", self.student_form(last_name=name)))

    def test_half_a_parent_contact_is_refused(self):
        partial = [
            {"parent_first_name": "Grace"},
            {"parent_last_name": "Brooks"},
            {"parent_email": "grace@example.edu"},
            {"parent_first_name": "Grace", "parent_last_name": "Brooks"},
            {"parent_first_name": "Grace", "parent_email": "grace@example.edu"},
            {"parent_last_name": "Brooks", "parent_email": "grace@example.edu"},
        ]
        for fields in partial:
            with self.subTest(fields=fields):
                self.assertRefused(self.post("/signup/student", self.student_form(**fields)), PARENT_CONTACT_ERROR)

    def test_parent_contact_of_only_spaces_counts_as_empty(self):
        form = self.student_form(parent_first_name="   ", parent_last_name=" ", parent_email="  ")
        self.assertEqual(self.post("/signup/student", form).status_code, 302)

    def test_parent_email_must_differ_from_the_student_email(self):
        full = {"parent_first_name": "Grace", "parent_last_name": "Brooks"}
        for parent_email in ["ella@example.edu", " ELLA@example.edu "]:
            with self.subTest(parent_email=parent_email):
                form = self.student_form(parent_email=parent_email, **full)
                self.assertRefused(self.post("/signup/student", form), PARENT_EMAIL_SAME_ERROR)

    def test_bad_parent_details_are_refused(self):
        bad = [
            {"parent_first_name": "=cmd", "parent_last_name": "Brooks", "parent_email": "grace@example.edu"},
            {"parent_first_name": "Grace", "parent_last_name": "B\trooks", "parent_email": "grace@example.edu"},
            {"parent_first_name": "Grace", "parent_last_name": "Brooks", "parent_email": "not-an-email"},
        ]
        for fields in bad:
            with self.subTest(fields=fields):
                self.assertRefused(self.post("/signup/student", self.student_form(**fields)))

    def test_typed_values_come_back_but_passwords_never_do(self):
        form = self.student_form(first_name="Ella", email="ella@example.edu", password="Secret-but-short1", confirm_password="Different-1!!")
        html = self.post("/signup/student", form).get_data(as_text=True)
        self.assertIn('value="Ella"', html)
        self.assertIn('value="ella@example.edu"', html)
        self.assertNotIn("Secret-but-short1", html)
        self.assertNotIn("Different-1!!", html)

    def test_typed_values_are_escaped(self):
        attack = '"><script>alert(1)</script>'
        html = self.post("/signup/student", self.student_form(first_name=attack, password="x")).get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_sql_injection_is_just_text(self):
        attack = "Robert'); DROP TABLE users; --"
        response = self.post("/signup/student", self.student_form(first_name=attack))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.rows("SELECT first_name FROM users WHERE id = 4")[0]["first_name"], attack)
        self.assertEqual(self.user_count(), 4)  # the users table is still there

    def test_missing_csrf_token_is_refused(self):
        response = self.client.post("/signup/student", data=self.student_form())
        self.assertEqual(response.status_code, 400)
        self.assertIn("This form expired", response.get_data(as_text=True))
        self.assertEqual(self.user_count(), 3)

    def test_errors_are_linked_to_their_fields_for_screen_readers(self):
        html = self.post("/signup/student", self.student_form(email="bad")).get_data(as_text=True)
        self.assertIn('aria-describedby="email-errors"', html)
        self.assertIn('id="email-errors"', html)


class TestParentSignup(SignupTestCase):

    def test_new_parent_is_saved_logged_in_and_sent_to_add_a_child(self):
        # Step 7 changed this on purpose: a new parent goes straight to adding a child (was /account in step 6).
        response = self.post("/signup/parent", self.parent_form())
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/children/new")
        user = self.rows("SELECT * FROM users WHERE email = 'rosa@example.edu'")[0]
        self.assertEqual(user["role"], "parent")
        self.assertEqual(self.logged_in_id(), user["id"])
        html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Parent or guardian", html)
        self.assertIn("No children added yet.", html)

    def test_parent_gets_no_student_profile(self):
        self.post("/signup/parent", self.parent_form())
        self.assertEqual(self.rows("SELECT count(*) AS n FROM student_profiles")[0]["n"], 0)

    def test_parent_cannot_act_for_any_existing_child(self):
        # A new parent is linked to nobody, even a child with the same last name.
        self.post("/signup/parent", self.parent_form(last_name="Rivera", email="other.rivera@example.edu"))
        self.assertNotIn("Maya", self.client.get("/account").get_data(as_text=True))

    def test_parent_form_refuses_the_same_problems(self):
        cases = [
            (self.parent_form(first_name=""), "Enter a first name."),
            (self.parent_form(email="sam@example.edu"), EMAIL_TAKEN_ERROR),
            (self.parent_form(email="nope"), None),
            (self.parent_form(password="short1!", confirm_password="short1!"), "Password must be at least 10 characters."),
            (self.parent_form(confirm_password="different-1!"), PASSWORD_MISMATCH_ERROR),
        ]
        for form, message in cases:
            with self.subTest(message=message):
                self.assertRefused(self.post("/signup/parent", form), message)

    def test_extra_fields_cannot_make_an_admin(self):
        self.post("/signup/parent", self.parent_form(role="admin"))
        self.assertEqual(self.rows("SELECT role FROM users WHERE email = 'rosa@example.edu'")[0]["role"], "parent")


class TestAllOrNothing(SignupTestCase):

    def test_if_the_profile_fails_the_account_is_not_saved_either(self):
        # Offer a year the database refuses (2101), so the second write in the transaction fails.
        # The first write (the users row) must be undone, leaving no half-made account.
        with patch("app.graduation_years", return_value=[2101]):
            response = self.post("/signup/student", self.student_form(graduation_year="2101"))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.user_count(), 3)
        self.assertEqual(self.rows("SELECT count(*) AS n FROM users WHERE email = 'ella@example.edu'")[0]["n"], 0)
        self.assertIsNone(self.logged_in_id())

    def test_500_page_shows_no_internal_detail(self):
        with patch("app.graduation_years", return_value=[2101]):
            html = self.post("/signup/student", self.student_form(graduation_year="2101")).get_data(as_text=True)
        for detail in ["CHECK constraint", "IntegrityError", "Traceback", "graduation_year BETWEEN"]:
            self.assertNotIn(detail, html)

    def test_email_taken_at_the_last_moment_gets_the_friendly_message(self):
        # Two sign-ups with one email at the same moment: the first check says "free", then the
        # database's UNIQUE rule refuses the write. The page must say "taken", not crash.
        with patch("app.email_is_taken", side_effect=[False, True]):
            response = self.post("/signup/student", self.student_form(email="sam@example.edu"))
        self.assertRefused(response, EMAIL_TAKEN_ERROR)

    def test_same_race_for_parents(self):
        with patch("app.email_is_taken", side_effect=[False, True]):
            response = self.post("/signup/parent", self.parent_form(email="sam@example.edu"))
        self.assertRefused(response, EMAIL_TAKEN_ERROR)


if __name__ == "__main__":
    unittest.main()
