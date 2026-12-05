-- schema.sql is the blueprint for the database.
-- It describes every table: its columns, what kind of data each column holds, and the rules that data must follow.
-- Running this file against an empty database builds all the tables.
-- Lines starting with "--" are comments. The database ignores them.

-- Three rules every table in this project follows, so a CRM can connect to this data later:
--   1. Never delete rows. Change a "status" column instead, so a sync never loses track of a record.
--   2. Every table has created_at and updated_at, so a sync can ask "what changed since last time?"
--   3. All times are stored in UTC (universal time), written like 2026-11-20T20:30:00Z.
--      The website converts them to Boston time only when showing them to people.

-- Why so many CHECK rules below: the database is the last line of defense.
-- Even if the Python code has a bug, or someone edits data by hand, bad data still cannot get in.

-- SQLite does NOT enforce foreign keys unless this is switched on, and it must be switched on
-- for EVERY connection. This line covers running this file by hand; db.py will turn it on for the website.
PRAGMA foreign_keys = ON;

-- DROP TABLE IF EXISTS deletes the old tables before rebuilding them.
-- This is only safe because the database holds placeholder data that the seed script recreates.
-- Order matters: a table that points to another table is dropped first (tutor_profiles points to users).
-- Dropping a table also drops its triggers.
-- This list runs in the reverse order of the tables below: the tables that point to others go first.
DROP TABLE IF EXISTS admin_actions;
DROP TABLE IF EXISTS conversation_reads;
DROP TABLE IF EXISTS messages;
DROP TABLE IF EXISTS conversations;
DROP TABLE IF EXISTS login_setup_codes;
DROP TABLE IF EXISTS link_code_failures;
DROP TABLE IF EXISTS link_codes;
DROP TABLE IF EXISTS signup_attempts;
DROP TABLE IF EXISTS failed_logins;
DROP TABLE IF EXISTS student_intake_subjects;
DROP TABLE IF EXISTS student_intake;
DROP TABLE IF EXISTS student_profiles;
DROP TABLE IF EXISTS parent_students;
DROP TABLE IF EXISTS reviews;
DROP TABLE IF EXISTS sessions;
DROP TABLE IF EXISTS purchases;
DROP TABLE IF EXISTS package_tutors;
DROP TABLE IF EXISTS packages;
DROP TABLE IF EXISTS availability_slots;
DROP TABLE IF EXISTS tutor_subjects;
DROP TABLE IF EXISTS subjects;
DROP TABLE IF EXISTS tutor_profiles;
DROP TABLE IF EXISTS users;


-- ============================================================
-- users: every account (students, parents, tutors, and admins).
-- Tutor-only details (bio, subjects, photo) live in tutor_profiles below.
-- Most rows can log in. The one exception is a child added by a parent: that child has no email or
-- password, and the parent logs in for them (see parent_students below).
-- ============================================================

CREATE TABLE users (
    -- id: a unique number for each person, assigned automatically by the database.
    -- PRIMARY KEY means it identifies the row. AUTOINCREMENT means numbers are never reused,
    -- so an id always points to the same person (important for CRM syncs).
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- role: what kind of account this is. CHECK only allows these four exact lowercase values.
    -- 'parent' is a parent or guardian who manages one or more children's accounts (milestone 4).
    role TEXT NOT NULL CHECK (role IN ('student', 'parent', 'tutor', 'admin')),

    -- Names. NOT NULL alone still allows '' (an empty string), so the CHECK also requires:
    --   name = trim(name)          no spaces at the start or end (this also rules out a name that is only spaces)
    --   length between 1 and 100   not empty, and not absurdly long
    --   instr(name, char(0)) = 0   no hidden "null byte" character, which can confuse other programs
    --   no tabs or line breaks     char(9) is a tab, char(10) and char(13) are line breaks. They break CSV exports
    --                              (what a CRM imports) and can be abused in email headers. Emails and headlines get this rule too.
    --   cannot start with = + @    a spreadsheet may treat such a name as a formula when an admin opens a CSV export
    --                              ("CSV injection"). A hyphen is still fine, as in Mary-Kate.
    first_name TEXT NOT NULL CHECK (
        first_name = trim(first_name) AND length(first_name) BETWEEN 1 AND 100 AND instr(first_name, char(0)) = 0
        AND NOT (first_name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(first_name, 1, 1) NOT IN ('=', '+', '@')
    ),
    last_name TEXT NOT NULL CHECK (
        last_name = trim(last_name) AND length(last_name) BETWEEN 1 AND 100 AND instr(last_name, char(0)) = 0
        AND NOT (last_name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(last_name, 1, 1) NOT IN ('=', '+', '@')
    ),

    -- email: used to log in. Empty (NULL) only for a child whose parent logs in for them (see the CHECK at the end).
    -- UNIQUE means two accounts can never share an email. Empty emails do not count as duplicates of each other.
    -- COLLATE NOCASE makes UNIQUE ignore capital letters, so Alex@x.edu and alex@x.edu count as the same.
    -- The CHECK is a basic shape test, not full validation (Python will validate more carefully):
    --   LIKE '_%@_%._%'           something, then @, then something, a dot, something
    --   instr(email, ' ') = 0     no spaces anywhere
    --   length up to 254          the longest a real email address can be
    -- (Python also lowercases every email first with auth.normalize_email, because NOCASE only covers A to Z.)
    email TEXT UNIQUE COLLATE NOCASE CHECK (
        email IS NULL
        OR (email LIKE '_%@_%._%' AND instr(email, ' ') = 0 AND length(email) <= 254 AND instr(email, char(0)) = 0
            AND NOT (email GLOB '*[' || char(9, 10, 13) || ']*'))
    ),

    -- password_hash: NEVER the real password, only the scrambled version werkzeug produces.
    -- werkzeug hashes always start with 'scrypt:' or 'pbkdf2:'. Requiring that prefix means
    -- a plain-text password can never be saved here by mistake.
    -- Empty (NULL) only for a child whose parent logs in for them (see the CHECK at the end).
    password_hash TEXT CHECK (password_hash IS NULL OR password_hash LIKE 'scrypt:%' OR password_hash LIKE 'pbkdf2:%'),

    -- student_number: optional, because tutors and admins do not have one. Capped at 50 characters.
    student_number TEXT CHECK (student_number IS NULL OR (length(student_number) BETWEEN 1 AND 50 AND NOT (student_number GLOB '*[' || char(9, 10, 13) || ']*'))),

    -- status: replaces deleting. 'active' is normal, 'inactive' is paused, 'deactivated' cannot log in.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'inactive', 'deactivated')),

    -- Timestamps, in UTC, like 2026-11-20T20:30:00Z (the Z means UTC).
    -- The CHECK asks SQLite to re-format the value as a real date and time. If it comes back identical,
    -- the value was a real date in exactly this format. Junk like 'yesterday', month 13, Feb 30,
    -- or hour 25 comes back different (or empty), so it is rejected.
    -- IS is used instead of = because = with an empty (NULL) result would quietly let bad data through.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    -- updated_at: the trigger users_touch_updated_at (below) keeps this current automatically.
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),
    -- last_login: empty until the person logs in for the first time.
    last_login TEXT CHECK (
        last_login IS NULL
        OR last_login IS strftime('%Y-%m-%dT%H:%M:%SZ', last_login)
    ),

    -- session_version: a counter that ends old logins (milestone 4 follow-up).
    -- Logging in copies this number into the login cookie, and every page compares the two.
    -- Changing the password, or "Log out everywhere else", adds 1, so every older cookie stops working.
    -- A whole number from 1 up. typeof() refuses text like '2', which would never equal the number 2.
    session_version INTEGER NOT NULL DEFAULT 1 CHECK (typeof(session_version) = 'integer' AND session_version >= 1),

    -- Login rules for the whole row. A CHECK that compares two columns goes after all the columns.
    --   (email IS NULL) = (password_hash IS NULL)   an account has BOTH an email and a password, or NEITHER.
    --                                               Half a login (an email with no password) is never allowed.
    --   email IS NOT NULL OR role = 'student'       only a student can be login-free (a child a parent manages).
    --                                               Parents, tutors, and admins always log in themselves.
    CHECK ((email IS NULL) = (password_hash IS NULL)),
    CHECK (email IS NOT NULL OR role = 'student')
);

-- A TRIGGER is a small rule the database runs automatically when something happens to a table.

-- Rule 1 (never delete), enforced by the database: any attempt to delete a user is refused.
-- RAISE(ABORT, '...') cancels the statement and returns that message as the error.
CREATE TRIGGER users_no_delete
BEFORE DELETE ON users
BEGIN
    SELECT RAISE(ABORT, 'Users are never deleted. Set status to deactivated instead.');
END;

