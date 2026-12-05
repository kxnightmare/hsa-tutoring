# tests/test_admin.py checks the admin view (milestone 8, Budom's decisions):
#   /admin    the admin home: every student account, with a search box
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists out of pages.
import re

# sqlite3 adds extra students straight into the test database.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# escape is the function Jinja uses on page text, so expected text is written exactly as the page writes it.
from markupsafe import escape

# The login world: [1] Sam student, [2] Tia tutor (inactive, can still log in), [3] Dee student (deactivated),
# [4] Paula parent of [5] Maya (a student with no login), [6] Dana admin, [7] José student.
from test_login import FAST_HASH, LoginTestCase

import db
from app import ADMIN_STUDENTS_SHOWN, MAX_SEARCH_LENGTH, app


class AdminTestCase(LoginTestCase):

    # --- helpers ---

    def browser(self, email):
        """A fresh test browser, logged in as this account."""
        client = app.test_client()
        self.login(email, client=client)
        return client

    def admin_page(self, query=None):
        """The admin home as Dana sees it, optionally with ?q=... (passed as a real query value)."""
        client = self.browser("admin@example.edu")
        response = client.get("/admin", query_string={} if query is None else {"q": query})
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def student_items(self, html):
        """The text of each student in the list, tags removed and spaces squeezed. Empty if no list."""
        match = re.search(r'<ul class="session-list" id="students">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        items = re.findall(r"<li>(.*?)</li>", match.group(1), re.S)
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in items]

    def names(self, html):
        """Just the student names in list order (the bold part of each item)."""
        match = re.search(r'<ul class="session-list" id="students">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        return re.findall(r"<strong>(.*?)</strong>", match.group(1))

    def add_students(self, count):
        """Add this many extra active students with no login, named Zed 001, Zed 002, and so on."""
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        for number in range(1, count + 1):
            con.execute(
                "INSERT INTO users (role, first_name, last_name) VALUES ('student', 'Zed', ?)", (f"{number:03d}",)
            )
        con.commit()
        con.close()


class TestWhoCanOpenIt(AdminTestCase):

    def test_admins_only(self):
        self.assertEqual(self.browser("admin@example.edu").get("/admin").status_code, 200)
        # Students, parents, and tutors are logged in but get the 403 page.
        for email in ["sam@example.edu", "paula@example.edu", "tia@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/admin").status_code, 403)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        response = app.test_client().get("/admin")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/login?next=/admin")

    def test_the_403_page_shows_no_student(self):
        html = self.browser("sam@example.edu").get("/admin").get_data(as_text=True)
        for text in ["Maya", "Dee", "José", "dee@example.edu"]:
            with self.subTest(text=text):
                self.assertNotIn(text, html)

    def test_post_is_not_allowed(self):
        # The page only reads. A form sent to it gets 405 Method Not Allowed (CSRF is checked first, so a POST
        # with no token gets 400 instead). Either way nothing is shown or changed.
        response = self.browser("admin@example.edu").post("/admin")
        self.assertIn(response.status_code, (400, 405))

    def test_the_page_is_not_cached(self):
        # Student emails are on this page, so the browser must not keep a copy for the Back button.
        response = self.browser("admin@example.edu").get("/admin")
        self.assertEqual(response.headers["Cache-Control"], "no-store")


class TestLandingAndNav(AdminTestCase):

    def test_admin_lands_on_the_admin_home_after_logging_in(self):
        self.assertEqual(self.login("admin@example.edu").headers["Location"], "/admin")

    def test_dashboard_link_sends_admins_to_the_admin_home(self):
        response = self.browser("admin@example.edu").get("/dashboard")
        self.assertEqual(response.headers["Location"], "/admin")

    def test_admin_nav_link_for_admins_only(self):
        link = '<a class="nav-link" href="/admin">Admin</a>'
        self.assertIn(link, self.browser("admin@example.edu").get("/account").get_data(as_text=True))
        for email in ["sam@example.edu", "paula@example.edu", "tia@example.edu"]:
            with self.subTest(email=email):
                html = self.browser(email).get("/account").get_data(as_text=True)
                self.assertNotIn(link, html)

    def test_a_safe_next_page_still_wins_over_the_admin_home(self):
        # Logging in from a "please log in" redirect returns to that page, the same as for every role.
        response = self.login("admin@example.edu", next_url="/students/1/dashboard")
        self.assertEqual(response.headers["Location"], "/students/1/dashboard")


