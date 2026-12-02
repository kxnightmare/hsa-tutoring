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
from auth import (
    email_problem,
    graduation_years,
    has_hidden_characters,
    ip_key,
    is_safe_next,
    name_problem,
    normalize_email,
    password_problems,
)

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



class TestPasswordRules(unittest.TestCase):
    """Budom's rules: at least 10 characters, at least one number, at least one symbol."""

    def test_good_passwords_pass(self):
        for password in ["Correct-horse-7", "abcdefgh1!", "1234567890!", "pass word 1 !", "x" * 990 + "1!", "ñandú-2024-río"]:
            with self.subTest(password=password[:20]):
                self.assertEqual(password_problems(password), [])

    def test_exactly_ten_characters_is_enough_and_nine_is_not(self):
        self.assertEqual(password_problems("abcdefgh1!"), [])
        self.assertIn("at least 10 characters", password_problems("abcdefg1!")[0])

    def test_missing_number_or_symbol(self):
        self.assertEqual(password_problems("abcdefghij!"), ["Password needs at least one number."])
        self.assertEqual(password_problems("abcdefghij1"), ["Password needs at least one symbol, like ! or #."])

    def test_every_problem_is_listed_at_once(self):
        self.assertEqual(len(password_problems("abc")), 3)  # too short, no number, no symbol
        self.assertEqual(len(password_problems("")), 3)

    def test_a_space_is_not_a_symbol(self):
        self.assertIn("Password needs at least one symbol, like ! or #.", password_problems("pass word 12"))

    def test_letters_from_other_alphabets_are_letters_not_symbols(self):
        # é, ñ, and Greek letters are letters, so they do not count as the symbol.
        self.assertIn("Password needs at least one symbol, like ! or #.", password_problems("éñαβγδεζη1"))

    def test_emoji_counts_as_a_symbol(self):
        self.assertEqual(password_problems("smiley1234🙂"), [])

    def test_length_limits(self):
        self.assertEqual(password_problems("x" * 998 + "1!"), [])  # exactly 1000
        self.assertIn("Password can be at most 1000 characters.", password_problems("x" * 999 + "1!"))

    def test_hidden_characters_are_refused(self):
        for password in ["abcdefgh1!\t", "abc\x00defgh1!", "abcdefgh1!\n"]:
            with self.subTest(password=repr(password)):
                self.assertIn("Password can't contain tabs, line breaks, or other hidden characters.", password_problems(password))


class TestEmailProblem(unittest.TestCase):

    def test_good_emails_pass(self):
        for email in ["a@b.co", "maya.chen@example.edu", "josé@example.edu", "a+tag@sub.example.edu", "x" * 240 + "@example.edu"]:
            with self.subTest(email=email[:30]):
                self.assertIsNone(email_problem(email))

    def test_bad_shapes_are_refused(self):
        for email in ["a", "a@b", "@b.co", "a@", "a@@b.co", "a@b@c.co", "a@.co", "a@b.", "a b@c.co", "a@b.co\n", "a\x00@b.co"]:
            with self.subTest(email=repr(email)):
                self.assertIsNotNone(email_problem(email))

    def test_empty_and_too_long(self):
        self.assertEqual(email_problem(""), "Enter an email address.")
        self.assertIn("at most 254", email_problem("x" * 250 + "@x.edu"))


class TestNameProblem(unittest.TestCase):

    def test_real_names_pass(self):
        for name in ["Maya", "Mary-Kate", "O'Neil", "José", "Nguyễn", "李", "Jean Paul", "x" * 100]:
            with self.subTest(name=name):
                self.assertIsNone(name_problem(name, "First name"))

    def test_bad_names_are_refused_with_the_label(self):
        self.assertEqual(name_problem("", "Last name"), "Enter a last name.")
        self.assertIn("Last name can be at most 100", name_problem("x" * 101, "Last name"))
        self.assertIn("can't contain tabs", name_problem("Ma\tya", "First name"))
        for formula in ["=SUM(A1)", "+1", "@cmd"]:
            with self.subTest(name=formula):
                self.assertIn("can't start with", name_problem(formula, "First name"))


