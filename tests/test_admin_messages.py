# tests/test_admin_messages.py checks the admin message logs (milestone 8, step 5, Budom's decisions):
#   /admin/conversations/<conversation_id>    a reason unlocks one thread, read-only, for ADMIN_READ_ACCESS_MINUTES
# plus the Messages list on /admin/students/<id> and the view_conversation records.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re reads lists and forms out of pages.
import re

# sqlite3 adds a second admin and catches IntegrityError when a database rule refuses a change.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# timedelta moves the test clock; patch moves the frozen clock (app.utc_now).
from datetime import timedelta
from unittest.mock import patch

# escape is the function Jinja uses on page text.
from markupsafe import escape

# The messaging world (tests/test_messaging_pages.py): past sessions let these pairs message each other:
# Sam [1] with Ada [8], Maya [5] with Ada [8] (Paula [4] is Maya's parent), José [7] with Ben [9], and
# Dee [3] (deactivated) with Ada [8]. Rob [10] is Sam's parent. Dana [6] is the admin. NOW is frozen.
from test_booking import NOW
from test_login import FAST_HASH
from test_messaging_pages import MessagingPagesTestCase

import app as app_module
from app import ADMIN_READ_ACCESS_MINUTES, app

ADMIN = "admin@example.edu"


class AdminMessagesTestCase(MessagingPagesTestCase):

    def setUp(self):
        super().setUp()
        # Maya's thread with Ada: one message each from Maya's parent Paula and from Ada.
        self.send(self.browser("paula@example.edu"), 5, 8, "Can Maya move Thursday's session?")
        self.send(self.browser("ada@example.edu"), 5, 8, "Yes, Friday at 4 works.")
        self.thread = self.db_value("SELECT id FROM conversations WHERE student_id = 5 AND tutor_id = 8")

    # --- helpers ---

    def path(self, thread=None):
        return f"/admin/conversations/{thread or self.thread}"

    def unlock(self, reason="Parent reported a concern", client=None, thread=None):
        """Send the reason form like a browser and return the response."""
        client = client or self.browser(ADMIN)
        path = self.path(thread)
        return client.post(path, data={"csrf_token": self.page_token(client, path), "reason": reason})

    def records(self):
        """Every view_conversation record as (admin_id, user_id, conversation_id, reason)."""
        return [tuple(row) for row in self.rows(
            "SELECT admin_id, user_id, conversation_id, reason FROM admin_actions "
            "WHERE action = 'view_conversation' ORDER BY id"
        )]

    def shown(self, html):
        """The message bodies on the admin thread page, in page order."""
        return [body.strip() for body in re.findall(r'<p class="message-body">(.*?)</p>', html, re.S)]


class TestRecordRules(AdminMessagesTestCase):

    SQL = "INSERT INTO admin_actions (admin_id, action, user_id, conversation_id, reason) VALUES (6, ?, ?, ?, 'x')"

    def test_a_read_must_name_a_thread_of_that_student(self):
        self.run_sql(self.SQL, ("view_conversation", 5, self.thread))
        for user_id, thread in [(1, self.thread), (8, self.thread), (5, None), (5, 999)]:
            with self.subTest(user_id=user_id, thread=thread):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, ("view_conversation", user_id, thread))

    def test_no_other_action_names_a_thread(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql(self.SQL, ("hide_tutor", 8, self.thread))


class TestWhoCanUseIt(AdminMessagesTestCase):

    def test_nobody_but_admins_even_people_in_the_thread(self):
        for email in ["paula@example.edu", "ada@example.edu", "sam@example.edu"]:
            client = self.browser(email)
            with self.subTest(email=email):
                self.assertEqual(client.get(self.path()).status_code, 403)
                token = self.page_token(client, "/messages")
                self.assertEqual(client.post(self.path(), data={"csrf_token": token, "reason": "x"}).status_code, 403)
        self.assertEqual(self.records(), [])

    def test_logged_out_visitors_are_sent_to_log_in(self):
        self.assertTrue(app.test_client().get(self.path()).headers["Location"].startswith("/login"))

    def test_unknown_thread_is_404(self):
        client = self.browser(ADMIN)
        for path in ["/admin/conversations/999", "/admin/conversations/99999999999999999999"]:
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)

    def test_missing_csrf_token_records_nothing(self):
        self.assertEqual(self.browser(ADMIN).post(self.path(), data={"reason": "x"}).status_code, 400)
        self.assertEqual(self.records(), [])

    def test_the_form_carries_its_own_csrf_token(self):
        html = self.browser(ADMIN).get(self.path()).get_data(as_text=True)
        form = re.search(rf'<form class="auth-form" method="post" action="{self.path()}".*?</form>', html, re.S)
        self.assertIsNotNone(form)
        self.assertIn('name="csrf_token"', form.group(0))


