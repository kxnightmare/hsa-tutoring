# tests/test_messaging_pages.py checks the messaging pages (milestone 9, Marcus's decisions):
#   /messages                              the inbox
#   /messages/<student_id>/<tutor_id>      one conversation, and sending a message
#
# Run every test from the project folder with:
#   venv/bin/python -m unittest discover tests

import re
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

# The booking world (see BookingTestCase and LoginTestCase): Sam [1] (Rob [10] is his parent), Tia [2] inactive
# tutor with no profile, Dee [3] deactivated student, Paula [4] parent of Maya [5] (no login) and José [7],
# Dana [6] admin, Ada [8] public tutor (package 1), Ben [9] hidden tutor (package 2).
# Purchases: [1] Sam, [3] Maya (package 1), [4] José (package 2). NOW is frozen (2030-06-03 12:00 UTC).
from test_booking import NOW, at
from test_dashboard import DashboardTestCase

from app import (
    MAX_MESSAGE_LENGTH, MAX_MESSAGES_PER_HOUR, MESSAGE_EMPTY_ERROR, MESSAGE_LIMIT_ERROR, MESSAGE_NOT_SENT_ERROR,
    MESSAGE_TOO_LONG_ERROR, MESSAGES_SHOWN, PREVIEW_LENGTH, app, message_preview,
)


class MessagingPagesTestCase(DashboardTestCase):
    """Adds past completed sessions, so these pairs may message each other:
    Sam [1] with Ada [8], Maya [5] with Ada [8], José [7] with Ben [9], and Dee [3] (deactivated) with Ada [8].
    Nobody has a session with Tia, and Sam has none with Ben."""

    def setUp(self):
        super().setUp()
        self.run_sql("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (3, 1, 600)")  # [5] Dee
        self.add_session(at(days=-3), student_id=1, purchase_id=1)
        self.add_session(at(days=-3, hours=2), student_id=5, purchase_id=3)
        self.add_session(at(days=-3), student_id=7, purchase_id=4, tutor_id=9)
        # Dee's session happened while her account was active; it was deactivated afterwards.
        self.run_sql("UPDATE users SET status = 'active' WHERE id = 3")
        self.add_session(at(days=-4), student_id=3, purchase_id=5)
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 3")

    def send(self, client, student_id, tutor_id, body):
        """Send a message through the real form (with a real CSRF token) and return the response."""
        path = f"/messages/{student_id}/{tutor_id}"
        return client.post(path, data={"csrf_token": self.page_token(client, path), "body": body})

    def page(self, email, path):
        return self.browser(email).get(path)

    def html(self, email, path):
        return self.page(email, path).get_data(as_text=True)

    def message_count(self):
        return self.db_value("SELECT count(*) FROM messages")

    def thread_count(self):
        return self.db_value("SELECT count(*) FROM conversations")

    def senders(self, html):
        """The sender label of each message on a conversation page, in page order."""
        return re.findall(r'<p class="message-meta"><strong>(.*?)</strong>', html)

    def add_messages(self, student_id, tutor_id, sender_id, count, start):
        """Add many messages straight to the database (one a minute from `start`), making the thread if needed."""
        self.run_sql(
            "INSERT OR IGNORE INTO conversations (student_id, tutor_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (student_id, tutor_id, start, start),
        )
        thread = self.db_value("SELECT id FROM conversations WHERE student_id = ? AND tutor_id = ?", (student_id, tutor_id))
        for n in range(count):
            when = self.shift(start, minutes=n)
            self.run_sql(
                "INSERT INTO messages (conversation_id, sender_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (thread, sender_id, f"Message number {n}.", when, when),
            )

    def shift(self, utc_text, **offset):
        """A UTC time text moved by an offset."""
        moved = datetime.strptime(utc_text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc) + timedelta(**offset)
        return moved.strftime("%Y-%m-%dT%H:%M:%SZ")


