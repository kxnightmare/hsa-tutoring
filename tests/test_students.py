# tests/test_students.py checks the student sign-up tables in schema.sql (milestone 4):
#   - student_profiles: graduation year and an optional parent contact
#   - student_intake: the multiple-choice welcome step answers
#   - student_intake_subjects: which subjects the student picked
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
INSERT_PROFILE = (
    "INSERT INTO student_profiles (user_id, graduation_year, parent_first_name, parent_last_name, parent_email) "
    "VALUES (?, ?, ?, ?, ?)"
)
INSERT_INTAKE = "INSERT INTO student_intake (student_id, format_preference, goal) VALUES (?, ?, ?)"
INSERT_PICK = "INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)"


class StudentTestCase(unittest.TestCase):
    """Shared setup: a fresh database with a few accounts and subjects."""

    def setUp(self):
        # A brand-new in-memory database for each test, built from the real schema.
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA_PATH.read_text())

        self.student = self.add("student", "Sam", "Lee", "sam@x.edu", FAKE_HASH)
        self.child = self.add("student", "Maya", "Rivera", None, None)  # added by a parent, no login
        self.parent = self.add("parent", "Paula", "Rivera", "paula@x.edu", FAKE_HASH)
        self.tutor = self.add("tutor", "Tia", "Ng", "tia@x.edu", FAKE_HASH)
        self.admin = self.add("admin", "Dana", "Admin", "admin@x.edu", FAKE_HASH)

        # Two active subjects and one retired one.
        self.algebra = self.db.execute("INSERT INTO subjects (name) VALUES ('Algebra')").lastrowid
        self.biology = self.db.execute("INSERT INTO subjects (name) VALUES ('Biology')").lastrowid
        self.latin = self.db.execute("INSERT INTO subjects (name) VALUES ('Latin')").lastrowid
        self.db.execute("UPDATE subjects SET status = 'retired' WHERE id = ?", (self.latin,))

    def tearDown(self):
        self.db.close()

    def add(self, role, first, last, email, password_hash):
        """Insert a user and return the new id."""
        return self.db.execute(INSERT_USER, (role, first, last, email, password_hash)).lastrowid

    def profile(self, user_id, year=2031, parent=(None, None, None)):
        """Insert a student profile with an optional (first, last, email) parent contact."""
        self.db.execute(INSERT_PROFILE, (user_id, year, *parent))

    def value(self, sql, params=()):
        """Run a query and return the first column of the first row."""
        return self.db.execute(sql, params).fetchone()[0]

    def assertRejected(self, sql, params=()):
        """The database must refuse this statement."""
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(sql, params)


