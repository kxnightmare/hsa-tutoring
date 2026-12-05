# tests/test_admin_sessions.py checks the session fixes for admins (milestone 8, step 4, Budom's decisions):
#   /admin/sessions/<session_id>/<outcome>    mark Completed or Missed, switch a mark, or record a tutor no-show
# plus the "Sessions to mark" list on /admin and the "Past sessions" list on /admin/students/<id>.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists and forms out of pages.
import re

# sqlite3 catches IntegrityError when a database rule refuses a change.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock; patch moves the frozen clock and swaps functions for one test.
from datetime import timedelta
from unittest.mock import patch

# escape is the function Jinja uses on page text.
from markupsafe import escape

# The booking world: [1] Sam student, [4] Paula parent of [5] Maya and [7] José, [6] Dana admin, [8] Ada tutor
# (public), [10] Rob parent of Sam. Purchases: [1] Sam 600 min, [2] Sam 90 min, [3] Maya 600 min, [4] José.
# Ada's open slots include S1 (2 days 8 hours ahead). NOW is frozen in 2030.
# Most sessions here are dated 2025: ended by the app's clock (2030) AND by the database's real clock, so they need
# no open slots (that rule only applies to sessions in the real future).
from test_booking import NOW, BookingTestCase, at

import app as app_module
from app import MARK_WINDOW_DAYS, SESSIONS_TO_MARK_SHOWN, app

ADMIN = "admin@example.edu"


class AdminSessionsTestCase(BookingTestCase):

    # --- helpers ---

    def past_session(self, day=7, student_id=1, purchase_id=1, minutes=60, status="upcoming"):
        """Add a session on January <day>, 2025 at 21:00 UTC (long ended) and return its id."""
        start = f"2025-01-{day:02d}T21:00:00Z"
        self.run_sql(
            "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type) "
            "VALUES (8, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+' || ? || ' minutes'), 'online')",
            (student_id, purchase_id, student_id, start, minutes, start, minutes),
        )
        session_id = self.db_value("SELECT max(id) FROM sessions")
        if status != "upcoming":
            self.run_sql("UPDATE sessions SET status = ? WHERE id = ?", (status, session_id))
        return session_id

    def booked(self):
        """Book S1 with Ada through the real page (2 days 8 hours ahead, 60 minutes) and return the id."""
        response = self.book(self.browser("sam@example.edu"), 1, "S1")
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def act(self, session_id, outcome, reason="Checked with the tutor", client=None):
        """Load the confirm page like a browser, then send its form. Returns the response."""
        client = client or self.browser(ADMIN)
        path = f"/admin/sessions/{session_id}/{outcome}"
        return client.post(path, data={"csrf_token": self.page_token(client, path), "reason": reason})

    def status(self, session_id):
        return self.db_value("SELECT status FROM sessions WHERE id = ?", (session_id,))

    def adjusted(self, purchase_id=1):
        return self.db_value("SELECT minutes_adjusted FROM purchases WHERE id = ?", (purchase_id,))

    def records(self):
        """Every admin_actions row as (action, user_id, purchase_id, session_id, minutes_change, reason)."""
        return [tuple(row) for row in self.rows(
            "SELECT action, user_id, purchase_id, session_id, minutes_change, reason FROM admin_actions ORDER BY id"
        )]

    def error(self, response):
        match = re.search(r'<p class="form-error" role="alert">(.*?)</p>', response.get_data(as_text=True), re.S)
        return match.group(1).strip() if match else None

    def items(self, html, list_id):
        match = re.search(rf'<ul class="session-list" id="{list_id}">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in re.findall(r"<li>(.*?)</li>", match.group(1), re.S)]


class TestRecordRules(AdminSessionsTestCase):
    """The database rules added to admin_actions in step 4, tried directly."""

    SQL = ("INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, session_id, minutes_change, reason) "
           "VALUES (6, ?, ?, ?, ?, ?, 'x')")

    def test_valid_session_records(self):
        session_id = self.past_session()
        for action in ["mark_completed", "mark_missed", "change_to_completed", "change_to_missed", "tutor_no_show"]:
            self.run_sql(self.SQL, (action, 1, None, session_id, None))
        # The refund record names the session and the purchase that paid for it.
        self.run_sql(self.SQL, ("adjust_minutes", 1, 1, session_id, 60))
        self.assertEqual(len(self.records()), 6)

    def test_the_session_must_belong_to_the_student(self):
        session_id = self.past_session()
        for user_id, sid in [(5, session_id), (1, None), (1, 999)]:
            with self.subTest(user_id=user_id, session_id=sid):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, ("mark_completed", user_id, None, sid, None))

    def test_a_refund_must_go_to_the_purchase_that_paid(self):
        session_id = self.past_session(purchase_id=1)
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql(self.SQL, ("adjust_minutes", 1, 2, session_id, 60))

    def test_other_actions_name_no_session(self):
        session_id = self.past_session()
        for action, user_id, purchase_id in [("revoke_purchase", 1, 1), ("hide_tutor", 8, None), ("add_purchase", 1, 1)]:
            with self.subTest(action=action):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (action, user_id, purchase_id, session_id, None))

    def test_one_no_show_per_session(self):
        session_id = self.past_session()
        self.run_sql(self.SQL, ("tutor_no_show", 1, None, session_id, None))
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql(self.SQL, ("tutor_no_show", 1, None, session_id, None))
        # Another session can still have one.
        self.run_sql(self.SQL, ("tutor_no_show", 1, None, self.past_session(day=8), None))