class TestLockedUntilAReason(AdminMessagesTestCase):

    def test_nothing_from_the_thread_shows_before_a_reason(self):
        html = self.browser(ADMIN).get(self.path()).get_data(as_text=True)
        self.assertIn('name="reason"', html)
        self.assertEqual(self.shown(html), [])
        for text in ["Thursday", "Friday at 4"]:
            with self.subTest(text=text):
                self.assertNotIn(text, html)
        # Only loading the page records nothing.
        self.assertEqual(self.records(), [])

    def test_a_reason_is_required(self):
        for reason in ["", "   ", "a\nb"]:
            with self.subTest(reason=repr(reason)):
                response = self.unlock(reason)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.shown(response.get_data(as_text=True)), [])
        self.assertEqual(self.records(), [])

    def test_a_reason_unlocks_and_is_recorded(self):
        response = self.unlock("Parent reported a concern")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], self.path())
        # user_id is the student, so the record lands in Maya's admin history.
        self.assertEqual(self.records(), [(6, 5, self.thread, "Parent reported a concern")])

    def test_refreshing_records_nothing_more(self):
        client = self.browser(ADMIN)
        self.unlock(client=client)
        for _ in range(3):
            client.get(self.path())
        self.assertEqual(len(self.records()), 1)

    def test_each_unlock_is_recorded(self):
        client = self.browser(ADMIN)
        self.unlock("First look", client=client)
        self.unlock("Second look", client=client)
        self.assertEqual([record[3] for record in self.records()], ["First look", "Second look"])


class TestTheUnlockedThread(AdminMessagesTestCase):

    def opened(self):
        client = self.browser(ADMIN)
        self.unlock(client=client)
        return client.get(self.path()).get_data(as_text=True)

    def test_every_message_oldest_first_with_full_names_and_roles(self):
        html = self.opened()
        self.assertEqual(self.shown(html), [str(escape("Can Maya move Thursday's session?")), "Yes, Friday at 4 works."])
        self.assertEqual(self.senders(html), ["Paula Rivera (parent)", "Ada Lovelace (tutor)"])
        # No emails anywhere in the thread.
        self.assertNotIn("paula@example.edu", html)
        self.assertNotIn("ada@example.edu", html)

    def test_there_is_no_send_form(self):
        html = self.opened()
        self.assertNotIn('name="body"', html)
        self.assertNotIn("<textarea", html)

    def test_a_body_sent_to_the_page_is_never_saved_as_a_message(self):
        client = self.browser(ADMIN)
        token = self.page_token(client, self.path())
        before = self.message_count()
        client.post(self.path(), data={"csrf_token": token, "reason": "Look", "body": "Hello from HSA"})
        self.assertEqual(self.message_count(), before)

    def test_more_than_the_family_page_limit_is_shown(self):
        self.add_messages(5, 8, 5, app_module.MESSAGES_SHOWN + 20, "2030-06-01T00:00:00Z")
        self.assertEqual(len(self.shown(self.opened())), app_module.MESSAGES_SHOWN + 22)

    def test_message_text_is_escaped(self):
        self.send(self.browser("ada@example.edu"), 5, 8, "<script>alert(1)</script>")
        html = self.opened()
        self.assertIn(str(escape("<script>alert(1)</script>")), html)
        self.assertNotIn("<script>alert(1)</script>", html)

    def test_reading_moves_nobodys_read_marker(self):
        before = self.rows("SELECT * FROM conversation_reads ORDER BY conversation_id, user_id")
        maya_nav = self.html("paula@example.edu", "/account")
        self.opened()
        self.assertEqual(self.rows("SELECT * FROM conversation_reads ORDER BY conversation_id, user_id"), before)
        self.assertEqual(self.html("paula@example.edu", "/account").count("Messages ("), maya_nav.count("Messages ("))

    def test_a_deactivated_students_thread_can_still_be_read(self):
        self.run_sql("UPDATE users SET status = 'active' WHERE id = 3")
        self.send(self.browser("dee@example.edu"), 3, 8, "Last question before I leave.")
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 3")
        thread = self.db_value("SELECT id FROM conversations WHERE student_id = 3")
        client = self.browser(ADMIN)
        self.unlock(client=client, thread=thread)
        self.assertEqual(self.shown(client.get(self.path(thread)).get_data(as_text=True)), ["Last question before I leave."])


