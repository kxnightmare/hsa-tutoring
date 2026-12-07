# seed.py rebuilds the database and fills it with FAKE dummy data for development.
# Every person here is made up, and every email uses example.edu (a domain reserved for examples),
# so nothing in this file is real HSA data.
#
# Run it from the project folder with:
#   venv/bin/python seed.py
#
# WARNING: this erases everything in the database first.
#
# Every dummy account (students, tutors, and the admin) logs in with the password in DEV_PASSWORD below.
# It is only for local testing with fake accounts and must never be used for anything real.

# datetime and timedelta do date math. timezone.utc marks a time as UTC.
from datetime import datetime, timedelta, timezone

# ZoneInfo knows Boston's time zone rules, including daylight saving time.
from zoneinfo import ZoneInfo

# werkzeug comes with Flask. generate_password_hash scrambles a password before it is stored.
from werkzeug.security import generate_password_hash

# The app (for its settings) and the db helper.
import db
from app import app

# The shared password for every dummy account (development only).
DEV_PASSWORD = "dev-password-123"

# Boston's time zone, used to pick sensible local tutoring hours before converting them to UTC.
BOSTON = ZoneInfo("America/New_York")

# The format every timestamp in the database uses, like 2026-11-20T20:00:00Z.
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def boston_to_utc(day, hour):
    """Turn a date plus a Boston hour on a 24-hour clock (16 means 4 PM) into a UTC timestamp string."""
    # Build the time as Boston local time, then convert it to UTC for storage.
    local = datetime(day.year, day.month, day.day, hour, 0, 0, tzinfo=BOSTON)
    return local.astimezone(timezone.utc).strftime(UTC_FORMAT)


def add_user(password_hash, role, first, last, email, student_number=None):
    """Insert one user with the given password hash and return the new id."""
    return db.execute(
        "INSERT INTO users (role, first_name, last_name, email, password_hash, student_number) VALUES (?, ?, ?, ?, ?, ?)",
        (role, first, last, email, password_hash, student_number),
    )