class TestWhoCanUseIt(AdminSessionsTestCase):

    def test_other_roles_get_403(self):
        session_id = self.past_session()
        for email in ["sam@example.edu", "rob@example.edu", "ada@example.edu"]:
            client = self.browser(email)
            for outcome in ["completed", "missed", "no-show"]:
                with self.subTest(email=email, outcome=outcome):
                    self.assertEqual(client.get(f"/admin/sessions/{session_id}/{outcome}").status_code, 403)

    def test_the_tutor_cannot_post_a_no_show_refund(self):
        session_id = self.past_session()
        client = self.browser("ada@example.edu")
        token = self.page_token(client, "/tutor")
        response = client.post(f"/admin/sessions/{session_id}/no-show", data={"csrf_token": token, "reason": "x"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.status(session_id), "upcoming")
        self.assertEqual(self.adjusted(), 0)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        session_id = self.past_session()
        response = app.test_client().get(f"/admin/sessions/{session_id}/completed")
        self.assertTrue(response.headers["Location"].startswith("/login"))

    def test_unknown_outcome_or_session_is_404(self):
        session_id = self.past_session()
        client = self.browser(ADMIN)
        for path in [f"/admin/sessions/{session_id}/cancelled", f"/admin/sessions/{session_id}/upcoming",
                     f"/admin/sessions/{session_id}/Completed", f"/admin/sessions/{session_id}/no_show",
                     "/admin/sessions/999/completed", "/admin/sessions/99999999999999999999/completed"]:
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)

    def test_missing_csrf_token_changes_nothing(self):
        session_id = self.past_session()
        response = self.browser(ADMIN).post(f"/admin/sessions/{session_id}/no-show", data={"reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.status(session_id), "upcoming")
        self.assertEqual(self.records(), [])

    def test_the_form_carries_its_own_csrf_token(self):
        session_id = self.past_session()
        path = f"/admin/sessions/{session_id}/completed"
        html = self.browser(ADMIN).get(path).get_data(as_text=True)
        form = re.search(rf'<form class="auth-form" method="post" action="{path}".*?</form>', html, re.S)
        self.assertIsNotNone(form)
        self.assertIn('name="csrf_token"', form.group(0))


class TestMarking(AdminSessionsTestCase):

    def test_mark_completed(self):
        session_id = self.past_session()
        response = self.act(session_id, "completed", "Tutor emailed HSA")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/admin/students/1")
        self.assertEqual(self.status(session_id), "completed")
        self.assertEqual(self.records(), [("mark_completed", 1, None, session_id, None, "Tutor emailed HSA")])

    def test_mark_missed_keeps_the_hours_used(self):
        session_id = self.past_session()
        used = self.db_value("SELECT minutes_used FROM purchases WHERE id = 1")
        self.act(session_id, "missed")
        self.assertEqual(self.status(session_id), "missed")
        self.assertEqual(self.db_value("SELECT minutes_used FROM purchases WHERE id = 1"), used)
        self.assertEqual(self.adjusted(), 0)
        self.assertEqual(self.records()[0][0], "mark_missed")

    def test_there_is_no_seven_day_limit_for_admins(self):
        # This session ended in 2025, years before the test clock. A tutor could not mark it any more.
        session_id = self.past_session()
        self.assertEqual(self.act(session_id, "completed").status_code, 302)

    def test_switch_a_mark_both_ways(self):
        session_id = self.past_session(status="completed")
        self.act(session_id, "missed", "Family confirmed nobody came")
        self.assertEqual(self.status(session_id), "missed")
        self.act(session_id, "completed", "Tutor sent notes after all")
        self.assertEqual(self.status(session_id), "completed")
        self.assertEqual([record[0] for record in self.records()], ["change_to_missed", "change_to_completed"])

    def test_the_same_mark_again_is_refused(self):
        session_id = self.past_session(status="completed")
        response = self.act(session_id, "completed")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.records(), [])

    def test_a_cancelled_session_cannot_be_marked(self):
        session_id = self.past_session()
        self.run_sql("UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, "
                     "cancelled_at = '2025-01-01T00:00:00Z' WHERE id = ?", (session_id,))
        client = self.browser(ADMIN)
        for outcome in ["completed", "missed", "no-show"]:
            with self.subTest(outcome=outcome):
                # The confirm page explains and offers no form, instead of failing only after it is sent.
                html = client.get(f"/admin/sessions/{session_id}/{outcome}").get_data(as_text=True)
                self.assertIn(str(escape(app_module.SESSION_ACTION_NOT_ALLOWED_ERROR)), html)
                self.assertNotIn('name="reason"', html)
                self.assertEqual(self.act(session_id, outcome).status_code, 400)
        self.assertEqual(self.status(session_id), "cancelled")
        self.assertEqual(self.records(), [])

    def test_a_session_that_has_not_ended_cannot_be_marked(self):
        session_id = self.booked()
        client = self.browser(ADMIN)
        html = client.get(f"/admin/sessions/{session_id}/completed").get_data(as_text=True)
        self.assertIn(str(escape(app_module.SESSION_NOT_ENDED_ERROR)), html)
        self.assertNotIn('name="reason"', html)
        self.assertEqual(self.act(session_id, "no-show").status_code, 400)
        self.assertEqual(self.status(session_id), "upcoming")

    def test_marking_opens_exactly_when_the_session_ends(self):
        session_id = self.booked()
        end = NOW + timedelta(days=2, hours=9)
        self.assertEqual(self.db_value("SELECT end_at FROM sessions WHERE id = ?", (session_id,)), at(days=2, hours=9))
        with patch("app.utc_now", return_value=end - timedelta(seconds=1)):
            self.assertEqual(self.act(session_id, "completed").status_code, 400)
        with patch("app.utc_now", return_value=end):
            self.assertEqual(self.act(session_id, "completed").status_code, 302)

    def test_the_family_dashboard_and_tutor_list_follow_the_admin_mark(self):
        session_id = self.booked()
        later = NOW + timedelta(days=3)
        with patch("app.utc_now", return_value=later):
            # Before: the tutor sees it under To mark.
            self.assertIn(f"/tutor/sessions/{session_id}/mark/completed",
                          self.browser("ada@example.edu").get("/tutor").get_data(as_text=True))
            self.act(session_id, "missed")
            self.assertNotIn(f"/tutor/sessions/{session_id}/mark/",
                             self.browser("ada@example.edu").get("/tutor").get_data(as_text=True))
            self.assertIn("Missed", self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True))

    def test_a_reason_is_required(self):
        session_id = self.past_session()
        response = self.act(session_id, "completed", "  ")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), "Write a short reason first.")
        self.assertEqual(self.status(session_id), "upcoming")


