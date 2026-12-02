# tests/test_link_codes.py checks link codes (milestone 4 follow-up): how a parent links to a student who
# already has an account, instead of "Add a child" making a duplicate.
#   the code helpers in auth.py, the link_codes and link_code_failures tables,
#   making and cancelling codes, typing a code, the confirm step, and the wrong-code limit.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re pulls the code and CSRF tokens out of pages.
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

# The shared login setup: Sam [1] student (has a login), Tia [2] tutor, Dee [3] deactivated student,
# Paula [4] parent, Maya [5] Paula's child with NO login, Dana [6] admin, José [7] student with a login.
# setUp below adds Rob [8], a parent with no children. Every login password is PASSWORD.
from test_login import FAST_HASH, NOW, LoginTestCase

from auth import LINK_CODE_ALPHABET, LINK_CODE_LENGTH, hash_link_code, new_link_code, normalize_link_code
from app import (
    CHILD_LIMIT_ERROR,
    LINK_ALREADY_ERROR,
    LINK_CODE_FORMAT_ERROR,
    LINK_CODE_HOURS,
    LINK_CODE_LOCKED_ERROR,
    LINK_CODE_WINDOW_MINUTES,
    LINK_CODE_WRONG_ERROR,
    MAX_CHILDREN,
    MAX_WRONG_LINK_CODES_PER_IP,
    MAX_WRONG_LINK_CODES_PER_PARENT,
    RECORD_KEEP_DAYS,
    app,
)

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"
UTC = "%Y-%m-%dT%H:%M:%SZ"
CODE_PATTERN = re.compile(r'class="link-code"[^>]*>([A-Z0-9]{4}-[A-Z0-9]{4})<')


