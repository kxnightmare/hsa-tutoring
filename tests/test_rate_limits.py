# tests/test_rate_limits.py checks the milestone 4 follow-up limits through the real pages:
#   login:   5 failures per email from one computer, 50 per email overall, 100 per computer overall
#   sign-up: 10 accounts or "email already exists" answers per computer per hour
#   cleanup: failed logins and sign-up attempts older than 30 days are deleted
#   proxies: the X-Forwarded-For header is only trusted when TRUSTED_PROXY_COUNT says so
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# sqlite3 puts rows straight into the test database (faster than 100 real logins).
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock and builds old times.
from datetime import timedelta

# patch temporarily replaces a function (app.utc_now) during one test.
from unittest.mock import patch

# ProxyFix is wrapped around the app in one test, the same way app.py does on a real server.
from werkzeug.middleware.proxy_fix import ProxyFix

# The shared setups: LoginTestCase builds a database with test accounts (Sam is user 1, password PASSWORD).
# SignupTestCase builds a smaller one and freezes the clock at its NOW. Importing them reuses those
# setups without copying them. (They have no tests of their own, so nothing runs twice.)
from test_login import NOW, LoginTestCase
from test_signup import NOW as SIGNUP_NOW
from test_signup import SignupTestCase

import app as app_module
from app import (
    EMAIL_TAKEN_ERROR,
    LOCKOUT_ERROR,
    LOGIN_ERROR,
    MAX_FAILED_LOGINS,
    MAX_FAILED_LOGINS_PER_EMAIL,
    MAX_FAILED_LOGINS_PER_IP,
    MAX_SIGNUPS_PER_IP,
    MAX_TRUSTED_PROXIES,
    RECORD_KEEP_DAYS,
    SIGNUP_LIMIT_ERROR,
    SIGNUP_WINDOW_MINUTES,
    app,
    trusted_proxy_count,
)

# Two example computers. 127.0.0.1 is what the test client uses when no address is given.
HOME = "127.0.0.1"
STRANGER = "198.51.100.23"

UTC = "%Y-%m-%dT%H:%M:%SZ"


def as_text(moment):
    return moment.strftime(UTC)


class LimitHelpers:
    """Small tools shared by the login and sign-up limit tests."""

    def client_at(self, ip):
        """A browser on a given computer. environ_base sets the address every request from it comes from."""
        client = app.test_client()
        client.environ_base["REMOTE_ADDR"] = ip
        return client

    def insert(self, sql, rows):
        """Put many rows straight into the test database in one go."""
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            con.executemany(sql, rows)
            con.commit()
        finally:
            con.close()

    def count(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            return con.execute(sql, params).fetchone()[0]
        finally:
            con.close()

    def add_failures(self, email, ip, how_many, when):
        text = as_text(when)
        self.insert(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(email, ip, text, text)] * how_many,
        )

    def add_signups(self, ip, how_many, when, outcome="created"):
        text = as_text(when)
        self.insert(
            "INSERT INTO signup_attempts (outcome, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(outcome, ip, text, text)] * how_many,
        )


# ============================================================
# Login limits
# ============================================================