class TestTutorNoShow(AdminSessionsTestCase):

    def test_no_show_marks_missed_and_gives_the_hours_back(self):
        session_id = self.past_session(minutes=90)
        before_left = self.db_value("SELECT minutes_purchased + minutes_adjusted - minutes_used FROM purchases WHERE id = 1")
        response = self.act(session_id, "no-show", "Tutor forgot")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.status(session_id), "missed")
        self.assertEqual(self.adjusted(), 90)
        after_left = self.db_value("SELECT minutes_purchased + minutes_adjusted - minutes_used FROM purchases WHERE id = 1")
        self.assertEqual(after_left - before_left, 90)
        self.assertEqual(self.records(), [
            ("tutor_no_show", 1, None, session_id, None, "Tutor forgot"),
            ("adjust_minutes", 1, 1, session_id, 90, "Tutor forgot"),
        ])

    def test_no_show_works_from_any_mark(self):
        for status in ["completed", "missed"]:
            with self.subTest(status=status):
                session_id = self.past_session(day=10 if status == "completed" else 11, status=status)
                self.assertEqual(self.act(session_id, "no-show").status_code, 302)
                self.assertEqual(self.status(session_id), "missed")
        self.assertEqual(self.adjusted(), 120)

    def test_only_one_no_show_per_session(self):
        session_id = self.past_session()
        self.act(session_id, "no-show")
        response = self.act(session_id, "no-show")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), app_module.NO_SHOW_ALREADY_ERROR)
        self.assertEqual(self.adjusted(), 60)

    def test_switching_after_a_no_show_leaves_the_hours_and_says_so(self):
        session_id = self.past_session()
        self.act(session_id, "no-show")
        html = self.browser(ADMIN).get(f"/admin/sessions/{session_id}/completed").get_data(as_text=True)
        self.assertIn("The hours given back for the tutor no-show stay with the package.", html)
        self.act(session_id, "completed")
        self.assertEqual(self.status(session_id), "completed")
        self.assertEqual(self.adjusted(), 60)

    def test_no_show_on_a_revoked_package_is_refused(self):
        session_id = self.past_session(purchase_id=2)
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        response = self.act(session_id, "no-show")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), str(escape(app_module.NO_SHOW_REVOKED_ERROR)))
        self.assertEqual(self.status(session_id), "upcoming")
        self.assertEqual(self.adjusted(2), 0)