-- Rule 2 (updated_at), enforced by the database: after any edit to a user,
-- if the edit did not set updated_at itself, stamp it with the current UTC time.
-- (The WHEN check stops the trigger's own UPDATE from looping forever.)
CREATE TRIGGER users_touch_updated_at
AFTER UPDATE ON users
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE users SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;

-- A tutor who has a profile cannot be switched to another role,
-- otherwise a student or admin would end up with a public tutor profile.
CREATE TRIGGER users_keep_tutor_role
BEFORE UPDATE OF role ON users
FOR EACH ROW WHEN OLD.role = 'tutor' AND NEW.role <> 'tutor'
    AND EXISTS (SELECT 1 FROM tutor_profiles WHERE user_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'This user has a tutor profile, so their role must stay tutor.');
END;

-- The same idea for families: a parent linked to a child must stay a parent,
-- and a child linked to a parent must stay a student. Otherwise the link would point at the wrong kind of account.
-- session_version only ever goes up. Setting it back to an older number would bring old, possibly
-- stolen, login cookies back to life.
CREATE TRIGGER users_session_version_only_up
BEFORE UPDATE OF session_version ON users
FOR EACH ROW WHEN NEW.session_version < OLD.session_version
BEGIN
    SELECT RAISE(ABORT, 'session_version can only go up.');
END;

CREATE TRIGGER users_keep_family_roles
BEFORE UPDATE OF role ON users
FOR EACH ROW WHEN NEW.role IS NOT OLD.role AND (
    (OLD.role = 'parent' AND EXISTS (SELECT 1 FROM parent_students WHERE parent_id = OLD.id))
    OR (OLD.role = 'student' AND EXISTS (SELECT 1 FROM parent_students WHERE student_id = OLD.id))
)
BEGIN
    SELECT RAISE(ABORT, 'This user is part of a parent and child link, so their role cannot change.');
END;


-- ============================================================
-- parent_students: which parent manages which child (milestone 4).
-- One parent can have several children (siblings), and a child could later have two parents.
-- Sessions, purchases, and reviews still belong to the CHILD, so the booking rules do not change.
-- ============================================================

CREATE TABLE parent_students (
    -- The parent. Must be a real user (the triggers below also require role 'parent').
    parent_id INTEGER NOT NULL REFERENCES users(id),

    -- The child. Must be a real user (the triggers below also require role 'student').
    student_id INTEGER NOT NULL REFERENCES users(id),

    -- 'active' while the parent manages this child, 'removed' after the link ends. Rows are never deleted.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- Nobody can be their own parent.
    CHECK (parent_id <> student_id),

    -- The same parent + child pair can only appear once.
    PRIMARY KEY (parent_id, student_id)
);

-- A link must join a parent account to a student account.
-- The || ':' || trick checks both roles in one comparison, like 'parent:student'.
CREATE TRIGGER parent_students_roles_insert
BEFORE INSERT ON parent_students
FOR EACH ROW WHEN
    (SELECT role FROM users WHERE id = NEW.parent_id) || ':' || (SELECT role FROM users WHERE id = NEW.student_id)
    IS NOT 'parent:student'
BEGIN
    SELECT RAISE(ABORT, 'A parent link must join a parent account to a student account.');
END;

-- A link cannot be moved to a different parent or child after it is made. End it and make a new one instead.
CREATE TRIGGER parent_students_link_is_fixed
BEFORE UPDATE OF parent_id, student_id ON parent_students
FOR EACH ROW WHEN NEW.parent_id IS NOT OLD.parent_id OR NEW.student_id IS NOT OLD.student_id
BEGIN
    SELECT RAISE(ABORT, 'A parent link cannot be moved. Set status to removed and add a new link.');
END;

-- A child with no login of their own can only be reached through a parent.
-- Removing that child's last active parent link would lock the account away from everyone, so it is refused.
CREATE TRIGGER parent_students_keep_last_parent
BEFORE UPDATE OF status ON parent_students
FOR EACH ROW WHEN OLD.status = 'active' AND NEW.status = 'removed'
    AND (SELECT email FROM users WHERE id = OLD.student_id) IS NULL
    AND NOT EXISTS (
        SELECT 1 FROM parent_students
        WHERE student_id = OLD.student_id AND status = 'active' AND parent_id <> OLD.parent_id
    )
BEGIN
    SELECT RAISE(ABORT, 'This child has no login, so their last parent link cannot be removed.');
END;

CREATE TRIGGER parent_students_no_delete
BEFORE DELETE ON parent_students
BEGIN
    SELECT RAISE(ABORT, 'Parent links are never deleted. Set status to removed instead.');
END;

CREATE TRIGGER parent_students_touch_updated_at
AFTER UPDATE ON parent_students
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE parent_students SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE parent_id = NEW.parent_id AND student_id = NEW.student_id;
END;


-- ============================================================
-- student_profiles: details that only students have, collected at sign-up (milestone 4).
-- One row per student. It points back to that student's row in users, the same way tutor_profiles does.
-- Login details stay in users. Nothing here is ever shown on a public page.
-- ============================================================

CREATE TABLE student_profiles (
    -- user_id is both the primary key (one profile per student) and a foreign key to users.id.
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,

    -- graduation_year: the year the student finishes high school, like 2031.
    -- The sign-up form only offers this year up to 13 years ahead (a kindergartner starting in the fall
    -- graduates 13 years later), and that range moves forward on its own every year.
    -- The database rule is deliberately wider (2000 to 2100): it is a safety net against nonsense like 20031,
    -- not the real range. A fixed narrow range here would start refusing real kindergartners in a few years.
    -- typeof(...) = 'integer' refuses text like '2031' or decimals like 2031.5.
    graduation_year INTEGER NOT NULL CHECK (typeof(graduation_year) = 'integer' AND graduation_year BETWEEN 2000 AND 2100),

    -- A parent or guardian, for a student who signed up on their own and chose to list one.
    -- All three are optional. A child added by a parent leaves these empty, because the parent's own
    -- account (linked through parent_students) already holds that information.
    -- Same rules as names in users: no extra spaces, no tabs or line breaks, no hidden null byte,
    -- 100 characters at most, and no leading = + @ (CSV injection in admin exports).
    parent_first_name TEXT CHECK (
        parent_first_name IS NULL
        OR (parent_first_name = trim(parent_first_name) AND length(parent_first_name) BETWEEN 1 AND 100 AND instr(parent_first_name, char(0)) = 0
            AND NOT (parent_first_name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(parent_first_name, 1, 1) NOT IN ('=', '+', '@'))
    ),
    parent_last_name TEXT CHECK (
        parent_last_name IS NULL
        OR (parent_last_name = trim(parent_last_name) AND length(parent_last_name) BETWEEN 1 AND 100 AND instr(parent_last_name, char(0)) = 0
            AND NOT (parent_last_name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(parent_last_name, 1, 1) NOT IN ('=', '+', '@'))
    ),

    -- parent_email: same shape rules as users.email. Python lowercases it first with auth.normalize_email.
    -- It is NOT a login and NOT unique: two siblings who sign up on their own can list the same parent.
    parent_email TEXT COLLATE NOCASE CHECK (
        parent_email IS NULL
        OR (parent_email LIKE '_%@_%._%' AND instr(parent_email, ' ') = 0 AND length(parent_email) <= 254
            AND instr(parent_email, char(0)) = 0 AND NOT (parent_email GLOB '*[' || char(9, 10, 13) || ']*'))
    ),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- A listed parent is all or nothing: first name, last name, and email together, or none of them.
    -- Half a contact (an email with no name, or a first name only) is not useful to HSA staff.
    -- (x IS NULL) gives 1 or 0, so the three must all be 1 (none listed) or all be 0 (all listed).
    CHECK ((parent_first_name IS NULL) = (parent_last_name IS NULL)
       AND (parent_first_name IS NULL) = (parent_email IS NULL))
);

-- Only accounts whose role is 'student' may have a student profile (insert and edit, like tutor_profiles).
CREATE TRIGGER student_profiles_only_students_insert
BEFORE INSERT ON student_profiles
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.user_id) IS NOT 'student'
BEGIN
    SELECT RAISE(ABORT, 'Only users with role student can have a student profile.');
END;

CREATE TRIGGER student_profiles_only_students_update
BEFORE UPDATE OF user_id ON student_profiles
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.user_id) IS NOT 'student'
BEGIN
    SELECT RAISE(ABORT, 'Only users with role student can have a student profile.');
END;

-- A student who has a profile must stay a student, otherwise a tutor or admin would end up with
-- a graduation year and onboarding answers.
CREATE TRIGGER users_keep_student_role
BEFORE UPDATE OF role ON users
FOR EACH ROW WHEN OLD.role = 'student' AND NEW.role <> 'student'
    AND EXISTS (SELECT 1 FROM student_profiles WHERE user_id = OLD.id)
BEGIN
    SELECT RAISE(ABORT, 'This user has a student profile, so their role must stay student.');
END;

CREATE TRIGGER student_profiles_no_delete
BEFORE DELETE ON student_profiles
BEGIN
    SELECT RAISE(ABORT, 'Student profiles are never deleted. Set the user status to deactivated instead.');
END;

CREATE TRIGGER student_profiles_touch_updated_at
AFTER UPDATE ON student_profiles
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE student_profiles SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE user_id = NEW.user_id;
END;


-- ============================================================
-- tutor_profiles: the public-facing details that only tutors have.
-- One row per tutor. It points back to that tutor's row in users.
-- ============================================================

CREATE TABLE tutor_profiles (
    -- user_id is BOTH this table's primary key AND a foreign key to users.id.
    -- Foreign key (REFERENCES users(id)): the value must be the id of a real row in users.
    -- Primary key: no two profiles can share a user_id, so each tutor has at most one profile.
    -- ON DELETE RESTRICT: a second safety net against deleting a tutor who has a profile.
    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE RESTRICT,

    -- display_name: optional public name, like "Jules B". If empty, the site shows first name + last initial.
    display_name TEXT CHECK (
        display_name IS NULL
        OR (display_name = trim(display_name) AND length(display_name) BETWEEN 1 AND 60 AND instr(display_name, char(0)) = 0
            AND NOT (display_name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(display_name, 1, 1) NOT IN ('=', '+', '@'))
    ),

    -- headline: the one-line pitch on search results. Capped at 120 characters so it fits on a card.
    headline TEXT NOT NULL DEFAULT '' CHECK (length(headline) <= 120 AND instr(headline, char(0)) = 0 AND NOT (headline GLOB '*[' || char(9, 10, 13) || ']*')),

    -- bio: the longer "about me" text. Capped at 5,000 characters (about a full page),
    -- so nobody can stuff megabytes of text into the database.
    bio TEXT NOT NULL DEFAULT '' CHECK (length(bio) <= 5000 AND instr(bio, char(0)) = 0),

    -- photo_url: where the profile photo lives. Optional until the tutor uploads one.
    -- Only secure web links (https://) or the site's own files (/static/...) are allowed.
    -- This blocks tricks like 'javascript:...' links that could run code in a visitor's browser.
    photo_url TEXT CHECK (
        photo_url IS NULL
        OR ((photo_url LIKE 'https://%' OR photo_url LIKE '/static/%') AND length(photo_url) <= 500 AND instr(photo_url, ' ') = 0)
    ),

    -- Which formats the tutor offers. SQLite has no true/false type, so 1 means yes and 0 means no.
    offers_online INTEGER NOT NULL DEFAULT 1 CHECK (offers_online IN (0, 1)),
    offers_in_person INTEGER NOT NULL DEFAULT 0 CHECK (offers_in_person IN (0, 1)),

    -- approval_status: new tutors start as 'pending' until an admin approves them (the CRM's "Requests" tab).
    approval_status TEXT NOT NULL DEFAULT 'pending' CHECK (approval_status IN ('pending', 'approved', 'rejected')),

    -- approved_at: when an admin approved the tutor. This CHECK keeps the two columns consistent:
    -- an approved tutor MUST have a date, and a pending or rejected tutor must NOT have one.
    approved_at TEXT CHECK (
        (approval_status = 'approved') = (approved_at IS NOT NULL)
        AND (approved_at IS NULL
             OR approved_at IS strftime('%Y-%m-%dT%H:%M:%SZ', approved_at))
    ),

    -- searchable: whether the tutor shows up in public search (the CRM's "Hide from search").
    -- Starts hidden, and the CHECK makes it impossible to show a tutor who is not approved yet.
    searchable INTEGER NOT NULL DEFAULT 0 CHECK (searchable IN (0, 1) AND (searchable = 0 OR approval_status = 'approved')),

    -- Same timestamp rules as users.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Only accounts whose role is 'tutor' may have a tutor profile.
-- A CHECK cannot look at another table, so triggers do it instead: one for new profiles, one for edits.
CREATE TRIGGER tutor_profiles_only_tutors_insert
BEFORE INSERT ON tutor_profiles
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.user_id) IS NOT 'tutor'
BEGIN
    SELECT RAISE(ABORT, 'Only users with role tutor can have a tutor profile.');
END;

CREATE TRIGGER tutor_profiles_only_tutors_update
BEFORE UPDATE OF user_id ON tutor_profiles
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.user_id) IS NOT 'tutor'
BEGIN
    SELECT RAISE(ABORT, 'Only users with role tutor can have a tutor profile.');
END;

-- Rule 1 for profiles: hide a tutor with searchable = 0 instead of deleting the profile.
CREATE TRIGGER tutor_profiles_no_delete
BEFORE DELETE ON tutor_profiles
BEGIN
    SELECT RAISE(ABORT, 'Tutor profiles are never deleted. Set searchable to 0 instead.');
END;

-- Rule 2 for profiles: keep updated_at current automatically, same as users.
CREATE TRIGGER tutor_profiles_touch_updated_at
AFTER UPDATE ON tutor_profiles
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE tutor_profiles SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE user_id = NEW.user_id;
END;


-- ============================================================
-- subjects: the master list of subjects tutors can teach (Calculus, SAT Math, Spanish, ...).
-- Each subject is stored ONCE, so search can group tutors by subject and a CRM can count sessions per subject.
-- ============================================================

CREATE TABLE subjects (
    -- id: unique number for each subject, never reused.
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- name: UNIQUE COLLATE NOCASE means "Calculus" and "calculus" count as the same subject.
    -- Same text rules as a person's name (trimmed, no tabs or line breaks, no spreadsheet formulas).
    -- 60 characters is plenty: a long real one is "AP Computer Science Principles" (30).
    name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (
        name = trim(name) AND length(name) BETWEEN 1 AND 60 AND instr(name, char(0)) = 0
        AND NOT (name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(name, 1, 1) NOT IN ('=', '+', '@')
    ),

    -- status: 'active' means offered now, 'retired' means no longer offered. Subjects are never deleted.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),

    -- Timestamps, same rules as every table.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Subjects are retired, never deleted.
CREATE TRIGGER subjects_no_delete
BEFORE DELETE ON subjects
BEGIN
    SELECT RAISE(ABORT, 'Subjects are never deleted. Set status to retired instead.');
END;

-- Keep updated_at current automatically.
CREATE TRIGGER subjects_touch_updated_at
AFTER UPDATE ON subjects
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE subjects SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- tutor_subjects: which tutor teaches which subject.
-- This is a "link table": each row connects one tutor to one subject.
-- A tutor can teach many subjects, and a subject can have many tutors (a "many-to-many" relationship).
-- ============================================================

CREATE TABLE tutor_subjects (
    -- The tutor. Points at tutor_profiles, so only real tutors with a profile can be linked.
    tutor_id INTEGER NOT NULL REFERENCES tutor_profiles(user_id),

    -- The subject. Points at subjects.
    subject_id INTEGER NOT NULL REFERENCES subjects(id),

    -- 'active' while the tutor teaches it, 'removed' after they stop. Rows are never deleted.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- A primary key made of TWO columns: the same tutor + subject pair can only appear once.
    PRIMARY KEY (tutor_id, subject_id)
);

-- A tutor cannot newly take on a subject that has been retired.
CREATE TRIGGER tutor_subjects_active_subject_only
BEFORE INSERT ON tutor_subjects
FOR EACH ROW WHEN (SELECT status FROM subjects WHERE id = NEW.subject_id) IS NOT 'active'
BEGIN
    SELECT RAISE(ABORT, 'Tutors can only be linked to active subjects.');
END;

CREATE TRIGGER tutor_subjects_no_delete
BEFORE DELETE ON tutor_subjects
BEGIN
    SELECT RAISE(ABORT, 'Tutor subjects are never deleted. Set status to removed instead.');
END;

CREATE TRIGGER tutor_subjects_touch_updated_at
AFTER UPDATE ON tutor_subjects
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE tutor_subjects SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE tutor_id = NEW.tutor_id AND subject_id = NEW.subject_id;
END;


-- ============================================================
-- availability_slots: one-hour blocks when a tutor is free to be booked.
-- Tutors add and remove their own slots (milestone 7). Students book an open slot (milestone 5).
-- ============================================================

CREATE TABLE availability_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The tutor who is available.
    tutor_id INTEGER NOT NULL REFERENCES tutor_profiles(user_id),

    -- When the slot starts, in UTC. It must start exactly on the hour (minutes and seconds are 00:00).
    start_at TEXT NOT NULL CHECK (
        start_at IS strftime('%Y-%m-%dT%H:%M:%SZ', start_at) AND strftime('%M:%S', start_at) = '00:00'
    ),

    -- When the slot ends. Slots are always exactly one hour, so end_at must equal start_at + 1 hour.
    end_at TEXT NOT NULL CHECK (end_at IS strftime('%Y-%m-%dT%H:%M:%SZ', start_at, '+1 hour')),

    -- 'open' can be booked, 'booked' is taken, 'removed' means the tutor took it back.
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'booked', 'removed')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- A tutor cannot have two live slots starting at the same time.
-- This is a "partial unique index": the rule only applies to rows WHERE status is not 'removed',
-- so a tutor can remove a slot and later add the same time again.
CREATE UNIQUE INDEX availability_slots_one_per_hour
ON availability_slots (tutor_id, start_at) WHERE status <> 'removed';

CREATE TRIGGER availability_slots_no_delete
BEFORE DELETE ON availability_slots
BEGIN
    SELECT RAISE(ABORT, 'Slots are never deleted. Set status to removed instead.');
END;

CREATE TRIGGER availability_slots_touch_updated_at
AFTER UPDATE ON availability_slots
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE availability_slots SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- packages: the catalog of things a student can buy, like "SAT Private Tutoring, 10 hours".
-- Matches the Packages page in the current CRM. Payment happens in Shopify, not here.
-- ============================================================

CREATE TABLE packages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- name: unique, ignoring capital letters, with the usual text rules.
    name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (
        name = trim(name) AND length(name) BETWEEN 1 AND 100 AND instr(name, char(0)) = 0
        AND NOT (name GLOB '*[' || char(9, 10, 13) || ']*') AND substr(name, 1, 1) NOT IN ('=', '+', '@')
    ),

    -- description: optional longer text shown to students. Line breaks are fine here.
    description TEXT NOT NULL DEFAULT '' CHECK (length(description) <= 1000 AND instr(description, char(0)) = 0),

    -- minutes_included: how much tutoring one purchase gives. Stored as whole minutes, not hours,
    -- because decimals like 0.67 hours cause rounding errors. 600 minutes = 10 hours.
    -- Capped at 200 hours (12,000 minutes) to catch typos like an extra zero.
    minutes_included INTEGER NOT NULL CHECK (typeof(minutes_included) = 'integer' AND minutes_included BETWEEN 1 AND 12000),

    -- price_cents: the price in cents ($450.00 is 45000), again to avoid decimal rounding. 0 means free.
    price_cents INTEGER NOT NULL DEFAULT 0 CHECK (typeof(price_cents) = 'integer' AND price_cents >= 0),

    -- external_product_id: the matching product's id in Shopify, so the two systems can be lined up.
    -- Optional, but no two packages can point at the same Shopify product.
    external_product_id TEXT UNIQUE CHECK (
        external_product_id IS NULL
        OR (length(external_product_id) BETWEEN 1 AND 100 AND NOT (external_product_id GLOB '*[' || char(9, 10, 13, 32) || ']*'))
    ),

    -- 'active' is for sale, 'retired' is not (the CRM calls this "Deprecated").
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'retired')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

CREATE TRIGGER packages_no_delete
BEFORE DELETE ON packages
BEGIN
    SELECT RAISE(ABORT, 'Packages are never deleted. Set status to retired instead.');
END;

CREATE TRIGGER packages_touch_updated_at
AFTER UPDATE ON packages
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE packages SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- package_tutors: which tutors may teach which package (the CRM's "Assign Hosts" button).
-- Another link table, like tutor_subjects.
-- ============================================================

CREATE TABLE package_tutors (
    package_id INTEGER NOT NULL REFERENCES packages(id),
    tutor_id INTEGER NOT NULL REFERENCES tutor_profiles(user_id),

    -- 'active' while assigned, 'removed' after being unassigned.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- Each package + tutor pair appears once.
    PRIMARY KEY (package_id, tutor_id)
);

CREATE TRIGGER package_tutors_no_delete
BEFORE DELETE ON package_tutors
BEGIN
    SELECT RAISE(ABORT, 'Package assignments are never deleted. Set status to removed instead.');
END;

CREATE TRIGGER package_tutors_touch_updated_at
AFTER UPDATE ON package_tutors
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE package_tutors SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE package_id = NEW.package_id AND tutor_id = NEW.tutor_id;
END;


-- ============================================================
-- purchases: one row each time a student buys a package (the CRM's "Purchases" page).
-- The purchase holds that student's balance of minutes for that package.
-- ============================================================

CREATE TABLE purchases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- Who bought it (must be a student, checked by a trigger below) and what they bought.
    student_id INTEGER NOT NULL REFERENCES users(id),
    package_id INTEGER NOT NULL REFERENCES packages(id),

    -- minutes_purchased: copied from the package at the moment of purchase,
    -- so changing the package later does not change what this student already paid for.
    minutes_purchased INTEGER NOT NULL CHECK (typeof(minutes_purchased) = 'integer' AND minutes_purchased > 0),

    -- minutes_adjusted: admin corrections (the CRM's "Update hours"). Can be negative to take minutes away.
    minutes_adjusted INTEGER NOT NULL DEFAULT 0 CHECK (typeof(minutes_adjusted) = 'integer'),

    -- minutes_used: how many minutes booked sessions have used. Triggers on sessions keep this up to date.
    minutes_used INTEGER NOT NULL DEFAULT 0 CHECK (typeof(minutes_used) = 'integer' AND minutes_used >= 0),

    -- external_order_id: the Shopify order number, so purchases can be matched with Shopify. Optional but unique.
    external_order_id TEXT UNIQUE CHECK (
        external_order_id IS NULL
        OR (length(external_order_id) BETWEEN 1 AND 100 AND NOT (external_order_id GLOB '*[' || char(9, 10, 13, 32) || ']*'))
    ),

    -- 'active' can be used to book, 'revoked' cannot (the CRM's "Revoke" action).
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),

    -- When the purchase happened (can differ from created_at when importing older Shopify orders).
    purchased_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        purchased_at IS strftime('%Y-%m-%dT%H:%M:%SZ', purchased_at)
    ),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- Table-wide rules (SQLite requires these after all the columns):
    -- The balance can never go below zero: used minutes cannot exceed purchased + adjusted.
    -- (Minutes remaining is not stored. It is always calculated as purchased + adjusted - used,
    -- so it can never get out of sync with the other three numbers.)
    CHECK (minutes_used <= minutes_purchased + minutes_adjusted)
);

-- Only students can own purchases.
CREATE TRIGGER purchases_students_only
BEFORE INSERT ON purchases
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.student_id) IS NOT 'student'
BEGIN
    SELECT RAISE(ABORT, 'Only students can own purchases.');
END;

-- A purchase cannot be moved to a different student or package after the fact.
CREATE TRIGGER purchases_owner_is_fixed
BEFORE UPDATE OF student_id, package_id ON purchases
FOR EACH ROW WHEN NEW.student_id IS NOT OLD.student_id OR NEW.package_id IS NOT OLD.package_id
BEGIN
    SELECT RAISE(ABORT, 'A purchase cannot be moved to another student or package.');
END;

CREATE TRIGGER purchases_no_delete
BEFORE DELETE ON purchases
BEGIN
    SELECT RAISE(ABORT, 'Purchases are never deleted. Set status to revoked instead.');
END;

CREATE TRIGGER purchases_touch_updated_at
AFTER UPDATE ON purchases
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE purchases SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- sessions: one booked tutoring session between a tutor and a student.
-- Booking a session uses minutes from the student's purchase. Cancelling gives them back.
-- ============================================================

CREATE TABLE sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- Who is meeting, and which purchase pays for it.
    tutor_id INTEGER NOT NULL REFERENCES tutor_profiles(user_id),
    student_id INTEGER NOT NULL REFERENCES users(id),
    purchase_id INTEGER NOT NULL REFERENCES purchases(id),

    -- booked_by: which account booked it (milestone 5): the student, a parent linked to them, or an admin.
    -- Kept even if that parent's link ends later, so every booking can be traced. Checked by a trigger below.
    booked_by INTEGER NOT NULL REFERENCES users(id),

    -- When it starts (UTC) and how long it lasts, in minutes (15 minutes to 4 hours).
    start_at TEXT NOT NULL CHECK (start_at IS strftime('%Y-%m-%dT%H:%M:%SZ', start_at)),
    minutes INTEGER NOT NULL CHECK (typeof(minutes) = 'integer' AND minutes BETWEEN 15 AND 240),

    -- end_at must equal start_at + minutes, so the three values can never disagree.
    end_at TEXT NOT NULL CHECK (end_at IS strftime('%Y-%m-%dT%H:%M:%SZ', start_at, '+' || minutes || ' minutes')),

    -- type: online or in person (matches the CRM's Type column).
    type TEXT NOT NULL CHECK (type IN ('online', 'in_person')),

    -- location: where an in-person session happens. Required for in-person, optional for online.
    location TEXT CHECK (
        location IS NULL
        OR (location = trim(location) AND length(location) BETWEEN 1 AND 200 AND instr(location, char(0)) = 0
            AND NOT (location GLOB '*[' || char(9, 10, 13) || ']*'))
    ),

    -- meeting_link: the Zoom (or similar) link for the dashboard "Join" button. https only, same reason as photo_url.
    meeting_link TEXT CHECK (
        meeting_link IS NULL
        OR (meeting_link LIKE 'https://%' AND length(meeting_link) <= 500 AND NOT (meeting_link GLOB '*[' || char(9, 10, 13, 32) || ']*'))
    ),

    -- status: matches the CRM's session tabs. ('In-Progress' is not stored: it is just
    -- an upcoming session whose start time has passed, which the website can work out.)
    status TEXT NOT NULL DEFAULT 'upcoming' CHECK (status IN ('upcoming', 'completed', 'missed', 'cancelled')),

    -- Who cancelled and when. Both must be filled in for a cancelled session, and both empty otherwise.
    -- This gives the "student-cancelled vs tutor-cancelled" counts on the admin wishlist.
    cancelled_by TEXT CHECK (cancelled_by IN ('student', 'tutor', 'admin')),
    cancelled_at TEXT CHECK (cancelled_at IS NULL OR cancelled_at IS strftime('%Y-%m-%dT%H:%M:%SZ', cancelled_at)),
    -- cancelled_by_user: which account cancelled (milestone 5), next to the student/tutor/admin label above.
    -- A parent's cancellation is labeled 'student' (the family side) and this column says which parent.
    cancelled_by_user INTEGER REFERENCES users(id),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- Table-wide rules (SQLite requires these after all the columns):
    -- An in-person session must have a location.
    CHECK (type = 'online' OR location IS NOT NULL),
    -- A cancelled session must say who cancelled and when; any other session must leave both empty.
    CHECK ((status = 'cancelled') = (cancelled_by IS NOT NULL) AND (cancelled_by IS NULL) = (cancelled_at IS NULL)),
    -- ...and the account that cancelled is named exactly when the session is cancelled.
    CHECK ((status = 'cancelled') = (cancelled_by_user IS NOT NULL))
);

-- Checks that run before a session is booked. Each one cancels the booking with a clear message.
-- (Times are compared as text. That works because every time has the exact same format, so
-- alphabetical order is the same as time order.)
CREATE TRIGGER sessions_check_booking
BEFORE INSERT ON sessions
FOR EACH ROW
BEGIN
    -- The student must be an active student.
    SELECT RAISE(ABORT, 'Sessions can only be booked for an active student.')
    WHERE (SELECT role || ':' || status FROM users WHERE id = NEW.student_id) IS NOT 'student:active';

    -- The tutor must be approved, and their account active.
    SELECT RAISE(ABORT, 'Sessions can only be booked with an approved, active tutor.')
    WHERE (SELECT approval_status FROM tutor_profiles WHERE user_id = NEW.tutor_id) IS NOT 'approved'
       OR (SELECT status FROM users WHERE id = NEW.tutor_id) IS NOT 'active';

    -- The purchase must belong to this student and still be active.
    SELECT RAISE(ABORT, 'The purchase must be active and belong to this student.')
    WHERE NOT EXISTS (
        SELECT 1 FROM purchases WHERE id = NEW.purchase_id AND student_id = NEW.student_id AND status = 'active'
    );

    -- The tutor must be assigned to the package that was purchased.
    SELECT RAISE(ABORT, 'This tutor is not assigned to the package for this purchase.')
    WHERE NOT EXISTS (
        SELECT 1 FROM package_tutors pt JOIN purchases p ON p.package_id = pt.package_id
        WHERE p.id = NEW.purchase_id AND pt.tutor_id = NEW.tutor_id AND pt.status = 'active'
    );
END;

-- Who may book (milestone 5): the student themself, a parent with an ACTIVE link to the student, or an admin.
-- The same people can_act_for allows in app.py, checked again here so no page can get it wrong.
CREATE TRIGGER sessions_who_can_book
BEFORE INSERT ON sessions
FOR EACH ROW WHEN NOT (
    NEW.booked_by = NEW.student_id
    OR (SELECT role FROM users WHERE id = NEW.booked_by) IS 'admin'
    OR EXISTS (
        SELECT 1 FROM parent_students
        WHERE parent_id = NEW.booked_by AND student_id = NEW.student_id AND status = 'active'
    )
)
BEGIN
    SELECT RAISE(ABORT, 'Only the student, a linked parent, or an admin can book this session.');
END;

-- A new upcoming session in the future must sit inside the tutor's OPEN slots (milestone 5):
-- every hour it touches needs an open slot, so a session can never be booked at a time the tutor
-- did not offer, or on top of a slot that is already booked or removed.
-- How it counts: strftime('%s') is seconds since 1970. Dividing by 3600 (whole numbers) gives the hour number,
-- so "hours touched" runs from the hour the session starts in up to the hour it ends in (rounded up).
-- Each slot is exactly one hour on the hour, and a tutor has at most one live slot per hour, so the session is
-- covered exactly when the number of open slots it overlaps equals the number of hours it touches.
-- Past sessions (history, and the TutorOcean import later) have no slots, so the rule only covers future ones.
CREATE TRIGGER sessions_must_use_open_slots
BEFORE INSERT ON sessions
FOR EACH ROW WHEN NEW.status = 'upcoming' AND NEW.start_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    AND (
        SELECT count(*) FROM availability_slots
        WHERE tutor_id = NEW.tutor_id AND status = 'open' AND start_at < NEW.end_at AND end_at > NEW.start_at
    ) <> (
        (CAST(strftime('%s', NEW.end_at) AS INTEGER) + 3599) / 3600 - CAST(strftime('%s', NEW.start_at) AS INTEGER) / 3600
    )
BEGIN
    SELECT RAISE(ABORT, 'This time is not open on the tutor''s calendar.');
END;

-- Who may cancel (milestone 5), and the label must match the account:
--   the student, or a parent with an active link   -> cancelled_by 'student' (the family side)
--   the session's own tutor                        -> cancelled_by 'tutor'
--   an admin                                       -> cancelled_by 'admin'
CREATE TRIGGER sessions_who_can_cancel
BEFORE UPDATE OF status ON sessions
FOR EACH ROW WHEN NEW.status = 'cancelled' AND OLD.status <> 'cancelled' AND NOT (
    (NEW.cancelled_by = 'student' AND (
        NEW.cancelled_by_user = NEW.student_id
        OR EXISTS (
            SELECT 1 FROM parent_students
            WHERE parent_id = NEW.cancelled_by_user AND student_id = NEW.student_id AND status = 'active'
        )
    ))
    OR (NEW.cancelled_by = 'tutor' AND NEW.cancelled_by_user = NEW.tutor_id)
    OR (NEW.cancelled_by = 'admin' AND (SELECT role FROM users WHERE id = NEW.cancelled_by_user) IS 'admin')
)
BEGIN
    SELECT RAISE(ABORT, 'This account cannot cancel this session, or the cancelled_by label does not match it.');
END;

-- Marking a session (milestone 7): a session can become 'completed' or 'missed' only from 'upcoming'.
-- Switching between 'completed' and 'missed' stays allowed, so an admin can fix a wrong mark (milestone 8).
-- The time rules (only after the session ends, within 7 days) and the tutor-side rule that a mark is final
-- live in app.py: a trigger only sees the real clock, while tests set the app's clock (utc_now) on purpose,
-- and a trigger cannot tell who is making the change. The app also repeats the end-time rule inside its UPDATE.
CREATE TRIGGER sessions_mark_only_from_upcoming
BEFORE UPDATE OF status ON sessions
FOR EACH ROW WHEN NEW.status IN ('completed', 'missed') AND OLD.status NOT IN ('completed', 'missed', 'upcoming')
BEGIN
    SELECT RAISE(ABORT, 'Only an upcoming session can be marked completed or missed.');
END;

-- A completed or missed session can never be cancelled. Cancelling gives the minutes back,
-- and those minutes were already used (decision 4: a missed session keeps its hours).
CREATE TRIGGER sessions_marked_cannot_be_cancelled
BEFORE UPDATE OF status ON sessions
FOR EACH ROW WHEN NEW.status = 'cancelled' AND OLD.status IN ('completed', 'missed')
BEGIN
    SELECT RAISE(ABORT, 'A completed or missed session cannot be cancelled.');
END;

-- No double booking: a live (not cancelled) session cannot overlap another live session
-- for the same tutor or the same student. Two sessions overlap when each starts before the other ends.
-- This runs when a session is booked, and when a cancelled session is brought back.
CREATE TRIGGER sessions_no_overlap_insert
BEFORE INSERT ON sessions
FOR EACH ROW WHEN NEW.status <> 'cancelled'
BEGIN
    SELECT RAISE(ABORT, 'Double booking: this time overlaps another session for the tutor or the student.')
    WHERE EXISTS (
        SELECT 1 FROM sessions s
        WHERE s.status <> 'cancelled'
          AND (s.tutor_id = NEW.tutor_id OR s.student_id = NEW.student_id)
          AND s.start_at < NEW.end_at AND s.end_at > NEW.start_at
    );
END;

CREATE TRIGGER sessions_no_overlap_uncancel
BEFORE UPDATE OF status ON sessions
FOR EACH ROW WHEN OLD.status = 'cancelled' AND NEW.status <> 'cancelled'
BEGIN
    SELECT RAISE(ABORT, 'Double booking: this time overlaps another session for the tutor or the student.')
    WHERE EXISTS (
        SELECT 1 FROM sessions s
        WHERE s.id <> NEW.id AND s.status <> 'cancelled'
          AND (s.tutor_id = NEW.tutor_id OR s.student_id = NEW.student_id)
          AND s.start_at < NEW.end_at AND s.end_at > NEW.start_at
    );
END;

-- After booking:
--   1. Take the session's minutes out of the purchase. If the student does not have enough minutes left,
--      the purchases CHECK fails and the whole booking is cancelled.
--   2. Mark every open slot of this tutor that overlaps the session as booked
--      (a 2-hour session covers two 1-hour slots).
CREATE TRIGGER sessions_after_booking
AFTER INSERT ON sessions
FOR EACH ROW WHEN NEW.status <> 'cancelled'
BEGIN
    UPDATE purchases SET minutes_used = minutes_used + NEW.minutes WHERE id = NEW.purchase_id;
    UPDATE availability_slots SET status = 'booked'
    WHERE tutor_id = NEW.tutor_id AND status = 'open' AND start_at < NEW.end_at AND end_at > NEW.start_at;
END;

-- After cancelling:
--   1. Give the minutes back to the purchase.
--   2. Reopen the tutor's booked slots for that time, unless another live session still covers the slot.
CREATE TRIGGER sessions_after_cancel
AFTER UPDATE OF status ON sessions
FOR EACH ROW WHEN OLD.status <> 'cancelled' AND NEW.status = 'cancelled'
BEGIN
    UPDATE purchases SET minutes_used = minutes_used - OLD.minutes WHERE id = OLD.purchase_id;
    UPDATE availability_slots SET status = 'open'
    WHERE tutor_id = OLD.tutor_id AND status = 'booked' AND start_at < OLD.end_at AND end_at > OLD.start_at
      AND NOT EXISTS (
          SELECT 1 FROM sessions s
          WHERE s.tutor_id = OLD.tutor_id AND s.id <> OLD.id AND s.status <> 'cancelled'
            AND s.start_at < availability_slots.end_at AND s.end_at > availability_slots.start_at
      );
END;

-- After un-cancelling (bringing a cancelled session back): take the minutes and the slots again.
CREATE TRIGGER sessions_after_uncancel
AFTER UPDATE OF status ON sessions
FOR EACH ROW WHEN OLD.status = 'cancelled' AND NEW.status <> 'cancelled'
BEGIN
    UPDATE purchases SET minutes_used = minutes_used + NEW.minutes WHERE id = NEW.purchase_id;
    UPDATE availability_slots SET status = 'booked'
    WHERE tutor_id = NEW.tutor_id AND status = 'open' AND start_at < NEW.end_at AND end_at > NEW.start_at;
END;

-- Who, when, how long, which purchase, and who booked it are fixed once booked.
-- To reschedule, cancel the session and book a new one, so the minutes math always stays correct.
-- (booked_by joined this list in milestone 5, so the record of who booked can never be rewritten.)
CREATE TRIGGER sessions_booking_is_fixed
BEFORE UPDATE OF tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at ON sessions
FOR EACH ROW WHEN NEW.tutor_id IS NOT OLD.tutor_id OR NEW.student_id IS NOT OLD.student_id
    OR NEW.purchase_id IS NOT OLD.purchase_id OR NEW.booked_by IS NOT OLD.booked_by OR NEW.start_at IS NOT OLD.start_at
    OR NEW.minutes IS NOT OLD.minutes OR NEW.end_at IS NOT OLD.end_at
BEGIN
    SELECT RAISE(ABORT, 'A booked session cannot be changed. Cancel it and book a new one instead.');
END;

CREATE TRIGGER sessions_no_delete
BEFORE DELETE ON sessions
BEGIN
    SELECT RAISE(ABORT, 'Sessions are never deleted. Set status to cancelled instead.');
END;

CREATE TRIGGER sessions_touch_updated_at
AFTER UPDATE ON sessions
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE sessions SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- reviews: ratings after a completed session, in both directions (student reviews tutor,
-- tutor reviews student), matching the two review tabs in the current CRM.
-- ============================================================

CREATE TABLE reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The session being reviewed.
    session_id INTEGER NOT NULL REFERENCES sessions(id),

    -- Which direction this review goes.
    direction TEXT NOT NULL CHECK (direction IN ('student_to_tutor', 'tutor_to_student')),

    -- A whole-number star rating from 1 to 5.
    rating INTEGER NOT NULL CHECK (typeof(rating) = 'integer' AND rating BETWEEN 1 AND 5),

    -- Optional written comment. Line breaks are fine.
    comment TEXT NOT NULL DEFAULT '' CHECK (length(comment) <= 2000 AND instr(comment, char(0)) = 0),

    -- 'visible' shows publicly (for student_to_tutor reviews), 'hidden' lets an admin hide one without deleting it.
    status TEXT NOT NULL DEFAULT 'visible' CHECK (status IN ('visible', 'hidden')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- One review per session per direction.
    UNIQUE (session_id, direction)
);

-- Only completed sessions can be reviewed.
CREATE TRIGGER reviews_completed_sessions_only
BEFORE INSERT ON reviews
FOR EACH ROW WHEN (SELECT status FROM sessions WHERE id = NEW.session_id) IS NOT 'completed'
BEGIN
    SELECT RAISE(ABORT, 'Only completed sessions can be reviewed.');
END;

-- A review stays attached to its session and direction.
CREATE TRIGGER reviews_target_is_fixed
BEFORE UPDATE OF session_id, direction ON reviews
FOR EACH ROW WHEN NEW.session_id IS NOT OLD.session_id OR NEW.direction IS NOT OLD.direction
BEGIN
    SELECT RAISE(ABORT, 'A review cannot be moved to another session or direction.');
END;

CREATE TRIGGER reviews_no_delete
BEFORE DELETE ON reviews
BEGIN
    SELECT RAISE(ABORT, 'Reviews are never deleted. Set status to hidden instead.');
END;

CREATE TRIGGER reviews_touch_updated_at
AFTER UPDATE ON reviews
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE reviews SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- student_intake: the answers to the short multiple-choice welcome step after sign-up (milestone 4).
-- One row per student. A student can redo the welcome step later, which updates this row.
-- These answers are saved so a later feature can suggest matching tutors.
-- ============================================================

CREATE TABLE student_intake (
    -- Points at student_profiles (not users), so only a student who finished sign-up can have answers.
    student_id INTEGER PRIMARY KEY REFERENCES student_profiles(user_id) ON DELETE RESTRICT,

    -- "Online, in person, or either?" Stored as short fixed codes; the page shows friendly labels.
    format_preference TEXT NOT NULL CHECK (format_preference IN ('online', 'in_person', 'either')),

    -- "What is the main goal?" test prep / help with a class / getting ahead / other.
    goal TEXT NOT NULL CHECK (goal IN ('test_prep', 'class_help', 'getting_ahead', 'other')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

CREATE TRIGGER student_intake_no_delete
BEFORE DELETE ON student_intake
BEGIN
    SELECT RAISE(ABORT, 'Intake answers are never deleted. Update them instead.');
END;

CREATE TRIGGER student_intake_touch_updated_at
AFTER UPDATE ON student_intake
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE student_intake SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE student_id = NEW.student_id;
END;


-- ============================================================
-- student_intake_subjects: which subjects a student picked in the welcome step.
-- A student can pick several, so this is a link table, the same shape as tutor_subjects.
-- ============================================================

CREATE TABLE student_intake_subjects (
    -- The student. Points at student_intake, so subjects can only be saved alongside the other answers.
    student_id INTEGER NOT NULL REFERENCES student_intake(student_id),

    -- The subject. Points at subjects.
    subject_id INTEGER NOT NULL REFERENCES subjects(id),

    -- 'active' while picked, 'removed' if the student unpicks it when redoing the welcome step. Never deleted.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'removed')),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- The same student + subject pair can only appear once.
    PRIMARY KEY (student_id, subject_id)
);

-- A retired subject (like Latin in the seed data) cannot be newly picked, or picked again after being removed.
CREATE TRIGGER student_intake_subjects_active_subject_insert
BEFORE INSERT ON student_intake_subjects
FOR EACH ROW WHEN (SELECT status FROM subjects WHERE id = NEW.subject_id) IS NOT 'active'
BEGIN
    SELECT RAISE(ABORT, 'Students can only pick active subjects.');
END;

CREATE TRIGGER student_intake_subjects_active_subject_repick
BEFORE UPDATE OF status ON student_intake_subjects
FOR EACH ROW WHEN OLD.status = 'removed' AND NEW.status = 'active'
    AND (SELECT status FROM subjects WHERE id = NEW.subject_id) IS NOT 'active'
BEGIN
    SELECT RAISE(ABORT, 'Students can only pick active subjects.');
END;

-- A pick cannot be moved to a different student or subject. Remove it and add a new one instead.
CREATE TRIGGER student_intake_subjects_pick_is_fixed
BEFORE UPDATE OF student_id, subject_id ON student_intake_subjects
FOR EACH ROW WHEN NEW.student_id IS NOT OLD.student_id OR NEW.subject_id IS NOT OLD.subject_id
BEGIN
    SELECT RAISE(ABORT, 'A subject pick cannot be moved. Set status to removed and add a new one.');
END;

CREATE TRIGGER student_intake_subjects_no_delete
BEFORE DELETE ON student_intake_subjects
BEGIN
    SELECT RAISE(ABORT, 'Subject picks are never deleted. Set status to removed instead.');
END;

CREATE TRIGGER student_intake_subjects_touch_updated_at
AFTER UPDATE ON student_intake_subjects
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE student_intake_subjects SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE student_id = NEW.student_id AND subject_id = NEW.subject_id;
END;


-- ============================================================
-- failed_logins: one row for every wrong email or password typed on the login page (milestone 4).
-- Used for rate limiting. Within 15 minutes, the login page stops checking passwords after:
--   5 failures for one email from one computer (IP address), so a stranger cannot lock someone out
--     from their own computer,
--   50 failures for one email from anywhere, so spreading guesses over many computers still stops, and
--   100 failures from one computer across all emails, so trying one password on many emails stops too.
-- (The numbers live in Python, so they can be tuned without rebuilding the database.)
-- This table is never shown on any page. It is not linked to users on purpose: it also records emails
-- that have no account, and the lockout must behave the same for both, so it reveals nothing.
-- IP addresses are personal data, so rows are deleted after 30 days (see the delete rule below).
-- ============================================================

CREATE TABLE failed_logins (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- email: exactly what was typed, after auth.normalize_email (trimmed, lowercased).
    -- It does NOT have to belong to a real account, so there is no email-shape rule and no foreign key.
    -- Still capped and cleaned like other text, because an attacker controls this value:
    --   1 to 254 characters, no hidden null byte, no tabs or line breaks (they would break a CSV export).
    email TEXT NOT NULL COLLATE NOCASE CHECK (
        length(email) BETWEEN 1 AND 254 AND instr(email, char(0)) = 0
        AND NOT (email GLOB '*[' || char(9, 10, 13) || ']*')
    ),

    -- ip: which computer the attempt came from, as auth.ip_key writes it: an IPv4 address like 203.0.113.7,
    -- an IPv6 block like 2001:db8:1:2::/64, or 'unknown'. Required, so no failure is ever recorded
    -- without one (the lockout would silently stop counting it per computer).
    -- 1 to 64 characters, with the same hidden-character rules as email.
    ip TEXT NOT NULL CHECK (
        length(ip) BETWEEN 1 AND 64 AND instr(ip, char(0)) = 0
        AND NOT (ip GLOB '*[' || char(9, 10, 13, 32) || ']*')
    ),

    -- created_at is the moment of the failed attempt. The lockout counts rows newer than 15 minutes ago.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    -- updated_at exists because every table has one (project rule 2). A failed login is a fact about
    -- the past and is never edited, so it always equals created_at.
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- An index is like a book's index: it lets the database jump straight to one email's recent failures
-- instead of reading every row. The lockout check runs on every login, so this keeps it fast as the table grows.
CREATE INDEX failed_logins_by_email_and_time ON failed_logins (email, created_at);

-- The same idea for one computer's recent failures (the 100-per-computer limit),
-- and for finding rows older than 30 days quickly when they are cleaned up.
CREATE INDEX failed_logins_by_ip_and_time ON failed_logins (ip, created_at);
CREATE INDEX failed_logins_by_time ON failed_logins (created_at);

-- Failed logins are a record of what happened, so they can never be edited.
-- Otherwise someone with database access could quietly reset a lockout by changing the times.
CREATE TRIGGER failed_logins_no_update
BEFORE UPDATE ON failed_logins
BEGIN
    SELECT RAISE(ABORT, 'Failed logins are a record and are never edited.');
END;

-- Old failures are deleted after 30 days (the website does this itself, in app.py), because they hold
-- IP addresses. Anything less than a day old can never be deleted: deleting recent failures would quietly
-- end a lockout, the same trick the rule above blocks for editing. A day is far longer than the 15-minute
-- lockout, so the cleanup never comes close to this line.
CREATE TRIGGER failed_logins_no_delete
BEFORE DELETE ON failed_logins
FOR EACH ROW WHEN OLD.created_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day')
BEGIN
    SELECT RAISE(ABORT, 'Failed logins less than a day old are never deleted.');
END;


-- ============================================================
-- signup_attempts: one row each time a sign-up form creates a login, answers "an account with this email
-- already exists", or is given a wrong setup code (milestone 4 follow-up).
-- Used for rate limiting: one computer gets at most 10 of these per hour. That stops one computer from
-- creating piles of accounts, and slows anyone using the sign-up form to check which emails have
-- accounts down to 10 emails an hour. (The numbers live in Python.)
-- Only the computer and the time are kept, not the email or the account, because that is all the limit
-- needs. IP addresses are personal data, so rows are deleted after 30 days, like failed_logins.
-- ============================================================

CREATE TABLE signup_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- outcome: 'created' (a new login), 'email_taken' (the form said the email already has an account),
    -- or 'wrong_code' (a setup code that does not work, typed on the child login setup page).
    outcome TEXT NOT NULL CHECK (outcome IN ('created', 'email_taken', 'wrong_code')),

    -- ip: the same format and rules as failed_logins.ip.
    ip TEXT NOT NULL CHECK (
        length(ip) BETWEEN 1 AND 64 AND instr(ip, char(0)) = 0
        AND NOT (ip GLOB '*[' || char(9, 10, 13, 32) || ']*')
    ),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    -- Never edited, so it always equals created_at (every table has one, project rule 2).
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Fast counting of one computer's recent sign-ups, and fast cleanup of old rows.
CREATE INDEX signup_attempts_by_ip_and_time ON signup_attempts (ip, created_at);
CREATE INDEX signup_attempts_by_time ON signup_attempts (created_at);

-- A record of what happened: never edited, so the limit cannot be reset by changing times.
CREATE TRIGGER signup_attempts_no_update
BEFORE UPDATE ON signup_attempts
BEGIN
    SELECT RAISE(ABORT, 'Sign-up attempts are a record and are never edited.');
END;

-- Deleted only once at least a day old (the 30-day cleanup), so the hourly limit cannot be reset by deleting.
CREATE TRIGGER signup_attempts_no_delete
BEFORE DELETE ON signup_attempts
FOR EACH ROW WHEN OLD.created_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day')
BEGIN
    SELECT RAISE(ABORT, 'Sign-up attempts less than a day old are never deleted.');
END;


-- ============================================================
-- link_codes: one-time codes that link a parent to a student who already has an account
-- (milestone 4 follow-up). This fixes duplicate students: instead of "Add a child" making a second copy,
-- the student (or the parent who manages a child with no login) makes a code, and the parent enters it.
-- Budom's decisions: a code works for 24 hours and only once, and for a student with their own login,
-- only that student can make a code (so a student always agrees to every parent who gets access).
-- Rows are never deleted, so there is always a record of how each parent link was made.
-- ============================================================

CREATE TABLE link_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The student the code links a parent to.
    student_id INTEGER NOT NULL REFERENCES users(id),

    -- Who made the code: the student themself, or a parent who manages a child with no login (checked below).
    created_by INTEGER NOT NULL REFERENCES users(id),

    -- code_hash: the SHA-256 scramble of the code (auth.hash_link_code), never the code itself, so copying
    -- the database gives nobody a usable code. Exactly 64 characters from 0-9 and a-f.
    -- UNIQUE: two codes can never scramble to the same value, so a typed code finds at most one row.
    code_hash TEXT NOT NULL UNIQUE CHECK (length(code_hash) = 64 AND NOT (code_hash GLOB '*[^0-9a-f]*')),

    -- 'active' can be used (until expires_at), 'used' linked a parent, 'cancelled' was replaced or called off.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'used', 'cancelled')),

    -- When the code stops working (24 hours after it was made, set in Python).
    expires_at TEXT NOT NULL CHECK (expires_at IS strftime('%Y-%m-%dT%H:%M:%SZ', expires_at)),

    -- Which parent used the code, and when. Both empty until it is used.
    used_by INTEGER REFERENCES users(id),
    used_at TEXT CHECK (used_at IS NULL OR used_at IS strftime('%Y-%m-%dT%H:%M:%SZ', used_at)),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- A used code names who used it and when; any other code names neither.
    CHECK ((status = 'used') = (used_by IS NOT NULL)),
    CHECK ((used_by IS NULL) = (used_at IS NULL)),
    -- A code must expire after it was made.
    CHECK (expires_at > created_at)
);

