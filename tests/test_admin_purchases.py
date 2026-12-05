# tests/test_admin_purchases.py checks the packages and hours admin pages (milestone 8, step 3, Budom's decisions):
#   /admin/students/<id>                                     the student, parents, purchases, and admin history
#   /admin/students/<id>/purchases/new                       give the student a package
#   /admin/students/<id>/purchases/<purchase_id>/adjust      add or remove hours
#   /admin/students/<id>/purchases/<purchase_id>/<action>    revoke or restore a purchase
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

# The booking world: [1] Sam student (parent [10] Rob), [3] Dee student (deactivated), [4] Paula parent of
# [5] Maya (no login) and [7] José, [6] Dana admin, [8] Ada tutor (public), [9] Ben tutor (hidden).
# Packages: [1] "Math (10 hours)" 600 minutes (Ada), [2] "Writing (5 hours)" 300 minutes (Ben).
# Purchases: [1] Sam, package 1, 600 min (oldest). [2] Sam, package 1, 90 min. [3] Maya, package 1, 600 min.
# [4] José, package 2, 300 min. Ada's open slots include S1 (2 days 8 hours ahead). NOW is frozen.
# This file adds package [3] "Old Package" (retired).
from test_booking import NOW, UTC, BookingTestCase, at
from test_login import FAST_HASH

import app as app_module
from app import (
    ADD_PURCHASE_REPEAT_SECONDS, MAX_ADJUST_HOURS, MAX_ORDER_ID_LENGTH, PURCHASE_ACTIONS, app, parse_hours,
)

ADMIN = "admin@example.edu"


class AdminPurchasesTestCase(BookingTestCase):

    def setUp(self):
        super().setUp()
        self.run_sql("INSERT INTO packages (name, minutes_included, status) VALUES ('Old Package', 120, 'retired')")

    # --- helpers ---

    def send(self, path, data, client=None):
        """Load the page like a browser, then send its form with these fields. Returns the response."""
        client = client or self.browser(ADMIN)
        token = self.page_token(client, path)
        return client.post(path, data=dict(data, csrf_token=token))

    def adjust(self, purchase_id=1, hours="1", direction="add", reason="Goodwill credit", student_id=1, client=None):
        return self.send(f"/admin/students/{student_id}/purchases/{purchase_id}/adjust",
                         {"direction": direction, "hours": hours, "reason": reason}, client)

    def add_package(self, package_id="1", order_id="", reason="Paid by check", student_id=1, client=None):
        return self.send(f"/admin/students/{student_id}/purchases/new",
                         {"package_id": package_id, "order_id": order_id, "reason": reason}, client)

    def purchase_action(self, purchase_id, action, reason="Refunded", student_id=1, client=None):
        return self.send(f"/admin/students/{student_id}/purchases/{purchase_id}/{action}", {"reason": reason}, client)

    def purchase(self, purchase_id):
        return self.rows("SELECT * FROM purchases WHERE id = ?", (purchase_id,))[0]

    def records(self):
        """Every admin_actions row as (action, user_id, purchase_id, minutes_change, reason), oldest first."""
        return [tuple(row) for row in self.rows(
            "SELECT action, user_id, purchase_id, minutes_change, reason FROM admin_actions ORDER BY id"
        )]

    def error(self, response):
        """The page's error message, or None."""
        match = re.search(r'<p class="form-error" role="alert">(.*?)</p>', response.get_data(as_text=True), re.S)
        return match.group(1).strip() if match else None

    def items(self, html, list_id):
        match = re.search(rf'<ul class="session-list" id="{list_id}">(.*?)</ul>', html, re.S)
        if match is None:
            return []
        return [" ".join(re.sub(r"<[^>]+>", " ", item).split()) for item in re.findall(r"<li>(.*?)</li>", match.group(1), re.S)]


