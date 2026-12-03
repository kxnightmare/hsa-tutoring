# tests/test_cancelling.py checks cancelling (milestone 5, Marcus's decisions):
#   /students/<id>/sessions                     the old upcoming list, now a redirect to the dashboard (milestone 6)
#   /students/<id>/sessions/<id>/cancel         a confirm page, then cancel: until 24 hours before for families,
#                                               any time before the start for an admin
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re pulls CSRF tokens out of pages.
import re

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock.
from datetime import timedelta

# patch moves the frozen clock (app.utc_now) and stands in for one check in a race test.
from unittest.mock import patch

# The booking world: Ada [8] is the bookable tutor; Sam [1] (Rob [10] is his parent), Maya [5] and José [7]
# (Paula [4] is their parent), Dana [6] admin. Ada's slots: S1 (56 hours ahead) and S2 after it, S7 (80 hours ahead),
# EDGE (12 hours ahead). NOW is frozen. Purchases: [1] Sam 600 min, [3] Maya 600 min.
from test_booking import NOW, BookingTestCase, at, escaped

# dashboard_section reads one section of the dashboard (milestone 6).
from test_dashboard import dashboard_section

from app import CANCEL_CUTOFF_HOURS, CANCEL_NOT_UPCOMING_ERROR, CANCEL_TOO_LATE_ERROR, app


class CancelTestCase(BookingTestCase):

    def booked(self, email="sam@example.edu", student_id=1, slot="S1", **choices):
        """Book through the real page and return the new session id."""
        response = self.book(self.browser(email), student_id, slot, **choices)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def add_slot(self, start):
        self.run_sql(
            "INSERT INTO availability_slots (tutor_id, start_at, end_at) VALUES (8, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 hour'))",
            (start, start),
        )
        slot_id = self.db_value("SELECT id FROM availability_slots WHERE start_at = ? AND tutor_id = 8", (start,))
        self.slots[start] = slot_id
        return start

    def cancel_path(self, session_id, student_id=1):
        return f"/students/{student_id}/sessions/{session_id}/cancel"

    def cancel(self, client, session_id, student_id=1):
        path = self.cancel_path(session_id, student_id)
        return client.post(path, data={"csrf_token": self.page_token(client, "/account")})

    def session_row(self, session_id):
        return self.rows("SELECT * FROM sessions WHERE id = ?", (session_id,))[0]

    def minutes_used(self, purchase_id=1):
        return self.db_value("SELECT minutes_used FROM purchases WHERE id = ?", (purchase_id,))


class TestSessionsList(CancelTestCase):
    """The milestone 5 upcoming-list checks, unchanged, pointed at the dashboard where the list now lives (milestone 6)."""

    def test_account_links_to_the_list(self):
        self.assertIn('href="/students/1/dashboard"', self.browser("sam@example.edu").get("/account").get_data(as_text=True))
        paula = self.browser("paula@example.edu").get("/account").get_data(as_text=True)
        self.assertIn('href="/students/5/dashboard"', paula)
        self.assertIn('href="/students/7/dashboard"', paula)

    def test_upcoming_sessions_soonest_first(self):
        later = self.booked(slot="S7")
        sooner = self.booked(slot="S1")
        html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertIn("<h1>Sam Lee</h1>", html)
        self.assertIn("Upcoming sessions", html)
        links = re.findall(r'href="/students/1/sessions/(\d+)"', html)
        self.assertEqual(links, [str(sooner), str(later)])
        self.assertIn("Ada L", html)

    def test_cancelled_finished_and_other_students_sessions_are_left_out(self):
        kept = self.booked(slot="S1")
        cancelled = self.booked(slot="S7")
        self.cancel(self.browser("sam@example.edu"), cancelled)
        self.booked("paula@example.edu", 5, "S2", purchase_id="3")  # Maya's
        html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        # The dashboard also lists cancelled sessions in their own section (milestone 6), so only the
        # Upcoming section is read here.
        html = dashboard_section(html, "upcoming")
        self.assertEqual(re.findall(r'href="/students/1/sessions/(\d+)"', html), [str(kept)])
        # Once the session has ended, it leaves the list too.
        with patch("app.utc_now", return_value=NOW + timedelta(days=3)):
            html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertIn("No upcoming sessions.", html)

    def test_who_can_see_the_list(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/1/dashboard").status_code, 200)
        for email in ["josé@example.edu", "paula@example.edu", "ada@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/1/dashboard").status_code, 404)
        response = app.test_client().get("/students/1/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])


class TestOldSessionsAddress(CancelTestCase):
    """The milestone 5 list at /students/<id>/sessions moved to the dashboard (Marcus's decision, milestone 6).
    The old address keeps working by redirecting, but only for people who could see it before."""

    def test_the_old_address_redirects_to_the_dashboard(self):
        for email in ["sam@example.edu", "rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                response = self.browser(email).get("/students/1/sessions")
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.headers["Location"], "/students/1/dashboard")

    def test_strangers_still_get_404_not_a_redirect(self):
        # A redirect would hint that the student exists. Everyone else gets the same 404 as before.
        for email in ["josé@example.edu", "paula@example.edu", "ada@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get("/students/1/sessions").status_code, 404)
        self.assertEqual(self.browser("sam@example.edu").get("/students/999/sessions").status_code, 404)
        response = app.test_client().get("/students/1/sessions")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])