-- At most one active code per student. Making a new code cancels the old one first (in app.py).
-- A "partial" index only covers the rows matching its WHERE, so used and cancelled codes do not count.
CREATE UNIQUE INDEX link_codes_one_active_per_student ON link_codes (student_id) WHERE status = 'active';

-- Who may make a code (Budom's rule, enforced here as well as in Python):
--   the student themself, if they have their own login, or
--   a parent with an ACTIVE link to the student, only if the student has NO login of their own.
CREATE TRIGGER link_codes_who_can_create
BEFORE INSERT ON link_codes
FOR EACH ROW WHEN NOT (
    (SELECT role FROM users WHERE id = NEW.student_id) IS 'student'
    AND (
        (NEW.created_by = NEW.student_id AND (SELECT email FROM users WHERE id = NEW.student_id) IS NOT NULL)
        OR (
            (SELECT email FROM users WHERE id = NEW.student_id) IS NULL
            AND EXISTS (
                SELECT 1 FROM parent_students
                WHERE parent_id = NEW.created_by AND student_id = NEW.student_id AND status = 'active'
            )
        )
    )
)
BEGIN
    SELECT RAISE(ABORT, 'Only the student, or a parent managing a child with no login, can make a link code.');
END;

-- A new code always starts active and unused.
CREATE TRIGGER link_codes_start_active
BEFORE INSERT ON link_codes
FOR EACH ROW WHEN NEW.status IS NOT 'active'
BEGIN
    SELECT RAISE(ABORT, 'A new link code must start active.');
END;

-- What a code is for can never change after it is made.
CREATE TRIGGER link_codes_details_are_fixed
BEFORE UPDATE OF student_id, created_by, code_hash, expires_at, created_at ON link_codes
FOR EACH ROW WHEN NEW.student_id IS NOT OLD.student_id OR NEW.created_by IS NOT OLD.created_by
    OR NEW.code_hash IS NOT OLD.code_hash OR NEW.expires_at IS NOT OLD.expires_at OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'A link code cannot be changed. Cancel it and make a new one.');
