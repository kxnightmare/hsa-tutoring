# tests/test_change_password.py checks the milestone 4 follow-up for gap 8:
#   session_version   the counter on users that ends old logins (database rules and the cookie check)
#   /account/password change the password, which logs out every other browser
#   /account/logout-others   "Log out everywhere else", without changing the password
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re pulls CSRF tokens out of pages.
import re

# sqlite3 checks the database rules directly and reads results straight from the test database.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# patch replaces a function during one test (the clock, or check_password_hash to see whether it ran).
from unittest.mock import patch

# pathlib finds schema.sql for the database-rule tests.
from pathlib import Path

# check_password_hash confirms which password is stored after a change.
from werkzeug.security import check_password_hash

# The shared login setup: Sam [1] student, Tia [2] tutor (inactive), Dee [3] deactivated, Paula [4] parent,
# Maya [5] child with no login, Dana [6] admin, José [7]. Every login account's password is PASSWORD.
from test_login import NOW, PASSWORD, LoginTestCase

from app import (
    CURRENT_PASSWORD_MISSING_ERROR,
    CURRENT_PASSWORD_WRONG_ERROR,
    LOCKOUT_ERROR,
    MAX_FAILED_LOGINS,
    NEW_PASSWORD_SAME_ERROR,
    PASSWORD_MISMATCH_ERROR,
    app,
)

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# A new password that passes every rule, and differs from PASSWORD.
NEW_PASSWORD = "Brand-new-pass-9"


