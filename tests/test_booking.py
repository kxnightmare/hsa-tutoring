# tests/test_booking.py checks the booking pages (milestone 5, Marcus's decisions):
#   Book links on a tutor's profile, the "who is this for?" step, the booking form, and the session page.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# re pulls links and CSRF tokens out of pages.
import re

# sqlite3 sets up the test world and reads results straight from the test database.
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# datetime builds the frozen "now" and the slot times.
from datetime import datetime, timedelta, timezone

# patch freezes the clock (app.utc_now) and stands in for functions in a few tests.
from unittest.mock import patch

# The shared login setup: Sam [1] student, Tia [2] tutor (inactive), Dee [3] deactivated student,
# Paula [4] parent of Maya, Maya [5] child with no login, Dana [6] admin, José [7] student. Password: PASSWORD.
from test_login import FAST_HASH, LoginTestCase

from app import (
    BOOKING_NOTICE_HOURS,
    BOOKING_RACE_ERROR,
    LENGTH_ERROR,
    LOCATION_MISSING_ERROR,
    PACKAGE_ERROR,
    PACKAGE_TOO_SMALL_ERROR,
    SLOT_GONE_ERROR,
    app,
    minutes_label,
)

UTC = "%Y-%m-%dT%H:%M:%SZ"

# A frozen "now" far enough in the future that every slot below is also in the future for the database's own clock.
NOW = datetime(2030, 6, 3, 12, 0, 0, tzinfo=timezone.utc)


def at(**offset):
    """A UTC time text, offset from NOW, like at(days=2, hours=8)."""
    return (NOW + timedelta(**offset)).strftime(UTC)


def escaped(message):
    """Jinja writes an apostrophe as &#39;."""
    return message.replace("'", "&#39;")


class BookingTestCase(LoginTestCase):
    """
    Added to the login world:
      [8] Ada, tutor: active, approved, public, online and in person. Package 1 "Math (10 hours)" is assigned to her.
      [9] Ben, tutor: approved but hidden from the directory. Package 2 "Writing (5 hours)" is assigned to him.
      [10] Rob, parent of Sam only. Paula is the parent of Maya and also of José.
    Purchases: [1] Sam, package 1, 600 min (oldest). [2] Sam, package 1, 90 min. [3] Maya, package 1, 600 min.
               [4] José, package 2 only (cannot pay for Ada).
    Ada's slots: S1 (2 days ahead) and S2 (the hour right after), S7 (3 days ahead, next hour not open),
                 SOON (inside the 12-hour notice), FAR (past the 14 days shown), REMOVED (removed).
    Ben's slot: HIDDEN.
    """

    def setUp(self):
        super().setUp()
        con = sqlite3.connect(app.config["DATABASE"])
        con.execute("PRAGMA foreign_keys = ON")
        add_user = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)"
        con.execute(add_user, ("tutor", "Ada", "Lovelace", "ada@example.edu", FAST_HASH))   # 8
        con.execute(add_user, ("tutor", "Ben", "Hidden", "ben@example.edu", FAST_HASH))     # 9
        con.execute(add_user, ("parent", "Rob", "Lee", "rob@example.edu", FAST_HASH))       # 10
        con.execute(
            "INSERT INTO tutor_profiles (user_id, approval_status, approved_at, searchable, offers_online, offers_in_person) "
            "VALUES (8, 'approved', '2026-01-01T00:00:00Z', 1, 1, 1)"
        )
        con.execute(
            "INSERT INTO tutor_profiles (user_id, approval_status, approved_at, searchable) VALUES (9, 'approved', '2026-01-01T00:00:00Z', 0)"
        )
        con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (10, 1)")
        con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (4, 7)")
        con.execute("INSERT INTO packages (name, minutes_included) VALUES ('Math (10 hours)', 600)")
        con.execute("INSERT INTO packages (name, minutes_included) VALUES ('Writing (5 hours)', 300)")
        con.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (1, 8)")
        con.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (2, 9)")
        purchases = [(1, 1, 600, "2030-01-01T00:00:00Z"), (1, 1, 90, "2030-02-01T00:00:00Z"),
                     (5, 1, 600, "2030-01-01T00:00:00Z"), (7, 2, 300, "2030-01-01T00:00:00Z")]
        for student_id, package_id, minutes, when in purchases:
            con.execute(
                "INSERT INTO purchases (student_id, package_id, minutes_purchased, purchased_at) VALUES (?, ?, ?, ?)",
                (student_id, package_id, minutes, when),
            )
        self.slots = {}
        for name, tutor, start, status in [
            ("S1", 8, at(days=2, hours=8), "open"), ("S2", 8, at(days=2, hours=9), "open"),
            ("S7", 8, at(days=3, hours=8), "open"), ("SOON", 8, at(hours=11), "open"),
            ("EDGE", 8, at(hours=12), "open"), ("FAR", 8, at(days=15), "open"),
            ("REMOVED", 8, at(days=4, hours=8), "removed"), ("HIDDEN", 9, at(days=2, hours=8), "open"),
        ]:
            self.slots[name] = con.execute(
                "INSERT INTO availability_slots (tutor_id, start_at, end_at, status) "
                "VALUES (?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 hour'), ?)",
                (tutor, start, start, status),
            ).lastrowid
        con.commit()
        con.close()
        clock = patch("app.utc_now", return_value=NOW)
        clock.start()
        self.addCleanup(clock.stop)

    # --- helpers ---

    def browser(self, email):
        client = app.test_client()
        self.login(email, client=client)
        return client

    def page_token(self, client, path):
        html = client.get(path).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def form_path(self, student_id, slot="S1"):
        return f"/students/{student_id}/book/{self.slots[slot]}"

    def book(self, client, student_id, slot="S1", **choices):
        path = self.form_path(student_id, slot)
        data = {"minutes": "60", "purchase_id": "1" if student_id == 1 else "3", "type": "online", "location": ""}
        data.update(choices)
        data["csrf_token"] = self.page_token(client, path)
        return client.post(path, data=data)

    def run_sql(self, sql, params=()):
        """Change the test database directly (to set up a situation)."""
        con = sqlite3.connect(app.config["DATABASE"])
        try:
            con.execute(sql, params)
            con.commit()
        finally:
            con.close()

    def rows(self, sql, params=()):
        con = sqlite3.connect(app.config["DATABASE"])
        con.row_factory = sqlite3.Row
        try:
            return con.execute(sql, params).fetchall()
        finally:
            con.close()

    def sessions(self):
        return self.rows("SELECT * FROM sessions ORDER BY id")

    def slot_status(self, name):
        return self.db_value("SELECT status FROM availability_slots WHERE id = ?", (self.slots[name],))