END;

-- Only an active code can change status, so a used or cancelled code can never come back to life.
CREATE TRIGGER link_codes_one_way_status
BEFORE UPDATE OF status ON link_codes
FOR EACH ROW WHEN OLD.status IS NOT 'active' AND NEW.status IS NOT OLD.status
BEGIN
    SELECT RAISE(ABORT, 'A used or cancelled link code cannot change again.');
END;

-- Only a parent account can use a code.
CREATE TRIGGER link_codes_used_by_a_parent
BEFORE UPDATE OF used_by ON link_codes
FOR EACH ROW WHEN NEW.used_by IS NOT NULL AND (SELECT role FROM users WHERE id = NEW.used_by) IS NOT 'parent'
BEGIN
    SELECT RAISE(ABORT, 'Only a parent account can use a link code.');
END;

CREATE TRIGGER link_codes_no_delete
BEFORE DELETE ON link_codes
BEGIN
    SELECT RAISE(ABORT, 'Link codes are never deleted. Set status to cancelled instead.');
END;

CREATE TRIGGER link_codes_touch_updated_at
AFTER UPDATE ON link_codes
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE link_codes SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- link_code_failures: one row for every wrong link code a parent types (milestone 4 follow-up).
-- Used for rate limiting: 10 wrong codes per parent account, and 50 per computer, in one hour.
-- (The numbers live in Python.) Holds IP addresses, so rows are deleted after 30 days like failed_logins.
-- ============================================================

