# tests/test_login.py checks the login page, logout, the login cookie, CSRF protection,
# and rate limiting (milestone 4).
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# os sets the SECRET_KEY before the app is imported, and builds the temporary database path.
import os

# re pulls the CSRF token out of the page's HTML, the same way a browser would submit it.
import re

# sqlite3 lets tests look straight into the database (failed_logins, last_login).
import sqlite3

# tempfile gives each test its own throwaway folder for the database file.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# datetime builds fixed times for moving the clock in rate-limit tests.
from datetime import datetime, timedelta, timezone

# patch temporarily replaces a function (here: app.utc_now) during one test.
from unittest.mock import patch

# The app refuses to start without a SECRET_KEY. Tests use a harmless placeholder.
os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

# werkzeug makes real password hashes for the test accounts.
from werkzeug.security import generate_password_hash

import db
from app import LOCKOUT_ERROR, LOGIN_ERROR, MAX_FAILED_LOGINS, MISSING_FIELDS_ERROR, app

# The password every test account uses.
PASSWORD = "correct-horse-7!"

# A real hash, made with fast settings so the tests do not take ages. (The site itself uses werkzeug's
# slow default. The schema accepts both kinds, since both start with "pbkdf2:" or "scrypt:".)
FAST_HASH = generate_password_hash(PASSWORD, method="pbkdf2:sha256:1000")

# A fixed "now" for rate-limit tests, so every run gets the same result.
NOW = datetime(2026, 12, 1, 15, 0, 0, tzinfo=timezone.utc)


class LoginTestCase(unittest.TestCase):
    """
    Each test gets a fresh database with these accounts (all with PASSWORD unless noted):
      [1] Sam    student, active                sam@example.edu
      [2] Tia    tutor, inactive (on a break)   tia@example.edu
      [3] Dee    student, deactivated           dee@example.edu
      [4] Paula  parent, active                 paula@example.edu
      [5] Maya   student with NO login (Paula's child)
      [6] Dana   admin, active                  admin@example.edu
      [7] José   student, active                josé@example.edu (accented, for normalize_email)
    """

    def setUp(self):
        # Point the app at a fresh database file in a temporary folder, and build the tables.
        self.tmp = tempfile.TemporaryDirectory()
        self.real_db_path = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.tmp.name, "test.db")
        with app.app_context():
            db.init_db()

        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        users = [
            ("student", "Sam", "Lee", "sam@example.edu", FAST_HASH, "active"),
            ("tutor", "Tia", "Ng", "tia@example.edu", FAST_HASH, "inactive"),
            ("student", "Dee", "Park", "dee@example.edu", FAST_HASH, "deactivated"),
            ("parent", "Paula", "Rivera", "paula@example.edu", FAST_HASH, "active"),
            ("student", "Maya", "Rivera", None, None, "active"),
            ("admin", "Dana", "Admin", "admin@example.edu", FAST_HASH, "active"),
            ("student", "José", "Diaz", "josé@example.edu", FAST_HASH, "active"),
        ]
        for role, first, last, email, password_hash, status in users:
            con.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash, status) VALUES (?, ?, ?, ?, ?, ?)",
                (role, first, last, email, password_hash, status),
            )
        con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 5)")
        con.commit()
        con.close()

        # The test client acts like one browser: it keeps cookies between requests.
        self.client = app.test_client()

    def tearDown(self):
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()

    # --- helpers ---

    def token(self, client=None, path="/login"):
        """Load a page and pull out its CSRF token, like a browser reading the hidden field."""
        html = (client or self.client).get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def login(self, email, password=PASSWORD, remember=False, next_url=None, client=None):
        """Submit the login form with a valid token and return the response."""
        client = client or self.client
        data = {"csrf_token": self.token(client), "email": email, "password": password}
        if remember:
            data["remember"] = "on"
        if next_url is not None:
            data["next"] = next_url
        return client.post("/login", data=data)

    def logged_in_id(self, client=None):
        """The user id stored in the login cookie, or None."""
        with (client or self.client).session_transaction() as sess:
            return sess.get("user_id")

    def db_value(self, sql, params=()):
        """Read one value straight from the test database."""
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            return con.execute(sql, params).fetchone()[0]
        finally:
            con.close()

    def failures(self, email=None):
        """How many failed logins are recorded (for one email, or in total)."""
        if email is None:
            return self.db_value("SELECT count(*) FROM failed_logins")
        return self.db_value("SELECT count(*) FROM failed_logins WHERE email = ?", (email,))


