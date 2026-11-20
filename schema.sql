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
DROP TABLE IF EXISTS tutor_profiles;
DROP TABLE IF EXISTS users;


-- ============================================================
-- users: every person who can log in (students, tutors, and admins).
-- Tutor-only details (bio, subjects, photo) live in tutor_profiles below.
-- ============================================================

CREATE TABLE users (
    -- id: a unique number for each person, assigned automatically by the database.
    -- PRIMARY KEY means it identifies the row. AUTOINCREMENT means numbers are never reused,
    -- so an id always points to the same person (important for CRM syncs).
    id INTEGER PRIMARY KEY AUTOINCREMENT,

    -- role: what kind of account this is. CHECK only allows these three exact lowercase values.
    role TEXT NOT NULL CHECK (role IN ('student', 'tutor', 'admin')),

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

    -- email: used to log in. UNIQUE means two accounts can never share an email.
    -- COLLATE NOCASE makes UNIQUE ignore capital letters, so Alex@x.edu and alex@x.edu count as the same.
    -- The CHECK is a basic shape test, not full validation (Python will validate more carefully):
    --   LIKE '_%@_%._%'           something, then @, then something, a dot, something
    --   instr(email, ' ') = 0     no spaces anywhere
    --   length up to 254          the longest a real email address can be
    email TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (
        email LIKE '_%@_%._%' AND instr(email, ' ') = 0 AND length(email) <= 254 AND instr(email, char(0)) = 0
        AND NOT (email GLOB '*[' || char(9, 10, 13) || ']*')
    ),

    -- password_hash: NEVER the real password, only the scrambled version werkzeug produces.
    -- werkzeug hashes always start with 'scrypt:' or 'pbkdf2:'. Requiring that prefix means
    -- a plain-text password can never be saved here by mistake.
    password_hash TEXT NOT NULL CHECK (password_hash LIKE 'scrypt:%' OR password_hash LIKE 'pbkdf2:%'),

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
    )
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