CREATE TABLE link_code_failures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The parent account that typed the wrong code.
    parent_id INTEGER NOT NULL REFERENCES users(id),

    -- ip: the same format and rules as failed_logins.ip.
    ip TEXT NOT NULL CHECK (
        length(ip) BETWEEN 1 AND 64 AND instr(ip, char(0)) = 0
        AND NOT (ip GLOB '*[' || char(9, 10, 13, 32) || ']*')
    ),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    -- Never edited, so it always equals created_at (every table has one, project rule 2).
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Fast counting per parent and per computer, and fast cleanup of old rows.
CREATE INDEX link_code_failures_by_parent_and_time ON link_code_failures (parent_id, created_at);
CREATE INDEX link_code_failures_by_ip_and_time ON link_code_failures (ip, created_at);
CREATE INDEX link_code_failures_by_time ON link_code_failures (created_at);

-- A record of what happened: never edited, so the limit cannot be reset by changing times.
CREATE TRIGGER link_code_failures_no_update
BEFORE UPDATE ON link_code_failures
BEGIN
    SELECT RAISE(ABORT, 'Link code failures are a record and are never edited.');
END;

-- Deleted only once at least a day old (the 30-day cleanup), so the hourly limit cannot be reset by deleting.
CREATE TRIGGER link_code_failures_no_delete
BEFORE DELETE ON link_code_failures
FOR EACH ROW WHEN OLD.created_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-1 day')
BEGIN
    SELECT RAISE(ABORT, 'Link code failures less than a day old are never deleted.');
