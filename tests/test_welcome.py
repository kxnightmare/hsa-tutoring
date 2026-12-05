# tests/test_welcome.py checks the welcome step (milestone 4, step 7):
#   /welcome, /students/<id>/welcome (a student's three questions), /children/new (a parent adds a child),
#   and the welcome parts of the account page.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# os sets the SECRET_KEY before the app is imported, and builds the temporary database path.
import os

# re pulls the CSRF token out of a page's HTML.
import re

# sqlite3 sets up the test database and reads what the pages saved.
import sqlite3

# tempfile gives each test its own throwaway folder for the database file.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# datetime builds a fixed "now", so the offered graduation years are the same every run.
from datetime import datetime, timezone

# patch temporarily replaces a function during one test.
from unittest.mock import patch

os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

from werkzeug.security import generate_password_hash

import db
from app import (
    CHILD_LIMIT_ERROR,
    FORMAT_ERROR,
    GOAL_ERROR,
    MAX_CHILDREN,
    SUBJECTS_INVALID_ERROR,
    SUBJECTS_MISSING_ERROR,
    app,
)

PASSWORD = "correct-horse-7!"
FAST_HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")
NOW = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)

# Account ids in the test world.
SAM, KIM, PAULA, SOFIA, LIA, CARL, REX, TIA, DANA, NOPROF = range(1, 11)
# Subject ids: Algebra, Biology, Chemistry are active. Latin is retired.
ALGEBRA, BIOLOGY, CHEMISTRY, LATIN = 1, 2, 3, 4