class TestRecordRules(AdminPurchasesTestCase):
    """The database rules added to admin_actions in step 3, tried directly."""

    SQL = ("INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, minutes_change, reason) "
           "VALUES (6, ?, ?, ?, ?, 'x')")

    def test_valid_purchase_records(self):
        self.run_sql(self.SQL, ("adjust_minutes", 1, 1, 60))
        self.run_sql(self.SQL, ("adjust_minutes", 1, 1, -30))
        for action in ["add_purchase", "revoke_purchase", "restore_purchase"]:
            self.run_sql(self.SQL, (action, 1, 2, None))
        self.assertEqual(len(self.records()), 5)

    def test_the_purchase_must_belong_to_the_student(self):
        for user_id, purchase_id in [(5, 1), (1, 3), (1, None), (1, 999), (8, 1)]:
            with self.subTest(user_id=user_id, purchase_id=purchase_id):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, ("revoke_purchase", user_id, purchase_id, None))

    def test_tutor_actions_name_no_purchase(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql(self.SQL, ("hide_tutor", 8, 1, None))

    def test_only_adjustments_carry_an_amount_and_always_do(self):
        for action, change in [("adjust_minutes", None), ("adjust_minutes", 0), ("adjust_minutes", 1.5),
                               ("revoke_purchase", 60), ("add_purchase", 60)]:
            with self.subTest(action=action, change=change):
                with self.assertRaises(sqlite3.IntegrityError):
                    self.run_sql(self.SQL, (action, 1, 1, change))
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql(self.SQL.replace("VALUES (6, ?, ?, ?, ?", "VALUES (6, ?, ?, NULL, ?"), ("hide_tutor", 8, 60))


class TestParseHours(unittest.TestCase):

    def test_accepted_amounts(self):
        for text, minutes in [("1", 60), ("1.5", 90), ("0.5", 30), (".5", 30), ("2.50", 150), (" 3 ", 180),
                              ("20", 1200), ("20.0", 1200), ("020", 1200), ("1.0", 60)]:
            with self.subTest(text=text):
                self.assertEqual(parse_hours(text), (minutes, None))

    def test_refused_amounts(self):
        for text in ["", "   ", "abc", "-1", "+1", "1,5", "1e1", "1.5.5", "1/2", "½", "١", "1 5", "0x1",
                     "1.555", "1000", "nan", "inf", "\x00"]:
            with self.subTest(text=repr(text)):
                minutes, error = parse_hours(text)
                self.assertIsNone(minutes)
                self.assertIsNotNone(error)

    def test_half_hour_steps_only(self):
        for text in ["0.25", "0.01", "1.1", "0.75", "1.33"]:
            with self.subTest(text=text):
                self.assertEqual(parse_hours(text), (None, app_module.HOURS_STEP_ERROR))

    def test_zero_and_too_many(self):
        for text in ["0", "0.0", ".0", "00"]:
            with self.subTest(text=text):
                self.assertEqual(parse_hours(text), (None, app_module.HOURS_ZERO_ERROR))
        self.assertEqual(parse_hours(str(MAX_ADJUST_HOURS + 0.5)), (None, app_module.HOURS_TOO_MANY_ERROR))
        self.assertEqual(parse_hours("99"), (None, app_module.HOURS_TOO_MANY_ERROR))


class TestWhoCanUseIt(AdminPurchasesTestCase):

    PATHS = ["/admin/students/1", "/admin/students/1/purchases/new", "/admin/students/1/purchases/1/adjust",
             "/admin/students/1/purchases/1/revoke", "/admin/students/1/purchases/1/restore"]

    def test_other_roles_get_403_even_for_their_own_student(self):
        for email in ["sam@example.edu", "rob@example.edu", "ada@example.edu"]:
            client = self.browser(email)
            for path in self.PATHS:
                with self.subTest(email=email, path=path):
                    self.assertEqual(client.get(path).status_code, 403)

    def test_a_family_member_cannot_post_either(self):
        client = self.browser("sam@example.edu")
        token = self.page_token(client, "/students/1/dashboard")
        response = client.post("/admin/students/1/purchases/1/adjust",
                               data={"csrf_token": token, "direction": "add", "hours": "20", "reason": "x"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 0)

    def test_logged_out_visitors_are_sent_to_log_in(self):
        for path in self.PATHS:
            with self.subTest(path=path):
                self.assertTrue(app.test_client().get(path).headers["Location"].startswith("/login"))

    def test_not_a_student_or_not_this_students_purchase_is_404(self):
        client = self.browser(ADMIN)
        for path in ["/admin/students/8", "/admin/students/4", "/admin/students/6", "/admin/students/999",
                     "/admin/students/99999999999999999999", "/admin/students/8/purchases/new",
                     # Purchase 3 is Maya's, not Sam's.
                     "/admin/students/1/purchases/3/adjust", "/admin/students/1/purchases/3/revoke",
                     "/admin/students/5/purchases/1/adjust", "/admin/students/1/purchases/999/adjust",
                     "/admin/students/1/purchases/99999999999999999999/adjust",
                     "/admin/students/1/purchases/1/delete", "/admin/students/1/purchases/1/REVOKE"]:
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)

    def test_missing_csrf_token_changes_nothing(self):
        client = self.browser(ADMIN)
        posts = [("/admin/students/1/purchases/1/adjust", {"direction": "add", "hours": "1", "reason": "x"}),
                 ("/admin/students/1/purchases/new", {"package_id": "1", "reason": "x"}),
                 ("/admin/students/1/purchases/2/revoke", {"reason": "x"})]
        for path, data in posts:
            with self.subTest(path=path):
                self.assertEqual(client.post(path, data=data).status_code, 400)
        self.assertEqual(self.records(), [])
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 4)

    def test_every_form_carries_its_own_csrf_token(self):
        # The nav's Log out form has a token too, so this reads the token from inside each page's own form.
        client = self.browser(ADMIN)
        for path in ["/admin/students/1/purchases/new", "/admin/students/1/purchases/1/adjust",
                     "/admin/students/1/purchases/2/revoke"]:
            with self.subTest(path=path):
                html = client.get(path).get_data(as_text=True)
                form = re.search(rf'<form class="auth-form" method="post" action="{re.escape(path)}".*?</form>', html, re.S)
                self.assertIsNotNone(form)
                self.assertIn('name="csrf_token"', form.group(0))