def wrong_code(n):
    """The n-th made-up code that has the right shape but was never handed out (AAAA-AAAB, AAAA-AAAC, ...)."""
    return "AAAA-AA" + LINK_CODE_ALPHABET[n // 31 + 1] + LINK_CODE_ALPHABET[n % 31]


def escaped(message):
    """Jinja writes an apostrophe as &#39;, so messages are compared in that form."""
    return message.replace("'", "&#39;")


# ============================================================
# The helpers in auth.py
# ============================================================

class TestCodeHelpers(unittest.TestCase):

    def test_new_codes_look_like_k7qm_4xrp(self):
        for _ in range(200):
            code = new_link_code()
            self.assertRegex(code, r"^[A-Z0-9]{4}-[A-Z0-9]{4}$")
            self.assertTrue(all(character in LINK_CODE_ALPHABET for character in code.replace("-", "")))

    def test_confusing_characters_are_never_used(self):
        for character in "01OIL":
            self.assertNotIn(character, LINK_CODE_ALPHABET)
        self.assertEqual(len(LINK_CODE_ALPHABET), 31)
        self.assertEqual(LINK_CODE_LENGTH, 8)

    def test_codes_are_random(self):
        self.assertEqual(len({new_link_code() for _ in range(1000)}), 1000)

    def test_every_position_in_the_code_is_random(self):
        # A code with one fixed character would have 31 times fewer possibilities, and still all look different.
        codes = [new_link_code().replace("-", "") for _ in range(500)]
        for position in range(LINK_CODE_LENGTH):
            with self.subTest(position=position):
                self.assertGreater(len({code[position] for code in codes}), 20)

    def test_typing_differences_do_not_matter(self):
        for typed in ["K7QM-4XRP", "k7qm-4xrp", "K7QM4XRP", " k7qm 4xrp ", "K7-QM-4X-RP", "K7QM-4XRP\n"]:
            with self.subTest(typed=typed):
                self.assertEqual(normalize_link_code(typed), "K7QM4XRP")

    def test_things_that_cannot_be_codes_become_empty(self):
        for typed in ["", "K7QM-4XR", "K7QM-4XRPP", "K7QM-4XR0", "K7QM-4XRO", "K7QM-4XR1", "K7QM-4XRI",
                      "K7QM-4XRL", "K7QM_4XRP", "K7QM-4XRÉ", "' OR 1=1", None, 12345678, ["K7QM4XRP"]]:
            with self.subTest(typed=repr(typed)):
                self.assertEqual(normalize_link_code(typed), "")

    def test_the_hash_is_64_hex_characters_and_hides_the_code(self):
        hashed = hash_link_code("K7QM4XRP")
        self.assertRegex(hashed, r"^[0-9a-f]{64}$")
        self.assertNotIn("K7QM4XRP", hashed)
        self.assertEqual(hashed, hash_link_code("K7QM4XRP"))
        self.assertNotEqual(hashed, hash_link_code("K7QM4XRQ"))


# ============================================================
# The database rules
# ============================================================

class TestLinkCodeTables(unittest.TestCase):
    """
    [1] Sam, student with a login   [2] Paula, parent   [3] Maya, Paula's child with no login
    [4] Rob, parent with no links   [5] Tia, tutor      [6] José, student with a login, linked to Paula
    """

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())
        rows = [
            ("student", "Sam", "sam@x.edu"), ("parent", "Paula", "paula@x.edu"), ("student", "Maya", None),
            ("parent", "Rob", "rob@x.edu"), ("tutor", "Tia", "tia@x.edu"), ("student", "José", "jose@x.edu"),
        ]
        for role, first, email in rows:
            self.db.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, 'Test', ?, ?)",
                (role, first, email, "scrypt:x" if email else None),
            )
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (2, 3)")
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (2, 6)")
        self.counter = 0

    def tearDown(self):
        self.db.close()

    def add_code(self, student_id, created_by, status="active", expires="2099-01-01T00:00:00Z"):
        self.counter += 1
        self.db.execute(
            "INSERT INTO link_codes (student_id, created_by, code_hash, status, expires_at) VALUES (?, ?, ?, ?, ?)",
            (student_id, created_by, hash_link_code(f"CODE{self.counter:04d}"), status, expires),
        )
        return self.db.execute("SELECT last_insert_rowid()").fetchone()[0]

    def assertRejected(self, sql, params=()):
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)

    def assertCannotCreate(self, student_id, created_by):
        with self.assertRaises(sqlite3.IntegrityError):
            self.add_code(student_id, created_by)

    def test_a_student_with_a_login_can_make_their_own(self):
        self.add_code(1, 1)

    def test_the_parent_of_a_child_with_no_login_can_make_one(self):
        self.add_code(3, 2)

    def test_a_linked_parent_cannot_make_one_for_a_student_with_a_login(self):
        # Budom's rule: a student with a login agrees to every parent personally.
        self.assertCannotCreate(6, 2)

    def test_strangers_cannot_make_codes(self):
        for student_id, created_by in [(3, 4), (1, 4), (1, 6), (3, 5), (1, 5), (3, 3)]:
            with self.subTest(student=student_id, by=created_by):
                self.assertCannotCreate(student_id, created_by)

    def test_a_removed_parent_cannot_make_one(self):
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 3)")
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertCannotCreate(3, 4)

    def test_codes_are_only_for_students(self):
        self.assertCannotCreate(2, 2)
        self.assertCannotCreate(5, 5)

    def test_a_new_code_must_start_active(self):
        for status in ["used", "cancelled"]:
            with self.subTest(status=status):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.add_code(1, 1, status=status)

    def test_only_one_active_code_per_student(self):
        self.add_code(1, 1)
        self.assertCannotCreate(1, 1)
        self.db.execute("UPDATE link_codes SET status = 'cancelled'")
        self.add_code(1, 1)

    def test_bad_hashes_are_rejected(self):
        for bad in ["a" * 63, "a" * 65, "A" * 64, "g" * 64, "K7QM4XRP", ""]:
            with self.subTest(code_hash=bad):
                self.assertRejected(
                    "INSERT INTO link_codes (student_id, created_by, code_hash, expires_at) VALUES (1, 1, ?, '2099-01-01T00:00:00Z')",
                    (bad,),
                )

    def test_two_codes_can_never_share_a_hash(self):
        self.add_code(1, 1)
        same = self.db.execute("SELECT code_hash FROM link_codes").fetchone()[0]
        self.assertRejected(
            "INSERT INTO link_codes (student_id, created_by, code_hash, expires_at) VALUES (3, 2, ?, '2099-01-01T00:00:00Z')",
            (same,),
        )

    def test_a_code_must_expire_after_it_was_made(self):
        self.assertRejected(
            "INSERT INTO link_codes (student_id, created_by, code_hash, expires_at, created_at) "
            "VALUES (1, 1, ?, '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z')",
            (hash_link_code("AAAA2222"),),
        )

    def test_what_a_code_is_for_can_never_change(self):
        self.add_code(1, 1)
        for sql in ["UPDATE link_codes SET student_id = 3", "UPDATE link_codes SET created_by = 2",
                    f"UPDATE link_codes SET code_hash = '{'b' * 64}'",
                    "UPDATE link_codes SET expires_at = '2100-01-01T00:00:00Z'",
                    "UPDATE link_codes SET created_at = '2000-01-01T00:00:00Z'"]:
            with self.subTest(sql=sql):
                self.assertRejected(sql)

    def test_using_a_code_records_which_parent_and_when(self):
        self.add_code(1, 1)
        self.db.execute("UPDATE link_codes SET status = 'used', used_by = 4, used_at = '2026-12-01T10:00:00Z'")
        # Half the details is refused.
        self.add_code(3, 2)
        self.assertRejected("UPDATE link_codes SET status = 'used' WHERE student_id = 3")
        self.assertRejected("UPDATE link_codes SET status = 'used', used_by = 4 WHERE student_id = 3")
        self.assertRejected("UPDATE link_codes SET used_by = 4, used_at = '2026-12-01T10:00:00Z' WHERE student_id = 3")

    def test_only_a_parent_can_use_a_code(self):
        self.add_code(1, 1)
        for user_id in [1, 5, 6]:
            with self.subTest(user=user_id):
                self.assertRejected(
                    "UPDATE link_codes SET status = 'used', used_by = ?, used_at = '2026-12-01T10:00:00Z'", (user_id,)
                )

    def test_used_and_cancelled_codes_never_come_back(self):
        self.add_code(1, 1)
        self.db.execute("UPDATE link_codes SET status = 'used', used_by = 4, used_at = '2026-12-01T10:00:00Z'")
        self.assertRejected("UPDATE link_codes SET status = 'active', used_by = NULL, used_at = NULL")
        self.add_code(3, 2)
        self.db.execute("UPDATE link_codes SET status = 'cancelled' WHERE student_id = 3")
        self.assertRejected("UPDATE link_codes SET status = 'active' WHERE student_id = 3")
        self.assertRejected("UPDATE link_codes SET status = 'used', used_by = 4, used_at = '2026-12-01T10:00:00Z' WHERE student_id = 3")

    def test_codes_are_never_deleted(self):
        self.add_code(1, 1)
        self.assertRejected("DELETE FROM link_codes")

    def test_wrong_code_records_follow_the_ip_and_delete_rules(self):
        insert = "INSERT INTO link_code_failures (parent_id, ip, created_at, updated_at) VALUES (4, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?), strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?))"
        for bad in [None, "", "x" * 65, "1.2.3.4 ", "1.2\n3"]:
            with self.subTest(ip=repr(bad)):
                self.assertRejected(insert, (bad, "-0 seconds", "-0 seconds"))
        self.db.execute(insert, ("1.2.3.4", "-1 minute", "-1 minute"))
        self.assertRejected("UPDATE link_code_failures SET ip = '5.6.7.8'")
        self.assertRejected("DELETE FROM link_code_failures")
        self.db.execute(insert, ("1.2.3.4", "-31 days", "-31 days"))
        self.db.execute("DELETE FROM link_code_failures WHERE created_at < strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day')")
        self.assertEqual(self.db.execute("SELECT count(*) FROM link_code_failures").fetchone()[0], 1)


