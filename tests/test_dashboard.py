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

from app import DASHBOARD_HISTORY_LIMIT, JOIN_OPENS_MINUTES, app, join_state
from app import boston_time as boston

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

    def add_session(self, start, status="completed", student_id=1, purchase_id=1, minutes=60, tutor_id=8):
        """Add a session straight to the database, `start` given as UTC text. Returns its id.
        Sessions before NOW are added as completed or missed, which the open-slot rule does not check."""
        self.run_sql(
            "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type, status) "
            "VALUES (?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+' || ? || ' minutes'), 'online', ?)",
            (tutor_id, student_id, purchase_id, student_id, start, minutes, start, minutes, status),
        )
        return self.db_value("SELECT max(id) FROM sessions")

    def add_cancelled_session(self, start, side="admin", user_id=6, student_id=1, purchase_id=1, minutes=60, tutor_id=8):
        """Add a session that was cancelled before it took place, straight to the database. Returns its id.
        The row is added in its final state (the same row cancel_as leaves behind) because only an upcoming
        session can be cancelled, and an upcoming session at the 2030 test time would need open slots."""
        self.run_sql(
            "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type, status, "
            "cancelled_by, cancelled_by_user, cancelled_at) "
            "VALUES (?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+' || ? || ' minutes'), 'online', 'cancelled', ?, ?, ?)",
            (tutor_id, student_id, purchase_id, student_id, start, minutes, start, minutes, side, user_id, at()),
        )
        return self.db_value("SELECT max(id) FROM sessions")

    def cancel_as(self, session_id, side, user_id):
        """Mark a session cancelled straight in the database, by one side and account."""
        self.run_sql(
            "UPDATE sessions SET status = 'cancelled', cancelled_by = ?, cancelled_by_user = ?, cancelled_at = ? WHERE id = ?",
            (side, user_id, at(), session_id),
        )

    def session_links(self, html, student_id=1):
        """The session ids the page links to, in page order."""
        return re.findall(rf'href="/students/{student_id}/sessions/(\d+)"', html)


def dashboard_section(html, name):
    """Just one section of the dashboard, from its <h2 id="..."> up to the next <h2>."""
    start = html.index(f'<h2 id="{name}">')
    end = html.find("<h2", start + 1)
    return html[start:] if end == -1 else html[start:end]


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

    def test_tutors_go_to_their_schedule_and_admins_to_the_admin_home(self):
        # Tutors have their own page since milestone 7, and admins since milestone 8.
        self.assertEqual(self.browser("ada@example.edu").get("/dashboard").headers["Location"], "/tutor")
        self.assertEqual(self.browser("admin@example.edu").get("/dashboard").headers["Location"], "/admin")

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