class WelcomeTestCase(unittest.TestCase):
    """
    The test world:
      [1] Sam     student with a profile, has NOT answered the welcome questions
      [2] Kim     student with a profile, answered: online, class_help, Algebra
      [3] Paula   parent of Sofia and Lia
      [4] Sofia   Paula's child (no login), profile, not answered yet
      [5] Lia     Paula's child (no login), profile, DEACTIVATED
      [6] Carl    parent of Rex
      [7] Rex     Carl's child (no login), profile, answered: in_person, test_prep, Chemistry
      [8] Tia     tutor
      [9] Dana    admin
      [10] Noprof student with a login but no student profile (made before sign-up existed)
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
            ("student", "Kim", "Park", "kim@example.edu", FAST_HASH, "active"),
            ("parent", "Paula", "Rivera", "paula@example.edu", FAST_HASH, "active"),
            ("student", "Sofia", "Rivera", None, None, "active"),
            ("student", "Lia", "Rivera", None, None, "deactivated"),
            ("parent", "Carl", "Stone", "carl@example.edu", FAST_HASH, "active"),
            ("student", "Rex", "Stone", None, None, "active"),
            ("tutor", "Tia", "Ng", "tia@example.edu", FAST_HASH, "active"),
            ("admin", "Dana", "Admin", "admin@example.edu", FAST_HASH, "active"),
            ("student", "Noprof", "Old", "noprof@example.edu", FAST_HASH, "active"),
        ]
        for row in users:
            con.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash, status) VALUES (?, ?, ?, ?, ?, ?)", row
            )
        for name in ["Algebra", "Biology", "Chemistry", "Latin"]:
            con.execute("INSERT INTO subjects (name) VALUES (?)", (name,))
        con.execute("UPDATE subjects SET status = 'retired' WHERE id = ?", (LATIN,))
        for parent, child in [(PAULA, SOFIA), (PAULA, LIA), (CARL, REX)]:
            con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (parent, child))
        for student, year in [(SAM, 2028), (KIM, 2029), (SOFIA, 2033), (LIA, 2031), (REX, 2030)]:
            con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, ?)", (student, year))
        con.execute("INSERT INTO student_intake (student_id, format_preference, goal) VALUES (?, 'online', 'class_help')", (KIM,))
        con.execute("INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)", (KIM, ALGEBRA))
        con.execute("INSERT INTO student_intake (student_id, format_preference, goal) VALUES (?, 'in_person', 'test_prep')", (REX,))
        con.execute("INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)", (REX, CHEMISTRY))
        con.commit()
        con.close()

        clock = patch("app.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

        self.client = app.test_client()

    def tearDown(self):
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()

    # --- helpers ---

    def login(self, email):
        html = self.client.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        response = self.client.post("/login", data={"csrf_token": token, "email": email, "password": PASSWORD})
        self.assertEqual(response.status_code, 302, f"login failed for {email}")

    def token(self):
        """A logged-in browser's CSRF token, read from the logout form in the nav."""
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def post(self, path, data, with_token=True):
        data = dict(data)
        if with_token:
            data["csrf_token"] = self.token()
        return self.client.post(path, data=data)

    def answers(self, subjects=(ALGEBRA,), format="online", goal="test_prep", **extra):
        form = {"subjects": [str(s) for s in subjects], "format": format, "goal": goal}
        form.update(extra)
        return {k: v for k, v in form.items() if v is not None}

    def child_form(self, **changes):
        form = {"first_name": "Lucia", "last_name": "Rivera", "graduation_year": "2036", "next_step": "done"}
        form.update(self.answers(subjects=(BIOLOGY,), format="either", goal="getting_ahead"))
        form.update(changes)
        return {k: v for k, v in form.items() if v is not None}

    def rows(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def value(self, sql, params=()):
        return self.rows(sql, params)[0][0]

    def picked(self, student_id):
        """{subject_id: status} for every subject row this student has ever had."""
        return {r["subject_id"]: r["status"] for r in self.rows(
            "SELECT subject_id, status FROM student_intake_subjects WHERE student_id = ?", (student_id,))}

    def run_sql(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(sql, params)
        con.commit()
        con.close()


class TestWelcomeRouting(WelcomeTestCase):

    def test_logged_out_visitor_is_sent_to_log_in(self):
        response = self.client.get("/welcome")
        self.assertEqual(response.headers["Location"], "/login?next=/welcome")

    def test_each_role_goes_to_the_right_place(self):
        expected = {"sam@example.edu": f"/students/{SAM}/welcome", "paula@example.edu": "/children/new",
                    "tia@example.edu": "/account", "admin@example.edu": "/account"}
        for email, location in expected.items():
            with self.subTest(email=email):
                self.client = app.test_client()
                self.login(email)
                self.assertEqual(self.client.get("/welcome").headers["Location"], location)


class TestStudentWelcomePage(WelcomeTestCase):

    def test_page_offers_active_subjects_only(self):
        self.login("sam@example.edu")
        html = self.client.get(f"/students/{SAM}/welcome").get_data(as_text=True)
        for name in ["Algebra", "Biology", "Chemistry"]:
            self.assertIn(name, html)
        self.assertNotIn("Latin", html)
        self.assertIn("Welcome, Sam", html)
        self.assertIn("Skip for now", html)

    def test_existing_answers_are_already_selected(self):
        self.login("kim@example.edu")
        html = self.client.get(f"/students/{KIM}/welcome").get_data(as_text=True)
        self.assertRegex(html, r'value="1"\s+checked')            # Algebra
        self.assertNotRegex(html, r'value="2"\s+checked')         # Biology
        self.assertRegex(html, r'value="online" checked')
        self.assertRegex(html, r'value="class_help" checked')

    def test_saving_stores_answers_and_opens_matching_tutors(self):
        self.login("sam@example.edu")
        response = self.post(f"/students/{SAM}/welcome", self.answers(subjects=(CHEMISTRY, BIOLOGY), format="in_person", goal="class_help"))
        self.assertEqual(response.status_code, 302)
        # The first subject in A to Z order (Biology, id 2), plus the format.
        self.assertEqual(response.headers["Location"], "/tutors?subject=2&format=in_person")
        intake = self.rows("SELECT format_preference, goal FROM student_intake WHERE student_id = ?", (SAM,))[0]
        self.assertEqual(tuple(intake), ("in_person", "class_help"))
        self.assertEqual(self.picked(SAM), {BIOLOGY: "active", CHEMISTRY: "active"})

    def test_either_means_no_format_filter(self):
        self.login("sam@example.edu")
        response = self.post(f"/students/{SAM}/welcome", self.answers(format="either"))
        self.assertEqual(response.headers["Location"], "/tutors?subject=1")

    def test_changing_answers_updates_instead_of_duplicating(self):
        self.login("kim@example.edu")
        self.post(f"/students/{KIM}/welcome", self.answers(subjects=(BIOLOGY,), format="either", goal="other"))
        self.assertEqual(self.value("SELECT count(*) FROM student_intake WHERE student_id = ?", (KIM,)), 1)
        self.assertEqual(self.value("SELECT goal FROM student_intake WHERE student_id = ?", (KIM,)), "other")

    def test_unpicked_subjects_are_removed_not_deleted_and_can_come_back(self):
        self.login("kim@example.edu")
        self.post(f"/students/{KIM}/welcome", self.answers(subjects=(BIOLOGY,)))
        self.assertEqual(self.picked(KIM), {ALGEBRA: "removed", BIOLOGY: "active"})
        self.post(f"/students/{KIM}/welcome", self.answers(subjects=(ALGEBRA, BIOLOGY)))
        self.assertEqual(self.picked(KIM), {ALGEBRA: "active", BIOLOGY: "active"})
        self.assertEqual(self.value("SELECT count(*) FROM student_intake_subjects WHERE student_id = ?", (KIM,)), 2)

    def test_duplicate_subject_ids_are_saved_once(self):
        self.login("sam@example.edu")
        self.post(f"/students/{SAM}/welcome", self.answers(subjects=(ALGEBRA, ALGEBRA, ALGEBRA)))
        self.assertEqual(self.picked(SAM), {ALGEBRA: "active"})

    def test_missing_answers_are_refused_and_nothing_is_saved(self):
        self.login("sam@example.edu")
        cases = [
            (self.answers(subjects=()), SUBJECTS_MISSING_ERROR),
            (self.answers(format=None), FORMAT_ERROR),
            (self.answers(goal=None), GOAL_ERROR),
            (self.answers(format=""), FORMAT_ERROR),
        ]
        for form, message in cases:
            with self.subTest(message=message):
                response = self.post(f"/students/{SAM}/welcome", form)
                self.assertEqual(response.status_code, 400)
                self.assertIn(message, response.get_data(as_text=True))
        self.assertEqual(self.value("SELECT count(*) FROM student_intake WHERE student_id = ?", (SAM,)), 0)

    def test_made_up_answers_are_refused(self):
        self.login("sam@example.edu")
        cases = [
            (self.answers(format="Online"), FORMAT_ERROR),
            (self.answers(format="both"), FORMAT_ERROR),
            (self.answers(goal="fun"), GOAL_ERROR),
            (self.answers(goal="'; DROP TABLE users; --"), GOAL_ERROR),
        ]
        for form, message in cases:
            with self.subTest(form=form):
                self.assertEqual(self.post(f"/students/{SAM}/welcome", form).status_code, 400)
        self.assertEqual(self.value("SELECT count(*) FROM student_intake"), 2)  # only Kim's and Rex's

    def test_bad_subject_ids_are_refused(self):
        # Retired Latin, ids that do not exist, text, injection, and numbers too big for SQLite.
        self.login("sam@example.edu")
        for bad in [str(LATIN), "999", "0", "-1", "abc", "1 OR 1=1", "1.0", "", str(2**70)]:
            with self.subTest(subject=bad):
                form = self.answers()
                form["subjects"] = [str(ALGEBRA), bad]
                response = self.post(f"/students/{SAM}/welcome", form)
                self.assertEqual(response.status_code, 400)
                self.assertIn(SUBJECTS_INVALID_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.picked(SAM), {})

    def test_answers_stay_selected_after_a_refused_try(self):
        self.login("sam@example.edu")
        html = self.post(f"/students/{SAM}/welcome", self.answers(subjects=(BIOLOGY,), goal=None)).get_data(as_text=True)
        self.assertRegex(html, r'value="2"\s+checked')
        self.assertRegex(html, r'value="online" checked')

    def test_missing_csrf_token_is_refused(self):
        self.login("sam@example.edu")
        response = self.post(f"/students/{SAM}/welcome", self.answers(), with_token=False)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.picked(SAM), {})


class TestWelcomeAccess(WelcomeTestCase):
    """Every welcome page checks can_act_for first. Not allowed looks exactly like not found (404)."""

    def assertNoAccess(self, student_id):
        self.assertEqual(self.client.get(f"/students/{student_id}/welcome").status_code, 404)
        before = self.picked(student_id) if isinstance(student_id, int) and student_id < 100 else None
        self.assertEqual(self.post(f"/students/{student_id}/welcome", self.answers(subjects=(BIOLOGY,))).status_code, 404)
        if before is not None:
            self.assertEqual(self.picked(student_id), before)

    def test_student_cannot_open_another_students_page(self):
        self.login("sam@example.edu")
        for other in [KIM, SOFIA, REX]:
            with self.subTest(student=other):
                self.assertNoAccess(other)

    def test_parent_cannot_open_another_familys_child_or_a_deactivated_child(self):
        self.login("paula@example.edu")
        self.assertNoAccess(REX)
        self.assertNoAccess(LIA)
        self.assertNoAccess(SAM)

    def test_tutor_cannot_open_any_student_page(self):
        self.login("tia@example.edu")
        self.assertNoAccess(SAM)

    def test_missing_and_huge_ids_are_404(self):
        self.login("admin@example.edu")
        for student_id in [999, 2**63, 2**70]:
            with self.subTest(student_id=student_id):
                self.assertEqual(self.client.get(f"/students/{student_id}/welcome").status_code, 404)

    def test_non_student_ids_are_404(self):
        self.login("admin@example.edu")
        for user_id in [PAULA, TIA, DANA]:
            with self.subTest(user_id=user_id):
                self.assertEqual(self.client.get(f"/students/{user_id}/welcome").status_code, 404)

    def test_student_without_a_profile_gets_404_even_for_their_own_page(self):
        self.login("noprof@example.edu")
        self.assertEqual(self.client.get(f"/students/{NOPROF}/welcome").status_code, 404)

    def test_logged_out_visitor_is_sent_to_log_in(self):
        response = self.client.get(f"/students/{SAM}/welcome")
        self.assertEqual(response.headers["Location"], f"/login?next=/students/{SAM}/welcome")

    def test_404_for_not_allowed_looks_the_same_as_not_found(self):
        self.login("sam@example.edu")
        not_allowed = self.client.get(f"/students/{KIM}/welcome").get_data(as_text=True)
        not_found = self.client.get("/students/999/welcome").get_data(as_text=True)
        self.assertEqual(not_allowed, not_found)

    def test_parent_answers_for_their_child_and_returns_to_account(self):
        self.login("paula@example.edu")
        html = self.client.get(f"/students/{SOFIA}/welcome").get_data(as_text=True)
        self.assertIn("Welcome questions for Sofia", html)
        self.assertIn("Back to Account", html)
        response = self.post(f"/students/{SOFIA}/welcome", self.answers(subjects=(BIOLOGY,)))
        self.assertEqual(response.headers["Location"], "/account")
        self.assertEqual(self.picked(SOFIA), {BIOLOGY: "active"})
        account = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Saved the answers for Sofia.", account)
        # A flash message shows once only.
        self.assertNotIn("Saved the answers for Sofia.", self.client.get("/account").get_data(as_text=True))

    def test_admin_can_answer_for_any_student(self):
        self.login("admin@example.edu")
        self.assertEqual(self.client.get(f"/students/{REX}/welcome").status_code, 200)
        self.assertEqual(self.client.get(f"/students/{LIA}/welcome").status_code, 200)  # even deactivated


class TestAddChild(WelcomeTestCase):

    def test_only_parents_can_add_children(self):
        for email in ["sam@example.edu", "tia@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.client = app.test_client()
                self.login(email)
                self.assertEqual(self.client.get("/children/new").status_code, 403)
                self.assertEqual(self.post("/children/new", self.child_form()).status_code, 403)
        self.assertEqual(self.value("SELECT count(*) FROM users WHERE first_name = 'Lucia'"), 0)

    def test_logged_out_visitor_is_sent_to_log_in(self):
        self.assertEqual(self.client.get("/children/new").headers["Location"], "/login?next=/children/new")

    def test_last_name_is_prefilled_with_the_parents(self):
        self.login("carl@example.edu")
        self.assertIn('value="Stone"', self.client.get("/children/new").get_data(as_text=True))

    def test_adding_a_child_saves_everything(self):
        self.login("paula@example.edu")
        response = self.post("/children/new", self.child_form())
        self.assertEqual(response.headers["Location"], "/account")
        child = self.rows("SELECT * FROM users WHERE first_name = 'Lucia'")[0]
        self.assertEqual((child["role"], child["email"], child["password_hash"], child["status"]), ("student", None, None, "active"))
        cid = child["id"]
        self.assertEqual(self.value("SELECT status FROM parent_students WHERE parent_id = ? AND student_id = ?", (PAULA, cid)), "active")
        self.assertEqual(self.value("SELECT graduation_year FROM student_profiles WHERE user_id = ?", (cid,)), 2036)
        self.assertEqual(tuple(self.rows("SELECT format_preference, goal FROM student_intake WHERE student_id = ?", (cid,))[0]),
                         ("either", "getting_ahead"))
        self.assertEqual(self.picked(cid), {BIOLOGY: "active"})
        html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Added Lucia.", html)
        self.assertIn("Lucia Rivera", html)

    def test_add_another_comes_back_to_the_form(self):
        self.login("paula@example.edu")
        response = self.post("/children/new", self.child_form(next_step="add_another"))
        self.assertEqual(response.headers["Location"], "/children/new")
        self.assertIn("Added Lucia.", self.client.get("/children/new").get_data(as_text=True))

    def test_unknown_or_missing_button_value_finishes(self):
        self.login("paula@example.edu")
        for step in ["anything", None]:
            with self.subTest(next_step=step):
                response = self.post("/children/new", self.child_form(next_step=step, first_name=f"Kid{step}"))
                self.assertEqual(response.headers["Location"], "/account")

    def test_new_child_belongs_only_to_this_parent(self):
        self.login("paula@example.edu")
        self.post("/children/new", self.child_form())
        cid = self.value("SELECT id FROM users WHERE first_name = 'Lucia'")
        self.assertEqual(self.client.get(f"/students/{cid}/welcome").status_code, 200)
        self.client = app.test_client()
        self.login("carl@example.edu")
        self.assertEqual(self.client.get(f"/students/{cid}/welcome").status_code, 404)

    def test_extra_fields_cannot_give_the_child_a_login_or_another_parent(self):
        self.login("paula@example.edu")
        self.post("/children/new", self.child_form(email="lucia@example.edu", password="Sneaky-pass-1",
                                                     role="admin", parent_id=str(CARL), status="deactivated"))
        child = self.rows("SELECT * FROM users WHERE first_name = 'Lucia'")[0]
        self.assertEqual((child["role"], child["email"], child["password_hash"], child["status"]), ("student", None, None, "active"))
        self.assertEqual([r["parent_id"] for r in self.rows("SELECT parent_id FROM parent_students WHERE student_id = ?", (child["id"],))], [PAULA])

    def test_child_cannot_log_in(self):
        self.login("paula@example.edu")
        self.post("/children/new", self.child_form())
        other = app.test_client()
        html = other.get("/login").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        for email in ["", "lucia", "lucia@example.edu", "None"]:
            other.post("/login", data={"csrf_token": token, "email": email, "password": ""})
            with other.session_transaction() as sess:
                self.assertIsNone(sess.get("user_id"))

    def test_bad_child_details_are_refused_and_nothing_is_saved(self):
        self.login("paula@example.edu")
        before = self.value("SELECT count(*) FROM users")
        cases = [
            self.child_form(first_name=""),
            self.child_form(last_name="  "),
            self.child_form(first_name="=cmd"),
            self.child_form(first_name="x" * 101),
            self.child_form(first_name="Lu\ncia"),
            self.child_form(graduation_year="2025"),
            self.child_form(graduation_year="2040"),
            self.child_form(graduation_year="abc"),
            self.child_form(graduation_year=None),
            self.child_form(subjects=[]),
            self.child_form(subjects=[str(LATIN)]),
            self.child_form(format="both"),
            self.child_form(goal=None),
        ]
        for form in cases:
            with self.subTest(form={k: v for k, v in form.items() if k != "csrf_token"}):
                self.assertEqual(self.post("/children/new", form).status_code, 400)
        self.assertEqual(self.value("SELECT count(*) FROM users"), before)
        self.assertEqual(self.value("SELECT count(*) FROM parent_students"), 3)

    def test_typed_values_come_back_after_a_refused_try(self):
        self.login("paula@example.edu")
        html = self.post("/children/new", self.child_form(first_name="Lucia", goal=None)).get_data(as_text=True)
        self.assertIn('value="Lucia"', html)
        self.assertIn('<option value="2036" selected>', html)
        self.assertRegex(html, r'value="2"\s+checked')

    def test_child_names_are_escaped_everywhere(self):
        self.login("paula@example.edu")
        self.post("/children/new", self.child_form(first_name="<b>Lu</b>"))
        html = self.client.get("/account").get_data(as_text=True)
        self.assertNotIn("<b>Lu</b>", html)
        self.assertIn("&lt;b&gt;Lu&lt;/b&gt;", html)

    def test_missing_csrf_token_is_refused(self):
        self.login("paula@example.edu")
        self.assertEqual(self.post("/children/new", self.child_form(), with_token=False).status_code, 400)
        self.assertEqual(self.value("SELECT count(*) FROM users WHERE first_name = 'Lucia'"), 0)

    def test_if_any_part_fails_no_half_made_child_is_left(self):
        # The answers are the last write. Making it fail must undo the account, link, and profile too.
        self.login("paula@example.edu")
        with patch("app.save_intake", side_effect=sqlite3.IntegrityError("simulated failure")):
            response = self.post("/children/new", self.child_form())
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.value("SELECT count(*) FROM users WHERE first_name = 'Lucia'"), 0)
        self.assertEqual(self.value("SELECT count(*) FROM parent_students"), 3)
        self.assertEqual(self.value("SELECT count(*) FROM student_profiles"), 5)


class TestChildLimit(WelcomeTestCase):

    def fill_to(self, count):
        """Give Paula active children until she has count of them (she starts with 2)."""
        existing = self.value("SELECT count(*) FROM parent_students WHERE parent_id = ? AND status = 'active'", (PAULA,))
        for i in range(count - existing):
            self.run_sql("INSERT INTO users (role, first_name, last_name) VALUES ('student', ?, 'Rivera')", (f"Kid{i}",))
            child = self.value("SELECT max(id) FROM users")
            self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (PAULA, child))

    def test_one_below_the_limit_can_still_add(self):
        self.fill_to(MAX_CHILDREN - 1)
        self.login("paula@example.edu")
        self.assertEqual(self.post("/children/new", self.child_form()).status_code, 302)

    def test_at_the_limit_the_form_is_replaced_by_a_message(self):
        self.fill_to(MAX_CHILDREN)
        self.login("paula@example.edu")
        html = self.client.get("/children/new").get_data(as_text=True)
        self.assertIn(CHILD_LIMIT_ERROR, html)
        self.assertNotIn('name="first_name"', html)
        self.assertNotIn("Add a child", self.client.get("/account").get_data(as_text=True))

    def test_at_the_limit_a_hand_made_post_is_refused(self):
        self.fill_to(MAX_CHILDREN)
        self.login("paula@example.edu")
        before = self.value("SELECT count(*) FROM users")
        self.assertEqual(self.post("/children/new", self.child_form()).status_code, 400)
        self.assertEqual(self.value("SELECT count(*) FROM users"), before)

    def test_removed_links_do_not_count_toward_the_limit(self):
        self.fill_to(MAX_CHILDREN)
        # Give Kim (who has a login) a removed link to Paula: it must not count.
        self.run_sql("INSERT INTO parent_students (parent_id, student_id, status) VALUES (?, ?, 'removed')", (PAULA, KIM))
        newest = self.value("SELECT max(student_id) FROM parent_students WHERE parent_id = ?", (PAULA,))
        # Swap one active login-free child for a second parent, then remove Paula's link to it.
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (CARL, newest))
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = ? AND student_id = ?", (PAULA, newest))
        self.login("paula@example.edu")
        self.assertEqual(self.post("/children/new", self.child_form()).status_code, 302)


