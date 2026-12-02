# tests/test_booking_rules.py checks the database rules added for milestone 5 (booking):
#   booked_by           who booked: the student, a parent with an active link, or an admin (and it never changes)
#   open slots          a new future upcoming session must sit inside the tutor's open slots
#   cancelled_by_user   who cancelled, and that the student/tutor/admin label matches that account
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# sqlite3 is Python's built-in database library (the same one the website uses).
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# pathlib finds schema.sql no matter which folder the tests are run from.
from pathlib import Path

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# A fake but correctly shaped password hash (the schema only accepts this shape).
FAKE_HASH = "scrypt:32768:8:1$fakesalt$fakehash"

# Times far in the future, so "future" stays true for as long as this project exists.
F1 = "2099-01-07T21:00:00Z"
F2 = "2099-01-07T22:00:00Z"
F3 = "2099-01-07T23:00:00Z"
F4 = "2099-01-08T00:00:00Z"

# A time in the past, for history (past sessions have no slots).
PAST = "2025-01-07T21:00:00Z"


class BookingRulesTestCase(unittest.TestCase):
    """
    [1] Tia, approved tutor      [2] Sam, student          [3] Ola, another student
    [4] Paula, parent of Sam     [5] Rob, parent (no links) [6] Dana, admin
    [7] Al, another approved tutor (also assigned to the package)  [8] Kim, parent of Ola (not Sam)
    Package 1 (600 minutes) is assigned to both tutors. Purchase 1: Sam. Purchase 2: Ola.
    """

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA_PATH.read_text())
        add_user = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, 'Test', ?, ?)"
        for role, first in [("tutor", "Tia"), ("student", "Sam"), ("student", "Ola"), ("parent", "Paula"),
                            ("parent", "Rob"), ("admin", "Dana"), ("tutor", "Al"), ("parent", "Kim")]:
            self.db.execute(add_user, (role, first, f"{first.lower()}@example.edu", FAKE_HASH))
        for tutor_id in (1, 7):
            self.db.execute(
                "INSERT INTO tutor_profiles (user_id, approval_status, approved_at) VALUES (?, 'approved', '2026-01-01T00:00:00Z')",
                (tutor_id,),
            )
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 2)")
        self.db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (8, 3)")
        self.db.execute("INSERT INTO packages (name, minutes_included) VALUES ('Math (10 hours)', 600)")
        self.db.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 1)")
        self.db.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 7)")
        self.db.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (2, 1, 600)")
        self.db.execute("INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (3, 1, 600)")

    def tearDown(self):
        self.db.close()

    def value(self, sql, params=()):
        return self.db.execute(sql, params).fetchone()[0]

    def open_slot(self, start, tutor=1, status="open"):
        end = self.value("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 hour')", (start,))
        self.db.execute(
            "INSERT INTO availability_slots (tutor_id, start_at, end_at, status) VALUES (?, ?, ?, ?)", (tutor, start, end, status)
        )

    def book(self, start=F1, minutes=60, student=2, purchase=1, tutor=1, booked_by=2, status="upcoming"):
        end = self.value("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', ?, ?)", (start, f"+{minutes} minutes"))
        return self.db.execute(
            """INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'online', ?)""",
            (tutor, student, purchase, booked_by, start, minutes, end, status),
        ).lastrowid

    def assertBookingRefused(self, **kwargs):
        with self.assertRaises(sqlite3.Error):
            self.book(**kwargs)

    def cancel(self, session_id, label, user):
        self.db.execute(
            "UPDATE sessions SET status = 'cancelled', cancelled_by = ?, cancelled_by_user = ?, cancelled_at = ? WHERE id = ?",
            (label, user, "2099-01-01T00:00:00Z", session_id),
        )

    def assertCancelRefused(self, session_id, label, user):
        with self.assertRaises(sqlite3.Error):
            self.cancel(session_id, label, user)
        self.assertEqual(self.value("SELECT status FROM sessions WHERE id = ?", (session_id,)), "upcoming")