class TestMinutesLabel(unittest.TestCase):

    def test_labels(self):
        for minutes, label in [(60, "1 hour"), (120, "2 hours"), (90, "1 hour 30 minutes"), (45, "45 minutes"),
                               (1, "1 minute"), (0, "0 minutes"), (61, "1 hour 1 minute"), (600, "10 hours")]:
            with self.subTest(minutes=minutes):
                self.assertEqual(minutes_label(minutes), label)


class TestProfileLinks(BookingTestCase):

    def test_bookable_times_link_to_booking(self):
        html = app.test_client().get("/tutors/8").get_data(as_text=True)
        for name in ["S1", "S2", "S7", "EDGE"]:
            with self.subTest(slot=name):
                self.assertIn(f'href="/book/slot/{self.slots[name]}"', html)

    def test_the_notice_is_12_hours(self):
        # Marcus's decision, written as 12 so changing the setting by accident fails here.
        # SOON (11 hours ahead) and EDGE (12 hours ahead) are written as plain numbers in setUp for the same reason.
        self.assertEqual(BOOKING_NOTICE_HOURS, 12)
        html = app.test_client().get("/tutors/8").get_data(as_text=True)
        self.assertNotIn(f'href="/book/slot/{self.slots["SOON"]}"', html)
        self.assertIn(f'href="/book/slot/{self.slots["EDGE"]}"', html)
        self.assertEqual(self.browser("sam@example.edu").get(f"/book/slot/{self.slots['SOON']}").status_code, 404)

    def test_times_inside_the_notice_have_no_link(self):
        html = app.test_client().get("/tutors/8").get_data(as_text=True)
        self.assertNotIn(f'href="/book/slot/{self.slots["SOON"]}"', html)
        self.assertIn(f"at least {BOOKING_NOTICE_HOURS} hours ahead", html)


