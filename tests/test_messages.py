# tests/test_messages.py checks the milestone 9 database rules for messaging (schema.sql):
# the conversations table (one thread per student + tutor pair, only after a booking)
# and the messages table (only people in the thread can write, and nothing is ever edited or deleted).
#
# Run every test from the project folder with:
#   venv/bin/python -m unittest discover tests

import sqlite3
import unittest

# TablesTestCase builds the small milestone 1 world before each test (see its docstring),
# and T1 is a fixed past time that bookings in these tests use.
from test_tables import FAKE_HASH, T1, TablesTestCase

# Reusable SQL for this file.
ADD_USER = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)"
ADD_CONVERSATION = "INSERT INTO conversations (student_id, tutor_id) VALUES (?, ?)"
ADD_MESSAGE = "INSERT INTO messages (conversation_id, sender_id, body) VALUES (?, ?, ?)"


class MessagingTestCase(TablesTestCase):
    """Adds to the TablesTestCase world: parent 4 (actively linked to student 2), tutor 5 (with a profile,
    no bookings), admin 6, and parent 7 (linked to student 2, then the link was removed)."""

    def setUp(self):
        super().setUp()
        self.db.execute(ADD_USER, ("parent", "Pat", "Parent", "pat@example.edu", FAKE_HASH))      # id 4
        self.db.execute(ADD_USER, ("tutor", "Theo", "Other", "theo@example.edu", FAKE_HASH))      # id 5
        self.db.execute("INSERT INTO tutor_profiles (user_id) VALUES (5)")
        self.db.execute(ADD_USER, ("admin", "Ada", "Admin", "ada@example.edu", FAKE_HASH))        # id 6
        self.db.execute(ADD_USER, ("parent", "Rae", "Removed", "rae@example.edu", FAKE_HASH))     # id 7
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 2)")
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (7, 2)")
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 7")

    def open_thread(self, student=2, tutor=1):
        """Start the conversation between a student and a tutor and return its id."""
        return self.db.execute(ADD_CONVERSATION, (student, tutor)).lastrowid

    def booked_thread(self):
        """Book student 2 with tutor 1, then start their conversation. Returns the conversation id."""
        self.book()
        return self.open_thread()

    def send(self, conversation, sender, body="Hello"):
        """Add a message and return its id."""
        return self.db.execute(ADD_MESSAGE, (conversation, sender, body)).lastrowid


class TestConversations(MessagingTestCase):
    def test_upcoming_booking_opens_a_thread(self):
        self.book()
        self.open_thread()
        self.assertEqual(self.value("SELECT count(*) FROM conversations"), 1)

    def test_completed_booking_opens_a_thread(self):
        self.book(status="completed")
        self.open_thread()
        self.assertEqual(self.value("SELECT count(*) FROM conversations"), 1)

    def test_cancelled_booking_still_opens_a_thread(self):
        # Decided for milestone 9: any booking counts, because a family often needs to reschedule after a cancellation.
        session = self.book()
        self.db.execute(
            """UPDATE sessions SET status = 'cancelled', cancelled_by = 'student', cancelled_at = ?, cancelled_by_user = 2
               WHERE id = ?""",
            (T1, session),
        )
        self.open_thread()
        self.assertEqual(self.value("SELECT count(*) FROM conversations"), 1)

    def test_no_booking_means_no_thread(self):
        self.assertRejected(ADD_CONVERSATION, (2, 1))

    def test_booking_with_a_different_tutor_does_not_count(self):
        # Student 2 booked tutor 1, which does not open a thread with tutor 5.
        self.book()
        self.assertRejected(ADD_CONVERSATION, (2, 5))

    def test_another_students_booking_does_not_count(self):
        # Student 2 booked tutor 1, which does not let student 3 message tutor 1.
        self.book()
        self.assertRejected(ADD_CONVERSATION, (3, 1))

    def test_student_side_must_be_a_student(self):
        # A parent, a tutor, or an admin cannot sit on the student side, even if a booking exists for the student.
        self.book()
        for not_a_student in (4, 5, 6):
            with self.subTest(user=not_a_student):
                self.assertRejected(ADD_CONVERSATION, (not_a_student, 1))

    def test_tutor_side_needs_a_tutor_profile(self):
        # Student 3 has no tutor profile, so the foreign key refuses it on the tutor side.
        self.book()
        self.assertRejected(ADD_CONVERSATION, (2, 3))

    def test_missing_users_are_rejected(self):
        self.book()
        self.assertRejected(ADD_CONVERSATION, (999, 1))
        self.assertRejected(ADD_CONVERSATION, (2, 999))

    def test_one_thread_per_pair(self):
        self.booked_thread()
        self.assertRejected(ADD_CONVERSATION, (2, 1))

    def test_pair_cannot_be_moved(self):
        # Student 3 and tutor 5 get bookings too, so only the "pair is fixed" rule can stop these moves.
        thread = self.booked_thread()
        self.db.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (3, 1, 300)")
        self.book(student=3, purchase=2, start="2025-01-08T21:00:00Z")
        self.assertRejected("UPDATE conversations SET student_id = 3 WHERE id = ?", (thread,))
        self.assertRejected("UPDATE conversations SET tutor_id = 5 WHERE id = ?", (thread,))

    def test_never_deleted(self):
        self.booked_thread()
        self.assertRejected("DELETE FROM conversations")