END;


-- ============================================================
-- login_setup_codes: one-time codes that let a child with no login set up their own (milestone 4 follow-up).
-- Budom's decisions: the parent makes the code, and the child types it with their own email and their own
-- password, so the parent never knows the child's password. The child keeps the same users row (same id),
-- so every session, package, and answer stays theirs. The parent stays linked afterwards.
-- Same safety as link_codes: only the scrambled code is stored, it works once, for 24 hours.
-- ============================================================

CREATE TABLE login_setup_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The child the code sets up a login for, and the parent who made it.
    student_id INTEGER NOT NULL REFERENCES users(id),
    created_by INTEGER NOT NULL REFERENCES users(id),

    -- The SHA-256 scramble of the code (auth.hash_link_code), never the code itself.
    code_hash TEXT NOT NULL UNIQUE CHECK (length(code_hash) = 64 AND NOT (code_hash GLOB '*[^0-9a-f]*')),

    -- 'active' can be used (until expires_at), 'used' set up the login, 'cancelled' was replaced or called off.
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'used', 'cancelled')),

    expires_at TEXT NOT NULL CHECK (expires_at IS strftime('%Y-%m-%dT%H:%M:%SZ', expires_at)),

    -- When the child used it. Empty until then.
    used_at TEXT CHECK (used_at IS NULL OR used_at IS strftime('%Y-%m-%dT%H:%M:%SZ', used_at)),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- A used code says when; any other code does not.
    CHECK ((status = 'used') = (used_at IS NOT NULL)),
    CHECK (expires_at > created_at)
);