class TestChoosingTheStudent(BookingTestCase):

    def test_logged_out_visitors_log_in_and_come_back(self):
        client = app.test_client()
        path = f"/book/slot/{self.slots['S1']}"
        response = client.get(path)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login?next=", response.headers["Location"])
        back = self.login("sam@example.edu", client=client, next_url=path)
        self.assertEqual(back.headers["Location"], path)

    def test_a_student_goes_straight_to_their_own_form(self):
        response = self.browser("sam@example.edu").get(f"/book/slot/{self.slots['S1']}")
        self.assertEqual(response.headers["Location"], self.form_path(1))

    def test_a_parent_with_one_child_skips_the_question(self):
        response = self.browser("rob@example.edu").get(f"/book/slot/{self.slots['S1']}")
        self.assertEqual(response.headers["Location"], self.form_path(1))

    def test_a_parent_with_several_children_chooses(self):
        response = self.browser("paula@example.edu").get(f"/book/slot/{self.slots['S1']}")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 200)
        self.assertIn("Who is this session for?", html)
        self.assertIn(f'href="{self.form_path(5)}"', html)
        self.assertIn(f'href="{self.form_path(7)}"', html)
        self.assertNotIn(f'href="{self.form_path(1)}"', html)

    def test_removed_or_deactivated_children_are_not_offered(self):
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 4 AND student_id = 7")
        response = self.browser("paula@example.edu").get(f"/book/slot/{self.slots['S1']}")
        self.assertEqual(response.headers["Location"], self.form_path(5))  # only Maya is left

    def test_a_parent_with_no_children_is_told_how_to_add_one(self):
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 10")
        html = self.browser("rob@example.edu").get(f"/book/slot/{self.slots['S1']}").get_data(as_text=True)
        self.assertIn('href="/children/new"', html)
        self.assertIn('href="/children/link"', html)

    def test_tutors_and_admins_do_not_use_the_chooser(self):
        for email in ["ada@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(f"/book/slot/{self.slots['S1']}").status_code, 403)

    def test_times_that_cannot_be_booked_all_get_the_same_page(self):
        client = self.browser("sam@example.edu")
        pages = []
        for slot in ["SOON", "FAR", "REMOVED", "HIDDEN"]:
            response = client.get(f"/book/slot/{self.slots[slot]}")
            self.assertEqual(response.status_code, 404, slot)
            pages.append(response.get_data(as_text=True))
        for missing in [999999, 2**63]:
            response = client.get(f"/book/slot/{missing}")
            self.assertEqual(response.status_code, 404, missing)
            pages.append(response.get_data(as_text=True))
        self.assertIn(escaped(SLOT_GONE_ERROR), pages[0])
        self.assertEqual(len(set(pages)), 1)

    def test_a_booked_slot_is_gone(self):
        self.book(self.browser("sam@example.edu"), 1)
        response = self.browser("josé@example.edu").get(f"/book/slot/{self.slots['S1']}")
        self.assertEqual(response.status_code, 404)

    def test_the_12_hour_edge_is_bookable(self):
        response = self.browser("sam@example.edu").get(f"/book/slot/{self.slots['EDGE']}")
        self.assertEqual(response.status_code, 302)


class TestTheForm(BookingTestCase):

    def test_the_form_shows_the_tutor_time_and_choices(self):
        html = self.browser("sam@example.edu").get(self.form_path(1)).get_data(as_text=True)
        self.assertIn("Ada L", html)
        self.assertIn("Sam Lee", html)
        self.assertEqual(re.findall(r'name="minutes" value="(\d+)"', html), ["60", "120"])
        self.assertEqual(re.findall(r'name="type" value="(\w+)"', html), ["online", "in_person"])
        # Both of Sam's packages, oldest first, with hours left; the oldest is selected.
        self.assertEqual(re.findall(r'<option value="(\d+)"', html), ["1", "2"])
        self.assertIn("10 hours left", html)
        self.assertIn("1 hour 30 minutes left", html)
        self.assertRegex(html, r'<option value="1" selected>')

    def test_two_hours_is_only_offered_when_the_next_hour_is_open(self):
        html = self.browser("sam@example.edu").get(self.form_path(1, "S7")).get_data(as_text=True)
        self.assertEqual(re.findall(r'name="minutes" value="(\d+)"', html), ["60"])

    def test_another_tutors_next_hour_does_not_count(self):
        # Ben is open right after S7, but Ada is not, so Ada still offers only 1 hour.
        start = at(days=3, hours=9)
        self.run_sql(
            "INSERT INTO availability_slots (tutor_id, start_at, end_at) VALUES (9, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 hour'))",
            (start, start),
        )
        html = self.browser("sam@example.edu").get(self.form_path(1, "S7")).get_data(as_text=True)
        self.assertEqual(re.findall(r'name="minutes" value="(\d+)"', html), ["60"])

    def test_packages_that_cannot_pay_are_not_offered(self):
        self.run_sql("UPDATE purchases SET minutes_used = 31 WHERE id = 2")  # 59 minutes left: not even 1 hour
        html = self.browser("sam@example.edu").get(self.form_path(1)).get_data(as_text=True)
        self.assertEqual(re.findall(r'<option value="(\d+)"', html), ["1"])
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 1")
        html = self.browser("sam@example.edu").get(self.form_path(1)).get_data(as_text=True)
        self.assertIn(escaped("None of Sam's packages cover this tutor"), html)
        self.assertNotIn('name="minutes"', html)

    def test_no_package_for_this_tutor_explains_and_shows_no_form(self):
        html = self.browser("josé@example.edu").get(self.form_path(7)).get_data(as_text=True)
        self.assertIn(escaped("None of José's packages cover this tutor with enough hours left."), html)
        self.assertNotIn("<form class=\"auth-form\"", html)

    def test_online_only_tutors_offer_only_online(self):
        self.run_sql("UPDATE tutor_profiles SET offers_in_person = 0 WHERE user_id = 8")
        html = self.browser("sam@example.edu").get(self.form_path(1)).get_data(as_text=True)
        self.assertEqual(re.findall(r'name="type" value="(\w+)"', html), ["online"])
        self.assertNotIn('name="location"', html)

    def test_who_can_open_the_form(self):
        allowed = [("sam@example.edu", 1), ("rob@example.edu", 1), ("paula@example.edu", 5), ("admin@example.edu", 1)]
        for email, student_id in allowed:
            with self.subTest(email=email, student=student_id):
                self.assertEqual(self.browser(email).get(self.form_path(student_id)).status_code, 200)

    def test_everyone_else_gets_a_404(self):
        refused = [("sam@example.edu", 7), ("rob@example.edu", 5), ("paula@example.edu", 1), ("ada@example.edu", 1),
                   ("sam@example.edu", 999), ("admin@example.edu", 3), ("admin@example.edu", 8)]
        for email, student_id in refused:
            with self.subTest(email=email, student=student_id):
                self.assertEqual(self.browser(email).get(self.form_path(student_id)).status_code, 404)

    def test_a_removed_parent_loses_the_form(self):
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 10")
        self.assertEqual(self.browser("rob@example.edu").get(self.form_path(1)).status_code, 404)

    def test_logged_out_visitors_are_sent_to_login(self):
        response = app.test_client().get(self.form_path(1))
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])