class TestLoginLimitsPerComputer(LoginTestCase, LimitHelpers):

    def login_from(self, ip, email="sam@example.edu", password=None, when=NOW):
        client = self.client_at(ip)
        with patch("app.utc_now", return_value=when):
            if password is None:
                response = self.login(email, client=client)
            else:
                response = self.login(email, password, client=client)
        return response, client

    def fail_from(self, ip, email, times, when=NOW):
        for _ in range(times):
            self.login_from(ip, email, "wrong-password", when)

    def test_a_stranger_cannot_lock_someone_out_of_their_own_computer(self):
        # Gap 6: five wrong tries from the stranger's computer used to lock Sam out everywhere.
        self.fail_from(STRANGER, "sam@example.edu", MAX_FAILED_LOGINS)
        response, client = self.login_from(HOME, when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.logged_in_id(client), 1)

    def test_the_strangers_own_computer_is_locked_for_that_email(self):
        self.fail_from(STRANGER, "sam@example.edu", MAX_FAILED_LOGINS)
        response, client = self.login_from(STRANGER, when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 429)
        self.assertIsNone(self.logged_in_id(client))

    def test_failures_record_the_computer(self):
        self.fail_from(STRANGER, "sam@example.edu", 1)
        self.assertEqual(self.count("SELECT ip FROM failed_logins"), STRANGER)

    def test_ipv6_addresses_in_one_block_share_one_lock(self):
        # Switching to another address in the same /64 block must not reset the count.
        for last in range(1, MAX_FAILED_LOGINS + 1):
            self.fail_from(f"2001:db8:1:2::{last}", "sam@example.edu", 1)
        response, _ = self.login_from("2001:db8:1:2::ffff", when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 429)
        self.assertEqual(self.count("SELECT DISTINCT ip FROM failed_logins"), "2001:db8:1:2::/64")

    def test_failures_spread_over_many_computers_still_lock_the_email(self):
        # 50 failures for Sam from 10 different computers: now Sam is locked everywhere.
        for n in range(MAX_FAILED_LOGINS_PER_EMAIL // MAX_FAILED_LOGINS):
            self.add_failures("sam@example.edu", f"203.0.113.{n + 1}", MAX_FAILED_LOGINS, NOW)
        response, client = self.login_from(HOME, when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 429)
        self.assertIn(LOCKOUT_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.logged_in_id(client))

    def test_one_failure_short_of_the_email_limit_does_not_lock(self):
        # 49 failures, each computer under 5: Sam's home computer still logs in.
        for n in range(MAX_FAILED_LOGINS_PER_EMAIL - 1):
            self.add_failures("sam@example.edu", f"203.0.113.{n + 1}", 1, NOW)
        response, client = self.login_from(HOME, when=NOW + timedelta(minutes=1))
        self.assertEqual(self.logged_in_id(client), 1)

    def test_one_computer_trying_many_emails_gets_locked(self):
        # Gap 7: one password tried on 100 different emails from one computer.
        rows = [(f"person{n}@example.edu", STRANGER) for n in range(MAX_FAILED_LOGINS_PER_IP)]
        text = as_text(NOW)
        self.insert(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(email, ip, text, text) for email, ip in rows],
        )
        # Even a brand-new email with the right password is refused from that computer...
        response, client = self.login_from(STRANGER, when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 429)
        self.assertIsNone(self.logged_in_id(client))
        # ...while every other computer is unaffected.
        response, client = self.login_from(HOME, when=NOW + timedelta(minutes=1))
        self.assertEqual(self.logged_in_id(client), 1)

    def test_one_failure_short_of_the_computer_limit_does_not_lock(self):
        text = as_text(NOW)
        self.insert(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(f"person{n}@example.edu", STRANGER, text, text) for n in range(MAX_FAILED_LOGINS_PER_IP - 1)],
        )
        response, client = self.login_from(STRANGER, when=NOW + timedelta(minutes=1))
        self.assertEqual(self.logged_in_id(client), 1)

    def test_every_lock_looks_exactly_the_same(self):
        # Which limit was hit must not show, or the page would hint at how the limits work.
        self.fail_from(STRANGER, "sam@example.edu", MAX_FAILED_LOGINS)
        by_computer_and_email, _ = self.login_from(STRANGER, when=NOW + timedelta(minutes=1))

        self.add_failures("paula@example.edu", "203.0.113.50", MAX_FAILED_LOGINS_PER_EMAIL, NOW)
        by_email, _ = self.login_from(HOME, "paula@example.edu", when=NOW + timedelta(minutes=1))

        text = as_text(NOW)
        self.insert(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(f"p{n}@example.edu", "203.0.113.99", text, text) for n in range(MAX_FAILED_LOGINS_PER_IP)],
        )
        by_computer, _ = self.login_from("203.0.113.99", "admin@example.edu", when=NOW + timedelta(minutes=1))

        for response in [by_computer_and_email, by_email, by_computer]:
            with self.subTest():
                self.assertEqual(response.status_code, 429)
                self.assertIn(LOCKOUT_ERROR, response.get_data(as_text=True))

    def test_locked_tries_are_not_recorded_under_any_limit(self):
        self.add_failures("sam@example.edu", "203.0.113.50", MAX_FAILED_LOGINS_PER_EMAIL, NOW)
        before = self.count("SELECT count(*) FROM failed_logins")
        self.fail_from(HOME, "sam@example.edu", 3, NOW + timedelta(minutes=1))
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins"), before)

    def test_the_computer_limit_ends_after_15_minutes_too(self):
        text = as_text(NOW)
        self.insert(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            [(f"p{n}@example.edu", STRANGER, text, text) for n in range(MAX_FAILED_LOGINS_PER_IP)],
        )
        response, _ = self.login_from(STRANGER, when=NOW + timedelta(minutes=14, seconds=59))
        self.assertEqual(response.status_code, 429)
        response, client = self.login_from(STRANGER, when=NOW + timedelta(minutes=15))
        self.assertEqual(self.logged_in_id(client), 1)

    def test_a_missing_address_still_counts_as_one_computer(self):
        # A server that does not report the address must not crash login or skip the limit.
        self.fail_from("", "sam@example.edu", MAX_FAILED_LOGINS)
        self.assertEqual(self.count("SELECT DISTINCT ip FROM failed_logins"), "unknown")
        response, _ = self.login_from("", when=NOW + timedelta(minutes=1))
        self.assertEqual(response.status_code, 429)


