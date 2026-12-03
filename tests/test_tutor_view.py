# tests/test_tutor_view.py checks the tutor view (milestone 7, Budom's decisions):
#   /tutor    the logged-in tutor's upcoming sessions and profile status
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists out of pages.
import re

# sqlite3 lets the database-rule tests catch IntegrityError when a trigger refuses a change.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock.
from datetime import timedelta

# patch moves the frozen clock (app.utc_now).
from unittest.mock import patch

# escape is the function Jinja uses on page text, so it writes "can't" exactly as the page does.
from markupsafe import escape

# The booking world: Ada [8] is the bookable tutor (approved, public); Ben [9] is approved but hidden; Tia [2] is
# an inactive tutor with no profile row. Sam [1] (Rob [10] is his parent), Maya [5] and José [7] (Paula [4] is
# their parent), Dana [6] admin. Ada's slots: S1 (2 days 8 hours ahead), S2 after it, S7 (3 days ahead),
# EDGE (12 hours ahead). Ben's slot HIDDEN (2 days 8 hours ahead). Purchases: [1] Sam, [3] Maya,
# [4] José (package 2, which only Ben teaches). NOW is frozen.
from test_booking import NOW, BookingTestCase, at
from test_dashboard import dashboard_section, start_of

from app import (
    CANCEL_NOT_UPCOMING_ERROR, LINK_NOT_ALLOWED_ERROR, MARK_LABELS, MARK_NOT_ALLOWED_ERROR, MARK_WINDOW_DAYS,
    MAX_MEETING_LINK_LENGTH, TUTOR_CANCEL_CUTOFF_HOURS, TUTOR_CANCEL_TOO_LATE_ERROR, app, meeting_link_problem,
)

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
                    # Back to upcoming first: only an upcoming session can be marked (sessions_mark_only_from_upcoming).
                    self.run_sql("UPDATE sessions SET status = 'upcoming', cancelled_by = NULL, cancelled_by_user = NULL, "
                                 "cancelled_at = NULL WHERE id = ?", (self.session_id,))
                    self.run_sql("UPDATE sessions SET status = ? WHERE id = ?", (status, self.session_id))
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


