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
from datetime import date, datetime, timedelta, timezone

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
from test_login import FAST_HASH
from test_dashboard import dashboard_section, start_of

from app import (
    CANCEL_NOT_UPCOMING_ERROR, LINK_NOT_ALLOWED_ERROR, MARK_LABELS, MARK_NOT_ALLOWED_ERROR, MARK_WINDOW_DAYS,
    MAX_MEETING_LINK_LENGTH, OPEN_TIME_HOURS, OPEN_TIMES_BAD_FORM_ERROR, OPEN_TIMES_DAYS, OPEN_TIMES_NO_PROFILE_ERROR,
    TUTOR_CANCEL_CUTOFF_HOURS, TUTOR_CANCEL_TOO_LATE_ERROR, app, hour_label, hour_start_utc, meeting_link_problem,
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


class TestOpenTimes(TutorViewTestCase):
    """Step 4: tutors add and remove one-hour open times (Budom's decisions 6 and 7).

    NOW is 12:00 UTC on Mon, June 3, 2030, which is 8:00 AM in Boston (daylight time, UTC-4).
    Ada's fixture hours: SOON 7 PM and EDGE 8 PM on June 3, S1 4 PM and S2 5 PM on June 5, S7 4 PM on June 6,
    FAR 8 AM on June 18, REMOVED (removed) on June 7. Ben has HIDDEN at 4 PM on June 5.
    """

    def path(self, day=None):
        return "/tutor/times" + (f"/{day}" if day else "")

    def page(self, day=None, email="ada@example.edu", when=None):
        with patch("app.utc_now", return_value=when or NOW):
            return self.browser(email).get(self.path(day))

    def save(self, day, hours=(), was_open=(), email="ada@example.edu", when=None, token=True):
        """Press Save on a day page with these boxes checked and these hours remembered as open at load."""
        client = self.browser(email)
        data = {"hours": [str(h) for h in hours], "was_open": [str(h) for h in was_open]}
        if token:
            data["csrf_token"] = self.page_token(client, "/account")
        with patch("app.utc_now", return_value=when or NOW):
            return client.post(self.path(day), data=data)

    def boxes(self, day, email="ada@example.edu", when=None):
        """Each box on the day page as (hour, 'open' / 'booked' / '-')."""
        html = self.page(day, email, when).get_data(as_text=True)
        found = re.findall(r'<input type="checkbox" id="hour-(\d+)"([^>]*)>', html)
        return [(int(h), "booked" if "disabled" in attrs else "open" if "checked" in attrs else "-") for h, attrs in found]

    def statuses(self, start_at, tutor_id=8):
        """Every row's status for one tutor and start time, oldest first."""
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            return [row[0] for row in con.execute(
                "SELECT status FROM availability_slots WHERE tutor_id = ? AND start_at = ? ORDER BY id", (tutor_id, start_at))]
        finally:
            con.close()

    def day_line(self, day, email="ada@example.edu"):
        """The overview line for one day, tags removed and spaces squeezed."""
        html = self.page(email=email).get_data(as_text=True)
        match = re.search(rf'<li>\s*<a href="/tutor/times/{day}">.*?</li>', html, re.S)
        return " ".join(re.sub(r"<[^>]+>", " ", match.group(0)).split())

    # --- Budom's numbers ---

    def test_28_days_ahead(self):
        self.assertEqual(OPEN_TIMES_DAYS, 28)  # Budom's decision 6: four weeks

    def test_7_am_to_10_pm(self):
        self.assertEqual(list(OPEN_TIME_HOURS), list(range(7, 23)))
        self.assertEqual((hour_label(7), hour_label(12), hour_label(16), hour_label(22)), ("7:00 AM", "12:00 PM", "4:00 PM", "10:00 PM"))

    # --- Boston time to UTC ---

    def test_summer_and_winter_offsets(self):
        self.assertEqual(hour_start_utc(date(2030, 6, 5), 16), "2030-06-05T20:00:00Z")  # daylight time, UTC-4
        self.assertEqual(hour_start_utc(date(2030, 12, 5), 16), "2030-12-05T21:00:00Z")  # standard time, UTC-5

    def test_daylight_saving_change_days(self):
        # 2030: clocks go forward on March 10 and back on November 3. Hours 7 to 22 are past the change both days.
        self.assertEqual(hour_start_utc(date(2030, 3, 10), 7), "2030-03-10T11:00:00Z")
        self.assertEqual(hour_start_utc(date(2030, 3, 9), 7), "2030-03-09T12:00:00Z")
        self.assertEqual(hour_start_utc(date(2030, 11, 3), 7), "2030-11-03T12:00:00Z")
        self.assertEqual(hour_start_utc(date(2030, 11, 2), 7), "2030-11-02T11:00:00Z")
        # Every box on both change days is a different hour, exactly one hour apart.
        for day in [date(2030, 3, 10), date(2030, 11, 3)]:
            starts = [datetime.strptime(hour_start_utc(day, h), "%Y-%m-%dT%H:%M:%SZ") for h in OPEN_TIME_HOURS]
            with self.subTest(day=day):
                self.assertEqual({b - a for a, b in zip(starts, starts[1:])}, {timedelta(hours=1)})

    def test_adding_on_a_change_day_stores_the_right_hour(self):
        when = datetime(2030, 11, 1, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.save("2030-11-03", hours=[16], when=when).status_code, 302)
        self.assertEqual(self.statuses("2030-11-03T21:00:00Z"), ["open"])  # 4 PM standard time

    # --- the day list ---

    def test_the_list_shows_28_days_from_today(self):
        html = self.page().get_data(as_text=True)
        days = re.findall(r'href="/tutor/times/(\d{4}-\d\d-\d\d)"', html)
        self.assertEqual(len(days), 28)
        self.assertEqual((days[0], days[-1]), ("2030-06-03", "2030-06-30"))

    def test_today_follows_boston_not_utc(self):
        # 1:30 AM UTC on June 4 is still 9:30 PM on June 3 in Boston.
        when = datetime(2030, 6, 4, 1, 30, tzinfo=timezone.utc)
        html = self.page(when=when).get_data(as_text=True)
        self.assertEqual(re.findall(r'href="/tutor/times/(\d{4}-\d\d-\d\d)"', html)[0], "2030-06-03")

    def test_counts_per_day(self):
        self.assertIn("2 open, 0 booked", self.day_line("2030-06-05"))
        self.booked()  # S1
        self.assertIn("1 open, 1 booked", self.day_line("2030-06-05"))
        self.assertIn("no times", self.day_line("2030-06-04"))
        self.assertIn("no times", self.day_line("2030-06-07"))  # only a removed hour that day

    def test_counts_group_by_the_boston_day(self):
        # 10 PM Boston on June 10 is 2 AM UTC on June 11.
        self.run_sql("INSERT INTO availability_slots (tutor_id, start_at, end_at) VALUES (8, '2030-06-11T02:00:00Z', '2030-06-11T03:00:00Z')")
        self.assertIn("1 open", self.day_line("2030-06-10"))
        self.assertIn("no times", self.day_line("2030-06-11"))

    def test_only_the_tutors_own_hours_count(self):
        self.assertIn("1 open", self.day_line("2030-06-05", "ben@example.edu"))  # HIDDEN only
        self.assertIn("2 open", self.day_line("2030-06-05"))

    def test_the_schedule_links_here(self):
        self.assertIn('href="/tutor/times">Manage open times<', self.home())

    # --- the day page ---

    def test_the_day_page_boxes(self):
        boxes = self.boxes("2030-06-05")
        self.assertEqual([h for h, _ in boxes], list(range(7, 23)))
        self.assertEqual(dict(boxes)[16], "open")
        self.assertEqual(dict(boxes)[17], "open")
        self.assertEqual(dict(boxes)[15], "-")

    def test_booked_hours_are_locked(self):
        self.booked()  # S1, 4 PM June 5
        self.assertEqual(dict(self.boxes("2030-06-05"))[16], "booked")
        html = self.page("2030-06-05").get_data(as_text=True)
        self.assertNotIn('name="was_open" value="16"', html)
        self.assertIn('name="was_open" value="17"', html)

    def test_started_hours_are_hidden(self):
        # NOW is 8:00 AM in Boston: the 7 AM and 8 AM hours have started.
        self.assertEqual([h for h, _ in self.boxes("2030-06-03")], list(range(9, 23)))

    def test_a_day_with_every_hour_gone(self):
        late = datetime(2030, 6, 4, 3, 30, tzinfo=timezone.utc)  # 11:30 PM Boston on June 3
        html = self.page("2030-06-03", when=late).get_data(as_text=True)
        self.assertIn("already started or passed", html)
        self.assertNotIn("<fieldset", html)

    def test_another_tutors_hours_never_show(self):
        self.assertEqual(dict(self.boxes("2030-06-05", "ben@example.edu"))[17], "-")  # Ada's S2

    # --- adding and removing ---

    def test_adding_hours(self):
        response = self.save("2030-06-06", hours=[10, 11, 16], was_open=[16])
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/tutor/times/2030-06-06"))
        self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), ["open"])  # 10 AM Boston
        self.assertEqual(self.statuses("2030-06-06T15:00:00Z"), ["open"])
        self.assertEqual(self.statuses("2030-06-06T20:00:00Z"), ["open"])  # S7, unchanged, not duplicated
        end = self.db_value("SELECT end_at FROM availability_slots WHERE tutor_id = 8 AND start_at = '2030-06-06T14:00:00Z'")
        self.assertEqual(end, "2030-06-06T15:00:00Z")

    def test_families_can_book_an_added_hour(self):
        self.save("2030-06-06", hours=[10, 16], was_open=[16])
        slot_id = self.db_value("SELECT id FROM availability_slots WHERE tutor_id = 8 AND start_at = '2030-06-06T14:00:00Z'")
        self.assertIn(f'/book/slot/{slot_id}"', self.browser("sam@example.edu").get("/tutors/8").get_data(as_text=True))

    def test_removing_an_hour(self):
        self.assertEqual(self.save("2030-06-05", hours=[17], was_open=[16, 17]).status_code, 302)
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["removed"])  # S1
        self.assertEqual(self.statuses("2030-06-05T21:00:00Z"), ["open"])  # S2 kept

    def test_a_removed_hour_can_be_added_again(self):
        self.save("2030-06-05", hours=[17], was_open=[16, 17])
        self.save("2030-06-05", hours=[16, 17], was_open=[17])
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["removed", "open"])  # a new row; history kept

    def test_the_message_after_saving(self):
        client = self.browser("ada@example.edu")
        token = self.page_token(client, "/account")
        client.post(self.path("2030-06-05"), data={"csrf_token": token, "hours": ["9", "10", "17"], "was_open": ["16", "17"]})
        self.assertIn("Saved: 2 hours added, 1 hour removed.", client.get(self.path("2030-06-05")).get_data(as_text=True))
        client.post(self.path("2030-06-05"), data={"csrf_token": token, "hours": ["9", "10", "17"], "was_open": ["9", "10", "17"]})
        self.assertIn("No changes.", client.get(self.path("2030-06-05")).get_data(as_text=True))

    def test_a_booked_hour_is_never_removed(self):
        self.booked()  # S1 booked
        # Even a forged form that says 16 was open and is now unchecked leaves it booked.
        self.save("2030-06-05", hours=[17], was_open=[16, 17])
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["booked"])
        self.assertEqual(self.row_status(), "upcoming")

    def row_status(self):
        return self.db_value("SELECT status FROM sessions ORDER BY id DESC LIMIT 1")

    def test_checking_a_booked_hour_changes_nothing(self):
        self.booked()
        self.save("2030-06-05", hours=[16, 17], was_open=[17])
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["booked"])

    def test_an_old_copy_of_the_page_never_removes_a_newer_hour(self):
        # Another tab added 10 AM after this page loaded: this page never knew it was open, so saving keeps it.
        self.save("2030-06-05", hours=[10, 16, 17], was_open=[16, 17])
        self.save("2030-06-05", hours=[16, 17], was_open=[16, 17])
        self.assertEqual(self.statuses("2030-06-05T14:00:00Z"), ["open"])

    def test_the_page_remembers_only_the_open_hours(self):
        self.booked()  # S1 (4 PM) booked, S2 (5 PM) still open
        html = self.page("2030-06-05").get_data(as_text=True)
        self.assertEqual(re.findall(r'name="was_open" value="(\d+)"', html), ["17"])

    def test_an_old_copy_of_the_real_page(self):
        # Load the page exactly as a browser would, add 10 AM somewhere else, then submit the old page unchanged.
        client = self.browser("ada@example.edu")
        with patch("app.utc_now", return_value=NOW):
            html = client.get(self.path("2030-06-05")).get_data(as_text=True)
        form = {
            "csrf_token": re.search(r'name="csrf_token" value="([^"]+)"', html).group(1),
            "hours": re.findall(r'name="hours" value="(\d+)"\s*checked', html),
            "was_open": re.findall(r'name="was_open" value="(\d+)"', html),
        }
        self.save("2030-06-05", hours=[10, 16, 17], was_open=[16, 17])  # the other tab
        with patch("app.utc_now", return_value=NOW):
            self.assertEqual(client.post(self.path("2030-06-05"), data=form).status_code, 302)
        self.assertEqual(self.statuses("2030-06-05T14:00:00Z"), ["open"])
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["open"])

    def test_an_hour_booked_while_the_page_was_open(self):
        # The page showed 4 PM as open; a family booked it; the tutor then unchecks it and saves.
        self.booked()
        self.assertEqual(self.save("2030-06-05", hours=[17], was_open=[16, 17]).status_code, 302)
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["booked"])

    def test_an_hour_that_started_while_the_page_was_open_is_skipped(self):
        at_930 = datetime(2030, 6, 3, 13, 30, tzinfo=timezone.utc)  # 9:30 AM Boston
        self.assertEqual(self.save("2030-06-03", hours=[9, 10], when=at_930).status_code, 302)
        self.assertEqual(self.statuses("2030-06-03T13:00:00Z"), [])  # 9 AM: started, skipped
        self.assertEqual(self.statuses("2030-06-03T14:00:00Z"), ["open"])  # 10 AM: added

    def test_the_insert_never_doubles_an_hour(self):
        # The page thinks 10 AM is free, but it was just added: the INSERT's own check stops a second row.
        self.run_sql("INSERT INTO availability_slots (tutor_id, start_at, end_at) VALUES (8, '2030-06-06T14:00:00Z', '2030-06-06T15:00:00Z')")
        stale = [{"hour": 10, "label": "10:00 AM", "start_at": "2030-06-06T14:00:00Z", "status": None}]
        with patch("app.day_boxes", return_value=stale):
            self.assertEqual(self.save("2030-06-06", hours=[10]).status_code, 302)
        self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), ["open"])

    def test_the_same_hour_twice_in_the_form(self):
        self.save("2030-06-06", hours=[10, 10, 16], was_open=[16])
        self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), ["open"])

    def test_two_tutors_can_offer_the_same_hour(self):
        self.save("2030-06-06", hours=[16], email="ben@example.edu")
        self.assertEqual(self.statuses("2030-06-06T20:00:00Z", tutor_id=9), ["open"])
        self.assertEqual(self.statuses("2030-06-06T20:00:00Z"), ["open"])  # Ada's S7

    def test_another_tutor_cannot_remove_these_hours(self):
        self.save("2030-06-05", hours=[], was_open=[16, 17], email="ben@example.edu")
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z"), ["open"])
        self.assertEqual(self.statuses("2030-06-05T20:00:00Z", tutor_id=9), ["removed"])  # his own HIDDEN

    # --- bad input ---

    def test_unknown_hour_values_save_nothing(self):
        for bad in ["3", "23", "6", "abc", "", "16.0", " 16", "-1"]:
            for field in ["hours", "was_open"]:
                with self.subTest(value=bad, field=field):
                    form = {"hours": [10], "was_open": []}
                    form[field] = list(form[field]) + [bad]
                    response = self.save("2030-06-06", **form)
                    self.assertEqual(response.status_code, 400)
                    self.assertIn(OPEN_TIMES_BAD_FORM_ERROR, response.get_data(as_text=True))
                    self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), [])

    def test_days_outside_the_list_are_404(self):
        for day in ["2030-06-02", "2030-07-01", "2030-6-05", "2030-06-5", "20300605", "2030-02-30", "tomorrow", "2030-06-05x"]:
            with self.subTest(day=day):
                self.assertEqual(self.page(day).status_code, 404)
                self.assertEqual(self.save(day, hours=[10]).status_code, 404)

    def test_the_first_and_last_days_open(self):
        self.assertEqual(self.page("2030-06-03").status_code, 200)
        self.assertEqual(self.page("2030-06-30").status_code, 200)

    def test_no_form_token_saves_nothing(self):
        self.assertEqual(self.save("2030-06-06", hours=[10], token=False).status_code, 400)
        self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), [])

    # --- who can use it ---

    def test_families_and_admins_get_403(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.page(email=email).status_code, 403)
                self.assertEqual(self.page("2030-06-06", email=email).status_code, 403)
                self.assertEqual(self.save("2030-06-06", hours=[10], email=email).status_code, 403)
        self.assertEqual(self.statuses("2030-06-06T14:00:00Z"), [])

    def test_logged_out_goes_to_login(self):
        for path in [self.path(), self.path("2030-06-06")]:
            with self.subTest(path=path):
                response = app.test_client().get(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/login", response.headers["Location"])

    def test_a_tutor_without_a_profile(self):
        self.run_sql(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('tutor', 'New', 'Tutor', 'new@example.edu', ?)",
            (FAST_HASH,),
        )
        overview = self.page(email="new@example.edu").get_data(as_text=True)
        self.assertIn(OPEN_TIMES_NO_PROFILE_ERROR, overview)
        self.assertNotIn('href="/tutor/times/', overview)
        day = self.page("2030-06-06", email="new@example.edu").get_data(as_text=True)
        self.assertIn(OPEN_TIMES_NO_PROFILE_ERROR, day)
        self.assertNotIn("<fieldset", day)
        self.assertEqual(self.save("2030-06-06", hours=[10], email="new@example.edu").status_code, 400)
        self.assertEqual(self.db_value("SELECT count(*) FROM availability_slots WHERE start_at = '2030-06-06T14:00:00Z'"), 0)
