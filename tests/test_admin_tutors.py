# tests/test_admin_tutors.py checks the tutor admin pages (milestone 8, step 2, Budom's decisions):
#   /admin/tutors                          every tutor, grouped by where they stand
#   /admin/tutors/<tutor_id>/<action>      confirm page with a reason box, then the change
# and the admin_actions table that records every change (schema.sql).
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists and tokens out of pages.
import re

# sqlite3 catches IntegrityError when a database rule refuses a change.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock; patch moves the frozen clock (app.utc_now) and swaps values for one test.
from datetime import timedelta
from unittest.mock import patch

# escape is the function Jinja uses on page text.
from markupsafe import escape

# The booking world: [1] Sam student, [2] Tia tutor (inactive, no profile), [3] Dee student (deactivated),
# [4] Paula parent, [5] Maya student, [6] Dana admin, [7] José student, [8] Ada tutor (approved, public),
# [9] Ben tutor (approved, hidden), [10] Rob parent. Ada's open slots include S1 (2 days 8 hours ahead).
# This file adds [11] Mo, a tutor waiting for approval, and [12] Rex, a rejected tutor. NOW is frozen.
from test_booking import NOW, UTC, BookingTestCase, at
from test_login import FAST_HASH

from app import MAX_ADMIN_REASON_LENGTH, RECENT_ADMIN_ACTIONS_SHOWN, TUTOR_ACTIONS, app

ADMIN = "admin@example.edu"


class AdminTutorsTestCase(BookingTestCase):

    def setUp(self):
        super().setUp()
        con = sqlite3.connect(app.config["DATABASE"])
        add_user = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)"
        con.execute(add_user, ("tutor", "Mo", "Waiting", "mo@example.edu", FAST_HASH))     # 11
        con.execute(add_user, ("tutor", "Rex", "Turned", "rex@example.edu", FAST_HASH))    # 12
        con.execute("INSERT INTO tutor_profiles (user_id) VALUES (11)")
        con.execute("INSERT INTO tutor_profiles (user_id, approval_status) VALUES (12, 'rejected')")
        con.commit()
        con.close()

    # --- helpers ---

    def act(self, tutor_id, action, reason="Checked by HSA", client=None):
        """Load the confirm page like a browser, then send its form with this reason. Returns the response."""
        client = client or self.browser(ADMIN)
        path = f"/admin/tutors/{tutor_id}/{action}"
        token = self.page_token(client, path)
        return client.post(path, data={"csrf_token": token, "reason": reason})

    def profile(self, tutor_id):
        """The tutor's approval_status, searchable, and account status, as one tuple."""
        row = self.rows(
            "SELECT tutor_profiles.approval_status, tutor_profiles.searchable, users.status FROM users "
            "LEFT JOIN tutor_profiles ON tutor_profiles.user_id = users.id WHERE users.id = ?",
            (tutor_id,),
        )[0]
        return (row["approval_status"], row["searchable"], row["status"])

    def records(self):
        """Every admin_actions row as (admin_id, action, user_id, reason, created_at), oldest first."""
        return [tuple(row) for row in self.rows(
            "SELECT admin_id, action, user_id, reason, created_at FROM admin_actions ORDER BY id"
        )]

    def group_names(self, html, code):
        """The names in one group of /admin/tutors, in order."""
        match = re.search(rf'<ul class="session-list" id="tutors-{code}">(.*?)</ul>', html, re.S)
        return re.findall(r"<strong>(.*?)</strong>", match.group(1)) if match else []

    def buttons(self, html, tutor_id):
        """The action buttons shown for one tutor on /admin/tutors, in order."""
        return re.findall(rf'href="/admin/tutors/{tutor_id}/(\w+)"', html)

    def is_public(self, tutor_id):
        """True when the public profile page opens (it uses the same rules as the directory)."""
        return app.test_client().get(f"/tutors/{tutor_id}").status_code == 200