class TestLoginPage(LoginTestCase):

    def test_page_loads_with_a_csrf_token_and_post_form(self):
        response = self.client.get("/login")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn('method="post"', html)
        self.assertRegex(html, r'name="csrf_token" value="[^"]+"')

    def test_email_forms_turn_off_the_browsers_own_email_check(self):
        # Browsers check type="email" with old rules that reject accented letters, which blocked
        # josé@example.edu from even submitting. novalidate leaves all checking to the server.
        for path in ["/login", "/signup/student", "/signup/parent"]:
            with self.subTest(path=path):
                html = self.client.get(path).get_data(as_text=True)
                form_tag = re.search(r'<form class="auth-form"[^>]*>', html).group(0)
                self.assertIn("novalidate", form_tag)

    def test_nav_shows_log_in_when_logged_out(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('href="/login"', html)
        self.assertNotIn("Log out", html)


class TestCsrf(LoginTestCase):
    """Step 1 of milestone 4: forms without a valid token are refused before any code runs."""

    def test_login_without_token_is_refused(self):
        response = self.client.post("/login", data={"email": "sam@example.edu", "password": PASSWORD})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.logged_in_id())

    def test_login_with_wrong_token_is_refused(self):
        self.client.get("/login")
        response = self.client.post("/login", data={"csrf_token": "forged", "email": "sam@example.edu", "password": PASSWORD})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.logged_in_id())

    def test_token_from_another_browser_is_refused(self):
        # A token is tied to the browser's own session, so an attacker cannot reuse theirs.
        attacker = app.test_client()
        stolen = self.token(attacker)
        self.client.get("/login")
        response = self.client.post("/login", data={"csrf_token": stolen, "email": "sam@example.edu", "password": PASSWORD})
        self.assertEqual(response.status_code, 400)

    def test_refused_form_gets_the_friendly_page_with_no_internal_detail(self):
        html = self.client.post("/login", data={}).get_data(as_text=True)
        self.assertIn("This form expired", html)
        self.assertNotIn("CSRF token", html)  # Flask-WTF's internal error wording stays out of the page
        self.assertNotIn("Traceback", html)

    def test_refused_login_is_not_counted_as_a_failure(self):
        self.client.post("/login", data={"email": "sam@example.edu", "password": "wrong"})
        self.assertEqual(self.failures(), 0)

    def test_logout_without_token_is_refused(self):
        self.login("sam@example.edu")
        response = self.client.post("/logout")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.logged_in_id(), 1)  # still logged in

    def test_get_search_form_still_works_without_a_token(self):
        # GET requests are never checked, and the directory search is a GET form.
        self.assertEqual(self.client.get("/tutors?q=math").status_code, 200)