class TestWhoCanBook(BookingRulesTestCase):

    def setUp(self):
        super().setUp()
        self.open_slot(F1)

    def test_the_student_can_book_for_themself(self):
        self.book(booked_by=2)
        self.assertEqual(self.value("SELECT booked_by FROM sessions"), 2)

    def test_a_linked_parent_can_book(self):
        self.book(booked_by=4)
        self.assertEqual(self.value("SELECT booked_by FROM sessions"), 4)

    def test_an_admin_can_book(self):
        self.book(booked_by=6)

    def test_nobody_else_can_book(self):
        # Rob (no link), Ola (another student), Tia (even the session's own tutor), Al (another tutor).
        for user in [5, 3, 1, 7]:
            with self.subTest(booked_by=user):
                self.assertBookingRefused(booked_by=user)
        self.assertEqual(self.value("SELECT count(*) FROM sessions"), 0)

    def test_a_parent_of_a_different_child_cannot_book(self):
        # Kim is a real, linked parent, but of Ola, not Sam.
        self.assertBookingRefused(booked_by=8)

    def test_a_removed_parent_cannot_book(self):
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertBookingRefused(booked_by=4)

    def test_booked_by_is_required_and_must_be_a_real_account(self):
        self.assertBookingRefused(booked_by=None)
        self.assertBookingRefused(booked_by=999)

    def test_who_booked_can_never_be_changed(self):
        session_id = self.book(booked_by=4)
        for new_value in [2, 6, None]:
            with self.subTest(new_value=new_value):
                with self.assertRaises(sqlite3.Error):
                    self.db.execute("UPDATE sessions SET booked_by = ? WHERE id = ?", (new_value, session_id))
        self.assertEqual(self.value("SELECT booked_by FROM sessions"), 4)

    def test_the_record_stays_after_the_parent_link_ends(self):
        # So a removed parent's bookings can still be traced.
        self.book(booked_by=4)
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertEqual(self.value("SELECT booked_by FROM sessions"), 4)


class TestOpenSlotsOnly(BookingRulesTestCase):

    def test_a_session_in_an_open_slot_is_fine_and_takes_the_slot(self):
        self.open_slot(F1)
        self.book()
        self.assertEqual(self.value("SELECT status FROM availability_slots"), "booked")

    def test_no_slot_means_no_booking(self):
        self.assertBookingRefused()

    def test_removed_or_booked_slots_cannot_be_used(self):
        self.open_slot(F1, status="removed")
        self.assertBookingRefused()
        self.open_slot(F2)
        self.book(start=F2)  # Sam takes it...
        self.assertBookingRefused(start=F2, student=3, purchase=2, booked_by=3)  # ...so Ola cannot

    def test_a_held_slot_cannot_be_used_even_with_no_session_on_it(self):
        # A slot marked booked with no session (a held hour) is still not open.
        self.open_slot(F1, status="booked")
        self.assertBookingRefused()

    def test_another_tutors_slot_does_not_count(self):
        self.open_slot(F1, tutor=7)
        self.assertBookingRefused(tutor=1)
        self.book(tutor=7)

    def test_two_hours_need_two_back_to_back_open_slots(self):
        self.open_slot(F1)
        self.assertBookingRefused(minutes=120)  # only the first hour is open
        self.open_slot(F2)
        self.book(minutes=120)
        self.assertEqual(self.value("SELECT count(*) FROM availability_slots WHERE status = 'booked'"), 2)

    def test_a_gap_in_the_middle_is_refused(self):
        self.open_slot(F1)
        self.open_slot(F2, status="removed")
        self.open_slot(F3)
        self.assertBookingRefused(minutes=180)

    def test_a_short_session_fits_inside_one_slot(self):
        # Shorter sessions (like a 15-minute consultation an admin books later) only need the hour they sit in.
        self.open_slot(F1)
        self.book(minutes=15)

    def test_a_session_that_crosses_into_the_next_hour_needs_that_slot_too(self):
        self.open_slot(F1)
        half_past = "2099-01-07T21:30:00Z"
        self.assertBookingRefused(start=half_past, minutes=60)  # 9:30 to 10:30 touches the 10:00 hour
        self.open_slot(F2)
        self.book(start=half_past, minutes=60)

    def test_three_and_four_hours_follow_the_same_rule(self):
        for start in (F1, F2, F3, F4):
            self.open_slot(start)
        self.book(minutes=240)
        self.assertEqual(self.value("SELECT count(*) FROM availability_slots WHERE status = 'booked'"), 4)

    def test_past_sessions_need_no_slots(self):
        # History (and the TutorOcean import later) has no slots, so the rule only covers future sessions.
        self.book(start=PAST)
        self.book(start="2025-01-08T21:00:00Z", status="completed")
        self.assertEqual(self.value("SELECT count(*) FROM sessions"), 2)

    def test_a_cancelled_session_frees_the_slot_for_someone_else(self):
        self.open_slot(F1)
        session_id = self.book()
        self.cancel(session_id, "student", 2)
        self.assertEqual(self.value("SELECT status FROM availability_slots"), "open")
        self.book(student=3, purchase=2, booked_by=3)