class TestAccountWelcomeParts(WelcomeTestCase):

    def test_student_who_skipped_sees_a_reminder(self):
        self.login("sam@example.edu")
        html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Finish the welcome questions", html)
        self.assertIn(f'href="/students/{SAM}/welcome"', html)

    def test_student_with_answers_sees_them_as_labels(self):
        self.login("kim@example.edu")
        html = self.client.get("/account").get_data(as_text=True)
        for text in ["Algebra", "Online", "Help with a class", "Change answers"]:
            with self.subTest(text=text):
                self.assertIn(text, html)
        self.assertNotIn("class_help", html)  # the code is never shown, only its label

    def test_removed_subjects_are_not_listed(self):
        self.run_sql("UPDATE student_intake_subjects SET status = 'removed' WHERE student_id = ?", (KIM,))
        self.run_sql("INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)", (KIM, BIOLOGY))
        self.login("kim@example.edu")
        html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Biology", html)
        self.assertNotIn("Algebra", html)

    def test_parent_sees_each_child_with_the_right_link(self):
        self.login("carl@example.edu")
        self.run_sql("INSERT INTO users (role, first_name, last_name) VALUES ('student', 'Ivy', 'Stone')")
        ivy = self.value("SELECT max(id) FROM users")
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (CARL, ivy))
        html = self.client.get("/account").get_data(as_text=True)
        self.assertRegex(html, rf'href="/students/{REX}/welcome">\s*Change answers')
        self.assertRegex(html, rf'href="/students/{ivy}/welcome">\s*Finish welcome questions')
        self.assertIn('href="/children/new"', html)

    def test_tutors_and_admins_have_no_welcome_section(self):
        self.login("tia@example.edu")
        html = self.client.get("/account").get_data(as_text=True)
        self.assertNotIn("Welcome answers", html)
        self.assertNotIn("Finish the welcome questions", html)