class TestAdminActionsTable(AdminTutorsTestCase):
    """The database rules on admin_actions, tried directly (no pages)."""

    SQL = "INSERT INTO admin_actions (admin_id, action, user_id, reason) VALUES (?, ?, ?, ?)"

    def test_a_valid_record_is_saved(self):
        self.run_sql(self.SQL, (6, "approve_tutor", 11, "Interview passed"))
        self.assertEqual(self.db_value("SELECT count(*) FROM admin_actions"), 1)

    def test_only_admins_can_be_the_actor(self):
        for actor in [1, 4, 8]:
            with self.subTest(actor=actor):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (actor, "approve_tutor", 11, "x"))

    def test_tutor_actions_must_be_about_a_tutor(self):
        for target in [1, 4, 6]:
            with self.subTest(target=target):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (6, "hide_tutor", target, "x"))

    def test_unknown_actions_are_refused(self):
        for action in ["delete_tutor", "APPROVE_TUTOR", "", "approve"]:
            with self.subTest(action=action):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (6, action, 11, "x"))

    def test_reason_rules(self):
        bad = ["", " ", " x", "x ", "a\nb", "a\tb", "a\rb", "a\x00b", "x" * (MAX_ADMIN_REASON_LENGTH + 1), None]
        for reason in bad:
            with self.subTest(reason=repr(reason)[:20]):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (6, "approve_tutor", 11, reason))
        # Exactly the limit is fine.
        self.run_sql(self.SQL, (6, "approve_tutor", 11, "x" * MAX_ADMIN_REASON_LENGTH))

    def test_records_are_never_edited_or_deleted(self):
        self.run_sql(self.SQL, (6, "approve_tutor", 11, "Interview passed"))
        for sql in ["UPDATE admin_actions SET reason = 'changed'", "UPDATE admin_actions SET user_id = 12",
                    "UPDATE admin_actions SET created_at = created_at", "DELETE FROM admin_actions"]:
            with self.subTest(sql=sql):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(sql)
        self.assertEqual(self.records()[0][3], "Interview passed")