class TestHowLongAccessLasts(AdminMessagesTestCase):

    def test_open_for_exactly_the_access_window(self):
        client = self.browser(ADMIN)
        self.unlock(client=client)
        end = NOW + timedelta(minutes=ADMIN_READ_ACCESS_MINUTES)
        with patch("app.utc_now", return_value=end - timedelta(seconds=1)):
            self.assertEqual(len(self.shown(client.get(self.path()).get_data(as_text=True))), 2)
        with patch("app.utc_now", return_value=end):
            html = client.get(self.path()).get_data(as_text=True)
            self.assertEqual(self.shown(html), [])
            self.assertIn('name="reason"', html)

    def test_budoms_decision_is_thirty_minutes(self):
        # Written as a plain 30 (not the constant), so changing the window has to be a deliberate decision.
        client = self.browser(ADMIN)
        # The locked page states the window before any reason is given.
        self.assertIn("the thread opens for 30 minutes", client.get(self.path()).get_data(as_text=True))
        self.unlock(client=client)
        with patch("app.utc_now", return_value=NOW + timedelta(minutes=30)):
            self.assertEqual(self.shown(client.get(self.path()).get_data(as_text=True)), [])

    def test_a_new_reason_opens_it_again(self):
        client = self.browser(ADMIN)
        self.unlock("First", client=client)
        later = NOW + timedelta(minutes=ADMIN_READ_ACCESS_MINUTES + 5)
        with patch("app.utc_now", return_value=later):
            self.unlock("Follow-up", client=client)
            self.assertEqual(len(self.shown(client.get(self.path()).get_data(as_text=True))), 2)

    def test_one_thread_unlocked_does_not_open_another(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "Sam's own question.")
        other = self.db_value("SELECT id FROM conversations WHERE student_id = 1")
        client = self.browser(ADMIN)
        self.unlock(client=client)
        self.assertEqual(self.shown(client.get(self.path(other)).get_data(as_text=True)), [])

    def test_another_admins_reason_does_not_open_it(self):
        self.run_sql(
            "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)",
            ("admin", "Omar", "Second", "omar@example.edu", FAST_HASH),
        )
        self.unlock()
        omar = self.browser("omar@example.edu")
        self.assertEqual(self.shown(omar.get(self.path()).get_data(as_text=True)), [])
        self.unlock("Own reason", client=omar)
        self.assertEqual(len(self.shown(omar.get(self.path()).get_data(as_text=True))), 2)


class TestStudentPageAndHistory(AdminMessagesTestCase):

    def items(self, html, list_id):
        match = re.search(rf'<ul class="session-list" id="{list_id}">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in re.findall(r"<li>(.*?)</li>", match.group(1), re.S)]

    def test_the_student_page_lists_threads_without_their_text(self):
        html = self.browser(ADMIN).get("/admin/students/5").get_data(as_text=True)
        items = self.items(html, "threads")
        self.assertEqual(len(items), 1)
        self.assertTrue(items[0].startswith("With Ada Lovelace · 2 messages · last "))
        self.assertIn(f'href="{self.path()}">Read</a>', html)
        self.assertNotIn("Thursday", html)

    def test_a_student_with_no_threads(self):
        self.assertIn("No messages.", self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True))

    def test_reading_shows_in_the_students_history_and_on_the_admin_home(self):
        self.unlock("Parent reported a concern")
        ending = "Dana Admin read the messages with Ada Lovelace, for Maya Rivera · Parent reported a concern"
        student = self.items(self.browser(ADMIN).get("/admin/students/5").get_data(as_text=True), "history")
        self.assertTrue(student[0].endswith(ending))
        home = self.items(self.browser(ADMIN).get("/admin").get_data(as_text=True), "recent-actions")
        self.assertTrue(home[0].endswith(ending))


if __name__ == "__main__":
    unittest.main()