-- At most one active setup code per child. Making a new one cancels the old one first (in app.py).
CREATE UNIQUE INDEX login_setup_codes_one_active_per_student ON login_setup_codes (student_id) WHERE status = 'active';

-- Only a parent with an ACTIVE link can make a setup code, and only for a child who has no login yet.
CREATE TRIGGER login_setup_codes_who_can_create
BEFORE INSERT ON login_setup_codes
FOR EACH ROW WHEN NOT (
    (SELECT role FROM users WHERE id = NEW.student_id) IS 'student'
    AND (SELECT email FROM users WHERE id = NEW.student_id) IS NULL
    AND (SELECT role FROM users WHERE id = NEW.created_by) IS 'parent'
    AND EXISTS (
        SELECT 1 FROM parent_students
        WHERE parent_id = NEW.created_by AND student_id = NEW.student_id AND status = 'active'
    )
)
BEGIN
    SELECT RAISE(ABORT, 'Only a linked parent can make a setup code, and only for a child with no login.');
END;

CREATE TRIGGER login_setup_codes_start_active
BEFORE INSERT ON login_setup_codes
FOR EACH ROW WHEN NEW.status IS NOT 'active'
BEGIN
    SELECT RAISE(ABORT, 'A new setup code must start active.');
END;

CREATE TRIGGER login_setup_codes_details_are_fixed
BEFORE UPDATE OF student_id, created_by, code_hash, expires_at, created_at ON login_setup_codes
FOR EACH ROW WHEN NEW.student_id IS NOT OLD.student_id OR NEW.created_by IS NOT OLD.created_by
    OR NEW.code_hash IS NOT OLD.code_hash OR NEW.expires_at IS NOT OLD.expires_at OR NEW.created_at IS NOT OLD.created_at
BEGIN
    SELECT RAISE(ABORT, 'A setup code cannot be changed. Cancel it and make a new one.');
END;

CREATE TRIGGER login_setup_codes_one_way_status
BEFORE UPDATE OF status ON login_setup_codes
FOR EACH ROW WHEN OLD.status IS NOT 'active' AND NEW.status IS NOT OLD.status
BEGIN
    SELECT RAISE(ABORT, 'A used or cancelled setup code cannot change again.');
END;

CREATE TRIGGER login_setup_codes_no_delete
BEFORE DELETE ON login_setup_codes
BEGIN
    SELECT RAISE(ABORT, 'Setup codes are never deleted. Set status to cancelled instead.');
END;

CREATE TRIGGER login_setup_codes_touch_updated_at
AFTER UPDATE ON login_setup_codes
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE login_setup_codes SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = NEW.id;
END;


-- ============================================================
-- conversations: one message thread between a student and a tutor (milestone 9).
-- Exactly one thread per student + tutor pair. The student's linked parents read and write in the same thread,
-- so the family side always sees everything (many students are minors).
-- A thread can only start after the student has booked the tutor at least once, so strangers cannot message
-- each other. Any booking counts, even a cancelled one, because that is when a family most needs to reschedule.
-- ============================================================
CREATE TABLE conversations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The two sides of the thread. The tutor must have a tutor profile, the same way sessions require one.
    student_id INTEGER NOT NULL REFERENCES users(id),
    tutor_id INTEGER NOT NULL REFERENCES tutor_profiles(user_id),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- One thread per pair. Opening "the" conversation twice finds the same row instead of making a second one.
    UNIQUE (student_id, tutor_id)
);

-- The student side must be a student account. (The tutor side is already a tutor, through tutor_profiles.)
-- Today conversations_need_booking already implies this (only students own purchases, and a session's student
-- must own its purchase), so this is a second lock in case the booking rules ever change.
CREATE TRIGGER conversations_student_role
BEFORE INSERT ON conversations
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.student_id) IS NOT 'student'
BEGIN
    SELECT RAISE(ABORT, 'A conversation must be with a student account.');
END;

-- A thread needs at least one booking (of any status) between this student and this tutor.
CREATE TRIGGER conversations_need_booking
BEFORE INSERT ON conversations
FOR EACH ROW WHEN NOT EXISTS (
    SELECT 1 FROM sessions WHERE student_id = NEW.student_id AND tutor_id = NEW.tutor_id
)
BEGIN
    SELECT RAISE(ABORT, 'A student and tutor can only message each other after a booking.');
END;

-- The two sides of a thread never change. A thread moved to another student would show them someone else's messages.
CREATE TRIGGER conversations_pair_is_fixed
BEFORE UPDATE OF student_id, tutor_id ON conversations
FOR EACH ROW WHEN NEW.student_id IS NOT OLD.student_id OR NEW.tutor_id IS NOT OLD.tutor_id
BEGIN
    SELECT RAISE(ABORT, 'A conversation cannot be moved to a different student or tutor.');
END;

CREATE TRIGGER conversations_no_delete
BEFORE DELETE ON conversations
BEGIN
    SELECT RAISE(ABORT, 'Conversations are never deleted.');
END;

-- Unlike other tables, conversations has no "touch updated_at" trigger. The only column that ever changes is
-- updated_at itself, set to the newest message's time by messages_touch_conversation (below), so the inbox can
-- list the most recent thread first. A touch trigger would overwrite that with the current clock instead.


-- ============================================================
-- messages: what was said in a conversation (milestone 9).
-- A message is a permanent record: it can never be edited or deleted, so message logs stay honest
-- (admins will read them later, and the students are often minors).
-- ============================================================
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    conversation_id INTEGER NOT NULL REFERENCES conversations(id),

    -- Who wrote it: the thread's student, its tutor, or a parent with an active link to that student (trigger below).
    sender_id INTEGER NOT NULL REFERENCES users(id),

    -- The text. Line breaks are allowed (unlike names), but:
    --   no spaces, tabs or line breaks at the start or end   app.py trims them first, so this is only a safety net
    --   length between 1 and 2000                            not empty, and not absurdly long
    --   no hidden null byte                                  same reason as names
    body TEXT NOT NULL CHECK (
        body = trim(body, ' ' || char(9, 10, 13)) AND length(body) BETWEEN 1 AND 2000 AND instr(body, char(0)) = 0
    ),

    -- created_at is when the message was sent. updated_at exists because every table has one, and always equals
    -- created_at, since messages never change.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Showing one thread reads its messages in order, so this index finds them without scanning every message.
CREATE INDEX messages_by_conversation ON messages (conversation_id, id);

-- Only the people in the thread can write in it. A parent counts only while their link to the student is active,
-- so a parent whose link was removed can no longer write.
CREATE TRIGGER messages_who_can_send
BEFORE INSERT ON messages
FOR EACH ROW WHEN NOT EXISTS (
    SELECT 1 FROM conversations AS c
    WHERE c.id = NEW.conversation_id
      AND (
          NEW.sender_id = c.student_id
          OR NEW.sender_id = c.tutor_id
          OR EXISTS (
              SELECT 1 FROM parent_students AS p
              WHERE p.parent_id = NEW.sender_id AND p.student_id = c.student_id AND p.status = 'active'
          )
      )
)
BEGIN
    SELECT RAISE(ABORT, 'Only the student, their linked parents, and the tutor can write in this conversation.');
END;

-- A sent message is final: no edits of any column.
CREATE TRIGGER messages_never_edited
BEFORE UPDATE ON messages
BEGIN
    SELECT RAISE(ABORT, 'Messages cannot be edited.');
