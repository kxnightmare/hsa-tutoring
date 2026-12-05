# tests/test_directory.py checks milestone 2: the public tutor directory at /tutors.
# It covers who appears, what data the page is allowed to contain, the filters, keyword search,
# sorting, and junk or malicious input in the URL.
#
# Every test builds its own small world in a temporary database, so the real tutoring.db is never touched.
#
# Run with the rest of the tests from the project folder:
#   venv/bin/python -m unittest discover tests

# os sets environment variables and builds file paths.
import os

# re finds the tutor names inside the page's HTML (each card's name sits in an <h2>, inside a link).
import re

# sqlite3 fills the temporary database with test rows.
import sqlite3

# tempfile makes a throwaway folder that is deleted after each test.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# quote turns text like "100%" into a URL-safe form ("100%25"), the way a browser would.
from urllib.parse import quote

# app.py refuses to start without a SECRET_KEY. Give it a harmless test value if none is set.
os.environ.setdefault("SECRET_KEY", "test-only-not-secret-at-least-32-characters")

# These imports come after the SECRET_KEY line, because app.py checks for the key as soon as it loads.
import db
from app import app, boston_time, escape_like

# A correctly shaped but fake password hash. The schema only accepts values starting with scrypt: or pbkdf2:.
FAKE_HASH = "scrypt:32768:8:1$fakesalt$fakehash"