class TestMarkingSessions(TutorViewTestCase):
    """Step 3a: the tutor marks their own ended sessions Completed or Missed (Budom's decisions 3 and 4)."""

    def setUp(self):
        super().setUp()
        self.session_id = self.booked()  # Sam with Ada, online, starts 2 days 8 hours after NOW, 1 hour long
        # END is when that session ends; AFTER is one hour later, a normal time to mark it.
        self.END = start_of(at(days=2, hours=9))
        self.AFTER = self.END + timedelta(hours=1)

    def path(self, outcome="completed", session_id=None):
        return f"/tutor/sessions/{session_id or self.session_id}/mark/{outcome}"

    def mark(self, outcome="completed", email="ada@example.edu", session_id=None, when=None, token=True):
        """Press the confirm button: POST to the mark page at time `when` (AFTER by default)."""
        client = self.browser(email)
        data = {"csrf_token": self.page_token(client, "/account")} if token else {}
        with patch("app.utc_now", return_value=when or self.AFTER):
            return client.post(self.path(outcome, session_id), data=data)

    def confirm_page(self, outcome="completed", email="ada@example.edu", session_id=None, when=None):
        with patch("app.utc_now", return_value=when or self.AFTER):
            return self.browser(email).get(self.path(outcome, session_id))

    def status(self, session_id=None):
        return self.db_value("SELECT status FROM sessions WHERE id = ?", (session_id or self.session_id,))

    def to_mark_ids(self, when=None, email="ada@example.edu"):
        """Session ids listed in the To mark section (each appears once per outcome link)."""
        html = self.home(email, when or self.AFTER)
        # The section is left out of the page entirely when nothing is waiting.
        if 'id="to-mark"' not in html:
            return []
        section = dashboard_section(html, "to-mark")
        # dict.fromkeys drops the repeat (two outcome links per session) and keeps page order.
        return list(dict.fromkeys(re.findall(r"/tutor/sessions/(\d+)/mark/", section)))

    # --- Budom's numbers ---

    def test_the_window_is_7_days(self):
        self.assertEqual(MARK_WINDOW_DAYS, 7)  # Budom's decision 3, written as 7 on purpose

    def test_only_two_marks_exist(self):
        self.assertEqual(MARK_LABELS, {"completed": "Completed", "missed": "Missed"})

    # --- when a session can be marked ---

    def test_not_before_it_ends(self):
        one_second_early = self.END - timedelta(seconds=1)
        self.assertEqual(self.to_mark_ids(one_second_early), [])
        self.assertEqual(self.mark(when=one_second_early).status_code, 400)
        self.assertEqual(self.status(), "upcoming")

    def test_from_the_moment_it_ends(self):
        self.assertEqual(self.to_mark_ids(self.END), [str(self.session_id)])
        self.assertEqual(self.mark(when=self.END).status_code, 302)
        self.assertEqual(self.status(), "completed")

    def test_the_last_moment_of_the_window(self):
        last = self.END + timedelta(days=MARK_WINDOW_DAYS) - timedelta(seconds=1)
        self.assertEqual(self.to_mark_ids(last), [str(self.session_id)])
        self.assertEqual(self.mark("missed", when=last).status_code, 302)
        self.assertEqual(self.status(), "missed")

    def test_closed_exactly_7_days_after_the_end(self):
        closed = self.END + timedelta(days=MARK_WINDOW_DAYS)
        self.assertEqual(self.to_mark_ids(closed), [])
        self.assertEqual(self.mark(when=closed).status_code, 400)
        self.assertEqual(self.status(), "upcoming")
        # The page explains why and shows no button.
        html = self.confirm_page(when=closed).get_data(as_text=True)
        self.assertIn(MARK_NOT_ALLOWED_ERROR, html)
        self.assertNotIn("Yes, mark", html)

    def test_a_cancelled_session_cannot_be_marked(self):
        client = self.browser("sam@example.edu")
        client.post(f"/students/1/sessions/{self.session_id}/cancel", data={"csrf_token": self.page_token(client, "/account")})
        self.assertEqual(self.status(), "cancelled")
        self.assertEqual(self.to_mark_ids(), [])
        for outcome in MARK_LABELS:
            with self.subTest(outcome=outcome):
                self.assertEqual(self.mark(outcome).status_code, 400)
                self.assertEqual(self.status(), "cancelled")

    def test_in_person_sessions_can_be_marked_too(self):
        session_id = self.booked(slot="S7", type="in_person", location="Lamont Library")
        after = start_of(at(days=3, hours=9)) + timedelta(minutes=5)
        self.assertEqual(self.mark("completed", session_id=session_id, when=after).status_code, 302)
        self.assertEqual(self.status(session_id), "completed")

    # --- marking ---

    def test_marking_completed(self):
        response = self.mark("completed")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/tutor"))
        self.assertEqual(self.status(), "completed")
        # It leaves the To mark list, and the section disappears when nothing is left.
        html = self.home(when=self.AFTER)
        self.assertNotIn('id="to-mark"', html)

    def test_the_confirmation_message_is_shown(self):
        client = self.browser("ada@example.edu")
        token = self.page_token(client, "/account")
        with patch("app.utc_now", return_value=self.AFTER):
            client.post(self.path("missed"), data={"csrf_token": token})
            self.assertIn("Marked Missed.", client.get("/tutor").get_data(as_text=True))

    def test_missed_keeps_the_hours_used(self):
        used = "SELECT minutes_used FROM purchases WHERE id = 1"
        before = self.db_value(used)
        self.assertEqual(self.mark("missed").status_code, 302)
        self.assertEqual(self.status(), "missed")
        self.assertEqual(self.db_value(used), before)  # decision 4: no refund

    def test_completed_keeps_the_hours_used(self):
        used = "SELECT minutes_used FROM purchases WHERE id = 1"
        before = self.db_value(used)
        self.mark("completed")
        self.assertEqual(self.db_value(used), before)

    def test_a_mark_is_final_for_the_tutor(self):
        self.mark("completed")
        for outcome in MARK_LABELS:
            with self.subTest(outcome=outcome):
                self.assertEqual(self.mark(outcome).status_code, 400)
                self.assertEqual(self.status(), "completed")
                html = self.confirm_page(outcome).get_data(as_text=True)
                self.assertIn(MARK_NOT_ALLOWED_ERROR, html)
                self.assertNotIn("Yes, mark", html)

    def test_the_family_sees_the_mark(self):
        self.mark("missed")
        with patch("app.utc_now", return_value=self.AFTER):
            html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertIn(">Missed<", dashboard_section(html, "past"))

    # --- the confirm page ---

    def test_the_confirm_page(self):
        response = self.confirm_page("completed")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Mark as Completed?", html)
        self.assertIn("This is final.", html)
        self.assertIn("Sam", html)
        self.assertIn("Yes, mark Completed", html)
        self.assertNotIn("stay used", html)
        # Opening the page saves nothing.
        self.assertEqual(self.status(), "upcoming")

    def test_the_missed_confirm_page_says_the_hours_stay_used(self):
        html = self.confirm_page("missed").get_data(as_text=True)
        self.assertIn("Mark as Missed?", html)
        self.assertIn("The hours for this session stay used.", html)
        self.assertIn("Yes, mark Missed", html)

    # --- the To mark list ---

    def test_the_list_links_both_outcomes(self):
        section = dashboard_section(self.home(when=self.AFTER), "to-mark")
        for outcome, label in MARK_LABELS.items():
            with self.subTest(outcome=outcome):
                self.assertIn(f'href="{self.path(outcome)}">{label}<', section)

    def test_oldest_first(self):
        later = self.booked(slot="S7")  # ends one day after the first
        after_both = start_of(at(days=3, hours=9)) + timedelta(minutes=1)
        self.assertEqual(self.to_mark_ids(after_both), [str(self.session_id), str(later)])

    def test_student_names_only(self):
        section = dashboard_section(self.home(when=self.AFTER), "to-mark")
        self.assertIn("Sam", section)
        self.assertNotIn("@", section)  # no email addresses

    def test_the_upcoming_list_and_the_to_mark_list_never_overlap(self):
        for when in [self.END - timedelta(seconds=1), self.END]:
            with self.subTest(when=when):
                html = self.home(when=when)
                listed_upcoming = bool(self.upcoming_items(html))
                listed_to_mark = bool(self.to_mark_ids(when))
                self.assertNotEqual(listed_upcoming, listed_to_mark)

    def test_only_the_tutors_own_sessions_are_listed(self):
        ben = self.ben_session()  # same time as Sam's, with Ben
        self.assertEqual(self.to_mark_ids(), [str(self.session_id)])
        self.assertEqual(self.to_mark_ids(email="ben@example.edu"), [str(ben)])

    # --- who can mark ---

    def test_another_tutor_gets_404(self):
        for outcome in MARK_LABELS:
            with self.subTest(outcome=outcome):
                self.assertEqual(self.confirm_page(outcome, email="ben@example.edu").status_code, 404)
                self.assertEqual(self.mark(outcome, email="ben@example.edu").status_code, 404)
                self.assertEqual(self.status(), "upcoming")

    def test_families_and_admins_get_403(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.confirm_page(email=email).status_code, 403)
                self.assertEqual(self.mark(email=email).status_code, 403)
                self.assertEqual(self.status(), "upcoming")

    def test_logged_out_goes_to_login(self):
        response = app.test_client().get(self.path())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_unknown_outcomes_are_404(self):
        for outcome in ["cancelled", "upcoming", "Completed", "complete", "missed ", "%00"]:
            with self.subTest(outcome=outcome):
                self.assertEqual(self.confirm_page(outcome).status_code, 404)
                self.assertEqual(self.mark(outcome).status_code, 404)
                self.assertEqual(self.status(), "upcoming")

    def test_missing_and_huge_ids_are_404(self):
        for session_id in [999, 2 ** 63, 10 ** 30]:
            with self.subTest(session_id=session_id):
                self.assertEqual(self.confirm_page(session_id=session_id).status_code, 404)
                self.assertEqual(self.mark(session_id=session_id).status_code, 404)

    def test_no_form_token_saves_nothing(self):
        self.assertEqual(self.mark(token=False).status_code, 400)
        self.assertEqual(self.status(), "upcoming")

    def test_get_never_saves(self):
        for outcome in MARK_LABELS:
            self.confirm_page(outcome)
        self.assertEqual(self.status(), "upcoming")

    # --- the UPDATE repeats every rule (a page opened a moment ago may be out of date) ---

    def test_the_save_rechecks_the_status(self):
        # Marked in another tab after this page loaded: the page check passes, the UPDATE must still refuse.
        self.run_sql("UPDATE sessions SET status = 'completed' WHERE id = ?", (self.session_id,))
        with patch("app.mark_allowed", return_value=True):
            self.assertEqual(self.mark("missed").status_code, 400)
        self.assertEqual(self.status(), "completed")

    def test_the_save_rechecks_the_end_time(self):
        with patch("app.mark_allowed", return_value=True):
            self.assertEqual(self.mark(when=self.END - timedelta(seconds=1)).status_code, 400)
        self.assertEqual(self.status(), "upcoming")

    def test_the_save_rechecks_the_window(self):
        with patch("app.mark_allowed", return_value=True):
            self.assertEqual(self.mark(when=self.END + timedelta(days=MARK_WINDOW_DAYS)).status_code, 400)
        self.assertEqual(self.status(), "upcoming")

    def test_the_save_rechecks_the_tutor(self):
        # Even if the lookup were fooled into returning Ada's session for Ben, the UPDATE names the tutor.
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        row = con.execute("SELECT * FROM sessions WHERE id = ?", (self.session_id,)).fetchone()
        con.close()
        with patch("app.own_tutor_session", return_value=row):
            self.assertEqual(self.mark(email="ben@example.edu").status_code, 400)
        self.assertEqual(self.status(), "upcoming")