class TestCancelling(CancelTestCase):

    def test_the_session_page_offers_cancel_when_allowed(self):
        session_id = self.booked()
        html = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertIn(f'href="{self.cancel_path(session_id)}"', html)

    def test_inside_24_hours_the_page_says_to_contact_hsa(self):
        session_id = self.booked(slot="EDGE")  # 12 hours away
        html = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertNotIn(self.cancel_path(session_id), html)
        self.assertIn(escaped(CANCEL_TOO_LATE_ERROR), html)

    def test_the_confirm_page_changes_nothing(self):
        session_id = self.booked()
        html = self.browser("sam@example.edu").get(self.cancel_path(session_id)).get_data(as_text=True)
        self.assertIn("Cancel the session with Ada L?", html)
        self.assertIn('<button type="submit">Cancel session</button>', html)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_cancelling_gives_the_minutes_and_slot_back(self):
        session_id = self.booked()
        self.assertEqual(self.minutes_used(), 60)
        client = self.browser("sam@example.edu")
        response = self.cancel(client, session_id)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/students/1/dashboard")
        row = self.session_row(session_id)
        self.assertEqual((row["status"], row["cancelled_by"], row["cancelled_by_user"]), ("cancelled", "student", 1))
        self.assertEqual(row["cancelled_at"], NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(self.minutes_used(), 0)
        self.assertEqual(self.slot_status("S1"), "open")
        self.assertIn("Cancelled. The minutes went back to the package.", client.get("/students/1/dashboard").get_data(as_text=True))

    def test_a_two_hour_session_gives_both_slots_back(self):
        session_id = self.booked(minutes="120")
        self.cancel(self.browser("sam@example.edu"), session_id)
        self.assertEqual((self.slot_status("S1"), self.slot_status("S2")), ("open", "open"))
        self.assertEqual(self.minutes_used(), 0)

    def test_a_parent_cancels_as_the_family_side(self):
        session_id = self.booked()
        self.cancel(self.browser("rob@example.edu"), session_id)
        row = self.session_row(session_id)
        self.assertEqual((row["cancelled_by"], row["cancelled_by_user"]), ("student", 10))

    def test_either_family_member_can_cancel_the_others_booking(self):
        session_id = self.booked("rob@example.edu", 1, purchase_id="1")
        self.cancel(self.browser("sam@example.edu"), session_id)
        self.assertEqual(self.session_row(session_id)["cancelled_by_user"], 1)

    def test_families_cannot_cancel_inside_24_hours(self):
        self.assertEqual(CANCEL_CUTOFF_HOURS, 24)  # Marcus's decision, written as 24 on purpose
        session_id = self.booked(slot="EDGE")
        client = self.browser("sam@example.edu")
        page = client.get(self.cancel_path(session_id)).get_data(as_text=True)
        self.assertIn(escaped(CANCEL_TOO_LATE_ERROR), page)
        self.assertNotIn('<button type="submit">Cancel session</button>', page)
        response = self.cancel(client, session_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")
        self.assertEqual(self.minutes_used(), 60)

    def test_exactly_24_hours_ahead_can_still_be_cancelled(self):
        start = self.add_slot(at(hours=24))
        session_id = self.booked(slot=start)
        self.cancel(self.browser("sam@example.edu"), session_id)
        self.assertEqual(self.session_row(session_id)["status"], "cancelled")

    def test_one_second_inside_24_hours_cannot(self):
        start = self.add_slot(at(hours=24))
        session_id = self.booked(slot=start)
        with patch("app.utc_now", return_value=NOW + timedelta(seconds=1)):
            response = self.cancel(self.browser("sam@example.edu"), session_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_the_rule_is_checked_again_on_submit(self):
        # The confirm page was opened in time, but Confirm was pressed after the 24-hour line.
        start = self.add_slot(at(hours=25))
        session_id = self.booked(slot=start)
        client = self.browser("sam@example.edu")
        token = self.page_token(client, self.cancel_path(session_id))
        with patch("app.utc_now", return_value=NOW + timedelta(hours=1, seconds=1)):
            response = client.post(self.cancel_path(session_id), data={"csrf_token": token})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_an_admin_can_cancel_inside_24_hours(self):
        session_id = self.booked(slot="EDGE")
        admin = self.browser("admin@example.edu")
        self.assertIn(self.cancel_path(session_id), admin.get(f"/students/1/sessions/{session_id}").get_data(as_text=True))
        self.cancel(admin, session_id)
        row = self.session_row(session_id)
        self.assertEqual((row["status"], row["cancelled_by"], row["cancelled_by_user"]), ("cancelled", "admin", 6))

    def test_nobody_cancels_a_session_that_has_started(self):
        session_id = self.booked(slot="EDGE")
        with patch("app.utc_now", return_value=NOW + timedelta(hours=12, minutes=5)):
            response = self.cancel(self.browser("admin@example.edu"), session_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_a_cancelled_session_cannot_be_cancelled_again(self):
        session_id = self.booked()
        client = self.browser("sam@example.edu")
        self.cancel(client, session_id)
        response = self.cancel(client, session_id)
        self.assertEqual(response.status_code, 400)
        self.assertIn(CANCEL_NOT_UPCOMING_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.minutes_used(), 0)  # refunded once, not twice
        page = client.get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertNotIn(self.cancel_path(session_id), page)
        self.assertNotIn(escaped(CANCEL_TOO_LATE_ERROR), page)

    def test_two_cancels_at_once_only_change_it_once(self):
        # The page's check passes for both, but the second update finds the session already cancelled.
        session_id = self.booked()
        client = self.browser("sam@example.edu")
        self.cancel(client, session_id)
        with patch("app.cancel_allowed", return_value=True):
            response = self.cancel(client, session_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.session_row(session_id)["cancelled_by_user"], 1)
        self.assertEqual(self.minutes_used(), 0)

    def test_strangers_get_a_404(self):
        session_id = self.booked()
        for email in ["josé@example.edu", "paula@example.edu", "ada@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(self.cancel_path(session_id)).status_code, 404)
                self.assertEqual(self.cancel(self.browser(email), session_id).status_code, 404)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_a_removed_parent_cannot_cancel(self):
        session_id = self.booked()
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 10")
        self.assertEqual(self.cancel(self.browser("rob@example.edu"), session_id).status_code, 404)

    def test_the_session_must_belong_to_the_student_in_the_address(self):
        # Paula may act for Maya, but Sam's session under Maya's address is a 404.
        session_id = self.booked()
        paula = self.browser("paula@example.edu")
        self.assertEqual(self.cancel(paula, session_id, student_id=5).status_code, 404)
        self.assertEqual(paula.get(f"/students/5/sessions/{2**63}/cancel").status_code, 404)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_get_never_cancels_and_csrf_is_required(self):
        session_id = self.booked()
        client = self.browser("sam@example.edu")
        client.get(self.cancel_path(session_id))
        self.assertEqual(client.post(self.cancel_path(session_id)).status_code, 400)
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_logged_out_visitors_are_sent_to_login(self):
        session_id = self.booked()
        client = app.test_client()
        response = client.post(self.cancel_path(session_id), data={"csrf_token": self.page_token(client, "/login")})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])
        self.assertEqual(self.session_row(session_id)["status"], "upcoming")

    def test_the_freed_time_can_be_booked_again(self):
        session_id = self.booked()
        self.cancel(self.browser("sam@example.edu"), session_id)
        self.booked("paula@example.edu", 5, "S1", purchase_id="3")
        self.assertEqual(self.slot_status("S1"), "booked")


if __name__ == "__main__":
    unittest.main()