class TestSuccessfulLogin(LoginTestCase):

    def test_student_logs_in_and_lands_on_the_dashboard(self):
        # Marcus's decision (milestone 6): students and parents land on /dashboard, which sends each one on.
        response = self.login("sam@example.edu")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/dashboard")
        self.assertEqual(self.logged_in_id(), 1)

    def test_parent_lands_on_the_dashboard(self):
        self.assertEqual(self.login("paula@example.edu").headers["Location"], "/dashboard")

    def test_admin_lands_on_admin_home_and_tutor_on_their_schedule(self):
        # Budom's decisions: tutors land on /tutor (milestone 7) and admins on /admin (milestone 8).
        self.assertEqual(self.login("admin@example.edu").headers["Location"], "/admin")
        other = app.test_client()
        self.assertEqual(self.login("tia@example.edu", client=other).headers["Location"], "/tutor")

    def test_inactive_account_can_log_in(self):
        # Budom's decision: inactive means taking a break, not blocked.
        self.login("tia@example.edu")
        self.assertEqual(self.logged_in_id(), 2)

    def test_email_capitals_and_spaces_do_not_matter(self):
        self.login("  SAM@Example.EDU ")
        self.assertEqual(self.logged_in_id(), 1)

    def test_accented_capital_email_matches(self):
        self.login("JOSÉ@example.edu")
        self.assertEqual(self.logged_in_id(), 7)

    def test_nav_greets_by_first_name_with_a_logout_button(self):
        self.login("paula@example.edu")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn("Hi, Paula", html)
        self.assertIn('action="/logout"', html)
        self.assertNotIn('href="/login"', html)
        self.assertNotIn("paula@example.edu", html)  # the email is never shown in the nav

    def test_last_login_is_recorded(self):
        self.assertIsNone(self.db_value("SELECT last_login FROM users WHERE id = 1"))
        with patch("app.utc_now", return_value=NOW):
            self.login("sam@example.edu")
        self.assertEqual(self.db_value("SELECT last_login FROM users WHERE id = 1"), "2026-12-01T15:00:00Z")

    def test_successful_login_records_no_failure(self):
        self.login("sam@example.edu")
        self.assertEqual(self.failures(), 0)

    def test_already_logged_in_visitor_is_sent_on(self):
        self.login("sam@example.edu")
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/dashboard")


class TestLoginCookie(LoginTestCase):

    def cookie_header(self, response):
        return response.headers.get("Set-Cookie", "")

    def test_without_remember_the_cookie_ends_with_the_browser(self):
        # A browser-session cookie has no Expires date, so the browser drops it when it closes.
        response = self.login("sam@example.edu")
        self.assertNotIn("Expires=", self.cookie_header(response))

    def test_remember_me_keeps_the_cookie_for_30_days(self):
        response = self.login("sam@example.edu", remember=True)
        header = self.cookie_header(response)
        self.assertIn("Expires=", header)
        expires = re.search(r"Expires=([^;]+)", header).group(1)
        expires_at = datetime.strptime(expires, "%a, %d %b %Y %H:%M:%S GMT").replace(tzinfo=timezone.utc)
        days_left = (expires_at - datetime.now(timezone.utc)).days
        self.assertIn(days_left, (29, 30))

    def test_cookie_is_httponly_and_samesite_lax(self):
        header = self.cookie_header(self.login("sam@example.edu"))
        self.assertIn("HttpOnly", header)
        self.assertIn("SameSite=Lax", header)

    def test_cookie_holds_only_the_user_id_and_session_version(self):
        self.login("sam@example.edu")
        with self.client.session_transaction() as sess:
            # csrf_token is Flask-WTF's own value and _permanent is Flask's "Keep me signed in" marker.
            # session_version is a plain counter (milestone 4 follow-up) that ends old logins.
            # Nothing else: no role, no name, no email, no hash.
            self.assertEqual(set(sess.keys()) - {"csrf_token", "_permanent"}, {"user_id", "session_version"})
            self.assertEqual(sess["session_version"], 1)

    def test_planted_session_values_do_not_survive_login(self):
        # Session fixation: anything in the session before login is wiped.
        # Only a value with no user id is planted, so nothing else clears the session first:
        # this test is about the session.clear() inside login() itself.
        with self.client.session_transaction() as sess:
            sess["planted"] = "by an attacker"
        self.login("sam@example.edu")
        with self.client.session_transaction() as sess:
            self.assertNotIn("planted", sess)
            self.assertEqual(sess["user_id"], 1)

    def test_logging_in_as_someone_else_replaces_the_first_login(self):
        self.login("sam@example.edu")
        # Log out with the logged-in browser's token (read from the nav), then log in as Paula.
        self.client.post("/logout", data={"csrf_token": self._fresh_token()})
        self.login("paula@example.edu")
        self.assertEqual(self.logged_in_id(), 4)

    def _fresh_token(self):
        """A logged-in browser's token, read from the logout form in the nav."""
        html = self.client.get("/").get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def test_tampered_cookie_counts_as_logged_out(self):
        self.client.set_cookie("session", "eyJ1c2VyX2lkIjo2fQ.fake.signature")  # claims user_id 6 (the admin)
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("Hi, Dana", html)
        self.assertIn('href="/login"', html)

    def test_deactivated_while_logged_in_is_logged_out_on_next_click(self):
        self.login("sam@example.edu")
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE users SET status = 'deactivated' WHERE id = 1")
        con.commit()
        con.close()
        html = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("Hi, Sam", html)
        self.assertIsNone(self.logged_in_id())  # the cookie was cleared, not just ignored

    def test_cookie_for_a_missing_account_is_cleared(self):
        # session_version 1 is valid, so only the missing account can be the reason it is refused.
        with self.client.session_transaction() as sess:
            sess["user_id"] = 999
            sess["session_version"] = 1
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertIsNone(self.logged_in_id())

    def test_cookie_with_junk_user_id_does_not_crash(self):
        for junk in ["1 OR 1=1", "abc", "1", 2**70, 2**63, -1, 0, 1.0, True, [1], {"id": 1}]:
            with self.subTest(user_id=repr(junk)):
                client = app.test_client()
                with client.session_transaction() as sess:
                    sess["user_id"] = junk
                    sess["session_version"] = 1
                response = client.get("/")
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Hi, ", response.get_data(as_text=True))

    def test_cookie_pointing_at_a_login_free_child_is_refused(self):
        # Even with a validly signed cookie naming Maya, a child with no login can never be "logged in".
        # Maya's session_version is 1 too, so only the missing login can be the reason it is refused.
        with self.client.session_transaction() as sess:
            sess["user_id"] = 5
            sess["session_version"] = 1
        self.assertNotIn("Hi, Maya", self.client.get("/").get_data(as_text=True))
        self.assertIsNone(self.logged_in_id())