class TestOldRecordsAreCleanedUp(LoginTestCase, LimitHelpers):
    """Rows older than 30 days are deleted whenever a new failure or sign-up is recorded."""

    def fail_once(self):
        with patch("app.utc_now", return_value=NOW):
            self.login("sam@example.edu", "wrong-password", client=self.client_at(STRANGER))

    def test_failed_logins_past_30_days_are_deleted(self):
        self.add_failures("old@example.edu", STRANGER, 3, NOW - timedelta(days=RECORD_KEEP_DAYS, seconds=1))
        self.add_failures("recent@example.edu", STRANGER, 2, NOW - timedelta(days=RECORD_KEEP_DAYS - 1))
        self.fail_once()
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins WHERE email = 'old@example.edu'"), 0)
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins WHERE email = 'recent@example.edu'"), 2)
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins WHERE email = 'sam@example.edu'"), 1)

    def test_exactly_30_days_old_is_kept(self):
        # "Older than 30 days" means strictly older, so the boundary row stays.
        self.add_failures("edge@example.edu", STRANGER, 1, NOW - timedelta(days=RECORD_KEEP_DAYS))
        self.fail_once()
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins WHERE email = 'edge@example.edu'"), 1)

    def test_a_failed_login_also_cleans_old_signup_attempts(self):
        self.add_signups(STRANGER, 2, NOW - timedelta(days=RECORD_KEEP_DAYS + 1))
        self.add_signups(STRANGER, 1, NOW - timedelta(days=1))
        self.fail_once()
        self.assertEqual(self.count("SELECT count(*) FROM signup_attempts"), 1)

    def test_a_successful_login_records_and_cleans_nothing(self):
        self.add_failures("old@example.edu", STRANGER, 1, NOW - timedelta(days=RECORD_KEEP_DAYS + 1))
        with patch("app.utc_now", return_value=NOW):
            self.login("sam@example.edu")
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins"), 1)