class DirectoryTestCase(unittest.TestCase):
    """Builds this world before every test (ids in brackets):

    Visible tutors (approved, searchable, active):
      [1] Ada L     online only. Subjects: Calculus, Physics. Bio mentions "proofs". 3 reviews of 4 stars.
                    Headline contains "100% pass rate" (for the % search test). Retired subject Latin is still linked.
      [2] Benny K   display_name set (real name Ben Okonkwo). Online and in person. Subject: Spanish.
                    1 review of 5 stars. Chemistry link was removed.
      [3] Noa P     online only. No subjects at all. No reviews. No open slots.

    Hidden tutors (must never appear):
      [4] Pat       pending approval
      [5] Hal       approved but hidden from search (searchable = 0)
      [6] Dee       approved and searchable, but the account is deactivated

    [7] Stu         a student, used to book the sessions that the reviews belong to.
    """

    def setUp(self):
        # Point the app at a fresh database file in a temporary folder, and build the tables.
        self.tmp = tempfile.TemporaryDirectory()
        self.real_db_path = app.config["DATABASE"]
        app.config["DATABASE"] = os.path.join(self.tmp.name, "test.db")
        with app.app_context():
            db.init_db()

        # Fill in the world described above with a direct connection to the same file.
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")

        # Users. The emails and student numbers are private: tests check they never reach the page.
        users = [
            ("tutor", "Ada", "Lovelace", "ada.private@example.edu", "HUID-ADA-111"),     # 1
            ("tutor", "Ben", "Okonkwo", "ben.private@example.edu", "HUID-BEN-222"),      # 2
            ("tutor", "Noa", "Park", "noa.private@example.edu", None),                   # 3
            ("tutor", "Pat", "Pending", "pat.private@example.edu", None),                # 4
            ("tutor", "Hal", "Hidden", "hal.private@example.edu", None),                 # 5
            ("tutor", "Dee", "Deactivated", "dee.private@example.edu", None),            # 6
            ("student", "Stu", "Dent", "stu.private@example.edu", "HUID-STU-777"),       # 7
        ]
        for role, first, last, email, student_number in users:
            con.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash, student_number) VALUES (?, ?, ?, ?, ?, ?)",
                (role, first, last, email, FAKE_HASH, student_number),
            )

        # Tutor profiles: (user_id, display_name, headline, bio, online, in_person, approval, searchable)
        approved_at = "2026-01-01T00:00:00Z"
        profiles = [
            (1, None, "Math tutor with a 100% pass rate", "I love writing proofs.", 1, 0, "approved", 1),
            (2, "Benny K", "Spanish conversation coach", "", 1, 1, "approved", 1),
            (3, None, "New tutor", "", 1, 0, "approved", 1),
            (4, None, "Waiting for approval", "", 1, 0, "pending", 0),
            (5, None, "Hidden by an admin", "", 1, 0, "approved", 0),
            (6, None, "Account turned off", "", 1, 0, "approved", 1),
        ]
        for user_id, display, headline, bio, online, in_person, approval, searchable in profiles:
            con.execute(
                """INSERT INTO tutor_profiles
                   (user_id, display_name, headline, bio, offers_online, offers_in_person, approval_status, approved_at, searchable)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (user_id, display, headline, bio, online, in_person, approval,
                 approved_at if approval == "approved" else None, searchable),
            )
        # Deactivate Dee's account AFTER the profile exists (the profile itself stays approved and searchable).
        con.execute("UPDATE users SET status = 'deactivated' WHERE id = 6")

        # Subjects: 1 Calculus, 2 Physics, 3 Spanish, 4 Chemistry, 5 Latin.
        for name in ["Calculus", "Physics", "Spanish", "Chemistry", "Latin"]:
            con.execute("INSERT INTO subjects (name) VALUES (?)", (name,))

        # Links between tutors and subjects. Hidden tutors teach Calculus too, so a Calculus filter
        # would expose them if the always-on conditions were ever dropped.
        for tutor_id, subject_id in [(1, 1), (1, 2), (1, 5), (2, 3), (2, 4), (4, 1), (5, 1), (6, 1)]:
            con.execute("INSERT INTO tutor_subjects (tutor_id, subject_id) VALUES (?, ?)", (tutor_id, subject_id))

        # Ben stopped teaching Chemistry (link removed), and HSA stopped offering Latin (subject retired).
        con.execute("UPDATE tutor_subjects SET status = 'removed' WHERE tutor_id = 2 AND subject_id = 4")
        con.execute("UPDATE subjects SET status = 'retired' WHERE id = 5")

        # Availability slots, all in UTC:
        #   Ada: one open slot in the past (must be ignored), one removed future slot (ignored),
        #        and one open future slot on 2031-01-02 at 15:00 UTC (her real next opening).
        #   Ben: one open future slot on 2030-12-01 at 15:00 UTC, earlier than Ada's.
        #   Noa: none.
        slots = [
            (1, "2020-01-01T15:00:00Z", "2020-01-01T16:00:00Z", "open"),
            (1, "2031-01-01T15:00:00Z", "2031-01-01T16:00:00Z", "removed"),
            (1, "2031-01-02T15:00:00Z", "2031-01-02T16:00:00Z", "open"),
            (2, "2030-12-01T15:00:00Z", "2030-12-01T16:00:00Z", "open"),
        ]
        con.executemany("INSERT INTO availability_slots (tutor_id, start_at, end_at, status) VALUES (?, ?, ?, ?)", slots)

        # Reviews need completed sessions, and sessions need a package the tutor is assigned to
        # plus a purchase with enough minutes. One big package covers every session below.
        con.execute("INSERT INTO packages (name, minutes_included) VALUES ('Test package', 6000)")
        con.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 1)")
        con.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 2)")
        con.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (7, 1, 6000)")

        # Each review: (tutor, hour of a past session on 2025-03-03, direction, rating, visibility).
        # Ada: three visible student reviews of 4 stars (average 4.0, enough to rank),
        #      plus a hidden 1-star review and a tutor_to_student review, which must NOT count.
        # Ben: one visible 5-star review (higher average, but too few reviews to rank above Ada).
        reviews = [
            (1, 10, "student_to_tutor", 4, "visible"),
            (1, 11, "student_to_tutor", 4, "visible"),
            (1, 12, "student_to_tutor", 4, "visible"),
            (1, 13, "student_to_tutor", 1, "hidden"),
            (1, 14, "tutor_to_student", 1, "visible"),
            (2, 15, "student_to_tutor", 5, "visible"),
        ]
        for tutor_id, hour, direction, rating, visibility in reviews:
            start = f"2025-03-03T{hour}:00:00Z"
            end = f"2025-03-03T{hour + 1}:00:00Z"
            # Book as upcoming (the booking triggers check the student, tutor, and purchase), then mark completed.
            session_id = con.execute(
                """INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type)
                   VALUES (?, 7, 1, 7, ?, 60, ?, 'online')""",
                (tutor_id, start, end),
            ).lastrowid
            con.execute("UPDATE sessions SET status = 'completed' WHERE id = ?", (session_id,))
            con.execute(
                "INSERT INTO reviews (session_id, direction, rating, status) VALUES (?, ?, ?, ?)",
                (session_id, direction, rating, visibility),
            )

        con.commit()
        con.close()

        # The test client sends fake browser requests to the app without starting a real server.
        self.client = app.test_client()

    def tearDown(self):
        # Put the real database path back and delete the temporary folder.
        app.config["DATABASE"] = self.real_db_path
        self.tmp.cleanup()

    def page(self, query=""):
        """Load /tutors with an optional query string, check it loaded, and return the HTML as text."""
        response = self.client.get("/tutors" + query)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def names(self, query=""):
        """Return the tutor names shown on the page, in order. Each card's name is inside <h2>...</h2>,
        wrapped in a link to the profile, so the link tags are stripped off to leave just the name."""
        headings = re.findall(r"<h2>(.*?)</h2>", self.page(query))
        return [re.sub(r"<[^>]+>", "", heading) for heading in headings]

    def search(self, text):
        """Return the names shown when searching for text, URL-encoded the way a browser would send it."""
        return self.names("?q=" + quote(text))


class TestWhoAppears(DirectoryTestCase):
    def test_only_public_tutors_appear(self):
        # Default sort is Recommended: Ada (3 reviews) first, then Ben (1 review), then Noa (none).
        self.assertEqual(self.names(), ["Ada L", "Benny K", "Noa P"])

    def test_hidden_tutors_never_appear(self):
        html = self.page()
        for hidden in ["Pat", "Hal", "Dee"]:
            with self.subTest(tutor=hidden):
                self.assertNotIn(hidden, html)

    def test_hidden_tutors_stay_hidden_through_filters(self):
        # Pat, Hal, and Dee all teach Calculus. Filtering and searching for it must still only show Ada.
        self.assertEqual(self.names("?subject=1"), ["Ada L"])
        self.assertEqual(self.search("calculus"), ["Ada L"])

    def test_tutor_with_no_subjects_still_appears(self):
        # Noa has no subjects. LEFT JOIN keeps Noa on the page with a placeholder instead of dropping the card.
        html = self.page()
        self.assertIn("Noa P", html)
        self.assertIn("Subjects coming soon", html)

    def test_empty_directory_shows_a_message(self):
        # Hide everyone, then check the friendly empty message appears instead of a broken page.
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE tutor_profiles SET searchable = 0")
        con.commit()
        con.close()
        self.assertEqual(self.names(), [])
        self.assertIn("No tutors match", self.page())


class TestPrivacy(DirectoryTestCase):
    def test_no_private_data_in_the_page(self):
        # The core lesson of the current site's hole: private fields must never reach the browser,
        # not even hidden in the HTML. Check every page variation, not just the default one.
        private = ["@example.edu", "scrypt:", "fakehash", "HUID-", "Lovelace", "Okonkwo", "Park"]
        for query in ["", "?sort=name", "?sort=soonest", "?subject=1", "?q=a", "?format=in_person"]:
            html = self.page(query)
            for value in private:
                with self.subTest(query=query, value=value):
                    self.assertNotIn(value, html)

    def test_no_html_comments_reach_the_browser(self):
        # Template notes must use Jinja comments, which the server removes before sending the page.
        # HTML comments would be readable by anyone through "View Page Source", and Jinja still runs
        # any template code inside them.
        for query in ["", "?q=ada", "?subject=4"]:
            with self.subTest(query=query):
                self.assertNotIn("<!--", self.page(query))

    def test_last_names_are_not_searchable(self):
        # Searching a full last name must not confirm who has it.
        for last in ["Lovelace", "Okonkwo", "Park", "lovelace"]:
            with self.subTest(last_name=last):
                self.assertEqual(self.search(last), [])

    def test_emails_are_not_searchable(self):
        self.assertEqual(self.search("ada.private"), [])
        self.assertEqual(self.search("@example.edu"), [])

    def test_display_name_replaces_real_name(self):
        # Ben set "Benny K", so the page shows that and never "Ben O".
        html = self.page()
        self.assertIn("Benny K", html)
        self.assertNotIn("Ben O", html)

    def test_script_in_a_headline_is_shown_as_text(self):
        # If a tutor typed HTML into their headline, Jinja must escape it so it cannot run in a visitor's browser.
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE tutor_profiles SET headline = '<script>alert(1)</script>' WHERE user_id = 3")
        con.commit()
        con.close()
        html = self.page()
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html)


class TestSubjectsOnCards(DirectoryTestCase):
    def test_card_lists_all_active_subjects(self):
        html = self.page()
        self.assertIn("Calculus", html)
        self.assertIn("Physics", html)

    def test_removed_and_retired_subjects_do_not_show(self):
        # Ben's Chemistry link was removed and Latin was retired. Neither may appear on a card.
        # (They also do not appear in the subject dropdown: Chemistry is still offered there, so check the cards only.)
        cards = re.findall(r'<p class="subjects">(.*?)</p>', self.page())
        self.assertNotIn("Chemistry", " ".join(cards))
        self.assertNotIn("Latin", " ".join(cards))

    def test_retired_subject_is_not_in_the_dropdown(self):
        self.assertNotIn(">Latin<", self.page())


class TestFilters(DirectoryTestCase):
    def test_subject_filter(self):
        self.assertEqual(self.names("?subject=3"), ["Benny K"])

    def test_subject_filter_keeps_other_subjects_on_the_card(self):
        # Filtering by Calculus must still show Ada's Physics too (EXISTS, not a WHERE on subjects.id).
        html = self.page("?subject=1")
        self.assertIn("Calculus, Physics", html)

    def test_removed_subject_filter_finds_nobody(self):
        # Ben's Chemistry link is removed, so a Chemistry filter must not find him.
        self.assertEqual(self.names("?subject=4"), [])

    def test_format_filters(self):
        self.assertEqual(self.names("?format=in_person"), ["Benny K"])
        self.assertEqual(self.names("?format=online"), ["Ada L", "Benny K", "Noa P"])

    def test_filters_combine(self):
        self.assertEqual(self.names("?subject=1&format=in_person"), [])
        self.assertEqual(self.names("?subject=3&format=in_person"), ["Benny K"])

    def test_choices_stay_selected_after_reload(self):
        html = self.page("?subject=3&format=online&sort=name&q=coach")
        self.assertIn('value="3" selected', html)
        self.assertIn('value="online" selected', html)
        self.assertIn('value="name" selected', html)
        self.assertIn('value="coach"', html)


class TestKeywordSearch(DirectoryTestCase):
    def test_matches_each_public_field(self):
        cases = {
            "ada": ["Ada L"],            # first name
            "benny": ["Benny K"],        # display name
            "conversation": ["Benny K"], # headline
            "proofs": ["Ada L"],         # bio
            "physics": ["Ada L"],        # subject name
        }
        for keyword, expected in cases.items():
            with self.subTest(keyword=keyword):
                self.assertEqual(self.search(keyword), expected)

    def test_ignores_capital_letters_and_matches_part_of_a_word(self):
        self.assertEqual(self.search("SPAN"), ["Benny K"])

    def test_removed_and_retired_subjects_are_not_searchable(self):
        self.assertEqual(self.search("chemistry"), [])
        self.assertEqual(self.search("latin"), [])

    def test_percent_and_underscore_are_literal(self):
        # Unescaped, "%" would match every tutor and "_" would match any single character.
        # Escaped, "%" only matches Ada's "100% pass rate" headline, and "_" matches nobody.
        self.assertEqual(self.search("%"), ["Ada L"])
        self.assertEqual(self.search("100%"), ["Ada L"])
        self.assertEqual(self.search("_"), [])
        self.assertEqual(self.search("A_a"), [])

    def test_backslash_is_literal(self):
        # A backslash typed by a visitor must not escape the character after it.
        self.assertEqual(self.search("\\"), [])
        self.assertEqual(self.search("\\%"), [])

    def test_escape_like_helper(self):
        self.assertEqual(escape_like("100%"), "100\\%")
        self.assertEqual(escape_like("a_b"), "a\\_b")
        self.assertEqual(escape_like("c:\\"), "c:\\\\")
        self.assertEqual(escape_like("plain"), "plain")

    def test_sql_injection_is_plain_text(self):
        for attack in ["' OR 1=1 --", "\" OR \"\"=\"", "'; DROP TABLE users; --", "%' OR '1'='1"]:
            with self.subTest(attack=attack):
                self.assertEqual(self.search(attack), [])
        # The users table must still exist and the page must still work afterwards.
        self.assertEqual(self.names(), ["Ada L", "Benny K", "Noa P"])

    def test_blank_search_means_no_filter(self):
        self.assertEqual(self.search("   "), ["Ada L", "Benny K", "Noa P"])

    def test_spaces_around_a_keyword_are_trimmed(self):
        self.assertEqual(self.search("  ada  "), ["Ada L"])

    def test_very_long_search_is_cut_off_without_crashing(self):
        html = self.page("?q=" + "a" * 5000)
        # The search box shows at most 100 characters of what was sent.
        self.assertIn('value="' + "a" * 100 + '"', html)
        self.assertNotIn("a" * 101, html)

    def test_unicode_and_emoji_do_not_crash(self):
        for text in ["José", "数学", "🙂", "\u202e"]:
            with self.subTest(text=text):
                self.assertEqual(self.search(text), [])


class TestBadUrlValues(DirectoryTestCase):
    def test_junk_values_fall_back_to_defaults(self):
        everyone = ["Ada L", "Benny K", "Noa P"]
        for query in [
            "?subject=banana", "?subject=99999", "?subject=-1", "?subject=1.5", "?subject=",
            "?subject=1%20OR%201=1", "?subject=5",                # 5 is the retired Latin subject
            "?format=<script>", "?format=ONLINE", "?format=",
            "?sort=DROP%20TABLE%20users", "?sort=", "?sort=first_name",
            "?unknown=1", "?subject=1&subject=3",                 # repeated key: Flask uses the first one
        ]:
            with self.subTest(query=query):
                names = self.names(query)
                if query == "?subject=1&subject=3":
                    self.assertEqual(names, ["Ada L"])
                else:
                    self.assertEqual(sorted(names), sorted(everyone))

    def test_junk_format_is_not_echoed_into_the_page(self):
        self.assertNotIn("<script>", self.page("?format=<script>"))


class TestSorting(DirectoryTestCase):
    def test_recommended_ranks_enough_reviews_above_a_single_five_star(self):
        # Ada: 3 reviews averaging 4.0. Ben: 1 review of 5.0. Ada qualifies to rank, Ben does not yet.
        self.assertEqual(self.names("?sort=recommended"), ["Ada L", "Benny K", "Noa P"])

    def test_recommended_ranks_qualified_tutors_by_rating(self):
        # Give Ben two more 5-star reviews. Now both qualify, and Ben's 5.0 beats Ada's 4.0.
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        for hour in (16, 17):
            session_id = con.execute(
                """INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type)
                   VALUES (2, 7, 1, 7, ?, 60, ?, 'online')""",
                (f"2025-03-03T{hour}:00:00Z", f"2025-03-03T{hour + 1}:00:00Z"),
            ).lastrowid
            con.execute("UPDATE sessions SET status = 'completed' WHERE id = ?", (session_id,))
            con.execute("INSERT INTO reviews (session_id, direction, rating) VALUES (?, 'student_to_tutor', 5)", (session_id,))
        con.commit()
        con.close()
        self.assertEqual(self.names(), ["Benny K", "Ada L", "Noa P"])

    def test_soonest_available(self):
        # Ben's next opening (2030) is before Ada's (2031). Noa has none, so Noa goes last.
        self.assertEqual(self.names("?sort=soonest"), ["Benny K", "Ada L", "Noa P"])

    def test_name_sort_uses_the_name_on_the_card(self):
        self.assertEqual(self.names("?sort=name"), ["Ada L", "Benny K", "Noa P"])

    def test_sort_works_with_filters(self):
        self.assertEqual(self.names("?sort=soonest&format=online&q=a"), ["Benny K", "Ada L", "Noa P"])


class TestCardDetails(DirectoryTestCase):
    def test_rating_ignores_hidden_and_tutor_to_student_reviews(self):
        # Ada has 5 reviews in the database, but only 3 visible student reviews of 4 stars count.
        html = self.page()
        self.assertIn("4.0 (3 reviews)", html)
        self.assertIn("5.0 (1 review)", html)
        self.assertIn("No reviews yet", html)

    def test_next_opening_skips_past_and_removed_slots(self):
        # Ada's real next opening is 2031-01-02 15:00 UTC = 10:00 AM in Boston (winter, UTC-5).
        # Her past slot (2020) and removed slot (2031-01-01) must not be picked.
        html = self.page()
        self.assertIn("Next opening: Thu, Jan 2, 10:00 AM", html)
        self.assertNotIn("Jan 1,", html)
        self.assertIn("No open times right now", html)

    def test_booked_slot_is_not_an_opening(self):
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("UPDATE availability_slots SET status = 'booked' WHERE tutor_id = 2")
        con.commit()
        con.close()
        self.assertNotIn("Sun, Dec 1", self.page())

    def test_count_line(self):
        self.assertIn("3 tutors found", self.page())
        self.assertIn("1 tutor found", self.page("?subject=3"))
        self.assertIn("0 tutors found", self.page("?subject=4"))

    def test_clear_link_only_when_filtering(self):
        self.assertNotIn("Clear filters", self.page())
        self.assertIn("Clear filters", self.page("?q=ada"))


class TestBostonTime(unittest.TestCase):
    def test_winter_time_is_utc_minus_5(self):
        self.assertEqual(boston_time("2026-01-15T17:00:00Z"), "Thu, Jan 15, 12:00 PM")

    def test_summer_time_is_utc_minus_4(self):
        self.assertEqual(boston_time("2026-07-01T16:00:00Z"), "Wed, Jul 1, 12:00 PM")

    def test_utc_evening_can_be_a_different_day_in_boston(self):
        # 2:00 AM UTC on Jan 16 is still 9:00 PM on Jan 15 in Boston.
        self.assertEqual(boston_time("2026-01-16T02:00:00Z"), "Thu, Jan 15, 9:00 PM")

    def test_morning_hour_has_no_leading_zero(self):
        self.assertEqual(boston_time("2026-01-15T14:00:00Z"), "Thu, Jan 15, 9:00 AM")


if __name__ == "__main__":
    unittest.main()