class TestGraduationYearsAndHiddenCharacters(unittest.TestCase):

    def test_this_year_up_to_13_years_ahead(self):
        years = graduation_years(2026)
        self.assertEqual(years[0], 2026)
        self.assertEqual(years[-1], 2039)
        self.assertEqual(len(years), 14)

    def test_range_moves_forward_every_year(self):
        self.assertEqual(graduation_years(2030)[0], 2030)
        self.assertEqual(graduation_years(2030)[-1], 2043)

    def test_hidden_character_check(self):
        self.assertFalse(has_hidden_characters("Normal text, with punctuation!"))
        for text in ["\t", "\n", "\r", "\x00", "\x1f", "\x7f"]:
            with self.subTest(text=repr(text)):
                self.assertTrue(has_hidden_characters("a" + text + "b"))


class TestIpKey(unittest.TestCase):
    """ip_key must give one computer exactly one key, and never crash on odd input (it runs on every login)."""

    def test_ipv4_stays_as_it_is(self):
        self.assertEqual(ip_key("203.0.113.7"), "203.0.113.7")

    def test_spaces_and_line_breaks_around_an_address_are_ignored(self):
        self.assertEqual(ip_key("  203.0.113.7 "), "203.0.113.7")
        self.assertEqual(ip_key("203.0.113.7\n"), "203.0.113.7")

    def test_ipv6_becomes_its_whole_64_block(self):
        self.assertEqual(ip_key("2001:db8:1:2:aaaa:bbbb:cccc:dddd"), "2001:db8:1:2::/64")

    def test_addresses_in_one_ipv6_block_share_a_key(self):
        # One home connection can switch between these freely, so they must count as one computer.
        self.assertEqual(ip_key("2001:db8:1:2::1"), ip_key("2001:db8:1:2:ffff:ffff:ffff:ffff"))

    def test_neighboring_ipv6_blocks_get_different_keys(self):
        self.assertNotEqual(ip_key("2001:db8:1:2::1"), ip_key("2001:db8:1:3::1"))

    def test_neighboring_ipv4_addresses_get_different_keys(self):
        # IPv4 addresses are scarce, so each one is its own computer.
        self.assertNotEqual(ip_key("203.0.113.7"), ip_key("203.0.113.8"))

    def test_ways_of_writing_one_ipv6_address_give_one_key(self):
        # Capitals and the :: shortcut are just different spellings of the same address.
        self.assertEqual(ip_key("2001:DB8:0:0:0:0:0:1"), ip_key("2001:db8::1"))

    def test_ipv4_written_the_ipv6_way_is_the_same_computer(self):
        self.assertEqual(ip_key("::ffff:203.0.113.7"), "203.0.113.7")

    def test_missing_or_junk_addresses_become_unknown(self):
        for bad in [None, "", "   ", "junk", "999.1.1.1", "203.0.113", "1.2.3.4.5", "203.0.113.7/24",
                    "203.0.113.7 x", "' OR 1=1 --", 12345, b"203.0.113.7", ["203.0.113.7"]]:
            with self.subTest(address=repr(bad)):
                self.assertEqual(ip_key(bad), "unknown")

    def test_every_key_fits_the_database_rule(self):
        # The ip columns allow 1 to 64 characters with no spaces or hidden characters.
        for address in ["255.255.255.255", "ffff:ffff:ffff:ffff:ffff:ffff:ffff:ffff", "fe80::1%eth0", None,
                        "::", "0.0.0.0", "::1"]:
            with self.subTest(address=address):
                key = ip_key(address)
                self.assertTrue(1 <= len(key) <= 64)
                self.assertFalse(has_hidden_characters(key))
                self.assertNotIn(" ", key)

if __name__ == "__main__":
    unittest.main()
