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

from app import LINK_NOT_ALLOWED_ERROR, MAX_MEETING_LINK_LENGTH, app, meeting_link_problem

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


class TestMeetingLinks(TutorViewTestCase):

    def setUp(self):
        super().setUp()
        self.session_id = self.booked()  # Sam with Ada, online, 2 days 8 hours ahead

    def path(self, session_id=None):
        return f"/tutor/sessions/{session_id or self.session_id}/link"

    def save(self, link, email="ada@example.edu", session_id=None, when=None):
        client = self.browser(email)
        token = self.page_token(client, "/tutor")
        if when is None:
            return client.post(self.path(session_id), data={"meeting_link": link, "csrf_token": token})
        with patch("app.utc_now", return_value=when):
            return client.post(self.path(session_id), data={"meeting_link": link, "csrf_token": token})

    def stored(self, session_id=None):
        return self.db_value("SELECT meeting_link FROM sessions WHERE id = ?", (session_id or self.session_id,))

    def test_the_schedule_links_to_the_page(self):
        html = self.home()
        self.assertIn(f'href="{self.path()}"', html)
        self.assertIn(">Add link<", html)
        self.save(LINK)
        self.assertIn(">Change link<", self.home())

    def test_saving_a_link(self):
        response = self.save(LINK)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/tutor")
        self.assertEqual(self.stored(), LINK)
        self.assertIn("Online, link added", self.home())

    def test_the_family_join_button_uses_it(self):
        self.save(LINK)
        start = NOW + timedelta(days=2, hours=8)
        with patch("app.utc_now", return_value=start - timedelta(minutes=10)):
            html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertIn(f'class="join-button" href="{LINK}"', html)

    def test_the_form_shows_the_current_link(self):
        self.save(LINK)
        html = self.browser("ada@example.edu").get(self.path()).get_data(as_text=True)
        self.assertIn(f'value="{LINK}"', html)
        self.assertIn("Sam Lee", html)

    def test_spaces_at_the_ends_are_removed(self):
        self.save(f"   {LINK}  ")
        self.assertEqual(self.stored(), LINK)

    def test_an_empty_box_removes_the_link(self):
        self.save(LINK)
        client = self.browser("ada@example.edu")
        response = client.post(self.path(), data={"meeting_link": "  ", "csrf_token": self.page_token(client, "/tutor")})
        self.assertEqual(response.status_code, 302)
        self.assertIsNone(self.stored())
        self.assertIn("Link removed.", client.get("/tutor").get_data(as_text=True))

    def test_bad_links_are_refused_and_nothing_changes(self):
        self.save(LINK)
        for bad in ["http://zoom.example.com/j/1", "HTTPS://zoom.example.com/j/1", "javascript:alert(1)", "zoom.example.com/j/1", "https://",
                    "https://localhost/room", "https://zoom.example.com@evil.example/j/1", "https://user:pw@zoom.example.com/j/1",
                    "https://zoom.example.com/j/1 2", "https://zoom.example.com/j/1\t2", "https://zoom.example.com\\@evil.example",
                    "https://zoom.example.com/" + "a" * MAX_MEETING_LINK_LENGTH, "ftp://zoom.example.com/j/1", "//zoom.example.com/j/1"]:
            with self.subTest(link=bad):
                response = self.save(bad)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.stored(), LINK)
                self.assertIn('class="form-error"', response.get_data(as_text=True))

    def test_the_phishing_trick_gets_its_own_message(self):
        html = self.save("https://zoom.example.com@evil.example/j/1").get_data(as_text=True)
        self.assertIn("The link can&#39;t contain @ before the site name.", html)

    def test_good_links(self):
        for good in ["https://meet.google.com/abc-defg-hij?pwd=abc", "https://meet.google.com/abc-defg-hij",
                     "https://harvard.zoom.example.com/j/1", "https://meet.example.edu:8443/room",
                     "https://zoom.example.com/j/1#start", "https://teams.microsoft.com/l/meetup-join/a%40b"]:
            with self.subTest(link=good):
                self.assertEqual(self.save(good).status_code, 302)
                self.assertEqual(self.stored(), good)

    def test_exactly_500_characters_is_fine(self):
        link = "https://zoom.example.com/" + "a" * (MAX_MEETING_LINK_LENGTH - len("https://zoom.example.com/"))
        self.assertEqual(len(link), 500)
        self.assertEqual(self.save(link).status_code, 302)
        self.assertEqual(self.save(link + "a").status_code, 400)

    def test_a_refused_link_is_shown_again_safely(self):
        html = self.save('javascript:"><b>x</b>').get_data(as_text=True)
        self.assertIn('value="javascript:&#34;&gt;&lt;b&gt;x&lt;/b&gt;"', html)
        self.assertNotIn("<b>x</b>", html)

    def test_quotes_in_a_saved_link_stay_inside_the_link(self):
        odd = 'https://zoom.example.com/j/1"onmouseover="x'
        self.save(odd)
        start = NOW + timedelta(days=2, hours=8)
        with patch("app.utc_now", return_value=start):
            html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertNotIn('"onmouseover="', html)
        self.assertIn("&#34;onmouseover=&#34;x", html)

    def test_only_the_sessions_own_tutor(self):
        ben = self.browser("ben@example.edu")
        self.assertEqual(ben.get(self.path()).status_code, 404)
        response = ben.post(self.path(), data={"meeting_link": LINK, "csrf_token": self.page_token(ben, "/tutor")})
        self.assertEqual(response.status_code, 404)
        self.assertIsNone(self.stored())

    def test_families_and_admins_cannot_use_it(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(self.path()).status_code, 403)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        response = app.test_client().get(self.path())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_missing_and_huge_ids(self):
        ada = self.browser("ada@example.edu")
        for session_id in ["999", "99999999999999999999"]:
            with self.subTest(session_id=session_id):
                self.assertEqual(ada.get(f"/tutor/sessions/{session_id}/link").status_code, 404)

    def test_no_csrf_token_changes_nothing(self):
        response = self.browser("ada@example.edu").post(self.path(), data={"meeting_link": LINK})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.stored())

    def test_in_person_sessions_take_no_link(self):
        in_person = self.booked(slot="S7", type="in_person", location="Lamont Library")
        html = self.browser("ada@example.edu").get(self.path(in_person)).get_data(as_text=True)
        self.assertIn(LINK_NOT_ALLOWED_ERROR, html)
        self.assertNotIn('name="meeting_link"', html)
        self.assertEqual(self.save(LINK, session_id=in_person).status_code, 400)
        self.assertIsNone(self.stored(in_person))
        self.assertNotIn(f'href="{self.path(in_person)}"', self.home())

    def test_cancelled_and_marked_sessions_take_no_link(self):
        for status in ["cancelled", "completed", "missed"]:
            with self.subTest(status=status):
                if status == "cancelled":
                    self.run_sql("UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, "
                                 "cancelled_at = ? WHERE id = ?", (at(), self.session_id))
                else:
                    self.run_sql("UPDATE sessions SET status = ?, cancelled_by = NULL, cancelled_by_user = NULL, "
                                 "cancelled_at = NULL WHERE id = ?", (status, self.session_id))
                self.assertEqual(self.save(LINK).status_code, 400)
                self.assertIsNone(self.stored())
                # The page itself explains and shows no form.
                html = self.browser("ada@example.edu").get(self.path()).get_data(as_text=True)
                self.assertIn(LINK_NOT_ALLOWED_ERROR, html)
                self.assertNotIn('name="meeting_link"', html)

    def test_after_the_end_the_page_shows_no_form(self):
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=9)):
            html = self.browser("ada@example.edu").get(self.path()).get_data(as_text=True)
        self.assertIn(LINK_NOT_ALLOWED_ERROR, html)
        self.assertNotIn('name="meeting_link"', html)
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=8, minutes=59, seconds=59)):
            html = self.browser("ada@example.edu").get(self.path()).get_data(as_text=True)
        self.assertIn('name="meeting_link"', html)

    def test_allowed_until_the_session_ends(self):
        start = NOW + timedelta(days=2, hours=8)
        self.assertEqual(self.save(LINK, when=start + timedelta(minutes=59, seconds=59)).status_code, 302)
        self.assertEqual(self.save("https://zoom.example.com/j/2", when=start + timedelta(hours=1)).status_code, 400)
        self.assertEqual(self.stored(), LINK)

    def test_checked_again_on_submit(self):
        # The form was opened in time, but Save was pressed after the session ended.
        client = self.browser("ada@example.edu")
        token = self.page_token(client, self.path())
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=9)):
            response = client.post(self.path(), data={"meeting_link": LINK, "csrf_token": token})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.stored())


class TestMeetingLinkProblem(unittest.TestCase):
    """meeting_link_problem on its own."""

    def test_messages(self):
        self.assertIsNone(meeting_link_problem("https://zoom.example.com/j/1"))
        self.assertEqual(meeting_link_problem("http://zoom.example.com/j/1"), "The link must start with https://")
        self.assertEqual(meeting_link_problem("https://a b.com"), "The link can't contain spaces, tabs, or line breaks.")
        self.assertEqual(meeting_link_problem("https://zoom.example.com\\x"), "The link can't contain a backslash.")
        self.assertEqual(meeting_link_problem("https://x@zoom.example.com/j/1"), "The link can't contain @ before the site name.")
        self.assertEqual(meeting_link_problem("https://zoom"), "Enter a full meeting link, like https://meet.google.com/abc-defg-hij")
        self.assertEqual(meeting_link_problem("https://" + "a" * 600 + ".com"), "Keep the link under 500 characters.")
        # An @ after the site name (in the path) is fine: only the part before the site name is a trick.
        self.assertIsNone(meeting_link_problem("https://zoom.example.com/j/1?email=a@b.com"))


if __name__ == "__main__":
    unittest.main()