END;

CREATE TRIGGER messages_no_delete
BEFORE DELETE ON messages
BEGIN
    SELECT RAISE(ABORT, 'Messages are never deleted.');
END;

-- A new message moves its thread's updated_at to the message's time, so the newest thread lists first.
-- max() keeps the time from going backwards if an older timestamp is ever inserted.
CREATE TRIGGER messages_touch_conversation
AFTER INSERT ON messages
FOR EACH ROW
BEGIN
    UPDATE conversations SET updated_at = max(updated_at, NEW.created_at) WHERE id = NEW.conversation_id;
END;


-- ============================================================
-- conversation_reads: how far each person has read in each thread (milestone 9, step 3).
-- One row per person per thread, holding the newest message that person has seen. Anything newer, written by
-- someone else, is "new" for them. Each person has their own row (Marcus's decision), so a parent reading a reply
-- does not hide it from the student, or from a second parent.
-- ============================================================
CREATE TABLE conversation_reads (
    conversation_id INTEGER NOT NULL REFERENCES conversations(id),
    user_id INTEGER NOT NULL REFERENCES users(id),

    -- The newest message this person has seen in this thread. It must belong to the same thread (trigger below).
    last_read_message_id INTEGER NOT NULL REFERENCES messages(id),

    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    ),

    -- One marker per person per thread.
    PRIMARY KEY (conversation_id, user_id)
);

-- Only someone who can write in the thread gets a marker: its student, its tutor, or an actively linked parent
-- (the same people messages_who_can_send allows). The message must also belong to this thread.
CREATE TRIGGER conversation_reads_check_insert
BEFORE INSERT ON conversation_reads
FOR EACH ROW WHEN NOT (
    (SELECT conversation_id FROM messages WHERE id = NEW.last_read_message_id) IS NEW.conversation_id
    AND EXISTS (
        SELECT 1 FROM conversations AS c
        WHERE c.id = NEW.conversation_id
          AND (
              NEW.user_id = c.student_id
              OR NEW.user_id = c.tutor_id
              OR EXISTS (
                  SELECT 1 FROM parent_students AS p
                  WHERE p.parent_id = NEW.user_id AND p.student_id = c.student_id AND p.status = 'active'
              )
          )
    )
)
BEGIN
    SELECT RAISE(ABORT, 'A read marker must be for someone in the conversation and a message in it.');
END;

-- A marker never moves to another thread or person, and only moves forward, to a newer message in the same thread.
-- (Going back would make old messages show as new again.)
CREATE TRIGGER conversation_reads_check_update
BEFORE UPDATE OF conversation_id, user_id, last_read_message_id ON conversation_reads
FOR EACH ROW WHEN NEW.conversation_id IS NOT OLD.conversation_id
    OR NEW.user_id IS NOT OLD.user_id
    OR NEW.last_read_message_id < OLD.last_read_message_id
    OR (SELECT conversation_id FROM messages WHERE id = NEW.last_read_message_id) IS NOT NEW.conversation_id
BEGIN
    SELECT RAISE(ABORT, 'A read marker only moves forward, within its own conversation.');
END;

CREATE TRIGGER conversation_reads_no_delete
BEFORE DELETE ON conversation_reads
BEGIN
    SELECT RAISE(ABORT, 'Read markers are never deleted.');
END;

CREATE TRIGGER conversation_reads_touch_updated_at
AFTER UPDATE ON conversation_reads
FOR EACH ROW WHEN NEW.updated_at = OLD.updated_at
BEGIN
    UPDATE conversation_reads SET updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
    WHERE conversation_id = NEW.conversation_id AND user_id = NEW.user_id;
END;


-- ============================================================
-- admin_actions: a permanent record of what admins changed (milestone 8, Budom's decisions).
-- Every admin change is saved together with one row here, in the same transaction, so a change can never happen
-- without its record. A row is never edited or deleted, so HSA can always answer "who did this, when, and why".
-- ============================================================
CREATE TABLE admin_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- The admin who made the change (must be an admin account, trigger below).
    admin_id INTEGER NOT NULL REFERENCES users(id),

    -- What was done. Only these exact codes are allowed; app.py turns each into words for the page.
    -- Step 2: the six tutor actions. Step 3: the four purchase actions (packages and hours).
    -- Step 4: the five session actions (marking, correcting a mark, and a tutor no-show).
    -- Step 5: view_conversation, recorded each time an admin unlocks a message thread to read it.
    action TEXT NOT NULL CHECK (action IN (
        'approve_tutor', 'reject_tutor', 'hide_tutor', 'show_tutor', 'deactivate_tutor', 'reactivate_tutor',
        'add_purchase', 'adjust_minutes', 'revoke_purchase', 'restore_purchase',
        'mark_completed', 'mark_missed', 'change_to_completed', 'change_to_missed', 'tutor_no_show',
        'view_conversation'
    )),

    -- The account the change was about. For a purchase action, the student who owns the purchase.
    user_id INTEGER NOT NULL REFERENCES users(id),

    -- The purchase a purchase action was about (step 3). Empty for tutor actions. Trigger below.
    purchase_id INTEGER REFERENCES purchases(id),

    -- The session a session action was about (step 4). An adjust_minutes record names one too when it is the
    -- hours given back for a tutor no-show, so the refund can always be traced to its session. Trigger below.
    session_id INTEGER REFERENCES sessions(id),

    -- The message thread a view_conversation action unlocked (step 5). Empty for every other action. Trigger below.
    conversation_id INTEGER REFERENCES conversations(id),

    -- How many minutes an adjust_minutes action added (positive) or took away (negative). Never 0, since a
    -- change of nothing is not a change. Empty for every other action. Trigger below.
    minutes_change INTEGER CHECK (minutes_change IS NULL OR (typeof(minutes_change) = 'integer' AND minutes_change <> 0)),

    -- Why (Budom's decision: required for every action). One line of text:
    --   no spaces at the start or end     app.py trims them first, so this is only a safety net
    --   length between 1 and 500          not empty, and short enough to read in a list
    --   no hidden null byte, no tabs or line breaks
    reason TEXT NOT NULL CHECK (
        reason = trim(reason) AND length(reason) BETWEEN 1 AND 500 AND instr(reason, char(0)) = 0
        AND NOT (reason GLOB '*[' || char(9, 10, 13) || ']*')
    ),

    -- created_at is when the change was made. updated_at exists because every table has one, and always equals
    -- created_at, since a record never changes.
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        created_at IS strftime('%Y-%m-%dT%H:%M:%SZ', created_at)
    ),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')) CHECK (
        updated_at IS strftime('%Y-%m-%dT%H:%M:%SZ', updated_at)
    )
);

-- Only an admin account can appear as the one who made a change.
CREATE TRIGGER admin_actions_by_admins_only
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN (SELECT role FROM users WHERE id = NEW.admin_id) IS NOT 'admin'
BEGIN
    SELECT RAISE(ABORT, 'Only an admin account can make an admin action.');
END;

-- A tutor action must be about a tutor account, so the record can never point at the wrong kind of person.
CREATE TRIGGER admin_actions_tutor_actions_need_a_tutor
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN NEW.action LIKE '%\_tutor' ESCAPE '\'
    AND (SELECT role FROM users WHERE id = NEW.user_id) IS NOT 'tutor'
BEGIN
    SELECT RAISE(ABORT, 'A tutor action must be about a tutor account.');
END;

-- A purchase action must name a purchase, and that purchase must belong to the student in user_id, so the record
-- can never point at someone else's package. A tutor action names no purchase.
CREATE TRIGGER admin_actions_purchase_matches
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN
    (NEW.action IN ('add_purchase', 'adjust_minutes', 'revoke_purchase', 'restore_purchase')
     AND (SELECT student_id FROM purchases WHERE id = NEW.purchase_id) IS NOT NEW.user_id)
    OR (NEW.action NOT IN ('add_purchase', 'adjust_minutes', 'revoke_purchase', 'restore_purchase')
        AND NEW.purchase_id IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'A purchase action must name a purchase of that student, and only purchase actions can.');
END;

-- A session action must name a session of the student in user_id. An hours change may name one (a no-show refund),
-- and then the session must have been paid with that same purchase. No other action names a session.
CREATE TRIGGER admin_actions_session_matches
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN
    (NEW.action IN ('mark_completed', 'mark_missed', 'change_to_completed', 'change_to_missed', 'tutor_no_show')
     AND (SELECT student_id FROM sessions WHERE id = NEW.session_id) IS NOT NEW.user_id)
    OR (NEW.action = 'adjust_minutes' AND NEW.session_id IS NOT NULL
        AND (SELECT purchase_id FROM sessions WHERE id = NEW.session_id) IS NOT NEW.purchase_id)
    OR (NEW.action NOT IN ('mark_completed', 'mark_missed', 'change_to_completed', 'change_to_missed',
                           'tutor_no_show', 'adjust_minutes')
        AND NEW.session_id IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'A session action must name a session of that student, and only session actions can.');
END;

-- A tutor no-show gives the session's hours back, so it can be recorded only once per session. A second one
-- would give the same hours back twice.
CREATE TRIGGER admin_actions_one_no_show_per_session
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN NEW.action = 'tutor_no_show'
    AND EXISTS (SELECT 1 FROM admin_actions WHERE action = 'tutor_no_show' AND session_id = NEW.session_id)
BEGIN
    SELECT RAISE(ABORT, 'A tutor no-show was already recorded for this session.');
END;

-- Reading a thread must name a thread of the student in user_id, and only a read names a thread. user_id is always
-- the student, so a student's admin history shows every time staff read their messages.
CREATE TRIGGER admin_actions_conversation_matches
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN
    (NEW.action = 'view_conversation'
     AND (SELECT student_id FROM conversations WHERE id = NEW.conversation_id) IS NOT NEW.user_id)
    OR (NEW.action <> 'view_conversation' AND NEW.conversation_id IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'Reading a thread must name a thread of that student, and only a read names a thread.');
END;

-- Only an hours change carries an amount, and it always does.
CREATE TRIGGER admin_actions_minutes_change_only_for_adjustments
BEFORE INSERT ON admin_actions
FOR EACH ROW WHEN (NEW.action = 'adjust_minutes') <> (NEW.minutes_change IS NOT NULL)
BEGIN
    SELECT RAISE(ABORT, 'Only an hours change records an amount, and it must.');
END;

-- A record is final: no edits of any column.
CREATE TRIGGER admin_actions_never_edited
BEFORE UPDATE ON admin_actions
BEGIN
    SELECT RAISE(ABORT, 'Admin actions cannot be edited.');
END;

CREATE TRIGGER admin_actions_no_delete
BEFORE DELETE ON admin_actions
BEGIN
    SELECT RAISE(ABORT, 'Admin actions are never deleted.');
END;