class TestWhoCanSend(MessagingTestCase):
    def test_people_in_the_thread_can_write(self):
        thread = self.booked_thread()
        for sender in (2, 1, 4):  # the student, the tutor, and the actively linked parent
            with self.subTest(sender=sender):
                self.send(thread, sender)
        self.assertEqual(self.value("SELECT count(*) FROM messages"), 3)

    def test_outsiders_cannot_write(self):
        # Another student, another tutor, an admin (admin tools come with milestone 8), and a parent whose link ended.
        thread = self.booked_thread()
        for outsider in (3, 5, 6, 7):
            with self.subTest(sender=outsider):
                self.assertRejected(ADD_MESSAGE, (thread, outsider, "Hello"))

    def test_parent_loses_access_when_link_ends(self):
        thread = self.booked_thread()
        self.send(thread, 4)
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertRejected(ADD_MESSAGE, (thread, 4, "Hello again"))

    def test_parent_of_a_different_child_cannot_write(self):
        # Parent 4 is linked to student 2 only, so they cannot write in student 3's thread.
        self.db.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (3, 1, 300)")
        self.book(student=3, purchase=2)
        thread = self.open_thread(student=3)
        self.assertRejected(ADD_MESSAGE, (thread, 4, "Hello"))

    def test_missing_conversation_or_sender_is_rejected(self):
        thread = self.booked_thread()
        self.assertRejected(ADD_MESSAGE, (999, 2, "Hello"))
        self.assertRejected(ADD_MESSAGE, (thread, 999, "Hello"))


class TestMessageText(MessagingTestCase):
    def test_good_text_is_accepted(self):
        thread = self.booked_thread()
        for body in ("Hi", "Line one\nLine two", "x" * 2000, "Fractions: ½ and émigré"):
            with self.subTest(body=body[:20]):
                self.send(thread, 2, body)

    def test_bad_text_is_rejected(self):
        thread = self.booked_thread()
        bad = [
            "",               # empty
            "   ",            # only spaces
            "\n\t",           # only line breaks and tabs
            " Hi",            # space at the start
            "Hi\n",           # line break at the end
            "\tHi",           # tab at the start
            "x" * 2001,       # too long
            "Hi\x00there",    # hidden null byte
            None,             # missing
        ]
        for body in bad:
            with self.subTest(body=repr(body)[:20]):
                self.assertRejected(ADD_MESSAGE, (thread, 2, body))


class TestMessagesArePermanent(MessagingTestCase):
    def test_cannot_be_edited(self):
        thread = self.booked_thread()
        message = self.send(thread, 2)
        for column, value in (("body", "Changed"), ("sender_id", 1), ("conversation_id", thread), ("created_at", T1)):
            with self.subTest(column=column):
                # Column names come from the list above, not user input.
                self.assertRejected(f"UPDATE messages SET {column} = ? WHERE id = ?", (value, message))
        self.assertEqual(self.value("SELECT body FROM messages WHERE id = ?", (message,)), "Hello")

    def test_cannot_be_deleted(self):
        thread = self.booked_thread()
        self.send(thread, 2)
        self.assertRejected("DELETE FROM messages")
        self.assertEqual(self.value("SELECT count(*) FROM messages"), 1)