class TestProxySetting(LoginTestCase, LimitHelpers):

    def test_the_setting_accepts_whole_numbers_in_range(self):
        for text, expected in [(None, 0), ("", 0), ("  ", 0), ("0", 0), ("1", 1), (" 2 ", 2),
                               (str(MAX_TRUSTED_PROXIES), MAX_TRUSTED_PROXIES)]:
            with self.subTest(text=text):
                self.assertEqual(trusted_proxy_count(text), expected)

    def test_bad_settings_stop_the_app_with_a_clear_message(self):
        for text in ["-1", str(MAX_TRUSTED_PROXIES + 1), "1.5", "two", "²", "1e3", "999999999999"]:
            with self.subTest(text=text):
                with self.assertRaisesRegex(RuntimeError, "TRUSTED_PROXY_COUNT"):
                    trusted_proxy_count(text)

    def test_the_laptop_default_ignores_a_faked_address_header(self):
        # Without a proxy, anyone could send X-Forwarded-For with a new made-up address on every try
        # and never hit a limit. With the default setting the header must be ignored.
        self.assertEqual(app_module.PROXY_COUNT, 0)
        client = self.client_at(STRANGER)
        token = self.token(client)
        with patch("app.utc_now", return_value=NOW):
            client.post("/login", data={"csrf_token": token, "email": "sam@example.edu", "password": "nope"},
                        headers={"X-Forwarded-For": "203.0.113.200"})
        self.assertEqual(self.count("SELECT ip FROM failed_logins"), STRANGER)

    def test_behind_one_trusted_proxy_the_real_visitor_is_counted(self):
        # On a real server with TRUSTED_PROXY_COUNT=1, the proxy's own address is replaced by the visitor's.
        original = app.wsgi_app
        app.wsgi_app = ProxyFix(original, x_for=1)
        self.addCleanup(setattr, app, "wsgi_app", original)
        client = self.client_at("10.0.0.5")  # the proxy
        headers = {"X-Forwarded-For": STRANGER}
        token = self.token(client)
        with patch("app.utc_now", return_value=NOW):
            client.post("/login", data={"csrf_token": token, "email": "sam@example.edu", "password": "nope"},
                        headers=headers)
        self.assertEqual(self.count("SELECT ip FROM failed_logins"), STRANGER)

    def test_behind_one_proxy_an_extra_faked_entry_is_ignored(self):
        # The visitor sends their own fake header; the proxy adds the real address at the end.
        # Only the last entry (the one the trusted proxy wrote) is believed.
        original = app.wsgi_app
        app.wsgi_app = ProxyFix(original, x_for=1)
        self.addCleanup(setattr, app, "wsgi_app", original)
        client = self.client_at("10.0.0.5")
        token = self.token(client)
        with patch("app.utc_now", return_value=NOW):
            client.post("/login", data={"csrf_token": token, "email": "sam@example.edu", "password": "nope"},
                        headers={"X-Forwarded-For": f"203.0.113.200, {STRANGER}"})
        self.assertEqual(self.count("SELECT ip FROM failed_logins"), STRANGER)


# ============================================================
# Sign-up limit
# ============================================================