class TestMarkingDatabaseRules(TutorViewTestCase):
    """The two triggers in schema.sql that guard marks no matter which page or script makes the change."""

    def setUp(self):
        super().setUp()
        self.session_id = self.booked()

    def set_status(self, status):
        self.run_sql("UPDATE sessions SET status = ? WHERE id = ?", (status, self.session_id))

    def cancel(self):
        self.run_sql(
            "UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, cancelled_at = ? "
            "WHERE id = ?", (at(), self.session_id),
        )

    def test_a_marked_session_cannot_be_cancelled(self):
        for status in MARK_LABELS:
            with self.subTest(status=status):
                self.set_status(status)
                with self.assertRaisesRegex(sqlite3.IntegrityError, "cannot be cancelled"):
                    self.cancel()
                self.assertEqual(self.db_value("SELECT status FROM sessions WHERE id = ?", (self.session_id,)), status)

    def test_a_cancelled_session_cannot_be_marked(self):
        self.cancel()
        for status in MARK_LABELS:
            with self.subTest(status=status):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "Only an upcoming session"):
                    self.set_status(status)

    def test_an_admin_can_switch_between_completed_and_missed(self):
        # Kept open on purpose for the admin fix in milestone 8.
        self.set_status("completed")
        self.set_status("missed")
        self.set_status("completed")
        self.assertEqual(self.db_value("SELECT status FROM sessions WHERE id = ?", (self.session_id,)), "completed")

    def test_an_upcoming_session_can_still_be_cancelled(self):
        self.cancel()
        self.assertEqual(self.db_value("SELECT status FROM sessions WHERE id = ?", (self.session_id,)), "cancelled")