class TestFailedLogin(LoginTestCase):

    def test_wrong_password_gets_the_shared_error(self):
        response = self.login("sam@example.edu", "wrong-password")
        self.assertEqual(response.status_code, 401)
        self.assertIn(LOGIN_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.logged_in_id())

    def test_unknown_email_looks_exactly_like_a_wrong_password(self):
        # Same status and same page, apart from the email echoed back into the box.
        wrong_password = self.login("sam@example.edu", "wrong-password")
        unknown_email = self.login("nobody@example.edu", "wrong-password", client=app.test_client())
        self.assertEqual(wrong_password.status_code, unknown_email.status_code)
        strip = lambda r, email: re.sub(r'name="csrf_token" value="[^"]+"', "", r.get_data(as_text=True)).replace(email, "EMAIL")
        self.assertEqual(strip(wrong_password, "sam@example.edu"), strip(unknown_email, "nobody@example.edu"))

    def test_unknown_email_still_checks_a_password_hash(self):
        # The timing defense: an unknown email must still run a (slow) hash check.
        with patch("app.check_password_hash", return_value=False) as checker:
            self.login("nobody@example.edu", "anything")
        checker.assert_called_once()

    def test_deactivated_account_gets_the_shared_error_even_with_the_right_password(self):
        response = self.login("dee@example.edu")
        self.assertEqual(response.status_code, 401)
        self.assertIn(LOGIN_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.logged_in_id())

    def test_login_free_child_cannot_log_in(self):
        for email in ["", "maya", "maya@example.edu", "None", "null"]:
            with self.subTest(email=email):
                self.login(email, PASSWORD)
                self.assertIsNone(self.logged_in_id())

    def test_failures_are_recorded_with_the_normalized_email(self):
        self.login("  SAM@example.edu", "wrong")
        self.login("nobody@example.edu", "wrong")
        self.assertEqual(self.failures("sam@example.edu"), 1)
        self.assertEqual(self.failures("nobody@example.edu"), 1)

    def test_empty_fields_ask_for_both_and_are_not_counted(self):
        for email, password in [("", PASSWORD), ("sam@example.edu", ""), ("", ""), ("   ", PASSWORD)]:
            with self.subTest(email=email, password=password):
                response = self.login(email, password)
                self.assertEqual(response.status_code, 400)
                self.assertIn(MISSING_FIELDS_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.failures(), 0)

    def test_missing_fields_entirely_do_not_crash(self):
        response = self.client.post("/login", data={"csrf_token": self.token()})
        self.assertEqual(response.status_code, 400)

    def test_password_is_never_sent_back(self):
        html = self.login("sam@example.edu", "my-secret-guess-123").get_data(as_text=True)
        self.assertNotIn("my-secret-guess-123", html)

    def test_typed_email_is_kept_and_escaped(self):
        # The email box is refilled after a failure. Jinja escapes it, so it cannot inject HTML.
        attack = '"><script>alert(1)</script>@x.edu'
        html = self.login(attack, "wrong").get_data(as_text=True)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_sql_injection_in_email_does_not_log_in(self):
        for attack in ["' OR '1'='1", "sam@example.edu' --", "' OR 1=1 --@x.edu"]:
            with self.subTest(email=attack):
                self.login(attack, "anything")
                self.assertIsNone(self.logged_in_id())

    def test_huge_or_odd_input_gets_the_shared_error_without_crashing(self):
        cases = [
            ("a" * 300 + "@x.edu", PASSWORD),        # longer than any email can be
            ("sam@example.edu", "x" * 5000),         # absurdly long password, never hashed
            ("sam@exa\x00mple.edu", PASSWORD),       # hidden null byte
            ("sam@example.edu\nBcc: x@y.edu", PASSWORD),  # line break inside
        ]
        for email, password in cases:
            with self.subTest(email=email[:30]):
                response = self.login(email, password)
                self.assertEqual(response.status_code, 401)
                self.assertIn(LOGIN_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.logged_in_id())
        self.assertEqual(self.failures(), 0)  # not recordable, and no account could match anyway

    def test_huge_password_is_never_hashed(self):
        with patch("app.check_password_hash") as checker:
            self.login("sam@example.edu", "x" * 5000)
        checker.assert_not_called()

    def test_password_at_the_length_limit_is_still_checked(self):
        with patch("app.check_password_hash", return_value=False) as checker:
            self.login("sam@example.edu", "x" * 1000)
        checker.assert_called_once()

    def test_password_with_spaces_is_not_trimmed(self):
        # Spaces are part of a password. "correct-horse-7! " is a different password.
        self.login("sam@example.edu", PASSWORD + " ")
        self.assertIsNone(self.logged_in_id())
        self.login("sam@example.edu", " " + PASSWORD)
        self.assertIsNone(self.logged_in_id())

    def test_password_is_case_sensitive(self):
        self.login("sam@example.edu", PASSWORD.upper())
        self.assertIsNone(self.logged_in_id())


