# tests/test_auth.py checks the account rules in auth.py (milestone 4: accounts and login).
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# sqlite3 lets one test prove the rule end to end against the real schema.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# pathlib finds schema.sql no matter which folder the tests are run from.
from pathlib import Path

# The functions under test.
from auth import is_safe_next, normalize_email

# schema.sql lives one folder up from this file (tests/ -> project folder).
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# A fake but correctly shaped werkzeug password hash (the schema only accepts this shape).
FAKE_HASH = "scrypt:32768:8:1$fakesalt$fakehash"


class TestNormalizeEmail(unittest.TestCase):
    """normalize_email must turn every way of typing one address into the same text."""

    def test_capitals_become_small_letters(self):
        self.assertEqual(normalize_email("Alex.Kim@College.Harvard.EDU"), "alex.kim@college.harvard.edu")

    def test_accented_capitals_become_small_letters(self):
        # The known gap from milestone 1: SQLite alone treats JOSÉ and josé as different.
        self.assertEqual(normalize_email("JOSÉ@x.edu"), "josé@x.edu")
        self.assertEqual(normalize_email("JOSÉ@x.edu"), normalize_email("josé@x.edu"))

    def test_two_ways_of_storing_an_accent_become_one(self):
        # "é" is é as one character. "é" is a plain e plus a separate accent mark.
        # They look identical, so they must end up as identical text.
        composed = "josé@x.edu"
        decomposed = "josé@x.edu"
        self.assertNotEqual(composed, decomposed)
        self.assertEqual(normalize_email(composed), normalize_email(decomposed))

    def test_capital_plus_separate_accent_matches_small_composed_letter(self):
        # A capital E followed by a separate accent mark must still match the single-character é.
        self.assertEqual(normalize_email("JOSÉ@x.edu"), "josé@x.edu")

    def test_spaces_and_line_breaks_at_the_ends_are_removed(self):
        for messy in [" a@x.edu", "a@x.edu ", "\ta@x.edu\n", "  A@X.EDU \r\n"]:
            with self.subTest(email=repr(messy)):
                self.assertEqual(normalize_email(messy), "a@x.edu")

    def test_spaces_in_the_middle_are_kept(self):
        # Spaces inside are NOT silently removed. The address is wrong, and the database (and later the
        # sign-up form) rejects it, which is better than guessing what the person meant.
        self.assertEqual(normalize_email("a b@x.edu"), "a b@x.edu")

    def test_german_sharp_s_is_not_rewritten(self):
        # casefold() would turn ß into ss and change the address. lower() keeps it.
        self.assertEqual(normalize_email("STRAßE@x.edu"), "straße@x.edu")

    def test_already_normal_email_is_unchanged(self):
        self.assertEqual(normalize_email("maya.chen@example.edu"), "maya.chen@example.edu")

    def test_running_it_twice_gives_the_same_result(self):
        # Normalizing must be stable: a stored email, normalized again at login, must still match.
        for email in ["JOSÉ@x.edu", "josé@x.edu", " İstanbul@x.edu ", "STRAßE@x.edu"]:
            with self.subTest(email=repr(email)):
                once = normalize_email(email)
                self.assertEqual(normalize_email(once), once)

    def test_empty_and_blank_become_empty(self):
        # A blank form field comes back empty, so the form can say "email is required".
        self.assertEqual(normalize_email(""), "")
        self.assertEqual(normalize_email("   "), "")


class TestNormalizedEmailsInTheDatabase(unittest.TestCase):
    """End to end: with emails normalized first, the database blocks accented duplicates."""

    def setUp(self):
        # A fresh in-memory database built from the real schema for each test.
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(SCHEMA_PATH.read_text())

    def tearDown(self):
        self.db.close()

    def insert(self, email):
        self.db.execute(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)",
            ("student", "J", "N", normalize_email(email), FAKE_HASH),
        )

    def test_accented_capital_duplicate_is_rejected(self):
        # This is the fix for test_schema.py's expected failure: same address, different capitals.
        self.insert("josé@x.edu")
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("JOSÉ@x.edu")

    def test_decomposed_accent_duplicate_is_rejected(self):
        self.insert("josé@x.edu")
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("josé@x.edu")

    def test_padded_duplicate_is_rejected(self):
        self.insert("maya@x.edu")
        with self.assertRaises(sqlite3.IntegrityError):
            self.insert("  MAYA@x.edu ")



class TestIsSafeNext(unittest.TestCase):
    """is_safe_next must only allow pages on this site, so login cannot be used to send people to a fake site."""

    def test_pages_on_this_site_are_safe(self):
        for url in ["/", "/tutors", "/tutors/2", "/tutors?subject=3&format=online", "/tutors/2#reviews", "/%2F%2Fevil.example"]:
            with self.subTest(url=url):
                self.assertTrue(is_safe_next(url))

    def test_other_sites_are_refused(self):
        for url in [
            "https://evil.example", "http://evil.example/tutors", "HTTPS://EVIL.EXAMPLE",
            "//evil.example", "///evil.example", "//evil.example/tutors",
            "http:/evil.example", "https:evil.example",
        ]:
            with self.subTest(url=url):
                self.assertFalse(is_safe_next(url))

    def test_backslash_tricks_are_refused(self):
        # Browsers treat a backslash like a forward slash, so these act like "//evil.example".
        for url in ["/\\evil.example", "\\\\evil.example", "/\\/evil.example", "/tutors\\..\\x"]:
            with self.subTest(url=url):
                self.assertFalse(is_safe_next(url))

    def test_hidden_characters_are_refused(self):
        # Browsers strip tabs and line breaks, which can turn "/<tab>/evil.example" into "//evil.example".
        for url in ["/\t/evil.example", "/\n/evil.example", "/\r/evil.example", "/tutors\x00", "/\x7f/x", " /tutors"]:
            with self.subTest(url=repr(url)):
                self.assertFalse(is_safe_next(url))

    def test_script_and_data_addresses_are_refused(self):
        for url in ["javascript:alert(1)", "JaVaScRiPt:alert(1)", "data:text/html,hi", "mailto:a@x.edu"]:
            with self.subTest(url=url):
                self.assertFalse(is_safe_next(url))

    def test_relative_paths_without_a_leading_slash_are_refused(self):
        for url in ["tutors", "evil.example", "./tutors", "../tutors"]:
            with self.subTest(url=url):
                self.assertFalse(is_safe_next(url))

    def test_empty_and_non_text_values_are_refused(self):
        for url in ["", None, 0, ["/tutors"], b"/tutors"]:
            with self.subTest(url=repr(url)):
                self.assertFalse(is_safe_next(url))


if __name__ == "__main__":
    unittest.main()