class TestStudentProfiles(StudentTestCase):

    def test_student_with_and_without_login_can_have_a_profile(self):
        self.profile(self.student)
        self.profile(self.child)
        self.assertEqual(self.value("SELECT count(*) FROM student_profiles"), 2)

    def test_only_students_can_have_a_profile(self):
        for name, user_id in {"parent": self.parent, "tutor": self.tutor, "admin": self.admin}.items():
            with self.subTest(role=name):
                self.assertRejected(INSERT_PROFILE, (user_id, 2031, None, None, None))

    def test_missing_user_is_rejected(self):
        self.assertRejected(INSERT_PROFILE, (999, 2031, None, None, None))

    def test_one_profile_per_student(self):
        self.profile(self.student)
        self.assertRejected(INSERT_PROFILE, (self.student, 2032, None, None, None))

    def test_profile_cannot_be_moved_to_a_non_student(self):
        self.profile(self.student)
        self.assertRejected("UPDATE student_profiles SET user_id = ? WHERE user_id = ?", (self.tutor, self.student))

    def test_student_with_profile_must_stay_a_student(self):
        self.profile(self.student)
        for role in ["parent", "tutor", "admin"]:
            with self.subTest(role=role):
                self.assertRejected("UPDATE users SET role = ? WHERE id = ?", (role, self.student))

    def test_graduation_year_is_required(self):
        self.assertRejected(INSERT_PROFILE, (self.student, None, None, None, None))

    def test_graduation_year_safety_net(self):
        # The database only blocks nonsense. The real range (this year up to 13 ahead) lives in the form.
        for good in [2000, 2026, 2039, 2100]:
            with self.subTest(year=good):
                self.profile(self.add("student", "A", "B", f"a{good}@x.edu", FAKE_HASH), year=good)
        for bad in [1999, 2101, 20031, 0, -2031]:
            with self.subTest(year=bad):
                self.assertRejected(INSERT_PROFILE, (self.student, bad, None, None, None))

    def test_graduation_year_must_be_a_whole_number(self):
        # Decimals, words, mixed text, and raw bytes are refused.
        for bad in [2031.5, "twenty", "2031abc", " 2031x", b"2031", ""]:
            with self.subTest(year=repr(bad)):
                self.assertRejected(INSERT_PROFILE, (self.student, bad, None, None, None))

    def test_text_that_is_exactly_a_year_is_stored_as_a_real_number(self):
        # "Type affinity": an INTEGER column turns text like '2031' into the number 2031 BEFORE the CHECK runs.
        # A form always sends text, so this matters: what lands in the database is still a true integer.
        self.db.execute(INSERT_PROFILE, (self.student, "2031", None, None, None))
        self.assertEqual(
            self.db.execute("SELECT graduation_year, typeof(graduation_year) FROM student_profiles").fetchone(),
            (2031, "integer"),
        )

    def test_full_parent_contact_is_accepted(self):
        self.profile(self.student, parent=("Paula", "Lee", "paula.lee@x.edu"))
        self.assertEqual(self.value("SELECT parent_email FROM student_profiles"), "paula.lee@x.edu")

    def test_half_a_parent_contact_is_rejected(self):
        # First, last, and email go together, or none of them.
        partial = [
            ("Paula", None, None), (None, "Lee", None), (None, None, "p@x.edu"),
            ("Paula", "Lee", None), ("Paula", None, "p@x.edu"), (None, "Lee", "p@x.edu"),
        ]
        for parent in partial:
            with self.subTest(parent=parent):
                self.assertRejected(INSERT_PROFILE, (self.student, 2031, *parent))

    def test_parent_contact_cannot_be_half_removed_later(self):
        self.profile(self.student, parent=("Paula", "Lee", "paula.lee@x.edu"))
        self.assertRejected("UPDATE student_profiles SET parent_email = NULL")
        # Removing all three together is fine.
        self.db.execute("UPDATE student_profiles SET parent_first_name = NULL, parent_last_name = NULL, parent_email = NULL")

    def test_parent_names_follow_the_same_rules_as_user_names(self):
        bad_names = ["", " Paula", "Paula ", "Pau\nla", "Pau\tla", "Pau\x00la", "=HYPERLINK(1)", "+1", "@x", "x" * 101]
        for bad in bad_names:
            with self.subTest(first=repr(bad)):
                self.assertRejected(INSERT_PROFILE, (self.student, 2031, bad, "Lee", "p@x.edu"))
            with self.subTest(last=repr(bad)):
                self.assertRejected(INSERT_PROFILE, (self.student, 2031, "Paula", bad, "p@x.edu"))

    def test_hyphens_apostrophes_and_accents_in_parent_names_are_fine(self):
        self.profile(self.student, parent=("Mary-Kate", "O'Néill", "mk@x.edu"))
        self.assertEqual(self.value("SELECT parent_last_name FROM student_profiles"), "O'Néill")

    def test_parent_email_shape_rules(self):
        bad_emails = ["", "paula", "paula@", "@x.edu", "paula@x", "pa ula@x.edu", "p@x.edu\n", "p\x00@x.edu", "a" * 250 + "@x.edu"]
        for bad in bad_emails:
            with self.subTest(email=repr(bad)):
                self.assertRejected(INSERT_PROFILE, (self.student, 2031, "Paula", "Lee", bad))

    def test_siblings_can_list_the_same_parent_email(self):
        # parent_email is a contact, not a login, so it does not have to be unique.
        sibling = self.add("student", "Kim", "Lee", "kim@x.edu", FAKE_HASH)
        self.profile(self.student, parent=("Paula", "Lee", "paula.lee@x.edu"))
        self.profile(sibling, parent=("Paula", "Lee", "paula.lee@x.edu"))
        self.assertEqual(self.value("SELECT count(*) FROM student_profiles WHERE parent_email = 'paula.lee@x.edu'"), 2)

    def test_profiles_are_never_deleted(self):
        self.profile(self.student)
        self.assertRejected("DELETE FROM student_profiles")

    def test_updated_at_is_stamped_on_edit(self):
        self.db.execute(
            "INSERT INTO student_profiles (user_id, graduation_year, created_at, updated_at) VALUES (?, 2031, ?, ?)",
            (self.student, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        self.db.execute("UPDATE student_profiles SET graduation_year = 2032")
        self.assertNotEqual(self.value("SELECT updated_at FROM student_profiles"), "2026-01-01T00:00:00Z")


class TestStudentIntake(StudentTestCase):

    def setUp(self):
        super().setUp()
        # Intake needs a finished profile first.
        self.profile(self.student)

    def test_valid_answers_are_accepted(self):
        for fmt in ["online", "in_person", "either"]:
            for goal in ["test_prep", "class_help", "getting_ahead", "other"]:
                with self.subTest(format=fmt, goal=goal):
                    # A new student for each combination, since each student has only one intake row.
                    sid =self.add("student", "A", "B", f"{fmt}.{goal}@x.edu", FAKE_HASH)
                    self.profile(sid)
                    self.db.execute(INSERT_INTAKE, (sid, fmt, goal))

    def test_unknown_answers_are_rejected(self):
        for fmt, goal in [("Online", "test_prep"), ("in person", "test_prep"), ("both", "test_prep"),
                          ("online", "Test_Prep"), ("online", "fun"), ("online", ""), (None, "other"), ("online", None)]:
            with self.subTest(format=fmt, goal=goal):
                self.assertRejected(INSERT_INTAKE, (self.student, fmt, goal))

    def test_intake_needs_a_student_profile_first(self):
        # The child has no profile yet, and a tutor can never have one.
        self.assertRejected(INSERT_INTAKE, (self.child, "online", "other"))
        self.assertRejected(INSERT_INTAKE, (self.tutor, "online", "other"))
        self.assertRejected(INSERT_INTAKE, (999, "online", "other"))

    def test_one_intake_per_student_and_it_can_be_updated(self):
        self.db.execute(INSERT_INTAKE, (self.student, "online", "test_prep"))
        self.assertRejected(INSERT_INTAKE, (self.student, "either", "other"))
        self.db.execute("UPDATE student_intake SET goal = 'class_help' WHERE student_id = ?", (self.student,))
        self.assertEqual(self.value("SELECT goal FROM student_intake"), "class_help")

    def test_intake_is_never_deleted(self):
        self.db.execute(INSERT_INTAKE, (self.student, "online", "test_prep"))
        self.assertRejected("DELETE FROM student_intake")

    def test_updated_at_is_stamped_on_edit(self):
        self.db.execute(
            "INSERT INTO student_intake (student_id, format_preference, goal, created_at, updated_at) VALUES (?, 'online', 'other', ?, ?)",
            (self.student, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        self.db.execute("UPDATE student_intake SET goal = 'test_prep'")
        self.assertNotEqual(self.value("SELECT updated_at FROM student_intake"), "2026-01-01T00:00:00Z")


class TestStudentIntakeSubjects(StudentTestCase):

    def setUp(self):
        super().setUp()
        self.profile(self.student)
        self.db.execute(INSERT_INTAKE, (self.student, "online", "test_prep"))

    def test_student_can_pick_several_subjects(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.db.execute(INSERT_PICK, (self.student, self.biology))
        self.assertEqual(self.value("SELECT count(*) FROM student_intake_subjects"), 2)

    def test_same_subject_cannot_be_picked_twice(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.assertRejected(INSERT_PICK, (self.student, self.algebra))

    def test_retired_subject_cannot_be_picked(self):
        self.assertRejected(INSERT_PICK, (self.student, self.latin))

    def test_removed_pick_of_a_since_retired_subject_cannot_come_back(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.db.execute("UPDATE student_intake_subjects SET status = 'removed'")
        self.db.execute("UPDATE subjects SET status = 'retired' WHERE id = ?", (self.algebra,))
        self.assertRejected("UPDATE student_intake_subjects SET status = 'active'")

    def test_removed_pick_of_an_active_subject_can_come_back(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.db.execute("UPDATE student_intake_subjects SET status = 'removed'")
        self.db.execute("UPDATE student_intake_subjects SET status = 'active'")
        self.assertEqual(self.value("SELECT status FROM student_intake_subjects"), "active")

    def test_picks_need_intake_answers_first(self):
        # The child has no intake row, so their picks are refused.
        self.assertRejected(INSERT_PICK, (self.child, self.algebra))

    def test_missing_subject_is_rejected(self):
        self.assertRejected(INSERT_PICK, (self.student, 999))

    def test_pick_cannot_be_moved(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.assertRejected("UPDATE student_intake_subjects SET subject_id = ?", (self.biology,))
        other = self.add("student", "Kim", "Lee", "kim@x.edu", FAKE_HASH)
        self.profile(other)
        self.db.execute(INSERT_INTAKE, (other, "either", "other"))
        self.assertRejected("UPDATE student_intake_subjects SET student_id = ?", (other,))

    def test_only_listed_statuses_are_allowed(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.assertRejected("UPDATE student_intake_subjects SET status = 'deleted'")

    def test_picks_are_never_deleted(self):
        self.db.execute(INSERT_PICK, (self.student, self.algebra))
        self.assertRejected("DELETE FROM student_intake_subjects")

    def test_updated_at_is_stamped_on_edit(self):
        self.db.execute(
            "INSERT INTO student_intake_subjects (student_id, subject_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (self.student, self.algebra, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )
        self.db.execute("UPDATE student_intake_subjects SET status = 'removed'")
        self.assertNotEqual(self.value("SELECT updated_at FROM student_intake_subjects"), "2026-01-01T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