class TestRateLimiting(LoginTestCase):

    def fail_times(self, email, count, when=NOW):
        with patch("app.utc_now", return_value=when):
            for _ in range(count):
                self.login(email, "wrong-password", client=app.test_client())

    def test_five_failures_lock_the_email_even_for_the_right_password(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=1)):
            response = self.login("sam@example.edu")
        self.assertEqual(response.status_code, 429)
        self.assertIn(LOCKOUT_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.logged_in_id())

    def test_four_failures_do_not_lock(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS - 1)
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=1)):
            self.login("sam@example.edu")
        self.assertEqual(self.logged_in_id(), 1)

    def test_locked_email_does_not_check_passwords_at_all(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW), patch("app.check_password_hash") as checker:
            self.login("sam@example.edu")
        checker.assert_not_called()

    def test_tries_while_locked_are_not_recorded(self):
        # Otherwise every try would stretch the lock forever.
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        self.fail_times("sam@example.edu", 3)
        self.assertEqual(self.failures("sam@example.edu"), MAX_FAILED_LOGINS)

    def test_lock_ends_after_15_minutes(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=14, seconds=59)):
            self.assertEqual(self.login("sam@example.edu").status_code, 429)  # one second early: still locked
        # Exactly 15 minutes later the failures no longer count (the same boundary test_failed_logins.py checks).
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=15)):
            self.login("sam@example.edu")
        self.assertEqual(self.logged_in_id(), 1)

    def test_unknown_email_locks_exactly_the_same_way(self):
        # Otherwise "this email never locks" would reveal that it has no account.
        self.fail_times("nobody@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW):
            response = self.login("nobody@example.edu", "anything")
        self.assertEqual(response.status_code, 429)
        self.assertIn(LOCKOUT_ERROR, response.get_data(as_text=True))

    def test_lock_only_affects_that_email(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW):
            self.login("paula@example.edu")
        self.assertEqual(self.logged_in_id(), 4)

    def test_capitals_do_not_dodge_the_lock(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS)
        with patch("app.utc_now", return_value=NOW):
            self.assertEqual(self.login(" SAM@EXAMPLE.EDU ").status_code, 429)

    def test_old_failures_do_not_count(self):
        self.fail_times("sam@example.edu", MAX_FAILED_LOGINS, when=NOW - timedelta(hours=1))
        with patch("app.utc_now", return_value=NOW):
            self.login("sam@example.edu")
        self.assertEqual(self.logged_in_id(), 1)

    def test_failures_spread_over_the_window_still_lock(self):
        # Five failures, three minutes apart: all within 15 minutes, so the sixth try is locked.
        for minute in range(0, 15, 3):
            self.fail_times("sam@example.edu", 1, when=NOW + timedelta(minutes=minute))
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=13)):
            self.assertEqual(self.login("sam@example.edu").status_code, 429)