class TestTheDatabaseUpdatesHoldOnTheirOwn(AdminSessionsTestCase):
    """The page checks first, and each UPDATE repeats the rules. These tests feed the page check an old copy of the
    session (as if it changed in the split second between the two), so only the UPDATEs stand guard."""

    def stale(self, **changes):
        real = app_module.admin_session
        return patch("app.admin_session", side_effect=lambda session_id: dict(real(session_id), **changes))

    def test_a_second_refund_is_refused_even_if_the_page_missed_the_first(self):
        session_id = self.past_session()
        self.act(session_id, "no-show")
        with self.stale(has_no_show=0):
            self.assertEqual(self.act(session_id, "no-show").status_code, 400)
        self.assertEqual(self.adjusted(), 60)
        self.assertEqual(len(self.records()), 2)

    def test_a_package_revoked_meanwhile_undoes_the_whole_no_show(self):
        # The session update happens first, then the hours update finds the package revoked. Both are undone.
        session_id = self.past_session(purchase_id=2)
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        with self.stale(purchase_status="active"):
            response = self.act(session_id, "no-show")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), app_module.SESSION_CHANGED_ERROR)
        self.assertEqual(self.status(session_id), "upcoming")
        self.assertEqual(self.adjusted(2), 0)
        self.assertEqual(self.records(), [])

    def test_a_mark_made_meanwhile_wins(self):
        # The page saw it unmarked; the tutor marked it Completed first. Missed must not overwrite that silently.
        session_id = self.past_session(status="completed")
        with self.stale(status="upcoming"):
            self.assertEqual(self.act(session_id, "missed").status_code, 400)
        self.assertEqual(self.status(session_id), "completed")
        self.assertEqual(self.records(), [])

    def test_a_session_that_has_not_ended_is_refused_by_the_update(self):
        session_id = self.booked()
        with self.stale(end_at="2025-01-01T00:00:00Z"):
            self.assertEqual(self.act(session_id, "completed").status_code, 400)
            self.assertEqual(self.act(session_id, "no-show").status_code, 400)
        self.assertEqual(self.status(session_id), "upcoming")
        self.assertEqual(self.adjusted(), 0)

    def test_a_cancelled_session_is_refused_by_the_update(self):
        session_id = self.past_session()
        self.run_sql("UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, "
                     "cancelled_at = '2025-01-01T00:00:00Z' WHERE id = ?", (session_id,))
        with self.stale(status="upcoming"):
            self.assertEqual(self.act(session_id, "no-show").status_code, 400)
        self.assertEqual(self.status(session_id), "cancelled")
        self.assertEqual(self.adjusted(), 0)