class TestThreadOrder(MessagingTestCase):
    def test_new_message_moves_the_thread_forward(self):
        thread = self.booked_thread()
        self.db.execute(
            "INSERT INTO messages (conversation_id, sender_id, body, created_at, updated_at) VALUES (?, 2, 'Hi', ?, ?)",
            (thread, "2099-01-01T00:00:00Z", "2099-01-01T00:00:00Z"),
        )
        self.assertEqual(self.value("SELECT updated_at FROM conversations WHERE id = ?", (thread,)), "2099-01-01T00:00:00Z")

    def test_older_message_does_not_move_the_thread_back(self):
        thread = self.booked_thread()
        before = self.value("SELECT updated_at FROM conversations WHERE id = ?", (thread,))
        self.db.execute(
            "INSERT INTO messages (conversation_id, sender_id, body, created_at, updated_at) VALUES (?, 2, 'Hi', ?, ?)",
            (thread, "2000-01-01T00:00:00Z", "2000-01-01T00:00:00Z"),
        )
        self.assertEqual(self.value("SELECT updated_at FROM conversations WHERE id = ?", (thread,)), before)


ADD_READ = "INSERT INTO conversation_reads (conversation_id, user_id, last_read_message_id) VALUES (?, ?, ?)"


class TestReadMarkers(MessagingTestCase):
    """conversation_reads (step 3): one marker per person per thread, only moving forward."""

    def setUp(self):
        super().setUp()
        self.thread = self.booked_thread()
        self.first = self.send(self.thread, 2, "One")
        self.second = self.send(self.thread, 1, "Two")
        # A second thread (student 3 with tutor 1) with its own message, for "wrong thread" checks.
        self.db.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (3, 1, 300)")
        self.book(student=3, purchase=2, start="2025-01-08T21:00:00Z")
        self.other_thread = self.open_thread(student=3)
        self.other_message = self.send(self.other_thread, 3, "Elsewhere")

    def marker(self, user):
        return self.value(
            "SELECT last_read_message_id FROM conversation_reads WHERE conversation_id = ? AND user_id = ?",
            (self.thread, user),
        )

    def test_people_in_the_thread_get_markers(self):
        for user in (2, 1, 4):  # the student, the tutor, the actively linked parent
            with self.subTest(user=user):
                self.db.execute(ADD_READ, (self.thread, user, self.second))
        self.assertEqual(self.value("SELECT count(*) FROM conversation_reads"), 3)

    def test_outsiders_get_no_marker(self):
        for user in (3, 5, 6, 7):  # another student, another tutor, an admin, a parent whose link ended
            with self.subTest(user=user):
                self.assertRejected(ADD_READ, (self.thread, user, self.second))

    def test_marker_must_point_into_its_own_thread(self):
        self.assertRejected(ADD_READ, (self.thread, 2, self.other_message))
        self.assertRejected(ADD_READ, (self.thread, 2, 999))

    def test_one_marker_per_person_per_thread(self):
        self.db.execute(ADD_READ, (self.thread, 2, self.first))
        self.assertRejected(ADD_READ, (self.thread, 2, self.second))

    def test_marker_moves_forward_only(self):
        self.db.execute(ADD_READ, (self.thread, 2, self.first))
        self.db.execute("UPDATE conversation_reads SET last_read_message_id = ? WHERE user_id = 2", (self.second,))
        self.assertEqual(self.marker(2), self.second)
        self.assertRejected("UPDATE conversation_reads SET last_read_message_id = ? WHERE user_id = 2", (self.first,))
        self.assertEqual(self.marker(2), self.second)

    def test_marker_cannot_move_to_another_thread_or_person(self):
        self.db.execute(ADD_READ, (self.thread, 2, self.first))
        self.assertRejected("UPDATE conversation_reads SET last_read_message_id = ? WHERE user_id = 2", (self.other_message,))
        self.assertRejected("UPDATE conversation_reads SET conversation_id = ? WHERE user_id = 2", (self.other_thread,))
        self.assertRejected("UPDATE conversation_reads SET user_id = 1 WHERE user_id = 2")

    def test_never_deleted(self):
        self.db.execute(ADD_READ, (self.thread, 2, self.first))
        self.assertRejected("DELETE FROM conversation_reads")


if __name__ == "__main__":
    unittest.main()