class TestSessionVersionColumn(unittest.TestCase):
    """The database rules for users.session_version."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())
        self.db.execute("INSERT INTO users (role, first_name, last_name) VALUES ('student', 'Maya', 'Rivera')")

    def tearDown(self):
        self.db.close()

    def version(self):
        return self.db.execute("SELECT session_version FROM users WHERE id = 1").fetchone()[0]

    def assertRejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def test_new_accounts_start_at_1(self):
        self.assertEqual(self.version(), 1)

    def test_it_can_go_up(self):
        self.db.execute("UPDATE users SET session_version = session_version + 1 WHERE id = 1")
        self.db.execute("UPDATE users SET session_version = 10 WHERE id = 1")
        self.assertEqual(self.version(), 10)

    def test_it_can_never_go_down(self):
        # Going back to an old number would bring old (maybe stolen) cookies back to life.
        self.db.execute("UPDATE users SET session_version = 5 WHERE id = 1")
        for lower in [4, 1]:
            with self.subTest(lower=lower):
                self.assertRejected("UPDATE users SET session_version = ? WHERE id = 1", (lower,))
        self.assertEqual(self.version(), 5)

    def test_other_changes_leave_it_alone(self):
        self.db.execute("UPDATE users SET first_name = 'Mia' WHERE id = 1")
        self.assertEqual(self.version(), 1)

    def test_number_text_is_stored_as_a_real_number(self):
        # SQLite "type affinity": an INTEGER column turns the text '2' into the number 2 before the CHECK runs,
        # so it is saved as a real whole number (which the cookie check can match), never as text.
        self.db.execute("UPDATE users SET session_version = '2' WHERE id = 1")
        self.assertEqual(self.db.execute("SELECT typeof(session_version) FROM users WHERE id = 1").fetchone()[0], "integer")
        self.assertEqual(self.version(), 2)

    def test_bad_values_are_rejected(self):
        for bad in [0, -1, None, 2.5, "abc", "2.5", ""]:
            with self.subTest(value=repr(bad)):
                self.assertRejected(
                    "INSERT INTO users (role, first_name, last_name, session_version) VALUES ('student', 'A', 'B', ?)",
                    (bad,),
                )


class PasswordTestCase(LoginTestCase):
    """Helpers for the change-password and log-out-everywhere-else pages."""

    def page_token(self, client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def logged_in_browser(self, email="sam@example.edu"):
        client = app.test_client()
        self.login(email, client=client)
        return client

    def change(self, client, current=PASSWORD, new=NEW_PASSWORD, confirm=None):
        token = self.page_token(client, "/account/password")
        return client.post("/account/password", data={
            "csrf_token": token,
            "current_password": current,
            "new_password": new,
            "confirm_password": new if confirm is None else confirm,
        })

    def logout_others(self, client):
        token = self.page_token(client, "/account")
        return client.post("/account/logout-others", data={"csrf_token": token})

    def is_logged_in(self, client):
        # Loading a page runs the cookie check, then the cookie shows whether it survived.
        client.get("/")
        return self.logged_in_id(client) is not None

    def stored_hash(self, user_id=1):
        return self.db_value("SELECT password_hash FROM users WHERE id = ?", (user_id,))

    def version(self, user_id=1):
        return self.db_value("SELECT session_version FROM users WHERE id = ?", (user_id,))


class TestCookieVersionCheck(PasswordTestCase):

    def test_login_puts_the_current_version_in_the_cookie(self):
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE users SET session_version = 7 WHERE id = 1")
        con.commit()
        con.close()
        client = self.logged_in_browser()
        with client.session_transaction() as sess:
            self.assertEqual(sess["session_version"], 7)
        self.assertTrue(self.is_logged_in(client))

    def test_a_raised_version_logs_the_browser_out_on_its_next_click(self):
        client = self.logged_in_browser()
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE users SET session_version = session_version + 1 WHERE id = 1")
        con.commit()
        con.close()
        html = client.get("/").get_data(as_text=True)
        self.assertNotIn("Hi, Sam", html)
        self.assertIsNone(self.logged_in_id(client))  # the whole cookie was cleared

    def test_wrong_missing_or_odd_versions_are_refused(self):
        # Sam's real version is 1. Only exactly the whole number 1 may pass.
        for bad in ["missing", 2, 0, -1, "1", 1.0, True, None, [1]]:
            with self.subTest(version=repr(bad)):
                client = app.test_client()
                with client.session_transaction() as sess:
                    sess["user_id"] = 1
                    if bad != "missing":
                        sess["session_version"] = bad
                response = client.get("/")
                self.assertEqual(response.status_code, 200)
                self.assertNotIn("Hi, Sam", response.get_data(as_text=True))

    def test_the_right_version_is_accepted(self):
        # The same hand-made cookie with the right number works, so the test above fails for the right reason.
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = 1
            sess["session_version"] = 1
        self.assertIn("Hi, Sam", client.get("/").get_data(as_text=True))


class TestChangePasswordPage(PasswordTestCase):

    def test_logged_out_visitors_are_sent_to_login(self):
        response = app.test_client().get("/account/password")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_logged_out_post_changes_nothing(self):
        # A valid CSRF token (from the login page), so the request gets past CSRF and reaches the login check.
        client = app.test_client()
        before = self.stored_hash()
        response = client.post("/account/password", data={
            "csrf_token": self.page_token(client, "/login"),
            "current_password": PASSWORD, "new_password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD,
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.stored_hash(), before)

    def test_page_has_three_empty_password_boxes_and_a_token(self):
        html = self.logged_in_browser().get("/account/password").get_data(as_text=True)
        for name in ["current_password", "new_password", "confirm_password"]:
            self.assertIn(f'name="{name}" type="password"', html)
        self.assertIn('name="csrf_token"', html)
        self.assertNotIn("value=\"" + PASSWORD, html)

    def test_account_page_links_to_it(self):
        html = self.logged_in_browser().get("/account").get_data(as_text=True)
        self.assertIn('href="/account/password"', html)

    def test_changing_works_and_the_new_password_logs_in(self):
        client = self.logged_in_browser()
        response = self.change(client)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/account")
        self.assertTrue(check_password_hash(self.stored_hash(), NEW_PASSWORD))
        # The new password works at login, and the old one no longer does.
        fresh = app.test_client()
        self.login("sam@example.edu", NEW_PASSWORD, client=fresh)
        self.assertEqual(self.logged_in_id(fresh), 1)
        old = app.test_client()
        self.login("sam@example.edu", PASSWORD, client=old)
        self.assertIsNone(self.logged_in_id(old))

    def test_the_new_hash_is_a_real_hash_not_the_password(self):
        self.change(self.logged_in_browser())
        stored = self.stored_hash()
        self.assertNotIn(NEW_PASSWORD, stored)
        self.assertRegex(stored, r"^(scrypt|pbkdf2):")

    def test_this_browser_stays_and_every_other_browser_is_logged_out(self):
        other_laptop = self.logged_in_browser()
        phone = self.logged_in_browser()
        this_browser = self.logged_in_browser()
        self.change(this_browser)
        self.assertTrue(self.is_logged_in(this_browser))
        self.assertFalse(self.is_logged_in(other_laptop))
        self.assertFalse(self.is_logged_in(phone))

    def test_a_copied_old_cookie_stops_working(self):
        # Someone copied Sam's cookie before the change. Replaying it afterwards gets nowhere.
        client = self.logged_in_browser()
        stolen = client.get_cookie("session").value
        self.change(client)
        thief = app.test_client()
        thief.set_cookie("session", stolen)
        self.assertNotIn("Hi, Sam", thief.get("/").get_data(as_text=True))

    def test_the_version_goes_up_by_exactly_one(self):
        self.change(self.logged_in_browser())
        self.assertEqual(self.version(), 2)

    def test_other_accounts_are_not_touched(self):
        paula = self.logged_in_browser("paula@example.edu")
        self.change(self.logged_in_browser())
        self.assertEqual(self.version(4), 1)
        self.assertTrue(self.is_logged_in(paula))

    def test_keep_me_signed_in_survives_the_change(self):
        client = app.test_client()
        self.login("sam@example.edu", remember=True, client=client)
        self.change(client)
        with client.session_transaction() as sess:
            self.assertTrue(sess.permanent)

    def test_success_message_is_shown_on_account(self):
        client = self.logged_in_browser()
        self.change(client)
        html = client.get("/account").get_data(as_text=True)
        self.assertIn("Password changed. Every other browser has been logged out.", html)

    def test_every_login_role_can_change_their_password(self):
        for email, user_id in [("paula@example.edu", 4), ("tia@example.edu", 2), ("admin@example.edu", 6)]:
            with self.subTest(email=email):
                self.change(self.logged_in_browser(email))
                self.assertTrue(check_password_hash(self.stored_hash(user_id), NEW_PASSWORD))

    def test_csrf_token_is_required(self):
        client = self.logged_in_browser()
        response = client.post("/account/password", data={
            "current_password": PASSWORD, "new_password": NEW_PASSWORD, "confirm_password": NEW_PASSWORD,
        })
        self.assertEqual(response.status_code, 400)
        self.assertTrue(check_password_hash(self.stored_hash(), PASSWORD))


class TestChangePasswordRefused(PasswordTestCase):

    def assertNothingChanged(self, response, message=None, status=400):
        self.assertEqual(response.status_code, status)
        self.assertTrue(check_password_hash(self.stored_hash(), PASSWORD))
        self.assertEqual(self.version(), 1)
        html = response.get_data(as_text=True)
        if message:
            self.assertIn(message.replace("'", "&#39;"), html)
        # Nothing typed is ever sent back.
        self.assertNotIn(PASSWORD, html)
        self.assertNotIn(NEW_PASSWORD, html)

    def test_wrong_current_password(self):
        self.assertNothingChanged(self.change(self.logged_in_browser(), current="not-the-password"),
                                  CURRENT_PASSWORD_WRONG_ERROR)

    def test_wrong_current_password_counts_toward_the_login_limit(self):
        self.change(self.logged_in_browser(), current="not-the-password")
        self.assertEqual(self.failures("sam@example.edu"), 1)
        self.assertEqual(self.db_value("SELECT ip FROM failed_logins"), "127.0.0.1")

    def test_missing_current_password_is_not_recorded(self):
        self.assertNothingChanged(self.change(self.logged_in_browser(), current=""), CURRENT_PASSWORD_MISSING_ERROR)
        self.assertEqual(self.failures(), 0)

    def test_huge_current_password_is_wrong_and_never_hashed(self):
        client = self.logged_in_browser()
        with patch("app.check_password_hash", wraps=check_password_hash) as checker:
            response = self.change(client, current="x" * 1001)
        self.assertNothingChanged(response, CURRENT_PASSWORD_WRONG_ERROR)
        for call in checker.call_args_list:
            self.assertNotEqual(call.args[1], "x" * 1001)

    def test_after_too_many_wrong_tries_the_page_locks(self):
        client = self.logged_in_browser()
        with patch("app.utc_now", return_value=NOW):
            for _ in range(MAX_FAILED_LOGINS):
                self.change(client, current="not-the-password")
            # Even the right current password is refused now, without being checked.
            with patch("app.check_password_hash") as checker:
                response = self.change(client)
        checker.assert_not_called()
        self.assertNothingChanged(response, LOCKOUT_ERROR, status=429)

    def test_login_page_failures_lock_this_page_too(self):
        # One shared limit: guesses split between the two pages still add up.
        with patch("app.utc_now", return_value=NOW):
            for _ in range(MAX_FAILED_LOGINS):
                self.login("sam@example.edu", "wrong-password", client=app.test_client())
            response = self.change(self.logged_in_browser_while_locked())
        self.assertNothingChanged(response, LOCKOUT_ERROR, status=429)

    def logged_in_browser_while_locked(self):
        # Sam's email is locked at the login page, so this browser logs in with a hand-made valid cookie.
        client = app.test_client()
        with client.session_transaction() as sess:
            sess["user_id"] = 1
            sess["session_version"] = 1
        return client

    def test_new_password_must_follow_the_sign_up_rules(self):
        for bad in ["Short-1", "No-digits-here!", "NoSymbols12345", ""]:
            with self.subTest(new=bad):
                self.assertNothingChanged(self.change(self.logged_in_browser(), new=bad))

    def test_new_passwords_must_match(self):
        response = self.change(self.logged_in_browser(), confirm=NEW_PASSWORD + "x")
        self.assertNothingChanged(response, PASSWORD_MISMATCH_ERROR)

    def test_new_password_must_differ_from_the_current_one(self):
        self.assertNothingChanged(self.change(self.logged_in_browser(), new=PASSWORD), NEW_PASSWORD_SAME_ERROR)

    def test_same_password_message_never_helps_a_guesser(self):
        # With a wrong current password, "same as the current one" must not appear, or a guesser could
        # type a guess into the NEW box and learn whether it is the real password.
        response = self.change(self.logged_in_browser(), current="not-the-password", new=PASSWORD)
        self.assertNotIn(NEW_PASSWORD_SAME_ERROR, response.get_data(as_text=True))

    def test_a_refused_change_does_not_log_out_other_browsers(self):
        other = self.logged_in_browser()
        self.change(self.logged_in_browser(), current="not-the-password")
        self.assertTrue(self.is_logged_in(other))

    def test_get_changes_nothing(self):
        client = self.logged_in_browser()
        client.get("/account/password?new_password=" + NEW_PASSWORD)
        self.assertTrue(check_password_hash(self.stored_hash(), PASSWORD))
        self.assertEqual(self.version(), 1)


class TestLogoutEverywhereElse(PasswordTestCase):

    def test_account_page_has_the_button_as_a_post_form(self):
        html = self.logged_in_browser().get("/account").get_data(as_text=True)
        self.assertRegex(html, r'<form[^>]*method="post"[^>]*action="/account/logout-others"')
        self.assertIn("Log out everywhere else", html)

    def test_other_browsers_are_logged_out_and_this_one_stays(self):
        other = self.logged_in_browser()
        this_browser = self.logged_in_browser()
        response = self.logout_others(this_browser)
        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.is_logged_in(this_browser))
        self.assertFalse(self.is_logged_in(other))

    def test_the_password_does_not_change(self):
        self.logout_others(self.logged_in_browser())
        self.assertTrue(check_password_hash(self.stored_hash(), PASSWORD))
        self.assertEqual(self.version(), 2)

    def test_pressing_it_twice_still_keeps_this_browser(self):
        client = self.logged_in_browser()
        self.logout_others(client)
        self.logout_others(client)
        self.assertEqual(self.version(), 3)
        self.assertTrue(self.is_logged_in(client))

    def test_a_logged_out_browser_can_log_back_in(self):
        other = self.logged_in_browser()
        self.logout_others(self.logged_in_browser())
        self.assertFalse(self.is_logged_in(other))
        self.login("sam@example.edu", client=other)
        self.assertTrue(self.is_logged_in(other))

    def test_message_is_shown(self):
        client = self.logged_in_browser()
        self.logout_others(client)
        self.assertIn("Logged out of every other browser.", client.get("/account").get_data(as_text=True))

    def test_get_is_not_allowed(self):
        # A plain link (or a hidden image on another website) must not be able to trigger it.
        client = self.logged_in_browser()
        self.assertEqual(client.get("/account/logout-others").status_code, 405)
        self.assertEqual(self.version(), 1)

    def test_csrf_token_is_required(self):
        client = self.logged_in_browser()
        self.assertEqual(client.post("/account/logout-others").status_code, 400)
        self.assertEqual(self.version(), 1)

    def test_logged_out_visitors_change_nothing(self):
        # A valid CSRF token (from the login page), so the request gets past CSRF and reaches the login check.
        client = app.test_client()
        response = client.post("/account/logout-others", data={"csrf_token": self.page_token(client, "/login")})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.version(), 1)


if __name__ == "__main__":
    unittest.main()