class TestWhoCanCancel(BookingRulesTestCase):

    def setUp(self):
        super().setUp()
        self.open_slot(F1)
        self.session = self.book()

    def test_the_student_cancels_as_student(self):
        self.cancel(self.session, "student", 2)
        self.assertEqual(self.value("SELECT cancelled_by_user FROM sessions"), 2)

    def test_a_linked_parent_cancels_as_student(self):
        # The family side is labeled 'student'; cancelled_by_user says which parent.
        self.cancel(self.session, "student", 4)
        self.assertEqual(self.value("SELECT cancelled_by_user FROM sessions"), 4)

    def test_the_sessions_tutor_cancels_as_tutor(self):
        self.cancel(self.session, "tutor", 1)

    def test_an_admin_cancels_as_admin(self):
        self.cancel(self.session, "admin", 6)

    def test_strangers_cannot_cancel(self):
        for label, user in [("student", 5), ("student", 3), ("tutor", 7), ("admin", 4), ("admin", 2)]:
            with self.subTest(label=label, user=user):
                self.assertCancelRefused(self.session, label, user)

    def test_a_parent_of_a_different_child_cannot_cancel(self):
        self.assertCancelRefused(self.session, "student", 8)

    def test_a_removed_parent_cannot_cancel(self):
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4")
        self.assertCancelRefused(self.session, "student", 4)

    def test_the_label_must_match_the_account(self):
        for label, user in [("tutor", 2), ("admin", 1), ("student", 1), ("student", 6), ("tutor", 6), ("tutor", 4)]:
            with self.subTest(label=label, user=user):
                self.assertCancelRefused(self.session, label, user)

    def test_the_account_is_required_when_cancelled_and_only_then(self):
        with self.assertRaises(sqlite3.Error):
            self.db.execute(
                "UPDATE sessions SET status = 'cancelled', cancelled_by = 'student', cancelled_at = ? WHERE id = ?",
                ("2099-01-01T00:00:00Z", self.session),
            )
        with self.assertRaises(sqlite3.Error):
            self.db.execute("UPDATE sessions SET cancelled_by_user = 2 WHERE id = ?", (self.session,))

    def test_uncancelling_clears_the_account(self):
        self.cancel(self.session, "admin", 6)
        self.db.execute(
            "UPDATE sessions SET status = 'upcoming', cancelled_by = NULL, cancelled_by_user = NULL, cancelled_at = NULL WHERE id = ?",
            (self.session,),
        )
        self.assertIsNone(self.value("SELECT cancelled_by_user FROM sessions"))


if __name__ == "__main__":
    unittest.main()