class TestLists(AdminSessionsTestCase):

    def test_sessions_to_mark_oldest_first_and_only_unmarked_ended_ones(self):
        newer = self.past_session(day=9)
        older = self.past_session(day=7, student_id=5, purchase_id=3)
        self.past_session(day=8, status="completed")
        self.booked()
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        items = self.items(html, "to-mark")
        self.assertEqual(len(items), 2)
        self.assertIn("Maya Rivera with Ada Lovelace", items[0])
        self.assertIn("Sam Lee with Ada Lovelace", items[1])
        self.assertTrue(items[0].endswith("Completed Missed Tutor no-show"))
        self.assertIn(f'href="/admin/sessions/{older}/no-show"', html)
        self.assertIn(f'href="/admin/sessions/{newer}/completed"', html)

    def test_nothing_to_mark(self):
        self.assertIn("Every ended session is marked.", self.browser(ADMIN).get("/admin").get_data(as_text=True))

    def test_label_while_the_tutor_can_still_mark(self):
        session_id = self.booked()
        end = NOW + timedelta(days=2, hours=9)
        with patch("app.utc_now", return_value=end + timedelta(days=MARK_WINDOW_DAYS) - timedelta(seconds=1)):
            self.assertIn("tutor can still mark it", self.items(self.browser(ADMIN).get("/admin").get_data(as_text=True), "to-mark")[0])
        with patch("app.utc_now", return_value=end + timedelta(days=MARK_WINDOW_DAYS)):
            self.assertNotIn("tutor can still mark it", self.items(self.browser(ADMIN).get("/admin").get_data(as_text=True), "to-mark")[0])
        self.assertTrue(session_id)

    def test_the_list_is_capped(self):
        self.run_sql("UPDATE purchases SET minutes_purchased = 6000 WHERE id = 1")
        for number in range(SESSIONS_TO_MARK_SHOWN + 1):
            # One 15-minute session per hour on January 1 to 3, 2025, so none overlap.
            start = f"2025-01-{1 + number // 24:02d}T{number % 24:02d}:00:00Z"
            self.run_sql(
                "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type) "
                "VALUES (8, 1, 1, 1, ?, 15, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+15 minutes'), 'online')",
                (start, start),
            )
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        self.assertEqual(len(self.items(html, "to-mark")), SESSIONS_TO_MARK_SHOWN)
        self.assertIn(f"Showing the oldest {SESSIONS_TO_MARK_SHOWN}.", html)

    def test_student_page_lists_past_sessions_with_their_fixes(self):
        self.past_session(day=7, status="completed")
        self.past_session(day=8)
        cancelled = self.past_session(day=9)
        self.run_sql("UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, "
                     "cancelled_at = '2025-01-01T00:00:00Z' WHERE id = ?", (cancelled,))
        no_show = self.past_session(day=10)
        self.act(no_show, "no-show")
        self.booked()
        items = self.items(self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True), "past-sessions")
        # Newest first; the cancelled and the not-yet-ended sessions are not listed.
        self.assertEqual(len(items), 3)
        self.assertTrue(items[0].endswith("· Missed · tutor no-show, hours given back Completed"))
        self.assertTrue(items[1].endswith("· Ended Completed Missed Tutor no-show"))
        self.assertTrue(items[2].endswith("· Completed Missed Tutor no-show"))

    def test_history_words(self):
        session_id = self.past_session(day=7)
        self.act(session_id, "completed", "First")
        self.act(session_id, "missed", "Second")
        self.act(session_id, "no-show", "Third")
        items = self.items(self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True), "history")
        when = "Tue, Jan 7, 4:00 PM"
        self.assertTrue(items[0].endswith("Dana Admin added 1 hour to Math (10 hours) for Sam Lee · Third"))
        self.assertTrue(items[1].endswith(f"Dana Admin recorded a tutor no-show for the {when} session with Ada Lovelace, for Sam Lee · Third"))
        self.assertTrue(items[2].endswith(f"Dana Admin changed the {when} session with Ada Lovelace to Missed, for Sam Lee · Second"))
        self.assertTrue(items[3].endswith(f"Dana Admin marked the {when} session with Ada Lovelace as Completed, for Sam Lee · First"))


if __name__ == "__main__":
    unittest.main()