class TestStudentPage(AdminPurchasesTestCase):

    def test_admin_home_links_each_student_here(self):
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        self.assertIn('href="/admin/students/1">Manage</a>', html)

    def test_shows_the_student_parents_and_every_purchase(self):
        self.run_sql("UPDATE purchases SET minutes_adjusted = -30, external_order_id = 'SHOP-9' WHERE id = 2")
        html = self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True)
        self.assertIn("<h1>Sam Lee</h1>", html)
        self.assertIn("sam@example.edu", html)
        self.assertEqual(self.items(html, "parents"), ["Rob Lee · rob@example.edu"])
        purchases = self.items(html, "purchases")
        self.assertEqual(len(purchases), 2)
        self.assertIn("Bought 10 hours · used 0 minutes · 10 hours left", purchases[0])
        self.assertIn("order SHOP-9", purchases[1])
        self.assertIn("Bought 1 hour 30 minutes · adjusted -30 minutes · used 0 minutes · 1 hour left", purchases[1])
        self.assertNotIn(FAST_HASH, html)

    def test_a_child_with_no_login_and_her_parent(self):
        html = self.browser(ADMIN).get("/admin/students/5").get_data(as_text=True)
        self.assertIn("No login (managed by a parent)", html)
        self.assertEqual(self.items(html, "parents"), ["Paula Rivera · paula@example.edu"])

    def test_a_removed_parent_link_is_not_listed(self):
        self.run_sql("UPDATE parent_students SET status = 'removed' WHERE parent_id = 10")
        html = self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True)
        self.assertIn("No linked parents.", html)

    def test_revoked_purchases_are_listed_with_restore_only(self):
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        html = self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True)
        self.assertIn("Revoked", self.items(html, "purchases")[1])
        self.assertIn('href="/admin/students/1/purchases/2/restore"', html)
        self.assertNotIn('href="/admin/students/1/purchases/2/adjust"', html)
        self.assertNotIn('href="/admin/students/1/purchases/2/revoke"', html)

    def test_a_deactivated_student_still_opens(self):
        html = self.browser(ADMIN).get("/admin/students/3").get_data(as_text=True)
        self.assertIn("Deactivated", html)
        self.assertIn("No packages yet.", html)

    def test_history_shows_only_this_student(self):
        self.adjust(1, "1", reason="For Sam")
        self.adjust(3, "1", reason="For Maya", student_id=5)
        html = self.browser(ADMIN).get("/admin/students/1").get_data(as_text=True)
        history = self.items(html, "history")
        self.assertEqual(len(history), 1)
        self.assertTrue(history[0].endswith("Dana Admin added 1 hour to Math (10 hours) for Sam Lee · For Sam"))