class TestTutorCancelling(TutorViewTestCase):
    """Step 3b: the tutor cancels their own upcoming session at least 24 hours ahead (Budom's decision 5)."""

    def setUp(self):
        super().setUp()
        self.used_before_booking = self.minutes_used()
        self.session_id = self.booked()  # Sam with Ada, online, S1: starts 2 days 8 hours after NOW
        self.START = start_of(at(days=2, hours=8))
        # LAST_CHANCE is exactly 24 hours before the start: the last moment a tutor can cancel.
        self.LAST_CHANCE = self.START - timedelta(hours=TUTOR_CANCEL_CUTOFF_HOURS)

    def path(self, session_id=None):
        return f"/tutor/sessions/{session_id or self.session_id}/cancel"

    def cancel(self, email="ada@example.edu", session_id=None, when=None, token=True):
        """Press the confirm button at time `when` (NOW by default)."""
        client = self.browser(email)
        data = {"csrf_token": self.page_token(client, "/account")} if token else {}
        with patch("app.utc_now", return_value=when or NOW):
            return client.post(self.path(session_id), data=data)

    def confirm_page(self, email="ada@example.edu", session_id=None, when=None):
        with patch("app.utc_now", return_value=when or NOW):
            return self.browser(email).get(self.path(session_id))

    def row(self, session_id=None):
        return {
            column: self.db_value(f"SELECT {column} FROM sessions WHERE id = ?", (session_id or self.session_id,))
            for column in ["status", "cancelled_by", "cancelled_by_user"]
        }

    def slot_status(self, name):
        return self.db_value("SELECT status FROM availability_slots WHERE id = ?", (self.slots[name],))

    def minutes_used(self):
        return self.db_value("SELECT minutes_used FROM purchases WHERE id = 1")

    def schedule_has_cancel_link(self, when=None):
        return f'href="{self.path()}"' in self.home(when=when or NOW)

    # --- Budom's number ---

    def test_the_cutoff_is_24_hours(self):
        self.assertEqual(TUTOR_CANCEL_CUTOFF_HOURS, 24)  # Budom's decision 5, written as 24 on purpose

    # --- cancelling ---

    def test_cancelling(self):
        response = self.cancel()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/tutor"))
        self.assertEqual(self.row(), {"status": "cancelled", "cancelled_by": "tutor", "cancelled_by_user": 8})

    def test_the_hours_go_back_to_the_family(self):
        self.assertEqual(self.minutes_used(), self.used_before_booking + 60)
        self.cancel()
        self.assertEqual(self.minutes_used(), self.used_before_booking)

    def test_the_hour_comes_off_the_calendar(self):
        self.assertEqual(self.slot_status("S1"), "booked")
        self.cancel()
        self.assertEqual(self.slot_status("S1"), "removed")  # not reopened for another family
        # The profile no longer offers that time.
        html = self.browser("sam@example.edu").get("/tutors/8").get_data(as_text=True)
        self.assertNotIn(f'/book/slot/{self.slots["S1"]}"', html)

    def test_another_sessions_hour_stays_booked(self):
        other = self.booked(slot="S7")  # a second session with Ada, a day later
        self.cancel(session_id=other)
        self.assertEqual(self.slot_status("S7"), "removed")
        self.assertEqual(self.slot_status("S1"), "booked")  # the first session's hour is untouched

    def test_a_two_hour_session_takes_both_hours_off(self):
        # A fresh 2-hour booking on S2 is impossible (S1 is taken), so cancel the first one as the family,
        # then book S1 and S2 together and cancel that as the tutor.
        family = self.browser("sam@example.edu")
        family.post(f"/students/1/sessions/{self.session_id}/cancel", data={"csrf_token": self.page_token(family, "/account")})
        self.assertEqual(self.slot_status("S1"), "open")
        two_hours = self.booked(minutes="120")
        self.assertEqual((self.slot_status("S1"), self.slot_status("S2")), ("booked", "booked"))
        self.cancel(session_id=two_hours)
        self.assertEqual((self.slot_status("S1"), self.slot_status("S2")), ("removed", "removed"))

    def test_other_open_hours_are_left_alone(self):
        self.cancel()
        for name in ["S2", "S7", "FAR"]:
            with self.subTest(slot=name):
                self.assertEqual(self.slot_status(name), "open")
        self.assertEqual(self.slot_status("HIDDEN"), "open")  # Ben's

    def test_the_confirmation_message(self):
        client = self.browser("ada@example.edu")
        client.post(self.path(), data={"csrf_token": self.page_token(client, "/account")})
        self.assertIn("Cancelled. The hours went back to the family", client.get("/tutor").get_data(as_text=True))

    def test_the_family_sees_cancelled_by_the_tutor(self):
        self.cancel()
        html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        cancelled = dashboard_section(html, "cancelled")
        self.assertIn("Cancelled by the tutor", cancelled)
        self.assertNotIn("Ada", cancelled.split("Cancelled by")[1].split("<")[0])  # the side, never the person

    def test_it_leaves_the_schedule(self):
        self.cancel()
        self.assertEqual(self.upcoming_items(self.home()), [])

    # --- the 24-hour line ---

    def test_exactly_24_hours_before_is_allowed(self):
        self.assertTrue(self.schedule_has_cancel_link(self.LAST_CHANCE))
        self.assertEqual(self.cancel(when=self.LAST_CHANCE).status_code, 302)
        self.assertEqual(self.row()["status"], "cancelled")

    def test_one_second_later_is_too_late(self):
        too_late = self.LAST_CHANCE + timedelta(seconds=1)
        self.assertFalse(self.schedule_has_cancel_link(too_late))
        self.assertEqual(self.cancel(when=too_late).status_code, 400)
        self.assertEqual(self.row()["status"], "upcoming")
        self.assertEqual(self.slot_status("S1"), "booked")
        html = self.confirm_page(when=too_late).get_data(as_text=True)
        self.assertIn(str(escape(TUTOR_CANCEL_TOO_LATE_ERROR)), html)
        self.assertNotIn(">Cancel session<", html)

    # --- what cannot be cancelled ---

    def test_a_session_the_family_cancelled(self):
        family = self.browser("sam@example.edu")
        family.post(f"/students/1/sessions/{self.session_id}/cancel", data={"csrf_token": self.page_token(family, "/account")})
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(self.row()["cancelled_by"], "student")  # still the family's cancellation
        self.assertEqual(self.slot_status("S1"), "open")  # the family's cancel reopened it; nothing removed it
        self.assertIn(CANCEL_NOT_UPCOMING_ERROR, self.confirm_page().get_data(as_text=True))

    def test_cancelling_twice(self):
        self.cancel()
        used = self.minutes_used()
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(self.minutes_used(), used)  # no second refund

    def test_a_marked_session(self):
        self.run_sql("UPDATE sessions SET status = 'completed' WHERE id = ?", (self.session_id,))
        self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(self.row()["status"], "completed")

    # --- the confirm page ---

    def test_the_confirm_page(self):
        response = self.confirm_page()
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Cancel the session with Sam", html)
        self.assertIn("go back to the family", html)
        self.assertIn("comes off the calendar", html)
        self.assertIn(">Cancel session<", html)
        self.assertEqual(self.row()["status"], "upcoming")  # opening the page saves nothing

    def test_the_schedule_links_to_it(self):
        self.assertTrue(self.schedule_has_cancel_link())

    # --- who can cancel ---

    def test_another_tutor_gets_404(self):
        self.assertEqual(self.confirm_page(email="ben@example.edu").status_code, 404)
        self.assertEqual(self.cancel(email="ben@example.edu").status_code, 404)
        self.assertEqual(self.row()["status"], "upcoming")

    def test_families_and_admins_get_403(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.confirm_page(email=email).status_code, 403)
                self.assertEqual(self.cancel(email=email).status_code, 403)
                self.assertEqual(self.row()["status"], "upcoming")

    def test_logged_out_goes_to_login(self):
        response = app.test_client().get(self.path())
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_missing_and_huge_ids_are_404(self):
        for session_id in [999, 2 ** 63, 10 ** 30]:
            with self.subTest(session_id=session_id):
                self.assertEqual(self.confirm_page(session_id=session_id).status_code, 404)
                self.assertEqual(self.cancel(session_id=session_id).status_code, 404)

    def test_no_form_token_cancels_nothing(self):
        self.assertEqual(self.cancel(token=False).status_code, 400)
        self.assertEqual(self.row()["status"], "upcoming")

    # --- the UPDATE repeats every rule ---

    def test_the_save_rechecks_the_status(self):
        family = self.browser("sam@example.edu")
        family.post(f"/students/1/sessions/{self.session_id}/cancel", data={"csrf_token": self.page_token(family, "/account")})
        with patch("app.tutor_cancel_allowed", return_value=True):
            self.assertEqual(self.cancel().status_code, 400)
        self.assertEqual(self.row()["cancelled_by"], "student")
        self.assertEqual(self.slot_status("S1"), "open")

    def test_the_save_rechecks_the_24_hours(self):
        with patch("app.tutor_cancel_allowed", return_value=True):
            self.assertEqual(self.cancel(when=self.LAST_CHANCE + timedelta(seconds=1)).status_code, 400)
        self.assertEqual(self.row()["status"], "upcoming")
        self.assertEqual(self.slot_status("S1"), "booked")

    def test_the_save_rechecks_the_tutor(self):
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        # The same columns own_tutor_session returns, so the page can still show the session.
        row = con.execute(
            "SELECT sessions.*, users.first_name AS student_first, users.last_name AS student_last "
            "FROM sessions JOIN users ON users.id = sessions.student_id WHERE sessions.id = ?", (self.session_id,),
        ).fetchone()
        con.close()
        with patch("app.own_tutor_session", return_value=row):
            self.assertEqual(self.cancel(email="ben@example.edu").status_code, 400)
        self.assertEqual(self.row()["status"], "upcoming")
        self.assertEqual(self.slot_status("S1"), "booked")