class TestStudentList(AdminTestCase):

    def test_every_student_and_no_other_role(self):
        html = self.admin_page()
        # Sorted by last name: Diaz, Lee, Park, Rivera.
        self.assertEqual(self.names(html), ["José Diaz", "Sam Lee", "Dee Park", "Maya Rivera"])
        # Paula (parent), Tia (tutor), and Dana (admin) are not students.
        for text in ["Paula", "Tia", "Dana"]:
            with self.subTest(text=text):
                self.assertNotIn(text, " ".join(self.student_items(html)))

    def test_each_item_shows_email_status_and_dashboard_link(self):
        items = self.student_items(self.admin_page())
        self.assertEqual(items[0], "José Diaz · josé@example.edu Manage Dashboard")
        self.assertEqual(items[1], "Sam Lee · sam@example.edu Manage Dashboard")
        # Deactivated students are listed (an admin may need to fix them) and labelled.
        self.assertEqual(items[2], "Dee Park · dee@example.edu · Deactivated Manage Dashboard")
        # A child with no login has no email.
        self.assertEqual(items[3], "Maya Rivera · No login (managed by a parent) Manage Dashboard")

    def test_inactive_students_are_labelled(self):
        self.run_update("UPDATE users SET status = 'inactive' WHERE id = 1")
        self.assertIn("Sam Lee · sam@example.edu · Inactive Manage Dashboard", self.student_items(self.admin_page()))

    def test_dashboard_links_point_to_each_student(self):
        html = self.admin_page()
        for student_id in [7, 1, 3, 5]:
            with self.subTest(student_id=student_id):
                self.assertIn(f'href="/students/{student_id}/dashboard"', html)

    def test_the_links_open_for_the_admin_even_for_a_deactivated_student(self):
        client = self.browser("admin@example.edu")
        for student_id in [7, 1, 3, 5]:
            with self.subTest(student_id=student_id):
                self.assertEqual(client.get(f"/students/{student_id}/dashboard").status_code, 200)

    def test_no_password_hash_or_secret_column_reaches_the_page(self):
        html = self.admin_page()
        self.assertNotIn(FAST_HASH, html)
        self.assertNotIn("password_hash", html)

    def test_names_are_escaped(self):
        self.run_update("UPDATE users SET first_name = '<b>Sam</b>' WHERE id = 1")
        html = self.admin_page()
        self.assertIn(str(escape("<b>Sam</b>")), html)
        self.assertNotIn("<b>Sam</b>", html)

    def test_same_names_keep_a_steady_order(self):
        # Two students called "Sam Lee": the older account (smaller id) comes first, every time.
        self.run_update("INSERT INTO users (role, first_name, last_name) VALUES ('student', 'Sam', 'Lee')")
        html = self.admin_page()
        first = html.index('href="/students/1/dashboard"')
        second = html.index('href="/students/8/dashboard"')
        self.assertLess(first, second)

    def test_no_students_at_all(self):
        # A brand-new database with only the admin in it. (Students cannot simply be deleted from the login world:
        # parent links are never deleted, by design.)
        with app.app_context():
            db.init_db()
        self.run_update(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)",
            ("admin", "Dana", "Admin", "admin@example.edu", FAST_HASH),
        )
        html = self.admin_page()
        self.assertEqual(self.student_items(html), [])
        self.assertIn("No student accounts yet.", html)

    # --- helper for this class ---

    def run_update(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        con.execute(sql, params)
        con.commit()
        con.close()


class TestShownLimit(AdminTestCase):

    def test_exactly_the_limit_shows_no_note(self):
        # 4 students already exist, so this makes exactly ADMIN_STUDENTS_SHOWN.
        self.add_students(ADMIN_STUDENTS_SHOWN - 4)
        html = self.admin_page()
        self.assertEqual(len(self.student_items(html)), ADMIN_STUDENTS_SHOWN)
        self.assertNotIn("Search to find others.", html)

    def test_one_over_the_limit_shows_the_limit_and_a_note(self):
        self.add_students(ADMIN_STUDENTS_SHOWN - 3)
        html = self.admin_page()
        self.assertEqual(len(self.student_items(html)), ADMIN_STUDENTS_SHOWN)
        self.assertIn(f"Showing the first {ADMIN_STUDENTS_SHOWN} students. Search to find others.", html)

    def test_a_search_reaches_students_past_the_limit(self):
        # The extra students' last names are "001" to "100", and digits sort before letters, so they fill the
        # first 100 places. José Diaz drops off the list, and only a search can show him.
        self.add_students(ADMIN_STUDENTS_SHOWN)
        self.assertNotIn("José Diaz", self.names(self.admin_page()))
        self.assertEqual(self.names(self.admin_page("Diaz")), ["José Diaz"])


class TestSearch(AdminTestCase):

    def test_first_name_any_case(self):
        for query in ["sam", "SAM", "Sa"]:
            with self.subTest(query=query):
                self.assertEqual(self.names(self.admin_page(query)), ["Sam Lee"])

    def test_last_name(self):
        # Paula Rivera is a parent, so only Maya comes back.
        self.assertEqual(self.names(self.admin_page("rivera")), ["Maya Rivera"])

    def test_full_name(self):
        self.assertEqual(self.names(self.admin_page("Dee Park")), ["Dee Park"])

    def test_email(self):
        self.assertEqual(self.names(self.admin_page("dee@example")), ["Dee Park"])
        # Every student with a login has an example.edu email. Maya has none, so she does not match.
        self.assertEqual(self.names(self.admin_page("example.edu")), ["José Diaz", "Sam Lee", "Dee Park"])

    def test_part_of_an_accented_name(self):
        self.assertEqual(self.names(self.admin_page("josé")), ["José Diaz"])

    def test_spaces_around_the_search_are_ignored(self):
        self.assertEqual(self.names(self.admin_page("   sam   ")), ["Sam Lee"])

    def test_only_spaces_shows_everyone(self):
        self.assertEqual(len(self.names(self.admin_page("    "))), 4)

    def test_no_match_message(self):
        html = self.admin_page("nobody-has-this-name")
        self.assertEqual(self.student_items(html), [])
        self.assertIn("No students match that search.", html)
        # A "Show all" link clears the search.
        self.assertIn('<a class="child-action" href="/admin">Show all</a>', html)

    def test_wildcards_are_plain_characters(self):
        # % and _ would match everything in LIKE if they were not escaped.
        for query in ["%", "_", "%%", "\\", "\\%"]:
            with self.subTest(query=query):
                self.assertEqual(self.names(self.admin_page(query)), [])

    def test_a_parent_or_tutor_name_finds_no_student(self):
        for query in ["Paula", "Tia", "Dana", "admin@example.edu"]:
            with self.subTest(query=query):
                self.assertEqual(self.names(self.admin_page(query)), [])

    def test_injection_attempts_find_nothing(self):
        for query in ["' OR 1=1 --", "\" OR \"\"=\"", "sam'; DROP TABLE users; --"]:
            with self.subTest(query=query):
                self.assertEqual(self.names(self.admin_page(query)), [])
        # The users table is still there and still complete.
        self.assertEqual(self.db_value("SELECT count(*) FROM users"), 7)

    def test_the_search_box_keeps_the_search_escaped(self):
        html = self.admin_page('<script>"x"</script>')
        typed = '<script>"x"</script>'
        self.assertIn('value="' + str(escape(typed)) + '"', html)
        self.assertNotIn(typed, html)

    def test_a_long_search_is_cut_to_the_limit(self):
        query = "s" * (MAX_SEARCH_LENGTH + 50)
        html = self.admin_page(query)
        self.assertIn(f'value="{"s" * MAX_SEARCH_LENGTH}"', html)
        self.assertNotIn("s" * (MAX_SEARCH_LENGTH + 1), html)
        self.assertIn(f'maxlength="{MAX_SEARCH_LENGTH}"', html)

    def test_the_cut_happens_before_matching(self):
        # "Sam" followed by 200 spaces then junk: the junk lies past the limit, so after the cut and the trim
        # only "Sam" is left.
        self.assertEqual(self.names(self.admin_page("Sam" + " " * 200 + "junk")), ["Sam Lee"])

    def test_control_characters_find_nothing_and_do_not_crash(self):
        for query in ["\x00", "sam\x00", "\t", "\n"]:
            with self.subTest(query=repr(query)):
                client = self.browser("admin@example.edu")
                self.assertEqual(client.get("/admin", query_string={"q": query}).status_code, 200)

    def test_repeated_q_uses_the_first(self):
        client = self.browser("admin@example.edu")
        html = client.get("/admin?q=sam&q=dee").get_data(as_text=True)
        self.assertEqual(self.names(html), ["Sam Lee"])


if __name__ == "__main__":
    unittest.main()