class TestAdjustHours(AdminPurchasesTestCase):

    def test_add_hours(self):
        response = self.adjust(1, "1.5", "add", "Goodwill credit")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/admin/students/1")
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 90)
        self.assertEqual(self.records(), [("adjust_minutes", 1, 1, 90, "Goodwill credit")])

    def test_remove_hours(self):
        self.adjust(1, "2", "remove", "Correction")
        self.assertEqual(self.purchase(1)["minutes_adjusted"], -120)
        self.assertEqual(self.records(), [("adjust_minutes", 1, 1, -120, "Correction")])

    def test_the_family_dashboard_shows_the_new_total(self):
        self.adjust(2, "1", "add")
        html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertIn("2 hours 30 minutes", html)

    def test_removing_exactly_what_is_left_is_fine(self):
        # Purchase 2 has 90 minutes and none used.
        self.assertEqual(self.adjust(2, "1.5", "remove").status_code, 302)
        row = self.purchase(2)
        self.assertEqual(row["minutes_purchased"] + row["minutes_adjusted"] - row["minutes_used"], 0)

    def test_removing_more_than_is_left_is_refused(self):
        response = self.adjust(2, "2", "remove")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response),
                         "Only 1 hour 30 minutes left on this package, so at most that can be removed.")
        self.assertEqual(self.purchase(2)["minutes_adjusted"], 0)
        self.assertEqual(self.records(), [])

    def test_used_minutes_count_against_what_can_be_removed(self):
        # Booking a 60-minute session on purchase 1 leaves 540 minutes (9 hours).
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.assertEqual(self.purchase(1)["minutes_used"], 60)
        self.assertEqual(self.adjust(1, "9.5", "remove").status_code, 400)
        self.assertEqual(self.adjust(1, "9", "remove").status_code, 302)

    def test_the_largest_change_allowed(self):
        self.assertEqual(self.adjust(1, str(MAX_ADJUST_HOURS)).status_code, 302)
        response = self.adjust(1, str(MAX_ADJUST_HOURS + 0.5))
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), app_module.HOURS_TOO_MANY_ERROR)

    def test_bad_hours_show_the_right_message(self):
        for hours, message in [("", app_module.HOURS_EMPTY_ERROR), ("abc", app_module.HOURS_FORMAT_ERROR),
                               ("-1", app_module.HOURS_FORMAT_ERROR), ("0.25", app_module.HOURS_STEP_ERROR),
                               ("0", app_module.HOURS_ZERO_ERROR)]:
            with self.subTest(hours=hours):
                response = self.adjust(1, hours)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.error(response), str(escape(message)))
        self.assertEqual(self.records(), [])

    def test_direction_must_be_add_or_remove(self):
        for direction in ["", "both", "ADD", "-"]:
            with self.subTest(direction=direction):
                response = self.adjust(1, "1", direction)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.error(response), app_module.DIRECTION_ERROR)
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 0)

    def test_a_reason_is_required(self):
        response = self.adjust(1, "1", "add", "  ")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), "Write a short reason first.")
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 0)

    def test_typed_values_are_kept_after_a_mistake(self):
        html = self.adjust(1, "0.25", "remove", "Typo fix").get_data(as_text=True)
        self.assertIn('value="0.25"', html)
        self.assertIn('value="Typo fix"', html)
        self.assertIn('value="remove" checked', html)

    def test_a_revoked_purchase_cannot_change(self):
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        html = self.browser(ADMIN).get("/admin/students/1/purchases/2/adjust").get_data(as_text=True)
        self.assertIn(app_module.PURCHASE_NOT_ACTIVE_ERROR, html)
        self.assertNotIn('name="hours"', html)
        self.assertEqual(self.adjust(2, "1").status_code, 400)
        self.assertEqual(self.purchase(2)["minutes_adjusted"], 0)

    def test_a_double_click_changes_once(self):
        client = self.browser(ADMIN)
        path = "/admin/students/1/purchases/1/adjust"
        token = self.page_token(client, path)
        data = {"csrf_token": token, "direction": "add", "hours": "1", "reason": "Credit"}
        self.assertEqual(client.post(path, data=data).status_code, 302)
        second = client.post(path, data=data)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(self.error(second), app_module.ADJUST_REPEAT_ERROR)
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 60)

    def test_a_different_change_or_a_minute_later_is_fine(self):
        self.adjust(1, "1")
        self.assertEqual(self.adjust(1, "1", "remove").status_code, 302)
        self.assertEqual(self.adjust(2, "1").status_code, 302)
        # The first +1 hour was at NOW. One second short of the wait is still refused; the full wait is fine.
        with patch("app.utc_now", return_value=NOW + timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS - 1)):
            self.assertEqual(self.adjust(1, "1").status_code, 400)
        with patch("app.utc_now", return_value=NOW + timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS)):
            self.assertEqual(self.adjust(1, "1").status_code, 302)
        self.assertEqual(self.purchase(1)["minutes_adjusted"], 60)

    def test_the_database_update_refuses_on_its_own(self):
        # As if a booking used the minutes in the split second after the page's own check: the app's check is
        # fed an old balance, so only the UPDATE's rule stands between the balance and going below zero.
        real = app_module.admin_purchase
        stale = lambda student_id, purchase_id: dict(real(student_id, purchase_id), minutes_left=10_000)
        with patch("app.admin_purchase", side_effect=stale):
            response = self.adjust(2, "2", "remove")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), app_module.PURCHASE_CHANGED_ERROR)
        self.assertEqual(self.purchase(2)["minutes_adjusted"], 0)
        self.assertEqual(self.records(), [])

    def test_the_database_update_refuses_a_revoked_purchase_on_its_own(self):
        # As if the purchase was revoked in the split second after the page's own check.
        self.run_sql("UPDATE purchases SET status = 'revoked' WHERE id = 2")
        real = app_module.admin_purchase
        stale = lambda student_id, purchase_id: dict(real(student_id, purchase_id), status="active")
        with patch("app.admin_purchase", side_effect=stale):
            self.assertEqual(self.adjust(2, "1").status_code, 400)
        self.assertEqual(self.purchase(2)["minutes_adjusted"], 0)
        self.assertEqual(self.records(), [])

    def test_the_database_check_is_the_last_lock(self):
        # Even a direct write that skips the app cannot make a balance negative (schema.sql, purchases CHECK).
        with self.assertRaises(sqlite3.IntegrityError):
            self.run_sql("UPDATE purchases SET minutes_adjusted = -91 WHERE id = 2")


