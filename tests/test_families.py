# tests/test_families.py checks the parent account rules in schema.sql (milestone 4):
#   - the 'parent' role
#   - children added by a parent, who have no email or password of their own
#   - the parent_students table that links a parent to each child
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# sqlite3 is Python's built-in database library (the same one the website uses).
import sqlite3

# unittest is Python's built-in testing tool.
import unittest

# pathlib finds schema.sql no matter which folder the tests are run from.
from pathlib import Path

# schema.sql lives one folder up from this file (tests/ -> project folder).
SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schema.sql"

# A fake but correctly shaped werkzeug password hash (the schema only accepts this shape).
FAKE_HASH = "scrypt:32768:8:1$fakesalt$fakehash"

# Reusable SQL. The ? marks are placeholders that sqlite3 fills in safely.
INSERT_USER = "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)"
INSERT_LINK = "INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)"


class FamilyTestCase(unittest.TestCase):
    """Shared setup: a fresh database with one of each kind of account."""

    def setUp(self):
        # A brand-new in-memory database for each test, built from the real schema.
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA_PATH.read_text())

        # A parent who logs in, two children with no login (siblings), a student with their own login,
        # a tutor, and an admin.
        self.parent = self.add("parent", "Paula", "Rivera", "paula@x.edu", FAKE_HASH)
        self.child1 = self.add("student", "Maya", "Rivera", None, None)
        self.child2 = self.add("student", "Leo", "Rivera", None, None)
        self.student = self.add("student", "Sam", "Lee", "sam@x.edu", FAKE_HASH)
        self.tutor = self.add("tutor", "Tia", "Ng", "tia@x.edu", FAKE_HASH)
        self.admin = self.add("admin", "Dana", "Admin", "admin@x.edu", FAKE_HASH)

    def tearDown(self):
        self.db.close()

    def add(self, role, first, last, email, password_hash):
        """Insert a user and return the new id."""
        return self.db.execute(INSERT_USER, (role, first, last, email, password_hash)).lastrowid

    def value(self, sql, params=()):
        """Run a query and return the first column of the first row."""
        return self.db.execute(sql, params).fetchone()[0]

    def assertRejected(self, sql, params=()):
        """The database must refuse this statement."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)


class TestParentRoleAndLoginFreeChildren(FamilyTestCase):

    def test_parent_role_is_allowed(self):
        self.assertEqual(self.value("SELECT role FROM users WHERE id = ?", (self.parent,)), "parent")

    def test_unknown_roles_are_still_rejected(self):
        for role in ["Parent", "guardian", "parents", ""]:
            with self.subTest(role=role):
                self.assertRejected(INSERT_USER, (role, "A", "B", "a@x.edu", FAKE_HASH))

    def test_a_student_can_have_no_login(self):
        row = self.db.execute("SELECT email, password_hash FROM users WHERE id = ?", (self.child1,)).fetchone()
        self.assertEqual(row, (None, None))

    def test_only_students_can_have_no_login(self):
        # Parents, tutors, and admins always log in themselves.
        for role in ["parent", "tutor", "admin"]:
            with self.subTest(role=role):
                self.assertRejected(INSERT_USER, (role, "A", "B", None, None))

    def test_half_a_login_is_rejected(self):
        # An email with no password (or a password with no email) is never allowed, for any role.
        for role in ["student", "parent", "tutor", "admin"]:
            with self.subTest(role=role):
                self.assertRejected(INSERT_USER, (role, "A", "B", "a@x.edu", None))
                self.assertRejected(INSERT_USER, (role, "A", "B", None, FAKE_HASH))

    def test_many_login_free_children_do_not_count_as_duplicate_emails(self):
        # UNIQUE ignores empty (NULL) values, so any number of children can have no email.
        self.add("student", "Third", "Rivera", None, None)
        self.assertEqual(self.value("SELECT count(*) FROM users WHERE email IS NULL"), 3)

    def test_blank_email_is_not_the_same_as_no_email(self):
        # '' is not NULL. A blank email must be rejected, not treated as "no login".
        self.assertRejected(INSERT_USER, ("student", "A", "B", "", FAKE_HASH))
        self.assertRejected(INSERT_USER, ("student", "A", "B", "", ""))

    def test_login_free_child_cannot_get_only_an_email_later(self):
        self.assertRejected("UPDATE users SET email = 'maya@x.edu' WHERE id = ?", (self.child1,))
        self.assertRejected("UPDATE users SET password_hash = ? WHERE id = ?", (FAKE_HASH, self.child1))

    def test_login_free_child_can_get_a_full_login_later(self):
        # An older child could get their own login one day: email and password together is fine.
        self.db.execute("UPDATE users SET email = 'maya@x.edu', password_hash = ? WHERE id = ?", (FAKE_HASH, self.child1))
        self.assertEqual(self.value("SELECT email FROM users WHERE id = ?", (self.child1,)), "maya@x.edu")

    def test_student_with_login_cannot_lose_just_the_password(self):
        self.assertRejected("UPDATE users SET password_hash = NULL WHERE id = ?", (self.student,))

    def test_tutor_cannot_lose_their_login(self):
        self.assertRejected("UPDATE users SET email = NULL, password_hash = NULL WHERE id = ?", (self.tutor,))

    def test_login_free_child_cannot_become_a_parent(self):
        self.assertRejected("UPDATE users SET role = 'parent' WHERE id = ?", (self.child1,))

    def test_login_free_child_can_own_a_purchase(self):
        # Packages and sessions belong to the child, so the booking rules from milestone 1 still apply.
        package = self.db.execute("INSERT INTO packages (name, minutes_included) VALUES ('Math', 300)").lastrowid
        self.db.execute(
            "INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (?, ?, 300)", (self.child1, package)
        )
        self.assertEqual(self.value("SELECT count(*) FROM purchases WHERE student_id = ?", (self.child1,)), 1)

    def test_a_parent_cannot_own_a_purchase(self):
        # A parent pays, but the hours always belong to a specific child.
        package = self.db.execute("INSERT INTO packages (name, minutes_included) VALUES ('Math', 300)").lastrowid
        self.assertRejected(
            "INSERT INTO purchases (student_id, package_id, minutes_purchased) VALUES (?, ?, 300)", (self.parent, package)
        )


class TestParentStudentLinks(FamilyTestCase):

    def test_parent_can_link_siblings(self):
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.db.execute(INSERT_LINK, (self.parent, self.child2))
        self.assertEqual(self.value("SELECT count(*) FROM parent_students WHERE parent_id = ?", (self.parent,)), 2)

    def test_parent_can_link_a_student_who_has_their_own_login(self):
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        self.assertEqual(self.value("SELECT status FROM parent_students"), "active")

    def test_child_can_have_two_parents(self):
        second = self.add("parent", "Carlos", "Rivera", "carlos@x.edu", FAKE_HASH)
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.db.execute(INSERT_LINK, (second, self.child1))
        self.assertEqual(self.value("SELECT count(*) FROM parent_students WHERE student_id = ?", (self.child1,)), 2)

    def test_link_must_be_parent_to_student(self):
        # Every wrong pairing of roles is refused.
        bad_pairs = {
            "student to student": (self.student, self.child1),
            "tutor to student": (self.tutor, self.child1),
            "admin to student": (self.admin, self.child1),
            "parent to tutor": (self.parent, self.tutor),
            "parent to admin": (self.parent, self.admin),
            "parent to parent": (self.parent, self.add("parent", "X", "Y", "x@x.edu", FAKE_HASH)),
            "child to parent (backwards)": (self.child1, self.parent),
        }
        for name, pair in bad_pairs.items():
            with self.subTest(pair=name):
                self.assertRejected(INSERT_LINK, pair)

    def test_link_to_missing_users_is_rejected(self):
        self.assertRejected(INSERT_LINK, (999, self.child1))
        self.assertRejected(INSERT_LINK, (self.parent, 999))
        self.assertRejected(INSERT_LINK, (None, self.child1))
        self.assertRejected(INSERT_LINK, (self.parent, None))

    def test_nobody_is_their_own_parent(self):
        self.assertRejected(INSERT_LINK, (self.parent, self.parent))

    def test_self_link_check_works_even_without_the_role_trigger(self):
        # The role trigger already blocks a self link (one account cannot be both parent and student),
        # so the test above never reaches the CHECK (parent_id <> student_id). Dropping the trigger in this
        # throwaway database proves the CHECK is a real second layer, not dead code.
        self.db.execute("DROP TRIGGER parent_students_roles_insert")
        self.assertRejected(INSERT_LINK, (self.parent, self.parent))

    def test_duplicate_link_is_rejected(self):
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.assertRejected(INSERT_LINK, (self.parent, self.child1))

    def test_links_are_never_deleted(self):
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.assertRejected("DELETE FROM parent_students")

    def test_link_cannot_be_moved(self):
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.assertRejected("UPDATE parent_students SET student_id = ?", (self.child2,))
        second = self.add("parent", "Carlos", "Rivera", "carlos@x.edu", FAKE_HASH)
        self.assertRejected("UPDATE parent_students SET parent_id = ?", (second,))

    def test_only_listed_statuses_are_allowed(self):
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        self.assertRejected("UPDATE parent_students SET status = 'deleted'")

    def test_last_parent_of_a_login_free_child_cannot_be_removed(self):
        # Without a parent, nobody could ever reach this child's account again.
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.assertRejected(
            "UPDATE parent_students SET status = 'removed' WHERE student_id = ?", (self.child1,)
        )

    def test_one_of_two_parents_can_be_removed(self):
        second = self.add("parent", "Carlos", "Rivera", "carlos@x.edu", FAKE_HASH)
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.db.execute(INSERT_LINK, (second, self.child1))
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = ?", (second,))
        self.assertEqual(self.value("SELECT status FROM parent_students WHERE parent_id = ?", (second,)), "removed")

    def test_removed_second_parent_does_not_count_as_a_backup(self):
        # Only ACTIVE links count. With the other parent already removed, the last active one must stay.
        second = self.add("parent", "Carlos", "Rivera", "carlos@x.edu", FAKE_HASH)
        self.db.execute(INSERT_LINK, (self.parent, self.child1))
        self.db.execute(INSERT_LINK, (second, self.child1))
        self.db.execute("UPDATE parent_students SET status = 'removed' WHERE parent_id = ?", (second,))
        self.assertRejected("UPDATE parent_students SET status = 'removed' WHERE parent_id = ?", (self.parent,))

    def test_parent_of_a_student_with_own_login_can_be_removed(self):
        # That student can still log in alone, so nobody gets locked out.
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        self.db.execute("UPDATE parent_students SET status = 'removed'")
        self.assertEqual(self.value("SELECT status FROM parent_students"), "removed")

    def test_removed_link_can_be_reactivated(self):
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        self.db.execute("UPDATE parent_students SET status = 'removed'")
        self.db.execute("UPDATE parent_students SET status = 'active'")
        self.assertEqual(self.value("SELECT status FROM parent_students"), "active")

    def test_updated_at_is_stamped_on_edit(self):
        self.db.execute(
            "INSERT INTO parent_students (parent_id, student_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (self.parent, self.student, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        self.db.execute("UPDATE parent_students SET status = 'removed'")
        self.assertNotEqual(self.value("SELECT updated_at FROM parent_students"), "2026-01-01T00:00:00Z")
        self.assertEqual(self.value("SELECT created_at FROM parent_students"), "2026-01-01T00:00:00Z")


class TestFamilyRolesStayFixed(FamilyTestCase):

    def test_linked_parent_cannot_change_role(self):
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        for role in ["student", "tutor", "admin"]:
            with self.subTest(role=role):
                self.assertRejected("UPDATE users SET role = ? WHERE id = ?", (role, self.parent))

    def test_linked_student_cannot_change_role(self):
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        for role in ["parent", "tutor", "admin"]:
            with self.subTest(role=role):
                self.assertRejected("UPDATE users SET role = ? WHERE id = ?", (role, self.student))

    def test_unlinked_accounts_can_still_change_role(self):
        # The rule only protects accounts that are part of a link.
        self.db.execute("UPDATE users SET role = 'admin' WHERE id = ?", (self.student,))
        self.assertEqual(self.value("SELECT role FROM users WHERE id = ?", (self.student,)), "admin")

    def test_saving_the_same_role_is_fine(self):
        # An edit form might save every column, including an unchanged role. That must not be blocked.
        self.db.execute(INSERT_LINK, (self.parent, self.student))
        self.db.execute("UPDATE users SET role = 'parent', first_name = 'Paola' WHERE id = ?", (self.parent,))
        self.assertEqual(self.value("SELECT first_name FROM users WHERE id = ?", (self.parent,)), "Paola")


if __name__ == "__main__":
    unittest.main()