class TestNextPage(LoginTestCase):

    def test_safe_next_page_is_followed(self):
        response = self.login("sam@example.edu", next_url="/tutors/2?subject=3")
        self.assertEqual(response.headers["Location"], "/tutors/2?subject=3")

    def test_next_from_the_url_is_carried_into_the_form(self):
        html = self.client.get("/login?next=/tutors/2").get_data(as_text=True)
        self.assertIn('name="next" value="/tutors/2"', html)

    def test_unsafe_next_pages_fall_back_to_the_landing_page(self):
        for bad in ["https://evil.example", "//evil.example", "/\\evil.example", "javascript:alert(1)",
                    "/\t/evil.example", "evil.example", "http:/evil.example"]:
            with self.subTest(next=bad):
                client = app.test_client()
                response = self.login("sam@example.edu", next_url=bad, client=client)
                self.assertEqual(response.headers["Location"], "/dashboard")

    def test_unsafe_next_in_the_url_never_reaches_the_page(self):
        html = self.client.get("/login?next=https://evil.example").get_data(as_text=True)
        self.assertNotIn("evil.example", html)

    def test_next_survives_a_failed_try(self):
        html = self.login("sam@example.edu", "wrong", next_url="/tutors/2").get_data(as_text=True)
        self.assertIn('name="next" value="/tutors/2"', html)

    def test_already_logged_in_visitor_follows_a_safe_next(self):
        self.login("sam@example.edu")
        response = self.client.get("/login?next=/tutors/3")
        self.assertEqual(response.headers["Location"], "/tutors/3")


class TestLogout(LoginTestCase):

    def test_logout_clears_the_session_and_goes_home(self):
        self.login("sam@example.edu")
        token = re.search(r'name="csrf_token" value="([^"]+)"', self.client.get("/").get_data(as_text=True)).group(1)
        response = self.client.post("/logout", data={"csrf_token": token})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")
        self.assertIsNone(self.logged_in_id())
        self.assertIn('href="/login"', self.client.get("/").get_data(as_text=True))

    def test_logout_link_by_get_is_not_allowed(self):
        # A plain link (or a hidden image on another site) must not log anyone out.
        self.login("sam@example.edu")
        self.assertEqual(self.client.get("/logout").status_code, 405)
        self.assertEqual(self.logged_in_id(), 1)


if __name__ == "__main__":
    unittest.main()