class TestSignupLimit(SignupTestCase, LimitHelpers):
    """SignupTestCase freezes the clock at SIGNUP_NOW. Its accounts: [1] Sam, [2] Paula, [3] Maya (no login)."""

    def post_from(self, ip, path, form):
        client = self.client_at(ip)
        html = client.get(path).get_data(as_text=True)
        token = html.split('name="csrf_token" value="')[1].split('"')[0]
        return client.post(path, data={**form, "csrf_token": token})

    def signups(self, outcome=None):
        if outcome is None:
            return self.count("SELECT count(*) FROM signup_attempts")
        return self.count("SELECT count(*) FROM signup_attempts WHERE outcome = ?", (outcome,))

    def test_creating_an_account_is_counted(self):
        self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(self.signups("created"), 1)
        self.assertEqual(self.count("SELECT ip FROM signup_attempts"), STRANGER)

    def test_email_taken_answers_are_counted(self):
        response = self.post_from(STRANGER, "/signup/parent", self.parent_form(email="sam@example.edu"))
        self.assertIn(EMAIL_TAKEN_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.signups("email_taken"), 1)

    def test_the_last_moment_email_race_is_counted_once(self):
        with patch("app.email_is_taken", side_effect=[False, True]):
            self.post_from(STRANGER, "/signup/student", self.student_form(email="sam@example.edu"))
        self.assertEqual(self.signups(), 1)
        self.assertEqual(self.signups("email_taken"), 1)

    def test_ordinary_mistakes_are_not_counted(self):
        # A family fixing typos must not use up the limit.
        for form in [self.student_form(password="short"), self.student_form(email="nope"),
                     self.student_form(first_name="")]:
            self.post_from(STRANGER, "/signup/student", form)
        self.assertEqual(self.signups(), 0)

    def test_the_limit_blocks_the_next_signup(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=1))
        users_before = self.user_count()
        response = self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(response.status_code, 429)
        self.assertIn(SIGNUP_LIMIT_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.user_count(), users_before)
        self.assertEqual(self.signups(), MAX_SIGNUPS_PER_IP)

    def test_one_short_of_the_limit_still_works(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP - 1, SIGNUP_NOW - timedelta(minutes=1))
        response = self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(response.status_code, 302)

    def test_parent_signup_has_the_same_limit(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=1))
        response = self.post_from(STRANGER, "/signup/parent", self.parent_form())
        self.assertEqual(response.status_code, 429)
        self.assertIn(SIGNUP_LIMIT_ERROR, response.get_data(as_text=True))

    def test_both_outcomes_share_one_limit(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP // 2, SIGNUP_NOW - timedelta(minutes=5), "created")
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP - MAX_SIGNUPS_PER_IP // 2,
                         SIGNUP_NOW - timedelta(minutes=5), "email_taken")
        self.assertEqual(self.post_from(STRANGER, "/signup/parent", self.parent_form()).status_code, 429)

    def test_a_blocked_computer_learns_nothing_about_emails(self):
        # Gap 5: at the limit, a taken email gets the limit message, never "already exists".
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=1))
        taken = self.post_from(STRANGER, "/signup/parent", self.parent_form(email="sam@example.edu"))
        free = self.post_from(STRANGER, "/signup/parent", self.parent_form(email="free@example.edu"))
        self.assertNotIn(EMAIL_TAKEN_ERROR, taken.get_data(as_text=True))
        strip = lambda r: r.get_data(as_text=True).split('name="csrf_token" value="')[0]
        self.assertEqual(taken.status_code, free.status_code)
        self.assertEqual(strip(taken), strip(free))

    def test_blocked_tries_are_not_counted(self):
        # Otherwise every blocked try would stretch the block.
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=1))
        for _ in range(3):
            self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(self.signups(), MAX_SIGNUPS_PER_IP)

    def test_other_computers_are_not_affected(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=1))
        response = self.post_from(HOME, "/signup/student", self.student_form())
        self.assertEqual(response.status_code, 302)

    def test_the_limit_ends_after_an_hour(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP, SIGNUP_NOW - timedelta(minutes=SIGNUP_WINDOW_MINUTES))
        response = self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(response.status_code, 302)

    def test_one_second_before_the_hour_is_still_blocked(self):
        self.add_signups(STRANGER, MAX_SIGNUPS_PER_IP,
                         SIGNUP_NOW - timedelta(minutes=SIGNUP_WINDOW_MINUTES) + timedelta(seconds=1))
        self.assertEqual(self.post_from(STRANGER, "/signup/student", self.student_form()).status_code, 429)

    def test_adding_children_does_not_count(self):
        # Children live inside a parent's account, which already caps them at 10.
        self.insert("INSERT INTO subjects (name) VALUES (?)", [("Algebra",)])
        client = self.client_at(STRANGER)
        with client.session_transaction() as sess:
            sess["user_id"] = 2  # Paula
            sess["session_version"] = 1
        html = client.get("/children/new").get_data(as_text=True)
        token = html.split('name="csrf_token" value="')[1].split('"')[0]
        form = {"csrf_token": token, "first_name": "Leo", "last_name": "Rivera", "graduation_year": "2030",
                "format": "online", "goal": "class_help", "subjects": "1"}
        response = client.post("/children/new", data=form)
        # The child really was added (so this test cannot pass just because the form failed)...
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.count("SELECT count(*) FROM users WHERE first_name = 'Leo'"), 1)
        # ...and nothing counted toward the sign-up limit.
        self.assertEqual(self.signups(), 0)

    def test_a_failed_account_write_records_nothing(self):
        # The 'created' row is saved in the same transaction as the account, so a failed sign-up leaves no row.
        with patch("app.graduation_years", return_value=[2101]):
            response = self.post_from(STRANGER, "/signup/student", self.student_form(graduation_year="2101"))
        self.assertEqual(response.status_code, 500)
        self.assertEqual(self.signups(), 0)

    def test_signup_cleans_out_records_past_30_days(self):
        self.add_signups(HOME, 4, SIGNUP_NOW - timedelta(days=RECORD_KEEP_DAYS + 1))
        self.add_failures("old@example.edu", HOME, 2, SIGNUP_NOW - timedelta(days=RECORD_KEEP_DAYS + 1))
        self.post_from(STRANGER, "/signup/student", self.student_form())
        self.assertEqual(self.signups(), 1)
        self.assertEqual(self.count("SELECT count(*) FROM failed_logins"), 0)


if __name__ == "__main__":
    unittest.main()