class TestAddPackage(AdminPurchasesTestCase):

    def test_add_a_package(self):
        response = self.add_package("2", "SHOP-123", "Paid by check")
        self.assertEqual(response.status_code, 302)
        row = self.rows("SELECT * FROM purchases ORDER BY id DESC LIMIT 1")[0]
        self.assertEqual((row["student_id"], row["package_id"], row["minutes_purchased"], row["external_order_id"],
                          row["purchased_at"], row["status"]), (1, 2, 300, "SHOP-123", NOW.strftime(UTC), "active"))
        self.assertEqual(self.records(), [("add_purchase", 1, row["id"], None, "Paid by check")])

    def test_the_order_number_is_optional(self):
        self.add_package("1", "  ")
        self.assertIsNone(self.rows("SELECT external_order_id FROM purchases ORDER BY id DESC LIMIT 1")[0][0])

    def test_it_shows_on_the_family_dashboard(self):
        self.add_package("2")
        html = self.browser("paula@example.edu").get("/students/5/dashboard").get_data(as_text=True)
        self.assertNotIn("Writing (5 hours)", html)
        self.add_package("2", student_id=5)
        html = self.browser("paula@example.edu").get("/students/5/dashboard").get_data(as_text=True)
        self.assertIn("Writing (5 hours)", html)

    def test_only_packages_for_sale_are_offered_and_accepted(self):
        html = self.browser(ADMIN).get("/admin/students/1/purchases/new").get_data(as_text=True)
        self.assertIn("Math (10 hours)", html)
        self.assertNotIn("Old Package", html)
        for package_id in ["3", "999", "", "abc", "1.0", "-1"]:
            with self.subTest(package_id=package_id):
                response = self.add_package(package_id)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.error(response), app_module.PACKAGE_CHOICE_ERROR)
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 4)

    def test_a_package_retired_while_the_page_was_open(self):
        real_query = app_module.db.query
        # The page's own list still offers package 2, as if it loaded before the package was retired.
        self.run_sql("UPDATE packages SET status = 'retired' WHERE id = 2")
        offered = [{"id": 2, "name": "Writing (5 hours)", "minutes_included": 300}]
        fake = lambda sql, params=(), one=False: offered if "FROM packages WHERE status = 'active'" in sql else real_query(sql, params, one)
        with patch("app.db.query", side_effect=fake):
            response = self.add_package("2")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 4)
        self.assertEqual(self.records(), [])

    def test_bad_order_numbers(self):
        for order_id in ["SHOP 1", "SHOP\t1", "x" * (MAX_ORDER_ID_LENGTH + 1), "a\x00b"]:
            with self.subTest(order_id=repr(order_id)[:20]):
                response = self.add_package("1", order_id)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.error(response), app_module.ORDER_ID_ERROR)
        self.assertEqual(self.add_package("1", "x" * MAX_ORDER_ID_LENGTH).status_code, 302)

    def test_an_order_number_already_used(self):
        self.run_sql("UPDATE purchases SET external_order_id = 'SHOP-1' WHERE id = 3")
        response = self.add_package("1", "SHOP-1")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.error(response), app_module.ORDER_ID_TAKEN_ERROR)
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 4)
        self.assertEqual(self.records(), [])

    def test_any_other_database_refusal_is_a_real_error_and_saves_nothing(self):
        # Only a taken order number gets the friendly message. Here the record is refused for another reason (a
        # reason with a line break, which the database forbids), so the error must surface, not be disguised as
        # "order number taken", and the new purchase must be undone with it.
        with patch.dict(app.config, PROPAGATE_EXCEPTIONS=True), \
                patch("app.clean_admin_reason", return_value=("two\nlines", None)):
            with self.assertRaises(sqlite3.IntegrityError):
                self.add_package("1", "SHOP-55")
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 4)
        self.assertEqual(self.records(), [])

    def test_a_double_click_adds_one_package(self):
        client = self.browser(ADMIN)
        path = "/admin/students/1/purchases/new"
        token = self.page_token(client, path)
        data = {"csrf_token": token, "package_id": "1", "order_id": "", "reason": "Scholarship"}
        self.assertEqual(client.post(path, data=data).status_code, 302)
        second = client.post(path, data=data)
        self.assertEqual(second.status_code, 400)
        self.assertEqual(self.error(second), app_module.ADD_PURCHASE_REPEAT_ERROR)
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 5)

    def test_another_package_or_a_minute_later_is_fine(self):
        self.add_package("1")
        self.assertEqual(self.add_package("2").status_code, 302)
        self.assertEqual(self.add_package("1", student_id=5).status_code, 302)
        with patch("app.utc_now", return_value=NOW + timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS - 1)):
            self.assertEqual(self.add_package("1").status_code, 400)
        with patch("app.utc_now", return_value=NOW + timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS)):
            self.assertEqual(self.add_package("1").status_code, 302)
        self.assertEqual(self.db_value("SELECT count(*) FROM purchases"), 8)

    def test_a_reason_is_required_and_typed_values_are_kept(self):
        response = self.add_package("2", "SHOP-7", "")
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn('value="SHOP-7"', html)
        self.assertIn('<option value="2" selected>', html)


