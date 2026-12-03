# tests/test_tutor_view.py checks the tutor view (milestone 7, Budom's decisions):
#   /tutor    the logged-in tutor's upcoming sessions and profile status
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists out of pages.
import re

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock.
from datetime import timedelta

# patch moves the frozen clock (app.utc_now).
from unittest.mock import patch

# The booking world: Ada [8] is the bookable tutor (approved, public); Ben [9] is approved but hidden; Tia [2] is
# an inactive tutor with no profile row. Sam [1] (Rob [10] is his parent), Maya [5] and José [7] (Paula [4] is
# their parent), Dana [6] admin. Ada's slots: S1 (2 days 8 hours ahead), S2 after it, S7 (3 days ahead),
# EDGE (12 hours ahead). Ben's slot HIDDEN (2 days 8 hours ahead). Purchases: [1] Sam, [3] Maya,
# [4] José (package 2, which only Ben teaches). NOW is frozen.
from test_booking import NOW, BookingTestCase, at
from test_dashboard import dashboard_section

from app import app

LINK = "https://meet.example.edu/room-42"


class TutorViewTestCase(BookingTestCase):

    def booked(self, email="sam@example.edu", student_id=1, slot="S1", **choices):
        """Book with Ada through the real page and return the new session id."""
        response = self.book(self.browser(email), student_id, slot, **choices)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def ben_session(self):
        """A session for José with Ben (hidden tutors cannot be booked on the site, so it goes straight in)."""
        self.run_sql(
            "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type) "
            "VALUES (9, 7, 4, 7, ?, 60, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+60 minutes'), 'online')",
            (at(days=2, hours=8), at(days=2, hours=8)),
        )
        return self.db_value("SELECT max(id) FROM sessions")

    def home(self, email="ada@example.edu", when=None):
        client = self.browser(email)
        if when is None:
            return client.get("/tutor").get_data(as_text=True)
        with patch("app.utc_now", return_value=when):
            return client.get("/tutor").get_data(as_text=True)

    def upcoming_items(self, html):
        """The text of each upcoming list item, tags removed and spaces squeezed."""
        section = dashboard_section(html, "upcoming")
        items = re.findall(r"<li>(.*?)</li>", section, re.S)
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in items]


class TestWhoCanOpenIt(TutorViewTestCase):

    def test_tutors_only(self):
        for email in ["ada@example.edu", "ben@example.edu", "tia@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/tutor").status_code, 200)
        for email in ["sam@example.edu", "paula@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/tutor").status_code, 403)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        response = app.test_client().get("/tutor")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_tutors_land_here_after_logging_in(self):
        self.assertEqual(self.login("ada@example.edu", client=app.test_client()).headers["Location"], "/tutor")

    def test_the_nav_link_is_for_tutors_only(self):
        for email, shown in [("ada@example.edu", True), ("sam@example.edu", False), ("paula@example.edu", False),
                             ("admin@example.edu", False)]:
            with self.subTest(email=email):
                html = self.browser(email).get("/tutors").get_data(as_text=True)
                self.assertEqual('href="/tutor"' in html, shown)
        self.assertNotIn('href="/tutor"', app.test_client().get("/tutors").get_data(as_text=True))


class TestUpcomingSessions(TutorViewTestCase):

    def test_own_sessions_soonest_first_with_the_student_name(self):
        self.booked(slot="S7")
        self.booked("paula@example.edu", 5, "S1", purchase_id="3")  # Maya
        items = self.upcoming_items(self.home())
        self.assertEqual(len(items), 2)
        self.assertIn("Maya", items[0])
        self.assertIn("Sam Lee", items[1])

    def test_never_another_tutors_sessions(self):
        self.ben_session()
        self.assertEqual(self.upcoming_items(self.home()), [])
        self.assertIn("José", self.home("ben@example.edu"))

    def test_no_student_emails(self):
        self.booked()
        html = self.home()
        self.assertNotIn("sam@example.edu", html)
        self.assertNotIn("rob@example.edu", html)

    def test_cancelled_and_marked_sessions_are_left_out(self):
        self.booked(slot="S1")
        gone = self.booked(slot="S7")
        client = self.browser("sam@example.edu")
        client.post(f"/students/1/sessions/{gone}/cancel", data={"csrf_token": self.page_token(client, "/account")})
        done = self.booked(slot="EDGE")
        self.run_sql("UPDATE sessions SET status = 'completed' WHERE id = ?", (done,))
        self.assertEqual(len(self.upcoming_items(self.home())), 1)

    def test_a_running_session_stays_until_it_ends(self):
        self.booked(slot="S1")
        start = NOW + timedelta(days=2, hours=8)
        self.assertEqual(len(self.upcoming_items(self.home(when=start + timedelta(minutes=59, seconds=59)))), 1)
        self.assertIn("No upcoming sessions.", self.home(when=start + timedelta(hours=1)))

    def test_link_status_without_showing_the_link(self):
        session_id = self.booked()
        self.assertIn("Online, no link yet", self.upcoming_items(self.home())[0])
        self.run_sql("UPDATE sessions SET meeting_link = ? WHERE id = ?", (LINK, session_id))
        html = self.home()
        self.assertIn("Online, link added", self.upcoming_items(html)[0])

    def test_in_person_shows_the_location_safely(self):
        self.booked(type="in_person", location="Lamont <b>Library</b>")
        html = self.home()
        self.assertIn("In person: Lamont &lt;b&gt;Library&lt;/b&gt;", html)
        self.assertNotIn("<b>Library</b>", html)

    def test_student_names_are_escaped(self):
        self.booked()
        self.run_sql("UPDATE users SET first_name = '<i>Sam</i>' WHERE id = 1")
        html = self.home()
        self.assertNotIn("<i>Sam</i>", html)
        self.assertIn("&lt;i&gt;Sam&lt;/i&gt;", html)

    def test_empty(self):
        self.assertIn("No upcoming sessions.", self.home())


class TestProfileStatus(TutorViewTestCase):

    def test_each_status(self):
        self.assertIn("Profile: public in the tutor directory.", self.home("ada@example.edu"))
        self.assertIn("Profile: approved, but hidden from the tutor directory.", self.home("ben@example.edu"))
        # Tia has no profile row yet.
        self.assertIn("Profile: waiting for HSA approval.", self.home("tia@example.edu"))
        self.run_sql("UPDATE tutor_profiles SET approval_status = 'pending', approved_at = NULL WHERE user_id = 9")
        self.assertIn("Profile: waiting for HSA approval.", self.home("ben@example.edu"))
        self.run_sql("UPDATE tutor_profiles SET approval_status = 'rejected' WHERE user_id = 9")
        self.assertIn("Profile: not approved. Contact HSA with questions.", self.home("ben@example.edu"))


if __name__ == "__main__":
    unittest.main()
