# tests/test_dashboard.py checks the student dashboard (milestone 6, Marcus's decisions):
#   /dashboard                  a student goes to their own dashboard, a parent picks a child (one child skips it)
#   /students/<id>/dashboard    upcoming sessions with a Join button, and hours left per package
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re counts links and list items in pages.
import re

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock around a session's start and end.
from datetime import datetime, timedelta, timezone

# patch moves the frozen clock (app.utc_now).
from unittest.mock import patch

# template_rendered is a Flask signal that reports which template was drawn and what data it was given.
from flask import template_rendered

# The booking world: Ada [8] is the bookable tutor; Sam [1] (Rob [10] is his parent), Maya [5] and José [7]
# (Paula [4] is their parent), Dee [3] deactivated student, Dana [6] admin. Ada's slots: S1 (2 days 8 hours
# ahead) and S2 after it, S7 (3 days ahead). Purchases: [1] Sam 600 min (Jan), [2] Sam 90 min (Feb),
# [3] Maya 600 min, [4] José (package 2). NOW is frozen.
from test_booking import NOW, BookingTestCase, at
from test_login import FAST_HASH

from app import JOIN_OPENS_MINUTES, app, join_state

UTC = "%Y-%m-%dT%H:%M:%SZ"

# A meeting link that passes the database's https-only rule.
LINK = "https://meet.example.edu/room-42"


class DashboardTestCase(BookingTestCase):

    def booked(self, email="sam@example.edu", student_id=1, slot="S1", **choices):
        """Book through the real page and return the new session id."""
        response = self.book(self.browser(email), student_id, slot, **choices)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def dashboard(self, email="sam@example.edu", student_id=1, when=None):
        """The dashboard's HTML, optionally with the clock moved to `when`."""
        client = self.browser(email)
        if when is None:
            return client.get(f"/students/{student_id}/dashboard").get_data(as_text=True)
        with patch("app.utc_now", return_value=when):
            return client.get(f"/students/{student_id}/dashboard").get_data(as_text=True)

    def set_link(self, session_id, link=LINK):
        self.run_sql("UPDATE sessions SET meeting_link = ? WHERE id = ?", (link, session_id))

    def session_links(self, html, student_id=1):
        """The session ids the page links to, in page order."""
        return re.findall(rf'href="/students/{student_id}/sessions/(\d+)"', html)


def start_of(slot_text):
    """A stored UTC time text as a datetime, so the clock can be set relative to it."""
    return datetime.strptime(slot_text, UTC).replace(tzinfo=timezone.utc)