class TestWhoCanUseIt(AdminTutorsTestCase):

    PATHS = ["/admin/tutors", "/admin/tutors/11/approve", "/admin/tutors/8/hide", "/admin/tutors/9/deactivate"]

    def test_other_roles_get_403(self):
        for email in ["sam@example.edu", "paula@example.edu", "ada@example.edu"]:
            client = self.browser(email)
            for path in self.PATHS:
                with self.subTest(email=email, path=path):
                    self.assertEqual(client.get(path).status_code, 403)

    def test_other_roles_cannot_post_either(self):
        # A tutor with a valid token from a page of their own still cannot change anything.
        client = self.browser("ada@example.edu")
        token = self.page_token(client, "/tutor")
        response = client.post("/admin/tutors/8/hide", data={"csrf_token": token, "reason": "x"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])

    def test_logged_out_visitors_are_sent_to_log_in(self):
        for path in self.PATHS:
            with self.subTest(path=path):
                response = app.test_client().get(path)
                self.assertEqual(response.status_code, 302)
                self.assertTrue(response.headers["Location"].startswith("/login"))

    def test_unknown_action_or_non_tutor_is_404(self):
        client = self.browser(ADMIN)
        for path in ["/admin/tutors/8/delete", "/admin/tutors/8/APPROVE", "/admin/tutors/1/approve",
                     "/admin/tutors/6/hide", "/admin/tutors/999/hide", "/admin/tutors/99999999999999999999/hide"]:
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)

    def test_missing_csrf_token_changes_nothing(self):
        client = self.browser(ADMIN)
        response = client.post("/admin/tutors/8/hide", data={"reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])


class TestTutorList(AdminTutorsTestCase):

    def test_every_tutor_in_the_right_group(self):
        html = self.browser(ADMIN).get("/admin/tutors").get_data(as_text=True)
        self.assertEqual(self.group_names(html, "pending"), ["Mo Waiting"])
        self.assertEqual(self.group_names(html, "public"), ["Ada Lovelace"])
        self.assertEqual(self.group_names(html, "hidden"), ["Ben Hidden"])
        self.assertEqual(self.group_names(html, "rejected"), ["Rex Turned"])
        self.assertEqual(self.group_names(html, "no_profile"), ["Tia Ng"])
        self.assertEqual(self.group_names(html, "deactivated"), [])
        self.assertIn("<h2>Deactivated (0)</h2>", html)
        # No students, parents, or admins.
        for name in ["Sam Lee", "Paula Rivera", "Dana Admin"]:
            with self.subTest(name=name):
                self.assertNotIn(name, html)

    def test_buttons_match_what_each_tutor_allows(self):
        html = self.browser(ADMIN).get("/admin/tutors").get_data(as_text=True)
        self.assertEqual(self.buttons(html, 11), ["approve", "reject", "deactivate"])
        self.assertEqual(self.buttons(html, 8), ["hide", "deactivate"])
        self.assertEqual(self.buttons(html, 9), ["show", "deactivate"])
        self.assertEqual(self.buttons(html, 12), ["approve", "deactivate"])
        self.assertEqual(self.buttons(html, 2), ["deactivate"])

    def test_deactivated_tutors_offer_reactivate_and_only_actions_that_take_away(self):
        # Hide and Reject still work on a deactivated tutor; Approve, Show, and Deactivate do not.
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id IN (8, 11)")
        html = self.browser(ADMIN).get("/admin/tutors").get_data(as_text=True)
        self.assertEqual(self.group_names(html, "deactivated"), ["Ada Lovelace", "Mo Waiting"])
        self.assertEqual(self.buttons(html, 8), ["hide", "reactivate"])
        self.assertEqual(self.buttons(html, 11), ["reject", "reactivate"])

    def test_inactive_and_sessions_are_labelled(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        html = self.browser(ADMIN).get("/admin/tutors").get_data(as_text=True)
        self.assertIn("Inactive (on a break, not in search)", html)
        self.assertIn("1 session not ended yet", html)

    def test_admin_home_links_here_with_the_waiting_count(self):
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        self.assertIn('href="/admin/tutors">Tutors</a>', html)
        self.assertIn("1 waiting for approval", html)
        # A deactivated applicant is not waiting for anything.
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 11")
        self.assertNotIn("waiting for approval", self.browser(ADMIN).get("/admin").get_data(as_text=True))


class TestApproveAndReject(AdminTutorsTestCase):

    def test_approve_makes_the_tutor_public_and_records_it(self):
        self.assertFalse(self.is_public(11))
        response = self.act(11, "approve", "Interview passed")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/admin/tutors")
        # Budom's decision 2: approving also shows the tutor in search.
        self.assertEqual(self.profile(11), ("approved", 1, "active"))
        self.assertEqual(self.db_value("SELECT approved_at FROM tutor_profiles WHERE user_id = 11"), NOW.strftime(UTC))
        self.assertTrue(self.is_public(11))
        self.assertEqual(self.records(), [(6, "approve_tutor", 11, "Interview passed", NOW.strftime(UTC))])

    def test_the_done_message_is_shown_once(self):
        client = self.browser(ADMIN)
        self.act(11, "approve", client=client)
        html = client.get("/admin/tutors").get_data(as_text=True)
        self.assertIn(str(escape(f"Mo Waiting: {TUTOR_ACTIONS['approve']['done']}")), html)
        self.assertNotIn(TUTOR_ACTIONS["approve"]["done"], client.get("/admin/tutors").get_data(as_text=True))

    def test_a_rejected_tutor_can_still_be_approved(self):
        self.act(12, "approve")
        self.assertEqual(self.profile(12), ("approved", 1, "active"))

    def test_reject(self):
        self.act(11, "reject", "Not enough experience")
        self.assertEqual(self.profile(11), ("rejected", 0, "active"))
        self.assertFalse(self.is_public(11))
        self.assertEqual(self.records()[0][1:4], ("reject_tutor", 11, "Not enough experience"))

    def test_approved_or_rejected_tutors_cannot_be_rejected(self):
        for tutor_id in [8, 9, 12]:
            with self.subTest(tutor_id=tutor_id):
                self.assertEqual(self.act(tutor_id, "reject").status_code, 400)
        self.assertEqual(self.records(), [])

    def test_approved_tutors_cannot_be_approved_again(self):
        before = self.db_value("SELECT approved_at FROM tutor_profiles WHERE user_id = 9")
        self.assertEqual(self.act(9, "approve").status_code, 400)
        # Approving again would also have shown Ben, who is hidden on purpose.
        self.assertEqual(self.profile(9), ("approved", 0, "active"))
        self.assertEqual(self.db_value("SELECT approved_at FROM tutor_profiles WHERE user_id = 9"), before)

    def test_a_deactivated_applicant_cannot_be_approved(self):
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 11")
        self.assertEqual(self.act(11, "approve").status_code, 400)
        self.assertEqual(self.profile(11), ("pending", 0, "deactivated"))

    def test_a_tutor_with_no_profile_cannot_be_approved_or_hidden(self):
        for action in ["approve", "reject", "hide", "show"]:
            with self.subTest(action=action):
                self.assertEqual(self.act(2, action).status_code, 400)
        self.assertEqual(self.records(), [])

    def test_the_confirm_page_explains_and_hides_the_form_when_not_allowed(self):
        client = self.browser(ADMIN)
        html = client.get("/admin/tutors/11/approve").get_data(as_text=True)
        self.assertIn(TUTOR_ACTIONS["approve"]["explain"], html)
        self.assertIn('name="reason"', html)
        html = client.get("/admin/tutors/8/approve").get_data(as_text=True)
        self.assertIn(str(escape("This can't be done to this tutor right now.")), html)
        self.assertNotIn('name="reason"', html)


class TestHideAndShow(AdminTutorsTestCase):

    def test_hide_takes_the_tutor_out_of_search_and_keeps_bookings(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.act(8, "hide", "Asked for a pause")
        self.assertEqual(self.profile(8), ("approved", 0, "active"))
        self.assertFalse(self.is_public(8))
        self.assertEqual(self.sessions()[0]["status"], "upcoming")
        # Hidden tutors cannot be booked any more.
        self.assertEqual(self.browser("sam@example.edu").get(self.form_path(1, "S2")).status_code, 404)

    def test_show(self):
        self.act(9, "show")
        self.assertEqual(self.profile(9), ("approved", 1, "active"))
        self.assertTrue(self.is_public(9))
        self.assertEqual(self.records()[0][1], "show_tutor")

    def test_hide_and_show_only_from_the_other_state(self):
        self.assertEqual(self.act(9, "hide").status_code, 400)
        self.assertEqual(self.act(8, "show").status_code, 400)
        # A waiting applicant cannot be shown: the database also forbids it (searchable needs approved).
        self.assertEqual(self.act(11, "show").status_code, 400)
        self.assertEqual(self.records(), [])

    def test_a_deactivated_tutor_can_be_hidden_but_not_shown(self):
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id IN (8, 9)")
        self.assertEqual(self.act(9, "show").status_code, 400)
        self.assertEqual(self.act(8, "hide").status_code, 302)
        self.assertEqual(self.profile(8), ("approved", 0, "deactivated"))


class TestDeactivate(AdminTutorsTestCase):

    def test_deactivate_logs_the_tutor_out_and_blocks_login(self):
        ben = self.browser("ben@example.edu")
        self.assertEqual(ben.get("/tutor").status_code, 200)
        self.act(9, "deactivate", "Left HSA")
        self.assertEqual(self.profile(9), ("approved", 0, "deactivated"))
        # The next click finds the account deactivated and sends the tutor to log in.
        self.assertEqual(ben.get("/tutor").status_code, 302)
        self.assertNotEqual(self.login("ben@example.edu", client=app.test_client()).status_code, 302)
        self.assertEqual(self.records()[0][1:4], ("deactivate_tutor", 9, "Left HSA"))

    def test_a_public_tutor_leaves_search_when_deactivated(self):
        self.act(8, "deactivate")
        self.assertFalse(self.is_public(8))

    def test_sessions_that_have_not_ended_block_it(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        client = self.browser(ADMIN)
        html = client.get("/admin/tutors/8/deactivate").get_data(as_text=True)
        self.assertIn("This tutor has sessions that have not ended yet.", html)
        self.assertNotIn('name="reason"', html)
        # The session is listed with a link to its page, where an admin can cancel it.
        session_id = self.sessions()[0]["id"]
        self.assertIn(f'href="/students/1/sessions/{session_id}"', html)
        # Sending the form anyway (from an older page) changes nothing.
        token = self.page_token(client, "/admin/tutors/11/approve")
        response = client.post("/admin/tutors/8/deactivate", data={"csrf_token": token, "reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])

    def test_a_cancelled_session_does_not_block_it(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.run_sql("UPDATE sessions SET status = 'cancelled', cancelled_by = 'admin', cancelled_by_user = 6, cancelled_at = ?",
                     (NOW.strftime(UTC),))
        self.assertEqual(self.act(8, "deactivate").status_code, 302)

    def test_the_block_ends_exactly_when_the_session_ends(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        end = self.sessions()[0]["end_at"]
        one_second_before = (NOW + timedelta(days=2, hours=9) - timedelta(seconds=1))
        self.assertEqual(end, at(days=2, hours=9))
        with patch("app.utc_now", return_value=one_second_before):
            self.assertEqual(self.act(8, "deactivate").status_code, 400)
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=9)):
            self.assertEqual(self.act(8, "deactivate").status_code, 302)
        self.assertEqual(self.profile(8)[2], "deactivated")

    def test_a_booking_made_while_the_page_was_open_still_blocks_it(self):
        # The confirm page loads with no sessions, then a family books, then the admin sends the form.
        client = self.browser(ADMIN)
        token = self.page_token(client, "/admin/tutors/8/deactivate")
        self.book(self.browser("sam@example.edu"), 1, "S1")
        response = client.post("/admin/tutors/8/deactivate", data={"csrf_token": token, "reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.profile(8)[2], "active")
        self.assertEqual(self.records(), [])

    def test_reactivate(self):
        self.act(9, "deactivate")
        self.act(9, "reactivate", "Back for the spring")
        # Approval and the search setting are unchanged; the account works again.
        self.assertEqual(self.profile(9), ("approved", 0, "active"))
        self.assertEqual(self.login("ben@example.edu", client=app.test_client()).status_code, 302)
        self.assertEqual([record[1] for record in self.records()], ["deactivate_tutor", "reactivate_tutor"])

    def test_only_deactivated_tutors_can_be_reactivated(self):
        for tutor_id in [8, 9, 11, 2]:
            with self.subTest(tutor_id=tutor_id):
                self.assertEqual(self.act(tutor_id, "reactivate").status_code, 400)
        self.assertEqual(self.act(9, "deactivate").status_code, 302)
        self.assertEqual(self.act(9, "deactivate").status_code, 400)

    def test_an_inactive_tutor_with_no_profile_can_be_deactivated(self):
        self.assertEqual(self.act(2, "deactivate").status_code, 302)
        self.assertEqual(self.profile(2), (None, None, "deactivated"))


class TestReason(AdminTutorsTestCase):

    def test_empty_or_blank_reason_is_refused(self):
        for reason in ["", "   ", "\n\t"]:
            with self.subTest(reason=repr(reason)):
                response = self.act(8, "hide", reason)
                self.assertEqual(response.status_code, 400)
                self.assertIn("Write a short reason first.", response.get_data(as_text=True))
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])

    def test_missing_reason_field_is_refused(self):
        client = self.browser(ADMIN)
        token = self.page_token(client, "/admin/tutors/8/hide")
        self.assertEqual(client.post("/admin/tutors/8/hide", data={"csrf_token": token}).status_code, 400)
        self.assertEqual(self.records(), [])

    def test_length_limit_to_the_character(self):
        too_long = self.act(8, "hide", "x" * (MAX_ADMIN_REASON_LENGTH + 1))
        self.assertEqual(too_long.status_code, 400)
        self.assertIn(f"at most {MAX_ADMIN_REASON_LENGTH} characters", too_long.get_data(as_text=True))
        self.assertEqual(self.act(8, "hide", "x" * MAX_ADMIN_REASON_LENGTH).status_code, 302)

    def test_spaces_around_the_reason_are_trimmed_but_count_after_trimming(self):
        self.act(8, "hide", "   " + "x" * MAX_ADMIN_REASON_LENGTH + "   ")
        self.assertEqual(self.records()[0][3], "x" * MAX_ADMIN_REASON_LENGTH)

    def test_line_breaks_and_control_characters_are_refused(self):
        for reason in ["a\nb", "a\r\nb", "a\tb", "a\x00b", "a\x1bb"]:
            with self.subTest(reason=repr(reason)):
                response = self.act(8, "hide", reason)
                self.assertEqual(response.status_code, 400)
                self.assertIn("Write the reason as one line of plain text.", response.get_data(as_text=True))
        self.assertEqual(self.records(), [])

    def test_the_typed_reason_is_kept_after_a_mistake(self):
        response = self.act(8, "hide", "Paused\tfor now")
        self.assertIn('value="Paused\tfor now"', response.get_data(as_text=True))

    def test_reasons_are_escaped_everywhere(self):
        reason = '<script>alert("x")</script>'
        self.act(8, "hide", reason)
        self.assertEqual(self.records()[0][3], reason)
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        self.assertIn(str(escape(reason)), html)
        self.assertNotIn(reason, html)

    def test_injection_attempts_are_stored_as_plain_text(self):
        reason = "x'); DELETE FROM admin_actions; --"
        self.act(8, "hide", reason)
        self.assertEqual(self.records()[0][3], reason)


class TestOnlyOnce(AdminTutorsTestCase):

    def test_a_double_click_changes_and_records_once(self):
        client = self.browser(ADMIN)
        token = self.page_token(client, "/admin/tutors/11/approve")
        first = client.post("/admin/tutors/11/approve", data={"csrf_token": token, "reason": "ok"})
        second = client.post("/admin/tutors/11/approve", data={"csrf_token": token, "reason": "ok"})
        self.assertEqual((first.status_code, second.status_code), (302, 400))
        self.assertEqual(len(self.records()), 1)

    def test_a_change_made_elsewhere_first_wins(self):
        # The confirm page loads, then another admin rejects Mo, then this page's Approve is sent.
        client = self.browser(ADMIN)
        token = self.page_token(client, "/admin/tutors/11/approve")
        self.run_sql("UPDATE tutor_profiles SET approval_status = 'rejected' WHERE user_id = 11")
        self.run_sql("UPDATE tutor_profiles SET approval_status = 'approved', approved_at = ? WHERE user_id = 11",
                     (NOW.strftime(UTC),))
        response = client.post("/admin/tutors/11/approve", data={"csrf_token": token, "reason": "ok"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.records(), [])

    def test_the_change_is_undone_if_the_record_cannot_be_saved(self):
        # The record and the change are one transaction. An action code the database refuses makes the record
        # fail, and the hide must be undone with it.
        # PROPAGATE_EXCEPTIONS makes the error reach the test instead of becoming a 500 page. patch.dict puts the
        # setting back exactly as it was afterwards, so later test files are not affected.
        with patch.dict(app.config, PROPAGATE_EXCEPTIONS=True), \
                patch.dict(TUTOR_ACTIONS["hide"], code="not_a_real_code"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.act(8, "hide")
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])


class TestTheDatabaseUpdateHoldsOnItsOwn(AdminTutorsTestCase):
    """Each change is guarded twice: tutor_action_allowed checks first, and the UPDATE repeats the rules.

    These tests switch the first check off (as if the tutor changed in the split second between the two), so each
    UPDATE must refuse on its own, and no record may be written for a change that did not happen.
    """

    def forced(self, tutor_id, action):
        with patch("app.tutor_action_allowed", return_value=True):
            return self.act(tutor_id, action)

    def test_approve_refuses_an_approved_tutor(self):
        # Ben is approved and hidden. A second approve would show him.
        self.assertEqual(self.forced(9, "approve").status_code, 400)
        self.assertEqual(self.profile(9), ("approved", 0, "active"))
        self.assertEqual(self.records(), [])

    def test_approve_and_show_refuse_a_deactivated_tutor(self):
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id IN (9, 11)")
        self.assertEqual(self.forced(11, "approve").status_code, 400)
        self.assertEqual(self.forced(9, "show").status_code, 400)
        self.assertEqual(self.profile(11), ("pending", 0, "deactivated"))
        self.assertEqual(self.profile(9), ("approved", 0, "deactivated"))
        self.assertEqual(self.records(), [])

    def test_reject_hide_show_reactivate_refuse_the_wrong_state(self):
        for tutor_id, action in [(8, "reject"), (12, "reject"), (9, "hide"), (8, "show"), (8, "reactivate")]:
            with self.subTest(tutor_id=tutor_id, action=action):
                self.assertEqual(self.forced(tutor_id, action).status_code, 400)
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.profile(12), ("rejected", 0, "active"))
        self.assertEqual(self.records(), [])

    def test_deactivate_refuses_while_a_session_has_not_ended(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.assertEqual(self.forced(8, "deactivate").status_code, 400)
        self.assertEqual(self.profile(8), ("approved", 1, "active"))
        self.assertEqual(self.records(), [])

    def test_deactivate_refuses_an_already_deactivated_tutor(self):
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 9")
        self.assertEqual(self.forced(9, "deactivate").status_code, 400)
        self.assertEqual(self.records(), [])


class TestTheFormItself(AdminTutorsTestCase):

    def test_the_reason_form_carries_its_own_csrf_token(self):
        # The nav's Log out form has a token too, so this reads the token from inside the reason form only.
        html = self.browser(ADMIN).get("/admin/tutors/8/hide").get_data(as_text=True)
        form = re.search(r'<form class="auth-form" method="post" action="/admin/tutors/8/hide".*?</form>', html, re.S)
        self.assertIsNotNone(form)
        self.assertIn('name="csrf_token"', form.group(0))
        self.assertIn('name="reason"', form.group(0))


class TestRecentActions(AdminTutorsTestCase):

    def recent(self):
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        match = re.search(r'<ul class="session-list" id="recent-actions">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in re.findall(r"<li>(.*?)</li>", match.group(1), re.S)]

    def test_empty_at_first(self):
        self.assertEqual(self.recent(), [])
        self.assertIn("No admin actions yet.", self.browser(ADMIN).get("/admin").get_data(as_text=True))

    def test_newest_first_with_names_and_reasons(self):
        self.act(11, "approve", "Interview passed")
        self.act(9, "deactivate", "Left HSA")
        items = self.recent()
        self.assertEqual(len(items), 2)
        self.assertTrue(items[0].endswith("Dana Admin deactivated tutor Ben Hidden · Left HSA"))
        self.assertTrue(items[1].endswith("Dana Admin approved tutor Mo Waiting · Interview passed"))

    def test_only_the_newest_ones_are_shown(self):
        for number in range(RECENT_ADMIN_ACTIONS_SHOWN + 1):
            self.run_sql(
                "INSERT INTO admin_actions (admin_id, action, user_id, reason) VALUES (6, 'hide_tutor', 8, ?)",
                (f"reason {number:02d}",),
            )
        items = self.recent()
        self.assertEqual(len(items), RECENT_ADMIN_ACTIONS_SHOWN)
        self.assertTrue(items[0].endswith(f"reason {RECENT_ADMIN_ACTIONS_SHOWN:02d}"))
        self.assertNotIn("reason 00", " ".join(items))


if __name__ == "__main__":
    unittest.main()