def main():
    # Hash the dev password ONCE (hashing is slow on purpose, which protects real passwords),
    # then reuse that hash for every dummy account.
    password_hash = generate_password_hash(DEV_PASSWORD)

    # Today in Boston, used as the anchor for past and future sessions.
    today = datetime.now(BOSTON).date()

    # --- Start from an empty database ---
    db.init_db()

    # --- Subjects (the last one is retired, to show that case) ---
    subject_names = [
        "Algebra", "Geometry", "Calculus", "SAT Math", "SAT Reading and Writing", "ACT Prep",
        "Essay Writing", "Spanish", "Chemistry", "Physics", "Biology", "Computer Science",
    ]
    subjects = {name: db.execute("INSERT INTO subjects (name) VALUES (?)", (name,)) for name in subject_names}
    retired = db.execute("INSERT INTO subjects (name) VALUES (?)", ("Latin",))
    db.execute("UPDATE subjects SET status = 'retired' WHERE id = ?", (retired,))

    # --- One admin ---
    add_user(password_hash, "admin", "Dana", "Admin", "admin@example.edu")

    # --- Tutors ---
    # Each entry: first, last, display name, headline, bio, subjects, offers online, offers in person.
    tutors_data = [
        ("Avery", "Lin", "Avery L", "Math concentrator, 4 years of SAT and calculus tutoring",
         "I help students build real confidence in math by working through problems step by step.\n\n"
         "Most of my students are preparing for the SAT or taking AP Calculus.",
         ["Algebra", "Calculus", "SAT Math"], 1, 1),
        ("Jordan", "Okafor", None, "English and history double concentrator, essay coach",
         "I work on essays from first brainstorm to final draft, with a focus on clear arguments.",
         ["Essay Writing", "SAT Reading and Writing"], 1, 0),
        ("Priya", "Shah", "Priya S", "Chemistry and biology tutor, pre-med",
         "Science clicks once the core ideas do. I use diagrams and practice problems to get there.",
         ["Chemistry", "Biology"], 1, 1),
        ("Mateo", "Ruiz", None, "Native Spanish speaker, conversation and grammar",
         "Lessons are mostly conversation, with grammar folded in where it helps.",
         ["Spanish"], 1, 0),
        ("Sam", "Patel", "Sam P", "Physics and computer science, competitive programmer",
         "I teach physics with lots of real examples and coding from the basics up.",
         ["Physics", "Computer Science", "Algebra"], 1, 1),
        ("Riley", "Chen", None, "ACT and SAT strategy across every section",
         "Test prep is half content and half strategy. Sessions cover both.",
         ["ACT Prep", "SAT Math", "SAT Reading and Writing"], 1, 0),
        # More tutors, so the directory has enough people for the filters and sorts to show real differences:
        # every subject has at least one tutor, some tutors meet only in person, and open hours vary (OPEN_HOURS).
        ("Hannah", "Park", "Hannah P", "Geometry and algebra, patient with students who find math stressful",
         "Many of my students arrive saying they are bad at math. Most leave knowing that was never true.",
         ["Geometry", "Algebra"], 1, 1),
        ("Omar", "Haddad", None, "Physics concentrator, calculus and mechanics",
         "I connect every formula to something that moves, spins, or falls, so the math has a reason.",
         ["Physics", "Calculus"], 1, 0),
        ("Claire", "Liu", "Claire L", "Molecular biology lab researcher, AP Biology and Chemistry",
         "I teach science the way it is done in a lab: ask a question, test it, explain the result.",
         ["Biology", "Chemistry"], 0, 1),
        ("Daniel", "Mensah", None, "Computer science TA, intro programming and algebra",
         "First programs are hard for everyone. Sessions build small working pieces, one at a time.",
         ["Computer Science", "Algebra"], 1, 0),
        ("Isabel", "Torres", "Isabel T", "Bilingual writer, Spanish and essay coaching",
         "I help students write clearly in two languages, from grammar drills to college essays.",
         ["Spanish", "Essay Writing"], 1, 1),
        ("Nathan", "Cole", None, "Perfect ACT math score, test strategy for every level",
         "Practice tests, timing drills, and a plan for the questions that are worth skipping.",
         ["ACT Prep", "SAT Math"], 1, 0),
        ("Fatima", "Rahman", "Fatima R", "English concentrator, SAT reading and essay writing",
         "Strong reading comes from asking what the author wants. Sessions practice that question.",
         ["SAT Reading and Writing", "Essay Writing"], 0, 1),
        ("Leo", "Fischer", None, "Applied math, physics and calculus problem solving",
         "Step-by-step problem solving, with lots of practice on the problems that look scary at first.",
         ["Physics", "Calculus"], 1, 1),
        ("Aisha", "Bello", "Aisha B", "Pre-med, biology from middle school through AP",
         "Diagrams, flashcards that actually work, and practice questions in the style of the real exam.",
         ["Biology"], 1, 0),
        ("Ben", "Goldberg", None, "Math team coach, algebra through SAT math",
         "I coach math like a sport: warm up, drill the basics, then take on harder problems.",
         ["Algebra", "Geometry", "SAT Math"], 0, 1),
        ("Chloe", "Dubois", "Chloe D", "History and literature, essays and research papers",
         "Good essays start with a good question. Sessions find that question, then build the argument.",
         ["Essay Writing"], 1, 0),
        ("Kenji", "Watanabe", None, "Computer science and math, beginner friendly",
         "I teach coding and algebra side by side, since each one makes the other easier.",
         ["Computer Science", "Algebra"], 1, 1),
        ("Olivia", "Grant", "Olivia G", "Chemistry concentrator, AP and honors chemistry",
         "Chemistry is mostly a few big ideas used over and over. Sessions make those ideas solid.",
         ["Chemistry"], 1, 0),
        ("Tomas", "Silva", None, "Native Portuguese and Spanish speaker, conversation practice",
         "Speaking from the first minute, with grammar explained when a mistake comes up.",
         ["Spanish"], 0, 1),
        ("Nina", "Kapoor", "Nina K", "Geometry, calculus, and ACT math",
         "I break hard problems into small steps and check understanding at every one.",
         ["Geometry", "Calculus", "ACT Prep"], 1, 0),
    ]

    # Open hours in Boston time (first hour, hour the last slot ends) for tutors who are not open 4 PM to 8 PM.
    # The first six tutors keep 4 PM to 8 PM, since the sample sessions below sit inside those hours.
    open_hours = {
        "Hannah": (9, 12), "Omar": (18, 22), "Claire": (13, 17), "Daniel": (19, 22), "Isabel": (10, 14),
        "Nathan": (15, 19), "Fatima": (9, 11), "Leo": (17, 21), "Aisha": (12, 15), "Ben": (8, 11),
        "Chloe": (14, 18), "Kenji": (18, 21), "Olivia": (11, 14), "Tomas": (16, 19), "Nina": (13, 16),
    }
    tutors = {}
    for first, last, display, headline, bio, subject_list, online, in_person in tutors_data:
        tutor_id = add_user(password_hash, "tutor", first, last, f"{first.lower()}.{last.lower()}@example.edu")
        approved_at = (datetime.now(timezone.utc) - timedelta(days=60)).strftime(UTC_FORMAT)
        db.execute(
            """INSERT INTO tutor_profiles
               (user_id, display_name, headline, bio, offers_online, offers_in_person, approval_status, approved_at, searchable)
               VALUES (?, ?, ?, ?, ?, ?, 'approved', ?, 1)""",
            (tutor_id, display, headline, bio, online, in_person, approved_at),
        )
        for name in subject_list:
            db.execute("INSERT INTO tutor_subjects (tutor_id, subject_id) VALUES (?, ?)", (tutor_id, subjects[name]))
        tutors[first] = tutor_id

    # One tutor still waiting for approval, so the admin "Requests" view has something in it.
    pending_id = add_user(password_hash, "tutor", "Morgan", "Hayes", "morgan.hayes@example.edu")
    db.execute(
        "INSERT INTO tutor_profiles (user_id, headline, bio) VALUES (?, ?, ?)",
        (pending_id, "Biology tutor (application pending)", "New applicant."),
    )

    # --- Students ---
    student_names = [
        ("Ella", "Brooks"), ("Noah", "Kim"), ("Zoe", "Martinez"), ("Liam", "O'Neil"),
        ("Maya", "Johnson"), ("Ethan", "Wright"), ("Ava", "Nguyen"), ("Lucas", "Garcia"),
    ]
    students = {}
    for i, (first, last) in enumerate(student_names, start=1):
        students[first] = add_user(
            password_hash, "student", first, last, f"{first.lower()}.{last.lower().replace(chr(39), '')}@example.edu", f"S{1000 + i}"
        )

    # --- A family: one parent who manages two children (siblings) ---
    # The parent logs in with their own email and the dev password.
    # The children have no email or password (None becomes NULL), because the parent logs in for them.
    parent_id = add_user(password_hash, "parent", "Paula", "Rivera", "paula.rivera@example.edu")
    for child_first in ["Sofia", "Diego"]:
        child_id = add_user(None, "student", child_first, "Rivera", None)
        db.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (parent_id, child_id))
        students[child_first] = child_id

    # --- A second parent with no children linked yet, for trying link codes ---
    # Sofia's other parent (a separate household) links with a code Paula makes, and Ella's parent links
    # with a code Ella makes. Neither link exists yet, so both flows can be tried from the start.
    add_user(password_hash, "parent", "Marco", "Rivera", "marco.rivera@example.edu")
    add_user(password_hash, "parent", "Grace", "Brooks", "grace.brooks@example.edu")

    # --- Student profiles (graduation year and optional parent contact) and welcome-step answers ---
    # Graduation years are counted from the current year, so the seed data never goes stale.
    this_year = today.year
    # Each entry: years until graduation, parent contact (first, last, email) or None,
    # then the welcome-step answers (format, goal, subjects), or None for a student who skipped it so far.
    student_details = {
        "Ella": (1, ("Grace", "Brooks", "grace.brooks@example.edu"), ("online", "test_prep", ["SAT Math", "SAT Reading and Writing"])),
        "Noah": (2, None, ("either", "class_help", ["Chemistry"])),
        "Zoe": (1, ("Rosa", "Martinez", "rosa.martinez@example.edu"), ("in_person", "test_prep", ["ACT Prep"])),
        "Liam": (3, None, None),
        "Maya": (2, None, ("online", "getting_ahead", ["Calculus", "Physics"])),
        "Ethan": (4, None, ("online", "class_help", ["Algebra"])),
        "Ava": (1, None, ("either", "other", ["Essay Writing"])),
        "Lucas": (3, None, ("online", "class_help", ["Spanish"])),
        # The Rivera siblings: a middle schooler and a kindergartner (13 years out, the far end of the range).
        "Sofia": (6, None, ("online", "class_help", ["Algebra", "Spanish"])),
        "Diego": (13, None, ("in_person", "getting_ahead", ["Essay Writing"])),
    }
    for first, (years_left, parent, intake) in student_details.items():
        parent_first, parent_last, parent_email = parent or (None, None, None)
        db.execute(
            "INSERT INTO student_profiles (user_id, graduation_year, parent_first_name, parent_last_name, parent_email) "
            "VALUES (?, ?, ?, ?, ?)",
            (students[first], this_year + years_left, parent_first, parent_last, parent_email),
        )
        if intake:
            format_preference, goal, picked = intake
            db.execute(
                "INSERT INTO student_intake (student_id, format_preference, goal) VALUES (?, ?, ?)",
                (students[first], format_preference, goal),
            )
            for name in picked:
                db.execute(
                    "INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)",
                    (students[first], subjects[name]),
                )

    # --- Packages (prices in cents, lengths in minutes) ---
    packages_data = [
        # The free consultation is with any approved tutor, so it lists every one of them.
        ("Free Consultation", "A short intro call to find the right tutor.", 15, 0, list(tutors)),
        ("SAT Private Tutoring (10 hours)", "One-on-one SAT prep.", 600, 90000,
         ["Avery", "Riley", "Jordan", "Nathan", "Fatima", "Ben", "Nina"]),
        ("Math Tutoring (5 hours)", "Algebra through calculus.", 300, 42500,
         ["Avery", "Sam", "Hannah", "Omar", "Daniel", "Leo", "Ben", "Kenji", "Nina"]),
        ("Writing Tutoring (5 hours)", "Essays and school writing.", 300, 42500, ["Jordan", "Isabel", "Fatima", "Chloe"]),
        ("Science Tutoring (5 hours)", "Chemistry, biology, and physics.", 300, 42500,
         ["Priya", "Sam", "Omar", "Claire", "Leo", "Aisha", "Olivia"]),
        ("Language Tutoring (5 hours)", "Spanish conversation and grammar.", 300, 40000, ["Mateo", "Isabel", "Tomas"]),
    ]
    packages = {}
    for n, (name, description, minutes, price, tutor_names) in enumerate(packages_data, start=1):
        package_id = db.execute(
            "INSERT INTO packages (name, description, minutes_included, price_cents, external_product_id) VALUES (?, ?, ?, ?, ?)",
            (name, description, minutes, price, f"DEMO-PRODUCT-{n}"),
        )
        for tutor_name in tutor_names:
            db.execute("INSERT INTO package_tutors (package_id, tutor_id) VALUES (?, ?)", (package_id, tutors[tutor_name]))
        packages[name] = (package_id, minutes)

    # A retired package, to show that case (nobody can buy it any more).
    old_id = db.execute(
        "INSERT INTO packages (name, minutes_included, price_cents) VALUES (?, ?, ?)", ("Summer Bootcamp 2025", 1200, 150000)
    )
    db.execute("UPDATE packages SET status = 'retired' WHERE id = ?", (old_id,))

    # --- Purchases: which student bought which package ---
    purchases_plan = [
        ("Ella", "SAT Private Tutoring (10 hours)"), ("Ella", "Free Consultation"),
        ("Noah", "Math Tutoring (5 hours)"), ("Zoe", "Writing Tutoring (5 hours)"),
        ("Liam", "Science Tutoring (5 hours)"), ("Maya", "Language Tutoring (5 hours)"),
        ("Ethan", "SAT Private Tutoring (10 hours)"), ("Ava", "Math Tutoring (5 hours)"),
        ("Lucas", "Free Consultation"),
        # Sofia (Paula's child, no login of her own) has a package too, so a parent's message thread can be tried.
        ("Sofia", "Math Tutoring (5 hours)"),
    ]
    purchases = {}
    for n, (student, package_name) in enumerate(purchases_plan, start=1):
        package_id, minutes = packages[package_name]
        purchased_at = (datetime.now(timezone.utc) - timedelta(days=30)).strftime(UTC_FORMAT)
        purchases[(student, package_name)] = db.execute(
            """INSERT INTO purchases (student_id, package_id, minutes_purchased, external_order_id, purchased_at)
               VALUES (?, ?, ?, ?, ?)""",
            (students[student], package_id, minutes, f"DEMO-ORDER-{1000 + n}", purchased_at),
        )

    # An admin adjustment: one student got an extra hour as a goodwill credit.
    db.execute("UPDATE purchases SET minutes_adjusted = 60 WHERE id = ?", (purchases[("Noah", "Math Tutoring (5 hours)")],))

    # --- Availability: each approved tutor is open for the next 7 days, 4 PM to 8 PM Boston time unless
    # open_hours above gives that tutor different hours ---
    for tutor_name, tutor_id in tutors.items():
        first_hour, last_hour = open_hours.get(tutor_name, (16, 20))
        for day_offset in range(1, 8):
            day = today + timedelta(days=day_offset)
            for hour in range(first_hour, last_hour):
                start = boston_to_utc(day, hour)
                end = boston_to_utc(day, hour + 1)
                db.execute(
                    "INSERT INTO availability_slots (tutor_id, start_at, end_at) VALUES (?, ?, ?)", (tutor_id, start, end)
                )

    # --- Sessions ---
    def book(tutor, student, package_name, day, hour, minutes=60, kind="online", status="upcoming", location=None):
        """Book a session. The database itself checks hours, double booking, tutor assignment, who booked it,
        and (for future sessions) that the time is open on the tutor's calendar, then marks those slots as booked.
        In the sample data every student books their own sessions (booked_by is the student)."""
        start = boston_to_utc(day, hour)
        end = (datetime.strptime(start, UTC_FORMAT) + timedelta(minutes=minutes)).strftime(UTC_FORMAT)
        link = f"https://zoom.example/j/{100000 + hour * 100 + day.day}" if kind == "online" else None
        return db.execute(
            """INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type, location, meeting_link, status)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (tutors[tutor], students[student], purchases[(student, package_name)], students[student], start, minutes, end,
             kind, location, link, status),
        )

    # Past sessions (already happened).
    done1 = book("Avery", "Ella", "SAT Private Tutoring (10 hours)", today - timedelta(days=7), 17, status="completed")
    done2 = book("Avery", "Ella", "SAT Private Tutoring (10 hours)", today - timedelta(days=3), 17, status="completed")
    done3 = book("Sam", "Noah", "Math Tutoring (5 hours)", today - timedelta(days=4), 18, kind="in_person",
                 status="completed", location="Lamont Library, Room 210")
    book("Jordan", "Zoe", "Writing Tutoring (5 hours)", today - timedelta(days=2), 16, status="missed")
    book("Avery", "Lucas", "Free Consultation", today - timedelta(days=1), 16, minutes=15, status="completed")
    book("Avery", "Sofia", "Math Tutoring (5 hours)", today - timedelta(days=5), 16, status="completed")

    # Upcoming sessions.
    book("Avery", "Ella", "SAT Private Tutoring (10 hours)", today + timedelta(days=1), 17)
    book("Priya", "Liam", "Science Tutoring (5 hours)", today + timedelta(days=2), 16, kind="in_person",
         location="Science Center, Room 101")
    book("Mateo", "Maya", "Language Tutoring (5 hours)", today + timedelta(days=2), 18)
    # 6 to 8 PM: a 2-hour session uses two back-to-back open slots (tutors are open 4 to 8 PM in this data).
    book("Riley", "Ethan", "SAT Private Tutoring (10 hours)", today + timedelta(days=3), 18, minutes=120)
    cancelled = book("Sam", "Ava", "Math Tutoring (5 hours)", today + timedelta(days=4), 17)

    # One session the student cancelled: the minutes go back to the purchase and the slot reopens, automatically.
    cancel_time = datetime.now(timezone.utc).strftime(UTC_FORMAT)
    db.execute(
        "UPDATE sessions SET status = 'cancelled', cancelled_by = 'student', cancelled_by_user = ?, cancelled_at = ? WHERE id = ?",
        (students["Ava"], cancel_time, cancelled),
    )

    # --- Reviews on completed sessions, in both directions ---
    reviews = [
        (done1, "student_to_tutor", 5, "Really clear explanations. My practice score went up 60 points."),
        (done1, "tutor_to_student", 5, "Came prepared with questions."),
        (done2, "student_to_tutor", 4, "Helpful session, a bit fast at the end."),
        (done3, "student_to_tutor", 5, "Finally understand projectile motion."),
    ]
    for session_id, direction, rating, comment in reviews:
        db.execute(
            "INSERT INTO reviews (session_id, direction, rating, comment) VALUES (?, ?, ?, ?)",
            (session_id, direction, rating, comment),
        )

    # --- Messages (milestone 9): two sample threads, both between people who have a booking together ---
    # Each thread is a list of (who sent it, how many hours ago, text). The database checks that a booking exists
    # and that every sender belongs in the thread.
    sample_threads = [
        (students["Ella"], tutors["Avery"], [
            (students["Ella"], 26, "Hi Avery, could the next session focus on the reading section? Those questions take me the longest."),
            (tutors["Avery"], 24, "Sure. Bring a practice test that is already done, and the session can cover the missed questions."),
            (students["Ella"], 3, "Sounds good, thanks!"),
        ]),
        (students["Sofia"], tutors["Avery"], [
            (parent_id, 50, "Hello, this is Sofia's mom. How did the first session go?"),
            (tutors["Avery"], 47, "It went well. Sofia is solid on fractions. Next time is ratios.\nShe should finish page 12 before then."),
        ]),
    ]
    for student_id, tutor_id, lines in sample_threads:
        first_at = (datetime.now(timezone.utc) - timedelta(hours=lines[0][1])).strftime(UTC_FORMAT)
        thread_id = db.execute(
            "INSERT INTO conversations (student_id, tutor_id, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (student_id, tutor_id, first_at, first_at),
        )
        # last_own: each sender's newest message in this thread, for the read markers below.
        last_own = {}
        for sender_id, hours_ago, body in lines:
            sent_at = (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).strftime(UTC_FORMAT)
            last_own[sender_id] = db.execute(
                "INSERT INTO messages (conversation_id, sender_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (thread_id, sender_id, body, sent_at, sent_at),
            )
        # Writing a message means having read the thread up to it, so each sender's marker sits on their own
        # newest message. Anything after it is new for them: here, Ella's last reply for Avery, and Avery's reply
        # for Paula, so the "Messages (1)" nav count can be tried right away.
        for sender_id, message_id in last_own.items():
            db.execute(
                "INSERT INTO conversation_reads (conversation_id, user_id, last_read_message_id) VALUES (?, ?, ?)",
                (thread_id, sender_id, message_id),
            )

    # --- Summary, printed so it is clear the seed worked ---
    for table in ["users", "tutor_profiles", "subjects", "tutor_subjects", "availability_slots",
                  "packages", "package_tutors", "purchases", "sessions", "reviews", "parent_students",
                  "student_profiles", "student_intake", "student_intake_subjects", "failed_logins",
                  "signup_attempts", "link_codes", "link_code_failures",
                  "login_setup_codes", "conversations", "messages", "conversation_reads", "admin_actions"]:
        count = db.query(f"SELECT count(*) AS n FROM {table}", one=True)["n"]  # table names come from the list above, never from user input
        print(f"{table:24} {count}")


# Run main() only when this file is run directly (not when a test imports it).
if __name__ == "__main__":
    # app_context() gives db.py access to the app's settings, like the database path.
    with app.app_context():
        main()