class TestWhoCanSeeIt(DashboardTestCase):

    def test_the_student_a_linked_parent_and_an_admin(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/1/dashboard").status_code, 200)

    def test_everyone_else_gets_404(self):
        # Another student, a parent of other children, and a tutor.
        for email in ["josé@example.edu", "paula@example.edu", "ada@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/1/dashboard").status_code, 404)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        response = app.test_client().get("/students/1/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_ids_that_are_not_students_or_do_not_exist(self):
        admin = self.browser("admin@example.edu")
        # 8 is a tutor, 4 a parent, 999 nobody, and the last one is too big for SQLite.
        for student_id in ["8", "4", "999", "99999999999999999999"]:
            with self.subTest(student_id=student_id):
                self.assertEqual(admin.get(f"/students/{student_id}/dashboard").status_code, 404)

    def test_a_removed_parent_link_ends_access(self):
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 10 AND student_id = 1")
        self.assertEqual(self.browser("rob@example.edu").get("/students/1/dashboard").status_code, 404)

    def test_only_an_admin_sees_a_deactivated_student(self):
        self.assertEqual(self.browser("admin@example.edu").get("/students/3/dashboard").status_code, 200)

    def test_the_page_shows_no_emails_or_tutor_last_names(self):
        self.booked()
        html = self.dashboard()
        self.assertNotIn("sam@example.edu", html)
        self.assertNotIn("Lovelace", html)
        self.assertIn("Ada L", html)


class TestDashboardAddress(DashboardTestCase):

    def test_a_student_goes_to_their_own_dashboard(self):
        response = self.browser("sam@example.edu").get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/students/1/dashboard")

    def test_a_parent_with_one_child_skips_the_question(self):
        response = self.browser("rob@example.edu").get("/dashboard")
        self.assertEqual(response.headers["Location"], "/students/1/dashboard")

    def test_a_parent_with_several_children_picks_one(self):
        response = self.browser("paula@example.edu").get("/dashboard")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertEqual(re.findall(r'href="/students/(\d+)/dashboard"', html), ["5", "7"])
        self.assertNotIn('href="/students/1/dashboard"', html)

    def test_a_parent_with_no_children_is_shown_how_to_add_one(self):
        self.run_sql(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES ('parent', 'Zoe', 'None', 'zoe@example.edu', ?)",
            (FAST_HASH,),
        )
        html = self.browser("zoe@example.edu").get("/dashboard").get_data(as_text=True)
        self.assertIn("No children are linked to this account yet.", html)
        self.assertIn('href="/children/new"', html)

    def test_removed_links_leave_the_list(self):
        # Paula's link to José ends, so only Maya is left and the question is skipped.
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 7")
        self.assertEqual(self.browser("paula@example.edu").get("/dashboard").headers["Location"], "/students/5/dashboard")

    def test_an_inactive_child_stays_but_a_deactivated_one_does_not(self):
        self.run_sql("UPDATE users SET status = 'inactive' WHERE id = 7")
        html = self.browser("paula@example.edu").get("/dashboard").get_data(as_text=True)
        self.assertIn('href="/students/7/dashboard"', html)
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 7")
        response = self.browser("paula@example.edu").get("/dashboard")
        self.assertEqual(response.headers["Location"], "/students/5/dashboard")

    def test_tutors_and_admins_go_home(self):
        for email in ["ada@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/dashboard").headers["Location"], "/")

    def test_logged_out_visitors_are_sent_to_log_in(self):
        response = app.test_client().get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_the_nav_link_is_for_students_and_parents_only(self):
        for email, shown in [("sam@example.edu", True), ("paula@example.edu", True),
                             ("ada@example.edu", False), ("admin@example.edu", False)]:
            with self.subTest(email=email):
                html = self.browser(email).get("/tutors").get_data(as_text=True)
                self.assertEqual('href="/dashboard"' in html, shown)
        self.assertNotIn('href="/dashboard"', app.test_client().get("/tutors").get_data(as_text=True))

    def test_account_links_to_each_dashboard(self):
        self.assertIn('href="/students/1/dashboard"', self.browser("sam@example.edu").get("/account").get_data(as_text=True))
        paula = self.browser("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertIn('href="/students/5/dashboard"', paula)
        self.assertIn('href="/students/7/dashboard"', paula)

    def test_the_session_page_links_back(self):
        session_id = self.booked()
        html = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertIn('href="/students/1/dashboard"', html)

    def test_logging_in_ends_up_on_the_dashboard(self):
        client = app.test_client()
        self.login("sam@example.edu", client=client)
        self.assertEqual(client.get("/dashboard").headers["Location"], "/students/1/dashboard")


class TestUpcomingSessions(DashboardTestCase):

    def test_soonest_first(self):
        later = self.booked(slot="S7")
        sooner = self.booked(slot="S1")
        self.assertEqual(self.session_links(self.dashboard()), [str(sooner), str(later)])

    def test_cancelled_completed_and_other_students_sessions_are_left_out(self):
        kept = self.booked(slot="S1")
        cancelled = self.booked(slot="S7")
        self.cancel_it(cancelled)
        done = self.booked(slot="S2")
        self.run_sql("UPDATE sessions SET status = 'completed' WHERE id = ?", (done,))
        self.booked("paula@example.edu", 5, "EDGE", purchase_id="3")  # Maya's
        self.assertEqual(self.session_links(self.dashboard()), [str(kept)])

    def test_a_session_stays_until_it_ends_then_leaves(self):
        session_id = self.booked()
        start = start_of(at(days=2, hours=8))
        # Halfway through it is still listed (so Join keeps working).
        self.assertEqual(self.session_links(self.dashboard(when=start + timedelta(minutes=30))), [str(session_id)])
        # At the exact end it is gone.
        self.assertIn("No upcoming sessions.", self.dashboard(when=start + timedelta(hours=1)))

    def test_a_parent_sees_the_same_list(self):
        session_id = self.booked()
        self.assertEqual(self.session_links(self.dashboard("rob@example.edu")), [str(session_id)])

    def test_in_person_shows_the_location_safely(self):
        self.booked(type="in_person", location="Lamont <b>Library</b>")
        html = self.dashboard()
        self.assertIn("In person: Lamont &lt;b&gt;Library&lt;/b&gt;", html)
        self.assertNotIn("<b>Library</b>", html)

    def test_empty_list_points_to_find_a_tutor(self):
        html = self.dashboard()
        self.assertIn("No upcoming sessions.", html)
        self.assertIn('href="/tutors"', html)

    def cancel_it(self, session_id):
        client = self.browser("sam@example.edu")
        path = f"/students/1/sessions/{session_id}/cancel"
        client.post(path, data={"csrf_token": self.page_token(client, "/account")})


class TestJoinButton(DashboardTestCase):

    def setUp(self):
        super().setUp()
        self.session_id = self.booked()
        self.start = start_of(at(days=2, hours=8))

    def test_the_window_is_15_minutes(self):
        self.assertEqual(JOIN_OPENS_MINUTES, 15)  # Marcus's decision, written as 15 on purpose

    def test_no_link_yet(self):
        html = self.dashboard(when=self.start)
        self.assertIn("The tutor adds the link.", html)
        self.assertNotIn('class="join-button"', html)

    def test_days_ahead_the_link_is_not_in_the_page(self):
        self.set_link(self.session_id)
        html = self.dashboard()
        self.assertIn("Link opens 15 min before.", html)
        self.assertNotIn(LINK, html)

    def test_one_second_before_the_window_it_is_still_closed(self):
        self.set_link(self.session_id)
        html = self.dashboard(when=self.start - timedelta(minutes=15, seconds=1))
        self.assertNotIn(LINK, html)

    def test_exactly_15_minutes_before_it_opens(self):
        self.set_link(self.session_id)
        html = self.dashboard(when=self.start - timedelta(minutes=15))
        self.assertIn(f'href="{LINK}"', html)
        self.assertIn('class="join-button"', html)
        self.assertIn('rel="noopener noreferrer"', html)

    def test_it_stays_open_during_the_session(self):
        self.set_link(self.session_id)
        html = self.dashboard(when=self.start + timedelta(minutes=59, seconds=59))
        self.assertIn(f'href="{LINK}"', html)

    def test_in_person_sessions_never_get_a_join_button(self):
        # Even if a link is stored by mistake.
        in_person = self.booked(slot="S7", type="in_person", location="Lamont Library")
        self.set_link(in_person)
        html = self.dashboard(when=start_of(at(days=3, hours=8)))
        self.assertNotIn(LINK, html)
        self.assertIn("In person: Lamont Library", html)

    def test_the_link_is_not_even_handed_to_the_template_early(self):
        # The template only prints the link when Join is open, but the page code also removes it before
        # rendering, so a future template change cannot leak it. template_rendered shows what the template got.
        self.set_link(self.session_id)
        seen = []

        def record(sender, template, context, **extra):
            if template.name == "dashboard.html":
                seen.append(context["upcoming"])

        template_rendered.connect(record, app)
        try:
            self.dashboard()
        finally:
            template_rendered.disconnect(record, app)
        self.assertEqual([item["meeting_link"] for item in seen[0]], [None])
        self.assertEqual(seen[0][0]["join"], "not_yet")

    def test_another_students_link_never_shows(self):
        maya = self.booked("paula@example.edu", 5, "S7", purchase_id="3")
        self.set_link(maya, "https://meet.example.edu/maya")
        html = self.dashboard(when=start_of(at(days=3, hours=8)))
        self.assertNotIn("maya", html.lower())


class TestJoinState(unittest.TestCase):
    """join_state on its own, with plain dictionaries."""

    def row(self, **changes):
        row = {"type": "online", "meeting_link": LINK, "start_at": "2030-06-05T20:00:00Z", "end_at": "2030-06-05T21:00:00Z"}
        row.update(changes)
        return row

    def test_each_state(self):
        start = datetime(2030, 6, 5, 20, 0, 0, tzinfo=timezone.utc)
        self.assertEqual(join_state(self.row(type="in_person"), start), "in_person")
        self.assertEqual(join_state(self.row(meeting_link=None), start), "no_link")
        self.assertEqual(join_state(self.row(meeting_link=""), start), "no_link")
        self.assertEqual(join_state(self.row(), start - timedelta(minutes=16)), "not_yet")
        self.assertEqual(join_state(self.row(), start - timedelta(minutes=15)), "open")
        self.assertEqual(join_state(self.row(), start + timedelta(minutes=59)), "open")
        self.assertEqual(join_state(self.row(), start + timedelta(hours=1)), "not_yet")


class TestPackages(DashboardTestCase):

    def package_lines(self, html):
        return re.findall(r'<span class="package-hours">([^<]+)</span>', html)

    def test_hours_left_of_the_total_oldest_first(self):
        self.booked()  # 60 minutes from purchase 1 (the oldest)
        self.assertEqual(self.package_lines(self.dashboard()), ["9 hours left of 10 hours", "1 hour 30 minutes left of 1 hour 30 minutes"])

    def test_admin_corrections_count_in_the_total(self):
        self.run_sql("UPDATE purchases SET minutes_adjusted = 120 WHERE id = 1")
        self.assertEqual(self.package_lines(self.dashboard())[0], "12 hours left of 12 hours")

    def test_used_up_packages_move_to_their_own_list(self):
        self.booked(purchase_id="2")  # 60 of its 90 minutes
        self.run_sql("UPDATE purchases SET minutes_adjusted = -30 WHERE id = 2")  # 0 left
        html = self.dashboard()
        self.assertEqual(self.package_lines(html), ["10 hours left of 10 hours"])
        self.assertIn("Used up", html)
        # Stored at midnight UTC on Feb 1, which is still Jan 31 in Boston.
        self.assertIn("Math (10 hours) · 1 hour · Bought January 2030", html)

    def test_no_used_up_heading_when_none_are_used_up(self):
        self.assertNotIn("Used up", self.dashboard())

    def test_revoked_packages_are_hidden(self):
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        html = self.dashboard()
        self.assertEqual(self.package_lines(html), ["10 hours left of 10 hours"])
        self.assertNotIn("January 2030", html)

    def test_only_this_students_packages(self):
        # Sam has two packages; Maya's and José's never show on his page.
        self.assertEqual(len(self.package_lines(self.dashboard())), 2)
        self.assertNotIn("Writing", self.dashboard())
        self.assertIn("Writing (5 hours)", self.dashboard("paula@example.edu", 7))

    def test_no_packages(self):
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE student_id = 1")
        self.assertIn("No package with hours left.", self.dashboard())


if __name__ == "__main__":
    unittest.main()