class TestParentFamilyRow(DashboardTestCase):
    """A parent's dashboard has a row to switch children and an Add a child link (not just on Account)."""

    def family_row(self, html):
        """The family row's HTML, or None when the page has none."""
        found = re.search(r'<p class="family-bar" id="family-bar">(.*?)</p>', html, re.S)
        return found.group(1) if found else None

    def test_a_parent_can_switch_children_and_add_one(self):
        row = self.family_row(self.browser("paula@example.edu").get("/students/5/dashboard").get_data(as_text=True))
        self.assertIsNotNone(row)
        # Maya's page is open, so José is the link; Maya's own page is not linked to itself.
        self.assertIn('href="/students/7/dashboard"', row)
        self.assertNotIn('href="/students/5/dashboard"', row)
        self.assertIn('href="/children/new"', row)

    def test_a_parent_with_one_child_still_gets_add_a_child(self):
        # Rob has only Sam, so /dashboard skips the chooser and lands straight on Sam's page.
        row = self.family_row(self.browser("rob@example.edu").get("/students/1/dashboard").get_data(as_text=True))
        self.assertIn('href="/children/new"', row)

    def test_the_chooser_page_has_add_a_child_too(self):
        html = self.browser("paula@example.edu").get("/dashboard").get_data(as_text=True)
        self.assertIn('href="/children/new"', html)

    def test_no_row_for_the_student_or_an_admin(self):
        for email in ["sam@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                html = self.browser(email).get("/students/1/dashboard").get_data(as_text=True)
                self.assertIsNone(self.family_row(html))
                self.assertNotIn('href="/children/new"', html)

    def test_never_lists_another_family(self):
        # Rob's row only has Sam: Paula's children Maya and José never show up on it.
        row = self.family_row(self.browser("rob@example.edu").get("/students/1/dashboard").get_data(as_text=True))
        self.assertNotIn("/students/5/", row)
        self.assertNotIn("/students/7/", row)

    def test_add_a_child_is_hidden_at_the_cap(self):
        with patch("app.MAX_CHILDREN", 2):
            client = self.browser("paula@example.edu")
            row = self.family_row(client.get("/students/5/dashboard").get_data(as_text=True))
            self.assertNotIn('href="/children/new"', row)
            self.assertNotIn('href="/children/new"', client.get("/dashboard").get_data(as_text=True))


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
        self.assertEqual(self.session_links(dashboard_section(self.dashboard(), "upcoming")), [str(kept)])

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


class TestHistory(DashboardTestCase):
    """Past and cancelled sessions (milestone 6, step 2)."""

    def test_the_limit_is_20(self):
        self.assertEqual(DASHBOARD_HISTORY_LIMIT, 20)  # Marcus's decision, written as 20 on purpose

    def test_past_sessions_newest_first_with_labels(self):
        older = self.add_session(at(days=-9), "completed")
        newer = self.add_session(at(days=-2), "missed")
        past = dashboard_section(self.dashboard(), "past")
        self.assertEqual(self.session_links(past), [str(newer), str(older)])
        self.assertIn("Completed", past)
        self.assertIn('class="session-status session-missed">Missed<', past)

    def test_a_finished_session_not_marked_yet_reads_ended(self):
        session_id = self.booked()
        after = start_of(at(days=2, hours=9))  # the exact end
        html = self.dashboard(when=after)
        self.assertEqual(self.session_links(dashboard_section(html, "past")), [str(session_id)])
        self.assertIn(">Ended<", dashboard_section(html, "past"))
        self.assertEqual(self.session_links(dashboard_section(html, "upcoming")), [])
        # Its own page says Ended too, not Upcoming.
        with patch("app.utc_now", return_value=after):
            page = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertIn("<dd>Ended</dd>", page)
        self.assertNotIn("<dd>Upcoming</dd>", page)

    def test_a_running_session_is_upcoming_not_past(self):
        session_id = self.booked()
        html = self.dashboard(when=start_of(at(days=2, hours=8)) + timedelta(minutes=59, seconds=59))
        self.assertEqual(self.session_links(dashboard_section(html, "upcoming")), [str(session_id)])
        self.assertEqual(self.session_links(dashboard_section(html, "past")), [])

    def test_the_session_page_still_says_upcoming_before_the_end(self):
        session_id = self.booked()
        page = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertIn("<dd>Upcoming</dd>", page)

    def test_cancelled_sessions_are_not_past_and_past_are_not_cancelled(self):
        done = self.add_session(at(days=-3), "completed")
        gone = self.add_cancelled_session(at(days=-4))  # cancelled by an admin
        html = self.dashboard()
        self.assertEqual(self.session_links(dashboard_section(html, "past")), [str(done)])
        self.assertEqual(self.session_links(dashboard_section(html, "cancelled")), [str(gone)])

    def test_who_cancelled_shows_the_side_not_the_person(self):
        family = self.booked(slot="S1")
        tutor = self.booked(slot="S7")
        hsa = self.add_cancelled_session(at(days=-5))  # cancelled by an admin
        # Rob (Sam's parent) cancels from his own login.
        client = self.browser("rob@example.edu")
        client.post(f"/students/1/sessions/{family}/cancel", data={"csrf_token": self.page_token(client, "/account")})
        self.cancel_as(tutor, "tutor", 8)
        cancelled = dashboard_section(self.dashboard(), "cancelled")
        self.assertEqual(self.session_links(cancelled), [str(tutor), str(family), str(hsa)])
        self.assertIn("Cancelled by the family", cancelled)
        self.assertIn("Cancelled by the tutor", cancelled)
        self.assertIn("Cancelled by HSA", cancelled)
        # Never which person: not Rob, not Dana the admin.
        for name in ["Rob", "Dana"]:
            with self.subTest(name=name):
                self.assertNotIn(name, cancelled)

    def test_only_this_students_history(self):
        self.add_session(at(days=-3), "completed", student_id=5, purchase_id=3)  # Maya's
        self.add_cancelled_session(at(days=-4), student_id=5, purchase_id=3)  # Maya's, cancelled by an admin
        html = self.dashboard()
        self.assertIn("No past sessions yet.", html)
        self.assertIn("No cancelled sessions.", html)
        self.assertNotIn("/students/5/", html)

    def test_only_the_newest_20_past_sessions(self):
        ids = [self.add_session(at(days=-day), minutes=15) for day in range(1, 22)]  # 21 sessions, newest first
        past = dashboard_section(self.dashboard(), "past")
        self.assertEqual(self.session_links(past), [str(i) for i in ids[:20]])
        self.assertIn("Showing the last 20.", past)

    def test_19_past_sessions_show_no_limit_note(self):
        for day in range(1, 20):
            self.add_session(at(days=-day), minutes=15)
        self.assertNotIn("Showing the last", dashboard_section(self.dashboard(), "past"))

    def test_only_the_newest_20_cancelled_sessions(self):
        ids = [self.add_cancelled_session(at(days=-day), minutes=15) for day in range(1, 22)]  # all by an admin
        cancelled = dashboard_section(self.dashboard(), "cancelled")
        self.assertEqual(self.session_links(cancelled), [str(i) for i in ids[:20]])
        self.assertIn("Showing the last 20.", cancelled)

    def test_past_and_cancelled_link_to_their_own_pages(self):
        done = self.add_session(at(days=-3))
        for email in ["sam@example.edu", "rob@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(f"/students/1/sessions/{done}").status_code, 200)


class TestMyTutors(DashboardTestCase):
    """My tutors (milestone 6, step 3). Ben [9] is approved but hidden; package 1 is assigned to him too here,
    so Sam can have sessions with both tutors."""

    def setUp(self):
        super().setUp()
        self.run_sql("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 9)")
        self.run_sql("UPDATE tutor_profiles SET headline = 'SAT math and physics' WHERE user_id = 8")

    def section(self, email="sam@example.edu", student_id=1, when=None):
        return dashboard_section(self.dashboard(email, student_id, when), "my-tutors")

    def tutor_links(self, html):
        return re.findall(r'href="/tutors/(\d+)"', html)

    def test_empty_before_a_first_session(self):
        self.assertIn("Tutors show up here after a first session.", self.section())

    def test_a_past_tutor_with_last_session_and_book_again(self):
        self.add_session(at(days=-9))
        self.add_session(at(days=-3))
        section = self.section()
        self.assertIn("Ada L", section)
        self.assertIn("SAT math and physics", section)
        self.assertIn("Last session: " + boston(at(days=-3)), section)
        self.assertEqual(self.tutor_links(section), ["8"])
        self.assertIn(">Book again<", section)

    def test_an_upcoming_session_shows_next_instead(self):
        self.add_session(at(days=-3))
        self.booked(slot="S7")
        self.booked(slot="S1")
        section = self.section()
        self.assertIn("Next session: " + boston(at(days=2, hours=8)), section)
        self.assertNotIn("Last session", section)

    def test_a_running_session_still_counts_as_next(self):
        self.booked(slot="S1")
        section = self.section(when=start_of(at(days=2, hours=8)) + timedelta(minutes=30))
        self.assertIn("Next session: " + boston(at(days=2, hours=8)), section)

    def test_once_it_ends_it_becomes_the_last_session(self):
        self.booked(slot="S1")
        section = self.section(when=start_of(at(days=2, hours=9)))
        self.assertIn("Last session: " + boston(at(days=2, hours=8)), section)

    def test_one_entry_per_tutor(self):
        for day in [2, 4, 6]:
            self.add_session(at(days=-day))
        self.assertEqual(self.section().count("Ada L"), 1)

    def test_cancelled_only_tutors_are_left_out(self):
        self.add_cancelled_session(at(days=-3), tutor_id=9)  # cancelled by an admin
        self.add_session(at(days=-5))
        section = self.section()
        self.assertEqual(self.section().count("<li>"), 1)
        self.assertNotIn("Ben H", section)

    def test_a_cancelled_session_does_not_count_as_next(self):
        self.add_session(at(days=-3))
        upcoming = self.booked(slot="S1")
        self.cancel_as(upcoming, "admin", 6)
        section = self.section()
        self.assertIn("Last session: " + boston(at(days=-3)), section)
        self.assertNotIn("Next session", section)

    def test_most_recent_first(self):
        self.add_session(at(days=-9))                # Ada, longer ago
        self.add_session(at(days=-2), tutor_id=9)    # Ben, more recent
        self.run_sql("UPDATE tutor_profiles SET searchable = 1 WHERE user_id = 9")
        self.assertEqual(self.tutor_links(self.section()), ["9", "8"])

    def test_an_upcoming_session_makes_a_tutor_most_recent(self):
        self.add_session(at(days=-2), tutor_id=9)
        self.run_sql("UPDATE tutor_profiles SET searchable = 1 WHERE user_id = 9")
        self.booked(slot="S1")  # Ada, in the future
        self.assertEqual(self.tutor_links(self.section()), ["8", "9"])

    def test_tutors_no_longer_public_keep_the_name_only(self):
        self.add_session(at(days=-3), tutor_id=9)
        self.run_sql("UPDATE tutor_profiles SET headline = 'Hidden headline' WHERE user_id = 9")
        for change in ["UPDATE tutor_profiles SET searchable = 0 WHERE user_id = 9",
                       "UPDATE users SET status = 'inactive' WHERE id = 9"]:
            with self.subTest(change=change):
                self.run_sql("UPDATE tutor_profiles SET searchable = 1 WHERE user_id = 9")
                self.run_sql("UPDATE users SET status = 'active' WHERE id = 9")
                self.run_sql(change)
                section = self.section()
                self.assertIn("Ben H", section)
                self.assertIn("Not taking bookings right now", section)
                self.assertEqual(self.tutor_links(section), [])
                self.assertNotIn("Hidden headline", section)

    def test_a_tutor_back_in_public_gets_the_link_again(self):
        self.add_session(at(days=-3), tutor_id=9)
        self.run_sql("UPDATE tutor_profiles SET searchable = 1 WHERE user_id = 9")
        section = self.section()
        self.assertEqual(self.tutor_links(section), ["9"])
        # The link leads to a profile that opens.
        self.assertEqual(app.test_client().get("/tutors/9").status_code, 200)

    def test_marked_completed_before_its_end_still_shows_a_date(self):
        # Marked completed early (an admin fix): it counts as the last session, so the page never lacks a date.
        start = self.booked(slot="S1")
        self.run_sql("UPDATE sessions SET status = 'completed' WHERE id = ?", (start,))
        section = self.section()
        self.assertIn("Last session: " + boston(at(days=2, hours=8)), section)

    def test_only_this_students_tutors(self):
        self.add_session(at(days=-3), student_id=5, purchase_id=3)  # Maya with Ada
        self.assertIn("Tutors show up here after a first session.", self.section())
        self.assertIn("Ada L", self.section("paula@example.edu", 5))

    def test_the_tutor_name_is_public_only(self):
        self.add_session(at(days=-3))
        section = self.section()
        self.assertNotIn("Lovelace", section)
        self.assertNotIn("ada@example.edu", section)

    def test_the_headline_is_escaped(self):
        self.add_session(at(days=-3))
        self.run_sql("UPDATE tutor_profiles SET headline = '<script>x</script>' WHERE user_id = 8")
        section = self.section()
        self.assertNotIn("<script>", section)
        self.assertIn("&lt;script&gt;", section)

    def test_it_sits_between_upcoming_and_past(self):
        html = self.dashboard()
        self.assertLess(html.index('id="upcoming"'), html.index('id="my-tutors"'))
        self.assertLess(html.index('id="my-tutors"'), html.index('id="past"'))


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