# ============================================================
# The pages
# ============================================================

class LinkTestCase(LoginTestCase):

    def setUp(self):
        super().setUp()
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Rob', 'Lee', 'rob@example.edu', ?)",
            (FAST_HASH,),
        )
        con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (1, 2028)")
        con.commit()
        con.close()
        # Freeze the clock at NOW for every test (expiry times are worked out from it).
        clock = patch("app.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    def run_sql(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            con.execute(sql, params)
            con.commit()
        finally:
            con.close()

    def browser(self, email):
        client = app.test_client()
        self.login(email, client=client)
        return client

    def page_token(self, client, path="/account"):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def make_code(self, client, student_id):
        """Press "Create a link code" and return (response, the code shown or None)."""
        response = client.post(f"/students/{student_id}/link-code", data={"csrf_token": self.page_token(client)})
        found = CODE_PATTERN.search(response.get_data(as_text=True))
        return response, found.group(1) if found else None

    def enter_code(self, client, code, confirm=False):
        data = {"csrf_token": self.page_token(client, "/children/link"), "code": code}
        if confirm:
            data["step"] = "confirm"
        return client.post("/children/link", data=data)

    def link_with(self, client, code):
        """Type the code, then confirm, like a parent would."""
        self.enter_code(client, code)
        return self.enter_code(client, code, confirm=True)

    def first_value(self, sql, params=()):
        """One value from the test database, or None when there is no such row."""
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            row = con.execute(sql, params).fetchone()
        finally:
            con.close()
        return row[0] if row else None

    def link_status(self, parent_id, student_id):
        """'active', 'removed', or None when this parent was never linked to this student."""
        return self.first_value(
            "SELECT status FROM parent_students WHERE parent_id = ? AND student_id = ?", (parent_id, student_id)
        )

    def code_status(self, student_id):
        return self.first_value("SELECT status FROM link_codes WHERE student_id = ? ORDER BY id DESC LIMIT 1", (student_id,))

    def wrong_codes(self):
        return self.db_value("SELECT count(*) FROM link_code_failures")


class TestMakingCodes(LinkTestCase):

    def test_a_student_makes_a_code_for_their_own_account(self):
        response, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(code)
        self.assertEqual(self.code_status(1), "active")

    def test_only_the_scrambled_code_is_stored(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        row = self.db_value("SELECT code_hash FROM link_codes WHERE student_id = 1")
        self.assertEqual(row, hash_link_code(normalize_link_code(code)))
        con = sqlite3.connect(app.config["DATABASE"])
        everything = " ".join(str(value) for row in con.execute("SELECT * FROM link_codes") for value in row)
        con.close()
        self.assertNotIn(code, everything)
        self.assertNotIn(code.replace("-", ""), everything)

    def test_the_code_lasts_24_hours(self):
        # Budom's decision, written out as 24 so changing the setting by accident fails here.
        self.assertEqual(LINK_CODE_HOURS, 24)
        self.make_code(self.browser("sam@example.edu"), 1)
        expires = self.db_value("SELECT expires_at FROM link_codes")
        self.assertEqual(expires, (NOW + timedelta(hours=24)).strftime(UTC))

    def test_account_has_the_button_as_a_post_form(self):
        html = self.browser("sam@example.edu").get("/account").get_data(as_text=True)
        self.assertRegex(html, r'<form[^>]*method="post"[^>]*action="/students/1/link-code"')
        self.assertIn("Create a link code", html)

    def test_the_code_is_never_shown_again(self):
        client = self.browser("sam@example.edu")
        _, code = self.make_code(client, 1)
        html = client.get("/account").get_data(as_text=True)
        self.assertNotIn(code, html)
        self.assertIn("A link code is active until", html)

    def test_a_new_code_cancels_the_old_one(self):
        client = self.browser("sam@example.edu")
        _, first = self.make_code(client, 1)
        _, second = self.make_code(client, 1)
        self.assertNotEqual(first, second)
        self.assertEqual(self.db_value("SELECT count(*) FROM link_codes WHERE status = 'active'"), 1)
        self.assertEqual(self.db_value("SELECT count(*) FROM link_codes WHERE status = 'cancelled'"), 1)
        # The old code no longer works; the new one does.
        rob = self.browser("rob@example.edu")
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), self.enter_code(rob, first).get_data(as_text=True))
        self.assertIn("Sam Lee", self.enter_code(rob, second).get_data(as_text=True))

    def test_a_parent_makes_a_code_for_a_child_with_no_login(self):
        client = self.browser("paula@example.edu")
        self.assertIn("Invite another parent", client.get("/account").get_data(as_text=True))
        response, code = self.make_code(client, 5)
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(code)

    def test_a_parent_cannot_make_one_for_a_child_with_a_login(self):
        # Budom's rule: only José himself can invite a parent to his account.
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 7)")
        client = self.browser("paula@example.edu")
        self.assertEqual(self.make_code(client, 7)[0].status_code, 404)
        html = client.get("/account").get_data(as_text=True)
        self.assertEqual(html.count("Invite another parent"), 1)  # only for Maya

    def test_nobody_else_can_make_codes(self):
        cases = [
            ("rob@example.edu", 5),    # a parent with no link to Maya
            ("rob@example.edu", 1),    # a parent with no link to Sam
            ("paula@example.edu", 1),  # a parent with no link to Sam
            ("sam@example.edu", 7),    # another student
            ("sam@example.edu", 5),    # someone else's child
            ("tia@example.edu", 1),    # a tutor
            ("admin@example.edu", 1),  # an admin (admin tools come later)
            ("sam@example.edu", 999),  # nobody
            ("sam@example.edu", 3),    # a deactivated student
        ]
        for email, student_id in cases:
            with self.subTest(email=email, student=student_id):
                self.assertEqual(self.make_code(self.browser(email), student_id)[0].status_code, 404)
        self.assertEqual(self.db_value("SELECT count(*) FROM link_codes"), 0)

    def test_logged_out_visitors_are_sent_to_login(self):
        client = app.test_client()
        response = client.post("/students/1/link-code", data={"csrf_token": self.page_token(client, "/login")})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.db_value("SELECT count(*) FROM link_codes"), 0)

    def test_get_and_missing_csrf_token_are_refused(self):
        client = self.browser("sam@example.edu")
        self.assertEqual(client.get("/students/1/link-code").status_code, 405)
        self.assertEqual(client.post("/students/1/link-code").status_code, 400)
        self.assertEqual(self.db_value("SELECT count(*) FROM link_codes"), 0)

    def test_cancelling_a_code(self):
        client = self.browser("sam@example.edu")
        _, code = self.make_code(client, 1)
        response = client.post("/students/1/link-code/cancel", data={"csrf_token": self.page_token(client)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.code_status(1), "cancelled")
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR),
                      self.enter_code(self.browser("rob@example.edu"), code).get_data(as_text=True))

    def test_strangers_cannot_cancel_a_code(self):
        self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        response = rob.post("/students/1/link-code/cancel", data={"csrf_token": self.page_token(rob)})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.code_status(1), "active")

    def test_the_student_sees_their_linked_parents(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 1)")
        html = self.browser("sam@example.edu").get("/account").get_data(as_text=True)
        self.assertIn("Parents and guardians", html)
        self.assertIn("Rob Lee", html)

    def test_parents_see_where_to_link_an_existing_child(self):
        client = self.browser("paula@example.edu")
        self.assertIn('href="/children/link"', client.get("/account").get_data(as_text=True))
        # And "Add a child" warns against adding a child who already has an account.
        self.assertIn('href="/children/link"', client.get("/children/new").get_data(as_text=True))