class TestWhoCanOpenThePages(MessagingPagesTestCase):

    def test_inbox_is_for_students_parents_and_tutors(self):
        for email in ["sam@example.edu", "paula@example.edu", "ada@example.edu", "tia@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.page(email, "/messages").status_code, 200)
        self.assertEqual(self.page("admin@example.edu", "/messages").status_code, 403)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        for path in ["/messages", "/messages/1/8"]:
            with self.subTest(path=path):
                response = app.test_client().get(path)
                self.assertEqual(response.status_code, 302)
                self.assertIn("/login", response.headers["Location"])

    def test_nav_link_for_students_parents_and_tutors_only(self):
        for email, shown in [("sam@example.edu", True), ("paula@example.edu", True), ("ada@example.edu", True),
                             ("admin@example.edu", False)]:
            with self.subTest(email=email):
                self.assertEqual('href="/messages"' in self.html(email, "/tutors"), shown)
        self.assertNotIn('href="/messages"', app.test_client().get("/tutors").get_data(as_text=True))

    def test_who_can_open_which_conversation(self):
        allowed = [
            ("sam@example.edu", "/messages/1/8"),     # the student
            ("rob@example.edu", "/messages/1/8"),     # the student's parent
            ("ada@example.edu", "/messages/1/8"),     # the tutor
            ("paula@example.edu", "/messages/5/8"),   # a parent, for one child
            ("paula@example.edu", "/messages/7/9"),   # the same parent, for another child with another tutor
            ("ben@example.edu", "/messages/7/9"),     # a hidden tutor still talks to students they have taught
        ]
        refused = [
            ("sam@example.edu", "/messages/5/8"),     # another student's thread
            ("sam@example.edu", "/messages/1/9"),     # a tutor Sam never booked
            ("paula@example.edu", "/messages/1/8"),   # a child who is not hers
            ("rob@example.edu", "/messages/5/8"),
            ("ada@example.edu", "/messages/7/9"),     # another tutor's student
            ("ben@example.edu", "/messages/1/8"),
            ("tia@example.edu", "/messages/1/2"),     # no sessions, no profile
            ("sam@example.edu", "/messages/1/1"),     # nonsense pairs
            ("sam@example.edu", "/messages/999/8"),
            ("sam@example.edu", f"/messages/1/{2**63}"),
        ]
        for email, path in allowed:
            with self.subTest(email=email, path=path):
                self.assertEqual(self.page(email, path).status_code, 200)
        for email, path in refused:
            with self.subTest(email=email, path=path):
                self.assertEqual(self.page(email, path).status_code, 404)
        self.assertEqual(self.page("admin@example.edu", "/messages/1/8").status_code, 403)

    def test_deactivated_student_is_out_of_reach(self):
        # Dee has a session with Ada, but her account was deactivated.
        self.assertEqual(self.page("ada@example.edu", "/messages/3/8").status_code, 404)
        self.assertNotIn("Dee", self.html("ada@example.edu", "/messages"))

    def test_parent_loses_access_when_the_link_ends(self):
        self.assertEqual(self.page("paula@example.edu", "/messages/7/9").status_code, 200)
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 7")
        self.assertEqual(self.page("paula@example.edu", "/messages/7/9").status_code, 404)
        self.assertNotIn("José", self.html("paula@example.edu", "/messages"))

    def test_a_cancelled_booking_is_enough(self):
        # Decided for milestone 9: any booking opens messaging, even one that was cancelled.
        self.assertEqual(self.page("sam@example.edu", "/messages/1/9").status_code, 404)
        self.run_sql("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (1, 2, 300)")  # [6]
        self.add_cancelled_session(at(days=-1), side="student", user_id=1, purchase_id=6, tutor_id=9)
        self.assertEqual(self.page("sam@example.edu", "/messages/1/9").status_code, 200)

    def test_posting_to_a_pair_that_is_not_allowed_saves_nothing(self):
        client = self.browser("sam@example.edu")
        token = self.page_token(client, "/messages/1/8")
        response = client.post("/messages/5/8", data={"csrf_token": token, "body": "Hello"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.message_count(), 0)

    def test_without_a_csrf_token_nothing_is_saved(self):
        response = self.browser("sam@example.edu").post("/messages/1/8", data={"body": "Hello"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.message_count(), 0)


class TestSending(MessagingPagesTestCase):

    def test_first_message_starts_the_thread(self):
        response = self.send(self.browser("sam@example.edu"), 1, 8, "Hi Ada, quick question about homework.")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/messages/1/8#latest")
        self.assertEqual(self.thread_count(), 1)
        row = self.rows("SELECT sender_id, body, created_at FROM messages")[0]
        self.assertEqual((row["sender_id"], row["body"], row["created_at"]), (1, "Hi Ada, quick question about homework.", at()))

    def test_later_messages_use_the_same_thread(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "One")
        self.send(self.browser("ada@example.edu"), 1, 8, "Two")
        self.send(self.browser("rob@example.edu"), 1, 8, "Three")
        self.assertEqual(self.thread_count(), 1)
        self.assertEqual(self.message_count(), 3)

    def test_everyone_in_the_thread_sees_the_same_messages_with_the_right_names(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "From Sam")
        self.send(self.browser("rob@example.edu"), 1, 8, "From Rob")
        self.send(self.browser("ada@example.edu"), 1, 8, "From Ada")
        # The reader's own messages say "Me". The tutor appears by public name (first name and last initial).
        # A parent appears with "(parent)", which is Marcus's decision.
        self.assertEqual(self.senders(self.html("sam@example.edu", "/messages/1/8")), ["Me", "Rob Lee (parent)", "Ada L"])
        self.assertEqual(self.senders(self.html("rob@example.edu", "/messages/1/8")), ["Sam Lee", "Me", "Ada L"])
        self.assertEqual(self.senders(self.html("ada@example.edu", "/messages/1/8")), ["Sam Lee", "Rob Lee (parent)", "Me"])

    def test_tutor_display_name_is_used_when_set(self):
        self.run_sql("UPDATE tutor_profiles SET display_name = 'Ms. Ada' WHERE user_id = 8")
        self.send(self.browser("ada@example.edu"), 1, 8, "Hello")
        self.assertEqual(self.senders(self.html("sam@example.edu", "/messages/1/8")), ["Ms. Ada"])

    def test_empty_messages_are_refused(self):
        for body in ["", "   ", "\r\n\r\n", "\t"]:
            with self.subTest(body=repr(body)):
                response = self.send(self.browser("sam@example.edu"), 1, 8, body)
                self.assertEqual(response.status_code, 400)
                self.assertIn(MESSAGE_EMPTY_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.message_count(), 0)
        self.assertEqual(self.thread_count(), 0)

    def test_length_limit(self):
        too_long = "x" * (MAX_MESSAGE_LENGTH + 1)
        response = self.send(self.browser("sam@example.edu"), 1, 8, too_long)
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn(MESSAGE_TOO_LONG_ERROR, html)
        self.assertIn(too_long, html)  # put back in the box, so nothing typed is lost
        self.assertEqual(self.message_count(), 0)
        self.assertEqual(self.send(self.browser("sam@example.edu"), 1, 8, "x" * MAX_MESSAGE_LENGTH).status_code, 302)

    def test_spaces_at_the_ends_are_trimmed_and_line_breaks_kept(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "  \r\nLine one\r\nLine two\rLine three\n  ")
        self.assertEqual(self.db_value("SELECT body FROM messages"), "Line one\nLine two\nLine three")

    def test_line_breaks_alone_do_not_count_toward_length_twice(self):
        # Browsers send each line break as two characters (\r\n). Stored as one, so a message that fits still fits.
        body = "\r\n".join(["x" * 9] * 200)  # 200 lines of 9 = 1800 letters + 199 breaks = 1999 characters stored
        self.assertEqual(self.send(self.browser("sam@example.edu"), 1, 8, body).status_code, 302)

    def test_html_is_shown_as_plain_text(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "<script>alert(1)</script> <b>bold</b>")
        html = self.html("ada@example.edu", "/messages/1/8")
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt; &lt;b&gt;bold&lt;/b&gt;", html)
        inbox = self.html("ada@example.edu", "/messages")
        self.assertNotIn("<script>alert", inbox)

    def test_null_byte_is_refused(self):
        response = self.send(self.browser("sam@example.edu"), 1, 8, "Hi\x00there")
        self.assertEqual(response.status_code, 400)
        self.assertIn(MESSAGE_NOT_SENT_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.message_count(), 0)

    def test_refresh_after_sending_does_not_send_again(self):
        client = self.browser("sam@example.edu")
        response = self.send(client, 1, 8, "Once")
        client.get(response.headers["Location"])
        client.get(response.headers["Location"])
        self.assertEqual(self.message_count(), 1)

    def test_database_refusal_saves_nothing_and_says_so(self):
        # If the page check ever let an outsider through, the database still refuses, and the half-made thread is
        # undone too. message_pairs is replaced so Paula (not Sam's parent) reaches the save step for Sam's thread.
        pair = self.rows(
            "SELECT 1 AS student_id, 8 AS tutor_id, 'Sam' AS student_first, 'Lee' AS student_last, "
            "'Ada L' AS tutor_name, NULL AS conversation_id, 0 AS has_new"
        )
        with patch("app.message_pairs", return_value=pair):
            response = self.send(self.browser("paula@example.edu"), 1, 8, "Not my child")
        self.assertEqual(response.status_code, 400)
        self.assertIn(MESSAGE_NOT_SENT_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.message_count(), 0)
        self.assertEqual(self.thread_count(), 0)


class TestSendLimit(MessagingPagesTestCase):

    def test_the_limit_stops_the_next_message(self):
        self.add_messages(1, 8, 1, MAX_MESSAGES_PER_HOUR, at(minutes=-50))
        response = self.send(self.browser("sam@example.edu"), 1, 8, "One too many")
        self.assertEqual(response.status_code, 429)
        html = response.get_data(as_text=True)
        self.assertIn(MESSAGE_LIMIT_ERROR, html)
        self.assertIn("One too many", html)  # kept in the box
        self.assertEqual(self.message_count(), MAX_MESSAGES_PER_HOUR)

    def test_one_under_the_limit_still_sends(self):
        self.add_messages(1, 8, 1, MAX_MESSAGES_PER_HOUR - 1, at(minutes=-50))
        self.assertEqual(self.send(self.browser("sam@example.edu"), 1, 8, "Last one").status_code, 302)

    def test_older_messages_do_not_count(self):
        # The window is the last hour: messages sent 61 minutes ago or earlier are free again.
        self.add_messages(1, 8, 1, MAX_MESSAGES_PER_HOUR, at(minutes=-61 - MAX_MESSAGES_PER_HOUR))
        self.assertEqual(self.send(self.browser("sam@example.edu"), 1, 8, "Fine").status_code, 302)

    def test_the_limit_counts_every_thread_and_only_the_sender(self):
        # Paula's 30 messages in Maya's thread also block her in José's thread, but not Ben or Ada.
        # José's thread is started first (3 hours ago, by Ben), so the two threads have different ids.
        self.add_messages(7, 9, 9, 1, at(hours=-3))
        self.add_messages(5, 8, 4, MAX_MESSAGES_PER_HOUR, at(minutes=-30))
        self.assertEqual(self.send(self.browser("paula@example.edu"), 7, 9, "Other thread").status_code, 429)
        self.assertEqual(self.send(self.browser("ada@example.edu"), 5, 8, "Tutor reply").status_code, 302)


class TestConversationPage(MessagingPagesTestCase):

    def test_empty_thread_invites_the_first_message(self):
        html = self.html("sam@example.edu", "/messages/1/8")
        self.assertIn("No messages yet. Write the first one below.", html)
        self.assertIn('name="body"', html)

    def test_shows_the_latest_messages_oldest_first(self):
        self.add_messages(1, 8, 1, MESSAGES_SHOWN + 5, at(days=-2))
        html = self.html("ada@example.edu", "/messages/1/8")
        bodies = re.findall(r'<p class="message-body">(.*?)</p>', html)
        self.assertEqual(len(bodies), MESSAGES_SHOWN)
        self.assertEqual(bodies[0], "Message number 5.")
        self.assertEqual(bodies[-1], f"Message number {MESSAGES_SHOWN + 4}.")
        self.assertIn(f"Showing the latest {MESSAGES_SHOWN} messages.", html)

    def test_no_older_note_at_exactly_the_limit(self):
        self.add_messages(1, 8, 1, MESSAGES_SHOWN, at(days=-2))
        html = self.html("ada@example.edu", "/messages/1/8")
        self.assertEqual(len(re.findall(r'<p class="message-body">', html)), MESSAGES_SHOWN)
        self.assertNotIn("Showing the latest", html)

    def test_the_newest_message_is_the_jump_target(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "First")
        self.send(self.browser("ada@example.edu"), 1, 8, "Second")
        html = self.html("sam@example.edu", "/messages/1/8")
        self.assertEqual(html.count('id="latest"'), 1)
        self.assertLess(html.index("First"), html.index('id="latest"'))
        self.assertLess(html.index('id="latest"'), html.index("Second"))

    def test_heading_names_the_other_side(self):
        self.assertIn("<h1>Sam Lee</h1>", self.html("ada@example.edu", "/messages/1/8"))
        self.assertIn("<h1>Ada L</h1>", self.html("sam@example.edu", "/messages/1/8"))
        parent_view = self.html("paula@example.edu", "/messages/5/8")
        self.assertIn("<h1>Ada L</h1>", parent_view)
        self.assertIn("About Maya.", parent_view)

    def test_no_emails_anywhere(self):
        self.send(self.browser("rob@example.edu"), 1, 8, "Hello")
        for email in ["sam@example.edu", "rob@example.edu", "ada@example.edu"]:
            for path in ["/messages", "/messages/1/8"]:
                with self.subTest(email=email, path=path):
                    html = self.html(email, path)
                    for address in ["sam@example.edu", "rob@example.edu", "ada@example.edu"]:
                        self.assertNotIn(address, html)


class TestInbox(MessagingPagesTestCase):

    def thread_rows(self, html):
        """The text of each thread in the inbox, tags removed and spaces squeezed."""
        found = re.search(r'<ul class="thread-list">(.*?)</ul>', html, re.S)
        if found is None:
            return []
        items = re.findall(r"<li>(.*?)</li>", found.group(1), re.S)
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in items]

    def test_pairs_without_a_thread_are_offered(self):
        html = self.html("paula@example.edu", "/messages")
        self.assertIn("No messages yet.", html)
        self.assertIn("Start a conversation", html)
        self.assertIn('href="/messages/5/8"', html)
        self.assertIn('href="/messages/7/9"', html)
        self.assertIn("for Maya", html)
        self.assertIn("for José", html)

    def test_a_started_thread_moves_up(self):
        self.send(self.browser("paula@example.edu"), 5, 8, "Hello Ada")
        html = self.html("paula@example.edu", "/messages")
        rows = self.thread_rows(html)
        self.assertEqual(len(rows), 1)
        self.assertIn("Ada L", rows[0])
        self.assertIn("for Maya", rows[0])
        self.assertIn("Hello Ada", rows[0])
        # Maya's pair is no longer in the start list, José's still is.
        start = html.split("Start a conversation", 1)[1]
        self.assertNotIn('href="/messages/5/8"', start)
        self.assertIn('href="/messages/7/9"', start)

    def test_newest_thread_first(self):
        with patch("app.utc_now", return_value=NOW - timedelta(hours=2)):
            self.send(self.browser("paula@example.edu"), 7, 9, "Older thread")
        with patch("app.utc_now", return_value=NOW - timedelta(hours=1)):
            self.send(self.browser("paula@example.edu"), 5, 8, "Newer thread")
        rows = self.thread_rows(self.html("paula@example.edu", "/messages"))
        self.assertIn("Newer thread", rows[0])
        self.assertIn("Older thread", rows[1])
        # A reply in the older thread brings it back to the top.
        self.send(self.browser("ben@example.edu"), 7, 9, "Reply")
        rows = self.thread_rows(self.html("paula@example.edu", "/messages"))
        self.assertIn("Reply", rows[0])

    def test_student_sees_only_their_own_threads_without_a_for_label(self):
        self.send(self.browser("paula@example.edu"), 5, 8, "Maya's thread")
        self.send(self.browser("sam@example.edu"), 1, 8, "Sam's thread")
        html = self.html("sam@example.edu", "/messages")
        rows = self.thread_rows(html)
        self.assertEqual(len(rows), 1)
        self.assertIn("Sam's thread", html.replace("&#39;", "'"))
        self.assertNotIn("Maya", html)
        self.assertNotIn("for ", rows[0])

    def test_tutor_sees_only_their_own_students(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "To Ada")
        self.send(self.browser("josé@example.edu"), 7, 9, "To Ben")
        ada = self.html("ada@example.edu", "/messages")
        self.assertIn("To Ada", ada)
        self.assertNotIn("To Ben", ada)
        self.assertNotIn("José", ada)
        self.assertIn("Maya Rivera", ada)  # in Ada's start list
        ben = self.html("ben@example.edu", "/messages")
        self.assertIn("To Ben", ben)
        self.assertNotIn("To Ada", ben)

    def test_tutor_with_no_students_gets_a_short_note(self):
        self.assertIn("Messaging opens once a session has been booked.", self.html("tia@example.edu", "/messages"))

    def test_preview_is_one_line_and_cut_short(self):
        self.assertEqual(message_preview("Line one\nLine   two"), "Line one Line two")
        long_text = "word " * 40
        preview = message_preview(long_text)
        self.assertTrue(preview.endswith("..."))
        self.assertLessEqual(len(preview), PREVIEW_LENGTH + 3)
        self.assertEqual(message_preview("x" * PREVIEW_LENGTH), "x" * PREVIEW_LENGTH)


class TestUnread(MessagingPagesTestCase):
    """Step 3: the nav count (threads with something new) and the inbox's New label. Each person reads separately."""

    def nav_label(self, email):
        """The Messages link text in the nav, like 'Messages' or 'Messages (2)'."""
        html = self.html(email, "/tutors")
        return re.search(r'href="/messages">([^<]*)</a>', html).group(1)

    def test_a_reply_shows_as_new_until_opened(self):
        self.send(self.browser("ada@example.edu"), 1, 8, "Hello Sam")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages (1)")
        self.assertIn('class="new-label">New<', self.html("sam@example.edu", "/messages"))
        # Looking at the inbox alone does not count as reading the thread.
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages (1)")
        self.html("sam@example.edu", "/messages/1/8")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages")
        self.assertNotIn('class="new-label"', self.html("sam@example.edu", "/messages"))

    def test_own_messages_are_never_new(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "From Sam")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages")
        self.assertEqual(self.nav_label("ada@example.edu"), "Messages (1)")

    def test_each_person_reads_separately(self):
        # Sam reading Ada's reply does not hide it from Rob (Sam's parent), as Marcus decided.
        self.send(self.browser("ada@example.edu"), 1, 8, "Hello family")
        self.html("sam@example.edu", "/messages/1/8")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages")
        self.assertEqual(self.nav_label("rob@example.edu"), "Messages (1)")

    def test_counts_threads_not_messages(self):
        for text in ["One", "Two", "Three"]:
            self.send(self.browser("ada@example.edu"), 5, 8, text)
        self.assertEqual(self.nav_label("paula@example.edu"), "Messages (1)")
        self.send(self.browser("ben@example.edu"), 7, 9, "From Ben")
        self.assertEqual(self.nav_label("paula@example.edu"), "Messages (2)")

    def test_a_newer_message_after_reading_is_new_again(self):
        self.send(self.browser("ada@example.edu"), 1, 8, "First")
        self.html("sam@example.edu", "/messages/1/8")
        self.send(self.browser("ada@example.edu"), 1, 8, "Second")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages (1)")
        # Opening the thread again moves the marker forward, so it is read again.
        self.html("sam@example.edu", "/messages/1/8")
        self.assertEqual(self.nav_label("sam@example.edu"), "Messages")

    def test_reading_counts_up_to_the_newest_message_only(self):
        self.send(self.browser("ada@example.edu"), 1, 8, "First")
        self.send(self.browser("ada@example.edu"), 1, 8, "Second")
        self.html("sam@example.edu", "/messages/1/8")
        newest = self.db_value("SELECT max(id) FROM messages")
        self.assertEqual(
            self.db_value("SELECT last_read_message_id FROM conversation_reads WHERE user_id = 1"), newest
        )

    def test_the_page_shows_the_count_already_updated(self):
        # The count in the nav of the conversation page itself already leaves out the thread being read.
        self.send(self.browser("ada@example.edu"), 1, 8, "Hello")
        html = self.html("sam@example.edu", "/messages/1/8")
        self.assertIn('href="/messages">Messages</a>', html)

    def test_a_parent_whose_link_ended_stops_counting_that_thread(self):
        self.send(self.browser("ben@example.edu"), 7, 9, "Hello")
        self.assertEqual(self.nav_label("paula@example.edu"), "Messages (1)")
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 7")
        self.assertEqual(self.nav_label("paula@example.edu"), "Messages")

    def test_admins_and_visitors_get_no_count(self):
        self.send(self.browser("sam@example.edu"), 1, 8, "Hello")
        self.assertNotIn("Messages", self.html("admin@example.edu", "/tutors"))
        self.assertNotIn('href="/messages"', app.test_client().get("/tutors").get_data(as_text=True))


class TestMessageButtons(MessagingPagesTestCase):
    """Step 3: Message links on the dashboard's My tutors list and on the tutor's schedule."""

    def test_dashboard_my_tutors_links_to_the_thread(self):
        html = self.dashboard()  # Sam's dashboard, as Sam
        section = html.split('id="my-tutors"', 1)[1]
        self.assertIn('href="/messages/1/8">Message</a>', section)
        parent_view = self.dashboard("paula@example.edu", 5)
        self.assertIn('href="/messages/5/8">Message</a>', parent_view.split('id="my-tutors"', 1)[1])

    def test_dashboard_link_opens(self):
        self.assertEqual(self.page("sam@example.edu", "/messages/1/8").status_code, 200)
        self.assertEqual(self.page("paula@example.edu", "/messages/5/8").status_code, 200)

    def test_admins_get_no_message_link_on_a_dashboard(self):
        self.assertNotIn("/messages/", self.dashboard("admin@example.edu", 1))

    def test_tutor_schedule_links_upcoming_and_to_mark_sessions(self):
        self.booked(slot="S1")  # Sam, upcoming with Ada (2 days ahead)
        self.booked("paula@example.edu", 5, "EDGE", purchase_id="3")  # Maya, 12 hours ahead
        # 14 hours later, Maya's session has ended (To mark) and Sam's is still upcoming.
        with patch("app.utc_now", return_value=NOW + timedelta(hours=14)):
            html = self.html("ada@example.edu", "/tutor")
        upcoming = html.split('id="upcoming"', 1)[1]
        to_mark = html.split('id="to-mark"', 1)[1].split('id="upcoming"', 1)[0]
        self.assertIn('href="/messages/1/8">Message</a>', upcoming)
        self.assertIn('href="/messages/5/8">Message</a>', to_mark)

    def test_no_message_link_for_a_deactivated_student(self):
        # Dee's upcoming session was booked (in Ada's open S7 hour) before her account was deactivated.
        self.run_sql("UPDATE users SET status = 'active' WHERE id = 3")
        self.add_session(at(days=3, hours=8), status="upcoming", student_id=3, purchase_id=5)
        self.run_sql("UPDATE users SET status = 'deactivated' WHERE id = 3")
        html = self.html("ada@example.edu", "/tutor")
        self.assertIn("Dee", html)
        self.assertNotIn('href="/messages/3/8"', html)


if __name__ == "__main__":
    unittest.main()