class TestBooking(BookingTestCase):

    def test_booking_saves_the_session_and_shows_the_confirmation(self):
        client = self.browser("sam@example.edu")
        response = self.book(client, 1)
        self.assertEqual(response.status_code, 302)
        [row] = self.sessions()
        self.assertEqual(response.headers["Location"], f"/students/1/sessions/{row['id']}")
        self.assertEqual((row["tutor_id"], row["student_id"], row["purchase_id"], row["booked_by"]), (8, 1, 1, 1))
        self.assertEqual((row["start_at"], row["minutes"], row["type"], row["status"]), (at(days=2, hours=8), 60, "online", "upcoming"))
        self.assertIsNone(row["location"])
        # The database took the minutes and the slot.
        self.assertEqual(self.db_value("SELECT minutes_used FROM purchases WHERE id = 1"), 60)
        self.assertEqual(self.slot_status("S1"), "booked")
        page = client.get(response.headers["Location"]).get_data(as_text=True)
        self.assertIn("Booked.", page)
        self.assertIn("Session with Ada L", page)
        self.assertIn("9 hours left", page)

    def test_two_hours_take_both_slots(self):
        self.book(self.browser("sam@example.edu"), 1, minutes="120")
        self.assertEqual(self.sessions()[0]["minutes"], 120)
        self.assertEqual((self.slot_status("S1"), self.slot_status("S2")), ("booked", "booked"))

    def test_a_parent_books_for_a_child_and_is_recorded(self):
        self.book(self.browser("paula@example.edu"), 5)
        row = self.sessions()[0]
        self.assertEqual((row["student_id"], row["booked_by"], row["purchase_id"]), (5, 4, 3))

    def test_an_admin_books_and_is_recorded(self):
        self.book(self.browser("admin@example.edu"), 1)
        self.assertEqual(self.sessions()[0]["booked_by"], 6)

    def test_in_person_saves_the_location(self):
        self.book(self.browser("sam@example.edu"), 1, type="in_person", location="  Lamont Library, Room 210  ")
        row = self.sessions()[0]
        self.assertEqual((row["type"], row["location"]), ("in_person", "Lamont Library, Room 210"))

    def test_online_ignores_any_location_typed(self):
        self.book(self.browser("sam@example.edu"), 1, type="online", location="My house")
        self.assertIsNone(self.sessions()[0]["location"])

    def test_bad_locations_are_refused(self):
        client = self.browser("sam@example.edu")
        for location, message in [("", LOCATION_MISSING_ERROR), ("   ", LOCATION_MISSING_ERROR),
                                  ("x" * 201, "under 200"), ("Lamont\tLibrary", "hidden"), ("=HYPERLINK(1)", "start with"),
                                  ("+1", "start with"), ("@room", "start with")]:
            with self.subTest(location=location[:15]):
                response = self.book(client, 1, type="in_person", location=location)
                self.assertEqual(response.status_code, 400)
                self.assertIn(escaped(message), response.get_data(as_text=True))
        self.assertEqual(self.sessions(), [])

    def test_only_offered_lengths_are_accepted(self):
        client = self.browser("sam@example.edu")
        for minutes in ["90", "15", "240", "", "abc", "60.0", " 60"]:
            with self.subTest(minutes=minutes):
                response = self.book(client, 1, minutes=minutes)
                self.assertEqual(response.status_code, 400)
                self.assertIn(LENGTH_ERROR, response.get_data(as_text=True))
        # 2 hours is not offered at S7 (the next hour is not open), even though the form could be edited to send it.
        self.assertEqual(self.book(client, 1, slot="S7", minutes="120").status_code, 400)
        self.assertEqual(self.sessions(), [])

    def test_only_offered_packages_are_accepted(self):
        client = self.browser("sam@example.edu")
        # 3 is Maya's purchase, 4 is José's (wrong tutor), 99 does not exist.
        for purchase_id in ["3", "4", "99", "", "1 OR 1=1"]:
            with self.subTest(purchase_id=purchase_id):
                response = self.book(client, 1, purchase_id=purchase_id)
                self.assertEqual(response.status_code, 400)
                self.assertIn(PACKAGE_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.sessions(), [])

    def test_a_package_too_small_for_the_length_is_refused(self):
        response = self.book(self.browser("sam@example.edu"), 1, minutes="120", purchase_id="2")  # 90 minutes left
        self.assertEqual(response.status_code, 400)
        self.assertIn(PACKAGE_TOO_SMALL_ERROR, response.get_data(as_text=True))
        self.assertEqual(self.sessions(), [])

    def test_only_offered_formats_are_accepted(self):
        self.run_sql("UPDATE tutor_profiles SET offers_in_person = 0 WHERE user_id = 8")
        client = self.browser("sam@example.edu")
        for kind in ["in_person", "both", ""]:
            with self.subTest(kind=kind):
                self.assertEqual(self.book(client, 1, type=kind, location="Library").status_code, 400)
        self.assertEqual(self.sessions(), [])

    def test_a_time_taken_after_the_form_opened_is_refused_cleanly(self):
        sam = self.browser("sam@example.edu")
        path = self.form_path(1)
        token = self.page_token(sam, path)
        self.book(self.browser("rob@example.edu"), 1, purchase_id="2")  # Rob books S1 for Sam first
        response = sam.post(path, data={"csrf_token": token, "minutes": "60", "purchase_id": "1", "type": "online"})
        self.assertEqual(response.status_code, 404)
        self.assertIn(escaped(SLOT_GONE_ERROR), response.get_data(as_text=True))
        self.assertEqual(len(self.sessions()), 1)

    def test_when_the_database_refuses_nothing_is_saved(self):
        # The page's own checks pass, but the database refuses (for example the time was taken a moment earlier).
        # app_context lets bookable_slot reach the database outside a page request.
        with app.app_context():
            real_slot = dict(__import__("app").bookable_slot(self.slots["S1"]))
        self.run_sql(
            "INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type) "
            "VALUES (8, 5, 3, 5, ?, 60, ?, 'online')",
            (at(days=2, hours=8), at(days=2, hours=9)),
        )
        with patch("app.bookable_slot", return_value=real_slot):
            response = self.book(self.browser("sam@example.edu"), 1)
        self.assertEqual(response.status_code, 409)
        self.assertIn(escaped(BOOKING_RACE_ERROR), response.get_data(as_text=True))
        self.assertEqual(self.db_value("SELECT count(*) FROM sessions WHERE student_id = 1"), 0)
        self.assertEqual(self.db_value("SELECT minutes_used FROM purchases WHERE id = 1"), 0)

    def test_the_notice_is_checked_again_when_booking(self):
        client = self.browser("sam@example.edu")
        path = self.form_path(1)
        token = self.page_token(client, path)
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=8 - BOOKING_NOTICE_HOURS, seconds=1)):
            response = client.post(path, data={"csrf_token": token, "minutes": "60", "purchase_id": "1", "type": "online"})
        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.sessions(), [])

    def test_strangers_cannot_book(self):
        for email, student_id in [("rob@example.edu", 5), ("sam@example.edu", 7), ("ada@example.edu", 1)]:
            with self.subTest(email=email, student=student_id):
                client = self.browser(email)
                response = client.post(self.form_path(student_id), data={
                    "csrf_token": self.page_token(client, "/account"), "minutes": "60", "purchase_id": "1", "type": "online",
                })
                self.assertEqual(response.status_code, 404)
        self.assertEqual(self.sessions(), [])

    def test_csrf_token_is_required(self):
        response = self.browser("sam@example.edu").post(self.form_path(1), data={
            "minutes": "60", "purchase_id": "1", "type": "online",
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.sessions(), [])

    def test_get_never_books(self):
        self.browser("sam@example.edu").get(self.form_path(1) + "?minutes=60&purchase_id=1&type=online")
        self.assertEqual(self.sessions(), [])

    def test_typed_text_is_escaped(self):
        response = self.book(self.browser("sam@example.edu"), 1, type="in_person", location="<script>x</script>" + "y" * 200)
        html = response.get_data(as_text=True)
        self.assertNotIn("<script>x</script>", html)
        self.assertIn("&lt;script&gt;", html)


class TestSessionPage(BookingTestCase):

    def booked_id(self, email="sam@example.edu", student_id=1, **choices):
        response = self.book(self.browser(email), student_id, **choices)
        return int(response.headers["Location"].rsplit("/", 1)[1])

    def test_details_are_shown(self):
        session_id = self.booked_id(type="in_person", location="Lamont Library")
        html = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        for text in ["Ada L", "Sam Lee", "1 hour", "In person: Lamont Library", "Math (10 hours)", "Upcoming", "Booked by"]:
            self.assertIn(text, html)

    def test_who_booked_is_shown(self):
        session_id = self.booked_id("rob@example.edu", 1, purchase_id="2")
        html = self.browser("sam@example.edu").get(f"/students/1/sessions/{session_id}").get_data(as_text=True)
        self.assertRegex(html, r"<dt>Booked by</dt>\s*<dd>Rob Lee</dd>")

    def test_the_meeting_link_shows_once_the_tutor_adds_it(self):
        session_id = self.booked_id()
        client = self.browser("sam@example.edu")
        self.assertIn("the tutor adds the link", client.get(f"/students/1/sessions/{session_id}").get_data(as_text=True))
        self.run_sql("UPDATE sessions SET meeting_link = 'https://zoom.example/j/123' WHERE id = ?", (session_id,))
        self.assertIn('href="https://zoom.example/j/123"', client.get(f"/students/1/sessions/{session_id}").get_data(as_text=True))

    def test_a_linked_parent_and_an_admin_can_see_it(self):
        session_id = self.booked_id()
        for email in ["rob@example.edu", "admin@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(f"/students/1/sessions/{session_id}").status_code, 200)

    def test_nobody_else_can_see_it(self):
        session_id = self.booked_id()
        for email in ["josé@example.edu", "paula@example.edu", "ada@example.edu"]:
            with self.subTest(email=email):
                self.assertEqual(self.browser(email).get(f"/students/1/sessions/{session_id}").status_code, 404)

    def test_the_session_must_belong_to_the_student_in_the_address(self):
        # Paula may act for Maya (5), but Sam's session id under Maya's address is still a 404.
        session_id = self.booked_id()
        paula = self.browser("paula@example.edu")
        self.assertEqual(paula.get(f"/students/5/sessions/{session_id}").status_code, 404)
        self.assertEqual(paula.get(f"/students/5/sessions/{2**63}").status_code, 404)

    def test_logged_out_visitors_are_sent_to_login(self):
        session_id = self.booked_id()
        response = app.test_client().get(f"/students/1/sessions/{session_id}")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])


if __name__ == "__main__":
    unittest.main()