class TestSignupLeadsIntoWelcome(WelcomeTestCase):
    """The full path a new family takes: sign up, then the welcome step."""

    def test_new_student_signs_up_then_answers(self):
        html = self.client.get("/signup/student").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        self.client.post("/signup/student", data={
            "csrf_token": token, "first_name": "Ella", "last_name": "Brooks", "email": "ella@example.edu",
            "password": "Correct-horse-7", "confirm_password": "Correct-horse-7", "graduation_year": "2029",
        })
        page = self.client.get("/welcome", follow_redirects=True).get_data(as_text=True)
        self.assertIn("Welcome, Ella", page)

    def test_new_parent_signs_up_then_adds_two_children(self):
        html = self.client.get("/signup/parent").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        response = self.client.post("/signup/parent", data={
            "csrf_token": token, "first_name": "Rosa", "last_name": "Diaz", "email": "rosa@example.edu",
            "password": "Correct-horse-7", "confirm_password": "Correct-horse-7",
        })
        self.assertEqual(response.headers["Location"], "/children/new")
        self.post("/children/new", self.child_form(first_name="Ana", last_name="Diaz", next_step="add_another"))
        self.post("/children/new", self.child_form(first_name="Ben", last_name="Diaz", next_step="done"))
        html = self.client.get("/account").get_data(as_text=True)
        self.assertIn("Ana Diaz", html)
        self.assertIn("Ben Diaz", html)


if __name__ == "__main__":
    unittest.main()