class TestLinkingWithACode(LinkTestCase):

    def test_typing_a_code_shows_who_it_links_and_saves_nothing(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        response = self.enter_code(rob, code)
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Sam Lee", html)
        self.assertIn("Class of 2028", html)
        self.assertIn('name="step" value="confirm"', html)
        self.assertIsNone(self.link_status(8, 1))
        self.assertEqual(self.code_status(1), "active")

    def test_confirming_links_the_parent_and_uses_up_the_code(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        response = self.link_with(rob, code)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/account")
        self.assertEqual(self.link_status(8, 1), "active")
        self.assertEqual(self.code_status(1), "used")
        self.assertEqual(self.db_value("SELECT used_by FROM link_codes WHERE student_id = 1"), 8)
        self.assertEqual(self.db_value("SELECT used_at FROM link_codes WHERE student_id = 1"), NOW.strftime(UTC))
        # Rob's account now lists Sam, and Sam's lists Rob.
        rob_page = rob.get("/account").get_data(as_text=True)
        self.assertIn("Linked Sam.", rob_page)
        self.assertIn("Sam Lee", rob_page)
        self.assertIn("Rob Lee", self.browser("sam@example.edu").get("/account").get_data(as_text=True))

    def test_the_student_keeps_their_own_account(self):
        # Linking adds a parent; it does not create a new student or touch Sam's login.
        users_before = self.db_value("SELECT count(*) FROM users")
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.link_with(self.browser("rob@example.edu"), code)
        self.assertEqual(self.db_value("SELECT count(*) FROM users"), users_before)
        self.assertEqual(self.db_value("SELECT email FROM users WHERE id = 1"), "sam@example.edu")

    def test_how_the_code_is_typed_does_not_matter(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        sloppy = " " + code.lower().replace("-", " ") + " "
        self.link_with(self.browser("rob@example.edu"), sloppy)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_a_second_parent_links_to_a_child_with_no_login(self):
        _, code = self.make_code(self.browser("paula@example.edu"), 5)
        rob = self.browser("rob@example.edu")
        self.assertIn("Maya Rivera", self.enter_code(rob, code).get_data(as_text=True))
        self.enter_code(rob, code, confirm=True)
        self.assertEqual(self.link_status(8, 5), "active")
        self.assertEqual(self.link_status(4, 5), "active")  # Paula keeps her link
        self.assertIn("Maya Rivera", rob.get("/account").get_data(as_text=True))

    def test_a_code_works_only_once(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.link_with(self.browser("rob@example.edu"), code)
        response = self.enter_code(self.browser("paula@example.edu"), code)
        self.assertEqual(response.status_code, 400)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertIsNone(self.link_status(4, 1))

    def test_a_code_expires_after_24_hours(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        with patch("app.utc_now", return_value=NOW + timedelta(hours=LINK_CODE_HOURS)):
            response = self.enter_code(rob, code)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))

    def test_a_code_still_works_one_second_before_it_expires(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        with patch("app.utc_now", return_value=NOW + timedelta(hours=LINK_CODE_HOURS) - timedelta(seconds=1)):
            self.link_with(rob, code)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_every_dead_code_gets_the_same_message(self):
        # Never existed, used, cancelled, expired: one message, so a guesser learns nothing.
        rob = self.browser("rob@example.edu")
        never = self.enter_code(rob, "AAAA-2222").get_data(as_text=True)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), never)
        self.assertNotIn("Sam", never)

    def test_wrong_codes_are_recorded_and_typos_are_not(self):
        rob = self.browser("rob@example.edu")
        self.enter_code(rob, "AAAA-2222")
        self.assertEqual(self.wrong_codes(), 1)
        self.assertEqual(self.db_value("SELECT parent_id FROM link_code_failures"), 8)
        self.assertEqual(self.db_value("SELECT ip FROM link_code_failures"), "127.0.0.1")
        for typo in ["", "abc", "K7QM-4XR0", "x" * 500]:
            with self.subTest(typo=typo[:10]):
                response = self.enter_code(rob, typo)
                self.assertEqual(response.status_code, 400)
                self.assertIn(LINK_CODE_FORMAT_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.wrong_codes(), 1)

    def test_too_many_wrong_codes_lock_the_parent(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        for n in range(MAX_WRONG_LINK_CODES_PER_PARENT):
            self.enter_code(rob, wrong_code(n))
        # Locked: even the right code is not checked.
        with patch("app.find_usable_link_code") as finder:
            response = self.enter_code(rob, code)
        finder.assert_not_called()
        self.assertEqual(response.status_code, 429)
        self.assertIn(LINK_CODE_LOCKED_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.wrong_codes(), MAX_WRONG_LINK_CODES_PER_PARENT)  # locked tries are not recorded

    def test_one_short_of_the_parent_limit_still_works(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        for n in range(MAX_WRONG_LINK_CODES_PER_PARENT - 1):
            self.enter_code(rob, wrong_code(n))
        self.link_with(rob, code)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_the_lock_ends_after_an_hour(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        for n in range(MAX_WRONG_LINK_CODES_PER_PARENT):
            self.enter_code(rob, wrong_code(n))
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=LINK_CODE_WINDOW_MINUTES)):
            self.link_with(rob, code)
        self.assertEqual(self.link_status(8, 1), "active")

    def test_one_computer_trying_many_parents_gets_locked(self):
        text = NOW.strftime(UTC)
        con = sqlite3.connect(app.config["DATABASE"])
        con.executemany(
            "INSERT INTO link_code_failures (parent_id, ip, created_at, updated_at) VALUES (4, '127.0.0.1', ?, ?)",
            [(text, text)] * MAX_WRONG_LINK_CODES_PER_IP,
        )
        con.commit()
        con.close()
        # Rob has no wrong codes of his own, but this computer has too many.
        response = self.enter_code(self.browser("rob@example.edu"), "AAAA-2222")
        self.assertEqual(response.status_code, 429)

    def test_old_wrong_code_records_are_cleaned_up(self):
        old = (NOW - timedelta(days=RECORD_KEEP_DAYS + 1)).strftime(UTC)
        self.run_sql(
            "INSERT INTO link_code_failures (parent_id, ip, created_at, updated_at) VALUES (8, '1.2.3.4', ?, ?)", (old, old)
        )
        self.enter_code(self.browser("rob@example.edu"), "AAAA-2222")
        self.assertEqual(self.wrong_codes(), 1)

    def test_only_parents_can_enter_codes(self):
        for email in ["sam@example.edu", "tia@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/children/link").status_code, 403)

    def test_logged_out_visitors_are_sent_to_login(self):
        response = app.test_client().get("/children/link")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_an_already_linked_child_is_not_linked_twice(self):
        _, code = self.make_code(self.browser("paula@example.edu"), 5)
        response = self.enter_code(self.browser("paula@example.edu"), code)
        self.assertIn(LINK_ALREADY_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.code_status(5), "active")  # the code is still there for the real second parent
        self.assertEqual(self.wrong_codes(), 0)

    def test_the_children_limit_still_applies(self):
        for n in range(MAX_CHILDREN):
            con = sqlite3.connect(app.config["DATABASE"])
            child_id = con.execute(
                "INSERT INTO users (role, first_name, last_name) VALUES ('student', ?, 'Lee')", (f"Kid{n}",)
            ).lastrowid
            con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (8, ?)", (child_id,))
            con.commit()
            con.close()
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        rob = self.browser("rob@example.edu")
        response = self.link_with(rob, code)
        self.assertIn(CHILD_LIMIT_ERROR, response.get_data(as_text=True))
        self.assertIsNone(self.link_status(8, 1))

    def test_a_removed_link_is_switched_back_on(self):
        self.run_sql("INSERT INTO parent_students (parent_id, student_id, status) VALUES (8, 1, 'removed')")
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.link_with(self.browser("rob@example.edu"), code)
        self.assertEqual(self.link_status(8, 1), "active")
        self.assertEqual(self.db_value("SELECT count(*) FROM parent_students WHERE parent_id = 8"), 1)


class TestCodesStopWorkingWhenThingsChange(LinkTestCase):
    """Everything is checked again on Confirm, and a code made by a parent depends on that parent's link."""

    def test_confirm_checks_the_code_again(self):
        sam = self.browser("sam@example.edu")
        _, code = self.make_code(sam, 1)
        rob = self.browser("rob@example.edu")
        self.enter_code(rob, code)  # the confirm page is showing...
        sam.post("/students/1/link-code/cancel", data={"csrf_token": self.page_token(sam)})  # ...and Sam cancels
        response = self.enter_code(rob, code, confirm=True)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertIsNone(self.link_status(8, 1))

    def test_skipping_the_confirm_page_needs_a_real_code_too(self):
        response = self.enter_code(self.browser("rob@example.edu"), "AAAA-2222", confirm=True)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db_value("SELECT count(*) FROM parent_students WHERE parent_id = 8"), 0)

    def test_two_parents_confirming_at_once_only_one_wins(self):
        # Paula's code for Maya. Rob checks it, then the code is used by someone else before his Confirm lands.
        _, code = self.make_code(self.browser("paula@example.edu"), 5)
        rob = self.browser("rob@example.edu")
        stale = None
        real_finder = __import__("app").find_usable_link_code

        def finder_that_was_slow(normalized):
            nonlocal stale
            row = real_finder(normalized)
            if row is not None:
                stale = row
            return stale

        with patch("app.find_usable_link_code", side_effect=finder_that_was_slow):
            self.enter_code(rob, code)
            self.run_sql("UPDATE link_codes SET status = 'cancelled' WHERE student_id = 5")
            response = self.enter_code(rob, code, confirm=True)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))
        self.assertIsNone(self.link_status(8, 5))

    def test_a_deactivated_student_cannot_be_linked(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 1")
        response = self.enter_code(self.browser("rob@example.edu"), code)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))

    def test_a_parents_code_dies_if_that_parent_is_unlinked(self):
        _, code = self.make_code(self.browser("paula@example.edu"), 5)
        # A third parent keeps Maya reachable, so Paula's link can be removed.
        self.run_sql(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Kim', 'Ng', 'kim@example.edu', ?)",
            (FAST_HASH,),
        )
        self.run_sql("INSERT INTO parent_students (parent_id, student_id) VALUES (9, 5)")
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 5")
        response = self.enter_code(self.browser("rob@example.edu"), code)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))

    def test_a_parents_code_dies_once_the_child_has_their_own_login(self):
        # From then on only the child can invite a parent (Budom's rule).
        _, code = self.make_code(self.browser("paula@example.edu"), 5)
        self.run_sql("UPDATE users SET email = 'maya@example.edu', password_hash = ? WHERE id = 5", (FAST_HASH,))
        response = self.enter_code(self.browser("rob@example.edu"), code)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))

    def test_a_students_code_dies_if_their_login_is_removed(self):
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        self.run_sql("UPDATE users SET email = NULL, password_hash = NULL WHERE id = 1")
        response = self.enter_code(self.browser("rob@example.edu"), code)
        self.assertIn(escaped(LINK_CODE_WRONG_ERROR), response.get_data(as_text=True))

    def test_names_on_the_confirm_page_cannot_run_as_code(self):
        self.run_sql("UPDATE users SET first_name = '<b>Sam</b>' WHERE id = 1")
        _, code = self.make_code(self.browser("sam@example.edu"), 1)
        html = self.enter_code(self.browser("rob@example.edu"), code).get_data(as_text=True)
        self.assertNotIn("<b>Sam</b>", html)
        self.assertIn("&lt;b&gt;Sam&lt;/b&gt;", html)


if __name__ == "__main__":
    unittest.main()