class TestRevokeAndRestore(AdminPurchasesTestCase):

    def test_revoke(self):
        response = self.purchase_action(2, "revoke", "Refunded")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.purchase(2)["status"], "revoked")
        self.assertEqual(self.records(), [("revoke_purchase", 1, 2, None, "Refunded")])
        # The family's dashboard no longer shows it, and booking cannot pick it.
        html = self.browser("sam@example.edu").get("/students/1/dashboard").get_data(as_text=True)
        self.assertNotIn("1 hour 30 minutes", html)
        self.book(self.browser("sam@example.edu"), 1, "S1", purchase_id="2")
        self.assertEqual(self.sessions(), [])

    def test_restore(self):
        self.purchase_action(2, "revoke")
        self.purchase_action(2, "restore", "Refund cancelled")
        self.assertEqual(self.purchase(2)["status"], "active")
        self.assertEqual([record[0] for record in self.records()], ["revoke_purchase", "restore_purchase"])

    def test_only_from_the_other_state(self):
        self.assertEqual(self.purchase_action(2, "restore").status_code, 400)
        self.purchase_action(2, "revoke")
        self.assertEqual(self.purchase_action(2, "revoke").status_code, 400)
        self.assertEqual(len(self.records()), 1)

    def test_sessions_that_have_not_ended_block_revoking(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        session_id = self.sessions()[0]["id"]
        client = self.browser(ADMIN)
        html = client.get("/admin/students/1/purchases/1/revoke").get_data(as_text=True)
        self.assertIn(app_module.REVOKE_BLOCKED_ERROR, html)
        self.assertIn(f'href="/students/1/sessions/{session_id}"', html)
        self.assertNotIn('name="reason"', html)
        token = self.page_token(client, "/admin/students/1/purchases/2/revoke")
        response = client.post("/admin/students/1/purchases/1/revoke", data={"csrf_token": token, "reason": "x"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.purchase(1)["status"], "active")
        self.assertEqual(self.records(), [])

    def test_the_block_ends_exactly_when_the_session_ends(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.assertEqual(self.sessions()[0]["end_at"], at(days=2, hours=9))
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=9) - timedelta(seconds=1)):
            self.assertEqual(self.purchase_action(1, "revoke").status_code, 400)
        with patch("app.utc_now", return_value=NOW + timedelta(days=2, hours=9)):
            self.assertEqual(self.purchase_action(1, "revoke").status_code, 302)

    def test_a_session_on_another_purchase_does_not_block(self):
        self.book(self.browser("sam@example.edu"), 1, "S1")
        self.assertEqual(self.purchase_action(2, "revoke").status_code, 302)

    def test_the_database_update_refuses_on_its_own(self):
        # As if the session was booked in the split second after the page's own check.
        self.book(self.browser("sam@example.edu"), 1, "S1")
        real = app_module.admin_purchase
        stale = lambda student_id, purchase_id: dict(real(student_id, purchase_id), upcoming_count=0)
        with patch("app.admin_purchase", side_effect=stale):
            self.assertEqual(self.purchase_action(1, "revoke").status_code, 400)
        self.assertEqual(self.purchase(1)["status"], "active")
        self.assertEqual(self.records(), [])

    def test_restore_update_refuses_on_its_own(self):
        real = app_module.admin_purchase
        stale = lambda student_id, purchase_id: dict(real(student_id, purchase_id), status="revoked")
        with patch("app.admin_purchase", side_effect=stale):
            self.assertEqual(self.purchase_action(2, "restore").status_code, 400)
        self.assertEqual(self.records(), [])

    def test_the_confirm_page_explains(self):
        html = self.browser(ADMIN).get("/admin/students/1/purchases/2/revoke").get_data(as_text=True)
        self.assertIn(str(escape(PURCHASE_ACTIONS["revoke"]["explain"])), html)


class TestRecentActionWords(AdminPurchasesTestCase):

    def test_each_purchase_action_in_words(self):
        self.adjust(1, "1", "add", "Credit")
        self.adjust(1, "0.5", "remove", "Fix")
        self.add_package("2", reason="Scholarship")
        self.purchase_action(2, "revoke", "Refunded")
        self.purchase_action(2, "restore", "Undo")
        html = self.browser(ADMIN).get("/admin").get_data(as_text=True)
        items = self.items(html, "recent-actions")
        expected = [
            "Dana Admin restored Math (10 hours) for Sam Lee · Undo",
            "Dana Admin revoked Math (10 hours) for Sam Lee · Refunded",
            "Dana Admin added the package Writing (5 hours) for Sam Lee · Scholarship",
            "Dana Admin removed 30 minutes from Math (10 hours) for Sam Lee · Fix",
            "Dana Admin added 1 hour to Math (10 hours) for Sam Lee · Credit",
        ]
        self.assertEqual(len(items), len(expected))
        for item, ending in zip(items, expected):
            with self.subTest(ending=ending):
                self.assertTrue(item.endswith(ending), item)


if __name__ == "__main__":
    unittest.main()
