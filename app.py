# app.py is the entry point of the website.
# Flask reads this file, learns which URLs ("routes") exist, and runs the matching function for each request.

# os reads environment variables (settings that live outside the code, like the secret key).
import os

# secrets makes truly random values (used once below for a throwaway password).
import secrets

# sqlite3 is imported here only to recognize its IntegrityError (a write the database refused).
import sqlite3

# re checks that a typed amount of hours has the expected shape (admin hours changes, milestone 8).
import re

# datetime and timezone read the UTC times stored in the database.
from datetime import datetime, timedelta, timezone

# Decimal does exact decimal math, so 1.5 hours is exactly 90 minutes (plain floats can be slightly off).
from decimal import Decimal

# wraps keeps a decorated page function's real name, so url_for("account") still finds it after wrapping.
from functools import wraps

# urlsplit breaks a web address into its parts (scheme, host, path), so a meeting link can be checked piece by piece.
from urllib.parse import urlsplit

# ZoneInfo knows Boston's time zone rules, including daylight saving time (built into Python).
from zoneinfo import ZoneInfo

# load_dotenv reads the .env file and puts its values into environment variables.
from dotenv import load_dotenv

# Flask is the web framework. render_template turns a Jinja HTML template into a finished page.
# request holds everything about the current visit, including the ?key=value part of the URL (request.args)
# and submitted form fields (request.form).
# session is the signed login cookie. g is a per-request scratch pad (g.user holds who is logged in).
# redirect sends the browser to another page, and url_for builds that page's address from its function name.
# flash saves a one-time message (like "Saved Sofia.") that the next page shows once.
from flask import Flask, abort, flash, g, redirect, render_template, request, session, url_for

# werkzeug comes with Flask. check_password_hash scrambles a typed password the same way the stored hash
# was made and compares the two. generate_password_hash makes a hash (used once below for timing).
from werkzeug.security import check_password_hash, generate_password_hash

# ProxyFix (also from werkzeug) reads a visitor's real address when the site runs behind a proxy (see below).
from werkzeug.middleware.proxy_fix import ProxyFix

# CSRFProtect (from Flask-WTF) checks a secret token on every form submission.
# CSRF ("cross-site request forgery") is when another website tricks a logged-in visitor's browser
# into submitting a form here. The browser sends the login cookie automatically, so without a token
# the site could not tell a real click from a forged one.
from flask_wtf.csrf import CSRFError, CSRFProtect

# db is the project's own file, db.py: the one place the website opens the database.
import db

# auth.py holds the account rules: one standard form for emails, the check for safe "next" addresses,
# and the sign-up checks (names, emails, passwords, graduation years).
from auth import (
    MAX_EMAIL_LENGTH,
    MAX_PASSWORD_LENGTH,
    email_problem,
    graduation_years,
    has_hidden_characters,
    hash_link_code,
    ip_key,
    is_safe_next,
    name_problem,
    new_link_code,
    normalize_email,
    normalize_link_code,
    password_problems,
)

# Read .env now, before anything below tries to use SECRET_KEY.
load_dotenv()

# Create the Flask application. __name__ tells Flask where this file lives,
# so it can find the templates/ and static/ folders next to it.
app = Flask(__name__)

# SECRET_KEY signs the session cookie (used later for login) so a user cannot forge or edit it.
# It is read from the environment instead of typed here, so it never ends up in git.
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY")

# Safety check: if the key is missing, stop immediately with a clear message
# instead of running an app with insecure, unsigned logins.
if not app.config["SECRET_KEY"]:
    raise RuntimeError("SECRET_KEY is not set. Copy .env.example to .env and fill it in.")

# The example value from .env.example is public (it is on GitHub), so anyone could forge a login cookie with it,
# including an admin's. A key shorter than MIN_SECRET_KEY_LENGTH is easier to guess. Both stop the app at startup.
SECRET_KEY_PLACEHOLDER = "replace-me-with-a-long-random-string"
MIN_SECRET_KEY_LENGTH = 32
SECRET_KEY_HELP = 'Make one with: python -c "import secrets; print(secrets.token_hex(32))" and put it in .env.'


def secret_key_problem(key):
    """Why a SECRET_KEY must not be used, or None if it is fine. Checked once when the app starts."""
    # Spaces around the value are ignored, so " replace-me-... " is still caught.
    if key.strip() == SECRET_KEY_PLACEHOLDER:
        return "SECRET_KEY is still the example value from .env.example. " + SECRET_KEY_HELP
    if len(key) < MIN_SECRET_KEY_LENGTH:
        return f"SECRET_KEY must be at least {MIN_SECRET_KEY_LENGTH} characters. " + SECRET_KEY_HELP
    return None


if secret_key_problem(app.config["SECRET_KEY"]):
    raise RuntimeError(secret_key_problem(app.config["SECRET_KEY"]))

# DATABASE is the path to the SQLite file. By default it is tutoring.db next to this file.
# Reading it from the environment lets tests point the app at a temporary database instead.
app.config["DATABASE"] = os.environ.get(
    "DATABASE", os.path.join(os.path.dirname(os.path.abspath(__file__)), "tutoring.db")
)

# Hook db.py into the app: closes the database after each request and adds the "flask init-db" command.
db.init_app(app)

# Turn on CSRF protection for the whole site. From now on, every POST, PUT, PATCH, or DELETE request
# must carry a valid csrf_token, or Flask answers 400 Bad Request before the route even runs.
# GET requests (like the /tutors search form) are not checked, because GET pages must never change data.
# Forms add the token with one hidden field: <input type="hidden" name="csrf_token" value="{{ csrf_token() }}">
csrf = CSRFProtect(app)

# --- Login cookie settings ---
# HttpOnly: page scripts cannot read the login cookie, so an injected script cannot steal it. (Flask's default,
# written out so it is never switched off by accident.)
app.config["SESSION_COOKIE_HTTPONLY"] = True

# SameSite=Lax: the browser does not send the login cookie along with forms submitted from OTHER websites.
# This is a second layer of protection against CSRF, on top of the tokens.
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"

# Secure: the cookie only travels over https (encrypted). The laptop runs plain http, where a Secure cookie
# would never be sent back and login would silently fail, so this is switched on from .env on a real server.
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("SESSION_COOKIE_SECURE") == "1"

# How long "Keep me signed in" lasts. Without that box ticked, the login ends when the browser closes.
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)

# --- Visitor addresses behind a proxy ---
# Rate limits count by the visitor's IP address. On a real server, a proxy (a server in front of this one) usually
# passes every request along, so each request seems to come from the proxy. The proxy writes the real address
# into a header called X-Forwarded-For. Anyone can send that header too, so it is only trusted for as many
# proxies as really sit in front of the site. TRUSTED_PROXY_COUNT in .env says how many: 0 (the default, right
# for the laptop) ignores the header completely. Too high a number would let visitors pick their own address
# and dodge every limit; too low would make everyone look like the proxy and share one limit.
MAX_TRUSTED_PROXIES = 5


def trusted_proxy_count(text):
    """Read TRUSTED_PROXY_COUNT: a whole number from 0 to MAX_TRUSTED_PROXIES. Empty or missing means 0."""
    text = (text or "").strip()
    if not text:
        return 0
    message = f"TRUSTED_PROXY_COUNT must be a whole number from 0 to {MAX_TRUSTED_PROXIES}."
    # int() refuses "1.5" and "two" with a ValueError, which becomes the clear message above.
    try:
        count = int(text)
    except ValueError:
        raise RuntimeError(message) from None
    # Negative numbers and numbers above the maximum are whole numbers, so they are checked separately.
    if not 0 <= count <= MAX_TRUSTED_PROXIES:
        raise RuntimeError(message)
    return count


# A wrong setting stops the app at startup with a clear message, instead of quietly breaking the limits.
PROXY_COUNT = trusted_proxy_count(os.environ.get("TRUSTED_PROXY_COUNT"))
if PROXY_COUNT:
    # x_for is how many proxies' X-Forwarded-For entries to trust. ProxyFix then sets request.remote_addr
    # to the real visitor's address.
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=PROXY_COUNT)


# A "route" connects a URL to a Python function.
# @app.route("/") means: when someone visits the home page, run index().
@app.route("/")
def index():
    # Build templates/index.html (wrapped in layout.html) and send it back to the browser.
    return render_template("index.html")


# The public tutor directory. Anyone can view it, logged in or not, so it must only ever
# contain information that is safe for the whole internet to see.
#
# SECURITY RULE for this query: list every column by name. Never use SELECT *.
# The current HSA site's search page sends the browser whole user records (emails, phone numbers,
# password hashes) and only hides them on screen. Here, private columns are never selected,
# so they never leave the database, never reach the template, and never reach the browser.
#
# The query is split into two fixed pieces so filters can be added between them:
#   DIRECTORY_SELECT    the columns and joins (always the same)
#   (WHERE conditions)  built in tutors() from a fixed list of allowed SQL snippets
#   DIRECTORY_GROUP     the grouping (always the same)
#   (ORDER BY)          one fixed choice from SORT_OPTIONS
#
# How the full query works, in the order SQLite runs it:
#   1. FROM / JOIN: glue each tutor profile to its user account (users.id = tutor_profiles.user_id).
#   2. LEFT JOIN tutor_subjects and subjects: attach the tutor's subjects. LEFT JOIN keeps a tutor
#      even if they have no subjects yet (they get an empty subjects value instead of vanishing).
#      The status checks sit inside ON, not WHERE, so a removed link or a retired subject is simply
#      not attached, instead of knocking the whole tutor off the page.
#   3. WHERE: keep only approved, searchable tutors whose accounts are active, plus any filters chosen.
#   4. GROUP BY users.id: squash the one-row-per-subject results into one row per tutor.
#   5. SELECT: keep only the public columns. GROUP_CONCAT glues each tutor's subject names
#      into one piece of text, like "Algebra, Calculus, SAT Math".
#      substr(last_name, 1, 1) sends only the last initial, never the full last name.
#   6. ORDER BY: sort by the visitor's choice from SORT_OPTIONS.
DIRECTORY_SELECT = """
    SELECT
        users.id,
        users.first_name,
        substr(users.last_name, 1, 1) AS last_initial,
        tutor_profiles.display_name,
        tutor_profiles.headline,
        -- bio is only shown on the profile page. The directory template ignores it.
        tutor_profiles.bio,
        tutor_profiles.photo_url,
        tutor_profiles.offers_online,
        tutor_profiles.offers_in_person,
        GROUP_CONCAT(subjects.name, ', ') AS subjects,

        -- The three values below come from subqueries: small queries that run once per tutor.
        -- They are NOT joins, on purpose. Joining reviews as well as subjects would multiply the rows
        -- (3 subjects x 2 reviews = 6 rows for one tutor), and GROUP_CONCAT would repeat every subject.

        -- How many visible reviews students have left for this tutor.
        -- Reviews point at a session, and the session says which tutor taught it.
        -- Only student_to_tutor reviews count (tutor_to_student reviews are about the student).
        (
            SELECT COUNT(*)
            FROM reviews
            JOIN sessions ON sessions.id = reviews.session_id
            WHERE sessions.tutor_id = users.id
                AND reviews.direction = 'student_to_tutor'
                AND reviews.status = 'visible'
        ) AS review_count,

        -- The average star rating of those same reviews, rounded to one decimal (like 4.5).
        -- AVG of zero rows is NULL, so a tutor with no reviews gets NULL instead of 0 stars.
        (
            SELECT ROUND(AVG(reviews.rating), 1)
            FROM reviews
            JOIN sessions ON sessions.id = reviews.session_id
            WHERE sessions.tutor_id = users.id
                AND reviews.direction = 'student_to_tutor'
                AND reviews.status = 'visible'
        ) AS average_rating,

        -- The start time of the tutor's earliest OPEN slot that has not started yet (UTC), or NULL if none.
        -- Times are stored as text like 2026-11-29T21:00:00Z. Text in this exact format sorts in time order,
        -- so MIN() finds the earliest and > compares against the current time correctly.
        (
            SELECT MIN(availability_slots.start_at)
            FROM availability_slots
            WHERE availability_slots.tutor_id = users.id
                AND availability_slots.status = 'open'
                AND availability_slots.start_at > strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        ) AS next_open_at
    FROM tutor_profiles
    JOIN users
        ON users.id = tutor_profiles.user_id
    LEFT JOIN tutor_subjects
        ON tutor_subjects.tutor_id = tutor_profiles.user_id
        AND tutor_subjects.status = 'active'
    LEFT JOIN subjects
        ON subjects.id = tutor_subjects.subject_id
        AND subjects.status = 'active'
"""

DIRECTORY_GROUP = """
    GROUP BY users.id
"""

# A tutor needs at least this many reviews before their average rating can rank them at the top.
# Without this, one lucky 5-star review would beat a tutor with twenty 4.8-star reviews.
MIN_REVIEWS_TO_RANK = 3

# The allowed sort orders. Like FORMAT_FILTERS, the visitor only picks a KEY ("soonest"); the SQL
# always comes from this dictionary. ORDER BY cannot use ? placeholders, so a fixed list like this
# is the safe way to let visitors choose.
#
# Each entry is (label shown in the dropdown, ORDER BY text).
# The ORDER BY text can use the column names given with AS in DIRECTORY_SELECT (review_count, etc.).
# In SQLite, NULL counts as smaller than any value, so with DESC it lands at the bottom.
SORT_OPTIONS = {
    # Recommended:
    #   1. Tutors with enough reviews come first ((review_count >= 3) is 1 for yes, 0 for no; DESC puts 1 first).
    #   2. Among those, the highest average rating first. (The CASE gives NULL to everyone else,
    #      so this step only reorders the tutors who qualify.)
    #   3. Everyone else: most reviews first, then highest rating, so a longer track record wins.
    #   4. Ties are broken by name, so the order is always the same on every reload.
    "recommended": (
        "Recommended",
        f"""
        review_count >= {MIN_REVIEWS_TO_RANK} DESC,
        CASE WHEN review_count >= {MIN_REVIEWS_TO_RANK} THEN average_rating END DESC,
        review_count DESC,
        average_rating DESC,
        users.first_name COLLATE NOCASE
        """,
    ),
    # Soonest available: earliest open slot first. "next_open_at IS NULL" is 0 for tutors WITH an
    # opening and 1 for tutors without one, so tutors with no openings sink to the bottom.
    "soonest": (
        "Soonest available",
        "next_open_at IS NULL, next_open_at, users.first_name COLLATE NOCASE",
    ),
    # Name A to Z, by the name shown on the card (display name if set, otherwise first name).
    # COALESCE returns the first value that is not NULL. COLLATE NOCASE ignores capital letters.
    "name": (
        "Name (A to Z)",
        "COALESCE(tutor_profiles.display_name, users.first_name) COLLATE NOCASE, users.id",
    ),
}

# The sort used when the visitor has not picked one (or picked something that does not exist).
DEFAULT_SORT = "recommended"

# Boston's time zone. All times are stored in UTC and only converted here, for display.
BOSTON = ZoneInfo("America/New_York")


# A Jinja "filter" is a function templates can use with a pipe, like {{ tutor.next_open_at|boston_time }}.
@app.template_filter("boston_time")
def boston_time(utc_text):
    """Turn a stored UTC time like '2026-11-29T21:00:00Z' into 'Sat, Nov 29, 4:00 PM' in Boston time."""
    # Read the text into a datetime and mark it as UTC (the Z at the end means UTC).
    utc_time = datetime.strptime(utc_text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

    # Convert to Boston time. ZoneInfo handles daylight saving time automatically.
    local = utc_time.astimezone(BOSTON)

    # %I gives the hour with a leading zero ("04"); lstrip("0") turns it into "4".
    # (This avoids %-I, which works on a Mac but not on Windows.)
    hour = local.strftime("%I").lstrip("0")
    return local.strftime(f"%a, %b {local.day}, {hour}:%M %p")

@app.template_filter("boston_month")
def boston_month(utc_text):
    """Turn a stored UTC time like '2026-12-01T03:00:00Z' into 'November 2026' in Boston time.
    Converting first matters at month edges: 3 AM UTC on Dec 1 is still Nov 30 in Boston."""
    utc_time = datetime.strptime(utc_text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    # %B is the full month name, %Y the four-digit year.
    return utc_time.astimezone(BOSTON).strftime("%B %Y")


# Subject filter. EXISTS (...) is true when the inner query finds at least one row.
# Here it asks: "does this tutor have an active link to the chosen subject, and is that subject active?"
# This is used instead of "subjects.id = ?" in WHERE, because that would also hide the tutor's
# OTHER subjects from GROUP_CONCAT (a calculus search would show Avery as teaching only Calculus).
# The ? is filled in with the subject id from the URL. The visitor's value is never pasted into the SQL text.
SUBJECT_FILTER_SQL = """
    EXISTS (
        SELECT 1
        FROM tutor_subjects AS filter_link
        JOIN subjects AS filter_subject
            ON filter_subject.id = filter_link.subject_id
        WHERE filter_link.tutor_id = users.id
            AND filter_link.subject_id = ?
            AND filter_link.status = 'active'
            AND filter_subject.status = 'active'
    )
"""

# Format filter. The ONLY allowed format values, each mapped to a fixed piece of SQL written here.
# A visitor picks a key ("online"); the SQL itself always comes from this dictionary, never from the URL.
FORMAT_FILTERS = {
    "online": "tutor_profiles.offers_online = 1",
    "in_person": "tutor_profiles.offers_in_person = 1",
}

# Keyword search. Longest search allowed, in characters. Anything longer is cut off,
# so nobody can send a giant search that makes SQLite scan huge patterns.
MAX_SEARCH_LENGTH = 100

# Keyword filter: true if the keyword appears anywhere in a PUBLIC field.
# Every ? gets the same escaped pattern, like "%chem%".
#
# Fields searched: first name, display name, headline, bio, and active subject names.
# Last names are deliberately NOT searched. The page only shows a last initial, and searching the full
# last name would let anyone confirm it by guessing ("Bennett" returns 1 tutor, so that tutor is a Bennett).
#
# LIKE ignores capital letters for A to Z, so "CHEM" matches "Chemistry".
# ESCAPE '\' means a backslash in the pattern makes the next character literal (see escape_like below).
# This is a raw string (r"""...""") so Python leaves the backslash alone and SQLite receives it as is.
KEYWORD_FILTER_SQL = r"""
    (
        users.first_name LIKE ? ESCAPE '\'
        OR tutor_profiles.display_name LIKE ? ESCAPE '\'
        OR tutor_profiles.headline LIKE ? ESCAPE '\'
        OR tutor_profiles.bio LIKE ? ESCAPE '\'
        OR EXISTS (
            SELECT 1
            FROM tutor_subjects AS keyword_link
            JOIN subjects AS keyword_subject
                ON keyword_subject.id = keyword_link.subject_id
            WHERE keyword_link.tutor_id = users.id
                AND keyword_link.status = 'active'
                AND keyword_subject.status = 'active'
                AND keyword_subject.name LIKE ? ESCAPE '\'
        )
    )
"""

# How many ? marks KEYWORD_FILTER_SQL has, so the right number of copies of the pattern get passed in.
KEYWORD_PLACEHOLDERS = KEYWORD_FILTER_SQL.count("?")


def escape_like(text):
    """Make every character in text match literally inside a LIKE pattern.

    In LIKE, % means "any characters" and _ means "any one character". A search for "%" would
    otherwise match every tutor. Putting a backslash in front turns them back into plain characters.
    The backslash itself is escaped FIRST, so a backslash typed by the visitor stays a plain backslash
    instead of escaping whatever comes after it.
    """
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# When someone visits /tutors (with or without ?subject=...&format=...), run tutors().
# The rules that make a tutor public. A tutor is public only if:
#   - their account is active (not inactive or deactivated),
#   - an admin approved them (not pending or rejected),
#   - and they are searchable (the admin CRM's "Hide from search" switch is off).
# Both the directory (/tutors) and the profile page (/tutors/<id>) use this ONE list.
# Keeping the rules in one place means a hidden tutor can never be hidden from the directory
# but still reachable by typing their profile URL.
PUBLIC_TUTOR_CONDITIONS = [
    "users.status = 'active'",
    "tutor_profiles.approval_status = 'approved'",
    "tutor_profiles.searchable = 1",
]


@app.route("/tutors")
def tutors():
    # Active subjects for the dropdown, sorted A to Z. Retired subjects are not offered as a choice.
    subject_choices = db.query("SELECT id, name FROM subjects WHERE status = 'active' ORDER BY name")

    # --- Read and check the filters from the URL. Never trust these values. ---

    # type=int converts "3" to 3. If the value is missing or not a whole number ("banana", "3.5"),
    # Flask gives back None instead of crashing.
    subject_id = request.args.get("subject", type=int)

    # Only keep the subject if it is one of the active subjects in the dropdown.
    # An unknown or retired id (like 99999 or -1) is ignored, as if no subject was picked.
    if subject_id not in {row["id"] for row in subject_choices}:
        subject_id = None

    # format must be exactly one of the keys in FORMAT_FILTERS. Anything else means "any format".
    format_choice = request.args.get("format", "")
    if format_choice not in FORMAT_FILTERS:
        format_choice = ""

    # Keyword: strip spaces from both ends, then cut it down to MAX_SEARCH_LENGTH characters.
    # An empty keyword means no keyword filter.
    keyword = request.args.get("q", "").strip()[:MAX_SEARCH_LENGTH]

    # Sort: must be one of the keys in SORT_OPTIONS. Anything else uses the default.
    sort_choice = request.args.get("sort", DEFAULT_SORT)
    if sort_choice not in SORT_OPTIONS:
        sort_choice = DEFAULT_SORT

    # --- Build the WHERE part from fixed SQL snippets. ---

    # Start from the always-on public rules. list() makes a copy, so appending filters below
    # never changes the shared PUBLIC_TUTOR_CONDITIONS list itself.
    conditions = list(PUBLIC_TUTOR_CONDITIONS)
    # params holds the visitor's values, in the same order as the ? marks in the conditions.
    params = []

    if subject_id is not None:
        conditions.append(SUBJECT_FILTER_SQL)
        params.append(subject_id)

    if format_choice:
        # No ? needed here: the SQL comes straight from FORMAT_FILTERS, never from the URL.
        conditions.append(FORMAT_FILTERS[format_choice])

    if keyword:
        conditions.append(KEYWORD_FILTER_SQL)
        # Wrap the escaped keyword in % wildcards: "%chem%" means "contains chem anywhere".
        # The same pattern fills every ? in KEYWORD_FILTER_SQL, one copy per placeholder.
        pattern = "%" + escape_like(keyword) + "%"
        params.extend([pattern] * KEYWORD_PLACEHOLDERS)

    # Glue the pieces together: SELECT ... WHERE cond1 AND cond2 AND ... GROUP BY ... ORDER BY ...
    # The ORDER BY text comes from SORT_OPTIONS (index [1] is the SQL, [0] is the label).
    sql = (
        DIRECTORY_SELECT
        + " WHERE " + " AND ".join(conditions)
        + DIRECTORY_GROUP
        + " ORDER BY " + SORT_OPTIONS[sort_choice][1]
    )
    rows = db.query(sql, params)

    # Hand everything to the template. The chosen filters go back too, so the form can show
    # what is currently selected instead of resetting every time the page loads.
    return render_template(
        "tutors.html",
        tutors=rows,
        subject_choices=subject_choices,
        subject_id=subject_id,
        format_choice=format_choice,
        keyword=keyword,
        max_search_length=MAX_SEARCH_LENGTH,
        sort_options=SORT_OPTIONS,
        sort_choice=sort_choice,
    )


# The reviews shown on a tutor's profile page.
#   - Only student_to_tutor reviews. tutor_to_student reviews are a tutor's notes about a student
#     and are never public.
#   - Only visible reviews. An admin can hide a review without deleting it.
#   - Reviews point at a session, and the session says which tutor taught it (the first ?).
#   - Newest first. id breaks ties when two reviews share the same second.
#   - Reviews are anonymous: no student column is selected at all, so no student name, email,
#     or id can ever reach the page, even by a template mistake. Many students are minors.
PROFILE_REVIEWS_SQL = """
    SELECT reviews.rating, reviews.comment, reviews.created_at
    FROM reviews
    JOIN sessions ON sessions.id = reviews.session_id
    WHERE sessions.tutor_id = ?
        AND reviews.direction = 'student_to_tutor'
        AND reviews.status = 'visible'
    ORDER BY reviews.created_at DESC, reviews.id DESC
    LIMIT ?
"""

# Show at most this many reviews, newest first, so a tutor with hundreds of reviews
# does not produce a giant page. The rating summary at the top still counts all of them.
MAX_REVIEWS_SHOWN = 20


# Open times on a tutor's profile page: only OPEN slots (never booked or removed ones) that start
# after now and before the end of the window. Booked slots are left out completely, because showing
# them would reveal when another student has a session.
# Times are stored as text like 2026-12-01T21:00:00Z, which sorts in time order, so > and < work on it.
PROFILE_SLOTS_SQL = """
    SELECT id, start_at
    FROM availability_slots
    WHERE tutor_id = ?
        AND status = 'open'
        AND start_at > ?
        AND start_at < ?
    ORDER BY start_at
"""

# How many days ahead the profile page shows open times.
AVAILABILITY_DAYS = 14

# The exact text format every time is stored in (UTC, ending in Z).
UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


def utc_now():
    """The current time in UTC. Kept in its own small function so tests can replace it with a fixed time."""
    return datetime.now(timezone.utc)


def group_slots_by_day(rows, make_item=None):
    """Turn slot rows (each with a UTC start_at) into Boston-time days, in order, like:
        [("Mon, Dec 1", ["4:00 PM", "5:00 PM"]), ("Tue, Dec 2", ["4:00 PM"])]
    Grouping happens AFTER converting to Boston time, because 1 AM UTC on Dec 2 is still Dec 1 in Boston.

    make_item (optional) decides what goes in each day's list. By default it is the time label. The profile page
    passes a function that also keeps each slot's id and whether it can be booked (milestone 5)."""
    days = []
    for row in rows:
        # Read the stored text, mark it as UTC, and convert it to Boston time.
        local = datetime.strptime(row["start_at"], UTC_FORMAT).replace(tzinfo=timezone.utc).astimezone(BOSTON)

        # Labels: "Mon, Dec 1" for the day and "4:00 PM" for the time.
        # lstrip("0") turns "04" into "4" (avoids %-I, which only works on a Mac).
        day_label = local.strftime(f"%a, %b {local.day}")
        time_label = local.strftime("%I").lstrip("0") + local.strftime(":%M %p")
        item = make_item(row, time_label) if make_item else time_label

        # Rows arrive sorted by time, so a new day always starts a new group at the end of the list.
        if days and days[-1][0] == day_label:
            days[-1][1].append(item)
        else:
            days.append((day_label, [item]))
    return days


# The biggest whole number SQLite can store.
SQLITE_MAX_INTEGER = 2**63 - 1


# One tutor's public profile page, like /tutors/4.
# <int:tutor_id> is a slot in the URL: Flask puts the number into tutor_id.
# "int:" means only whole numbers match, so /tutors/banana is a 404 before this code even runs.
@app.route("/tutors/<int:tutor_id>")
def tutor_profile(tutor_id):
    # SQLite cannot store whole numbers above 2**63 - 1 (about 9.2 quintillion). A bigger number
    # from the URL would crash the query with an OverflowError (a 500 server error). No real id can
    # be that big, so treat it like any other missing tutor.
    if tutor_id > SQLITE_MAX_INTEGER:
        abort(404)

    # The same query as the directory, with the same public rules, plus "this one tutor".
    # tutor_id comes from the URL, so it goes in through a ? placeholder, never pasted into the SQL.
    conditions = list(PUBLIC_TUTOR_CONDITIONS) + ["users.id = ?"]
    sql = DIRECTORY_SELECT + " WHERE " + " AND ".join(conditions) + DIRECTORY_GROUP
    rows = db.query(sql, [tutor_id])

    # No row means the tutor does not exist OR is not public (pending, hidden, deactivated).
    # Both cases get the exact same 404 page, so a visitor guessing numbers cannot tell
    # a hidden tutor apart from an id that was never used.
    if not rows:
        abort(404)

    # Reviews are only looked up AFTER the tutor passed the public rules above,
    # so a hidden tutor's reviews are never even queried.
    reviews = db.query(PROFILE_REVIEWS_SQL, [tutor_id, MAX_REVIEWS_SHOWN])

    # Open times from now until AVAILABILITY_DAYS from now. Both ends are worked out in Python
    # (not with SQLite's 'now'), so tests can freeze the clock and get the same result every run.
    now = utc_now()
    window_end = now + timedelta(days=AVAILABILITY_DAYS)
    slot_rows = db.query(PROFILE_SLOTS_SQL, [tutor_id, now.strftime(UTC_FORMAT), window_end.strftime(UTC_FORMAT)])

    # Milestone 5: each time also carries its slot id, and whether it is far enough ahead to book
    # (BOOKING_NOTICE_HOURS, Marcus's decision). Sooner times are still shown, just without a Book link.
    earliest_bookable = (now + timedelta(hours=BOOKING_NOTICE_HOURS)).strftime(UTC_FORMAT)

    def slot_item(row, label):
        return {"label": label, "slot_id": row["id"], "bookable": row["start_at"] >= earliest_bookable}

    return render_template(
        "profile.html",
        tutor=rows[0],
        reviews=reviews,
        max_reviews=MAX_REVIEWS_SHOWN,
        open_days=group_slots_by_day(slot_rows, slot_item),
        availability_days=AVAILABILITY_DAYS,
        notice_hours=BOOKING_NOTICE_HOURS,
    )


# ============================================================
# Accounts and login (milestone 4)
# ============================================================

# Rate limiting (Budom's decisions). Within LOCKOUT_MINUTES, the login page stops checking passwords after:
#   MAX_FAILED_LOGINS failures for one email from one computer. Counting per computer means a stranger
#     who types someone's email wrong only locks it on the stranger's own computer, not everywhere.
#   MAX_FAILED_LOGINS_PER_EMAIL failures for one email from anywhere, so spreading guesses across
#     many computers still runs into a wall.
#   MAX_FAILED_LOGINS_PER_IP failures from one computer across all emails, so trying one common password
#     on many emails stops too. It is high because a whole dorm or household can share one address.
# The lock ends once the failures are older than LOCKOUT_MINUTES.
MAX_FAILED_LOGINS = 5
MAX_FAILED_LOGINS_PER_EMAIL = 50
MAX_FAILED_LOGINS_PER_IP = 100
LOCKOUT_MINUTES = 15

# Rate limiting for sign-up (Budom's decision): one computer gets at most MAX_SIGNUPS_PER_IP accounts created
# or "email already exists" answers in SIGNUP_WINDOW_MINUTES.
MAX_SIGNUPS_PER_IP = 10
SIGNUP_WINDOW_MINUTES = 60

# Failed logins and sign-up attempts hold IP addresses, which are personal data, so they are deleted once
# they are this many days old (Budom's decision). The database refuses to delete anything under a day old.
RECORD_KEEP_DAYS = 30

# One message for every kind of failed login: unknown email, wrong password, or a deactivated account.
# A more specific message ("no account with that email") would let anyone test which emails are customers.
LOGIN_ERROR = "Email or password is incorrect."
LOCKOUT_ERROR = f"Too many attempts. Try again in {LOCKOUT_MINUTES} minutes."
MISSING_FIELDS_ERROR = "Enter an email and a password."

# MAX_PASSWORD_LENGTH and MAX_EMAIL_LENGTH come from auth.py, so login and sign-up always use the same limits.
# Passwords longer than the limit are refused without hashing: hashing is slow on purpose, so hashing
# a huge "password" (megabytes of text) over and over could tie up the server.

# Statuses that can log in. 'inactive' means taking a break, so those accounts can still sign in and look
# around. 'deactivated' is the real block.
LOGIN_STATUSES = ("active", "inactive")

# A hash of a random password nobody knows. When the email has no account, the typed password is still
# checked against this, so the page takes the same time to answer either way. Without it, a fast answer
# would give away "this email has no account", even with the same error message.
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))

# The three failed-login counts since a cutoff time. Each one uses an index from schema.sql.
RECENT_FAILURES_SQL = "SELECT count(*) AS n FROM failed_logins WHERE email = ? AND created_at > ?"
RECENT_FAILURES_FROM_IP_FOR_EMAIL_SQL = (
    "SELECT count(*) AS n FROM failed_logins WHERE email = ? AND ip = ? AND created_at > ?"
)
RECENT_FAILURES_FROM_IP_SQL = "SELECT count(*) AS n FROM failed_logins WHERE ip = ? AND created_at > ?"

# Sign-up attempts from one computer since a cutoff time.
RECENT_SIGNUPS_FROM_IP_SQL = "SELECT count(*) AS n FROM signup_attempts WHERE ip = ? AND created_at > ?"


def client_ip():
    """The current visitor's computer, as the key the rate limits count by (see auth.ip_key)."""
    # remote_addr is the address the request came from (the real visitor's, once ProxyFix has run).
    return ip_key(request.remote_addr)


def delete_old_records(con):
    """Delete failed logins, sign-up attempts, and wrong link codes older than RECORD_KEEP_DAYS (they hold IP addresses).

    Runs each time a new row is recorded, so cleanup happens on its own and nobody has to remember it.
    The created_at indexes keep it quick: the database jumps straight to the old rows.
    """
    cutoff = (utc_now() - timedelta(days=RECORD_KEEP_DAYS)).strftime(UTC_FORMAT)
    con.execute("DELETE FROM failed_logins WHERE created_at < ?", (cutoff,))
    con.execute("DELETE FROM signup_attempts WHERE created_at < ?", (cutoff,))
    con.execute("DELETE FROM link_code_failures WHERE created_at < ?", (cutoff,))


def record_failed_login(email, ip):
    """Record one wrong password for this email and computer (the login page and the change-password page)."""
    # One transaction, so the new failure and the cleanup of old ones are saved together.
    # The time comes from utc_now() (not the database's clock) so the lockout count and this record
    # always agree, and tests can move the clock.
    now_text = utc_now().strftime(UTC_FORMAT)
    with db.transaction() as con:
        con.execute(
            "INSERT INTO failed_logins (email, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (email, ip, now_text, now_text),
        )
        delete_old_records(con)


def login_is_locked(email, ip):
    """True if any of the three login limits has been reached for this email and computer."""
    # The cutoff time is worked out in Python with utc_now(), so tests can move the clock.
    cutoff = (utc_now() - timedelta(minutes=LOCKOUT_MINUTES)).strftime(UTC_FORMAT)
    from_this_ip = db.query(RECENT_FAILURES_FROM_IP_FOR_EMAIL_SQL, (email, ip, cutoff), one=True)["n"]
    for_this_email = db.query(RECENT_FAILURES_SQL, (email, cutoff), one=True)["n"]
    from_this_computer = db.query(RECENT_FAILURES_FROM_IP_SQL, (ip, cutoff), one=True)["n"]
    return (
        from_this_ip >= MAX_FAILED_LOGINS
        or for_this_email >= MAX_FAILED_LOGINS_PER_EMAIL
        or from_this_computer >= MAX_FAILED_LOGINS_PER_IP
    )


def signup_is_limited(ip):
    """True if this computer has reached the sign-up limit for the current window."""
    cutoff = (utc_now() - timedelta(minutes=SIGNUP_WINDOW_MINUTES)).strftime(UTC_FORMAT)
    return db.query(RECENT_SIGNUPS_FROM_IP_SQL, (ip, cutoff), one=True)["n"] >= MAX_SIGNUPS_PER_IP


def record_signup_attempt(con, outcome, ip):
    """Record one sign-up outcome ('created' or 'email_taken') for the limit, then clean out old rows."""
    now_text = utc_now().strftime(UTC_FORMAT)
    con.execute(
        "INSERT INTO signup_attempts (outcome, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
        (outcome, ip, now_text, now_text),
    )
    delete_old_records(con)


@app.before_request
def load_logged_in_user():
    """Before every request, look up who is logged in and put them on g.user (or None)."""
    # Start every request as "nobody", then fill it in only if everything checks out.
    g.user = None

    # The signed cookie only ever holds the user id. Flask has already checked the signature,
    # so an edited cookie arrives here as an empty session.
    user_id = session.get("user_id")
    if user_id is None:
        return

    # A real id is always a whole number that fits in SQLite. Anything else (text, a list, a number too
    # big for SQLite) could only come from a forged cookie, and would crash the query below, so it is thrown away.
    # type(...) is int also refuses True and False, which Python otherwise treats as 1 and 0.
    if type(user_id) is not int or not 1 <= user_id <= SQLITE_MAX_INTEGER:
        session.clear()
        return

    # Look the account up fresh on EVERY request, instead of trusting details saved in the cookie.
    # So a deactivated account is logged out on its very next click, not when the cookie expires.
    # "email IS NOT NULL" makes sure a child with no login of their own can never be a logged-in user.
    user = db.query(
        "SELECT id, role, first_name, session_version FROM users WHERE id = ? AND status IN (?, ?) AND email IS NOT NULL",
        (user_id, *LOGIN_STATUSES),
        one=True,
    )

    if user is None:
        # The account is gone, deactivated, or the id is junk: throw the whole cookie away.
        session.clear()
        return

    # The cookie must carry the account's current session_version. After a password change or
    # "Log out everywhere else", the account's number went up, so every older cookie fails here.
    # A cookie with no number at all (or a non-number) fails too. "is not" with type() refuses True and 1.0.
    cookie_version = session.get("session_version")
    if type(cookie_version) is not int or cookie_version != user["session_version"]:
        session.clear()
        return

    g.user = user


def start_logged_in_session(user_id, remember):
    """Log this account in: used by the login page and by sign-up, so both work exactly the same way."""
    # Wipe whatever was in the session first. If an attacker planted a session in this browser
    # before login ("session fixation"), it does not survive into the logged-in session.
    session.clear()
    session["user_id"] = user_id

    # The account's current session_version goes into the cookie, so this login keeps working
    # until the next password change or "Log out everywhere else".
    session["session_version"] = db.query(
        "SELECT session_version FROM users WHERE id = ?", (user_id,), one=True
    )["session_version"]

    # permanent = True keeps the cookie for PERMANENT_SESSION_LIFETIME (30 days).
    # permanent = False makes it a "browser session" cookie that disappears when the browser closes.
    session.permanent = remember

    # Record the login time for the admin CRM's "last login" column.
    db.execute("UPDATE users SET last_login = ? WHERE id = ?", (utc_now().strftime(UTC_FORMAT), user_id))


def landing_page(user):
    """Where someone goes right after logging in, when no safe "next" page was given."""
    # Students and parents land on the dashboard (Marcus's decision, milestone 6). /dashboard sends a student
    # to their own page and a parent to the child chooser. Tutors land on their own schedule (Budom's decision,
    # milestone 7). Admins land on the admin home (Budom's decision, milestone 8).
    if user["role"] in ("student", "parent"):
        return url_for("my_dashboard")
    if user["role"] == "tutor":
        return url_for("tutor_home")
    if user["role"] == "admin":
        return url_for("admin_home")
    # Any role added later goes home until a page is chosen for it on purpose.
    return url_for("index")


def render_login(error=None, email="", next_url="", status=200):
    """Show the login page, optionally with an error, keeping the typed email (never the password)."""
    return render_template("login.html", error=error, email=email, next_url=next_url), status


@app.route("/login", methods=["GET", "POST"])
def login():
    # The page this person was trying to reach, if any. It is only ever used after passing is_safe_next.
    # On GET it comes from the URL (?next=...). On POST it rides along in a hidden form field.
    next_url = request.values.get("next", "")
    if not is_safe_next(next_url):
        next_url = ""

    # Already logged in: nothing to do here.
    if g.user:
        return redirect(next_url or landing_page(g.user))

    # GET: just show the empty form.
    if request.method == "GET":
        return render_login(next_url=next_url)

    # --- POST: someone submitted the form. (CSRFProtect already checked the token before this line.) ---
    # .get(..., "") gives an empty string instead of crashing if a field is missing entirely.
    email = normalize_email(request.form.get("email", ""))
    password = request.form.get("password", "")

    # A checkbox only appears in the form data when it is ticked.
    remember = request.form.get("remember") == "on"

    # Both fields are required. Nothing is recorded as a failure: this is a typo, not a guess.
    if not email or not password:
        return render_login(MISSING_FIELDS_ERROR, email, next_url, 400)

    # Input no real account could ever have (too long, or hidden control characters) gets the normal
    # error straight away. It is not recorded, because failed_logins refuses such values on purpose.
    if (
        len(email) > MAX_EMAIL_LENGTH
        or len(password) > MAX_PASSWORD_LENGTH
        or any(ord(character) < 32 for character in email)
    ):
        return render_login(LOGIN_ERROR, "", next_url, 401)

    # Rate limiting: check the three limits for this email and this computer.
    ip = client_ip()
    if login_is_locked(email, ip):
        # Locked: the password is not even checked, so guessing gets nowhere. Nothing new is recorded,
        # so the lock ends LOCKOUT_MINUTES after the failures, instead of being stretched by every try.
        # This happens the same way for emails with and without an account, so it reveals nothing.
        # 429 is the standard "Too Many Requests" status.
        return render_login(LOCKOUT_ERROR, email, next_url, 429)

    # Find the account. Only the columns needed here are selected.
    # Children with no login have an empty (NULL) email, and NULL never equals anything, so they never match.
    user = db.query(
        "SELECT id, role, password_hash, status FROM users WHERE email = ?",
        (email,),
        one=True,
    )

    # Check the password. With no account, check against the dummy hash anyway, so the answer
    # takes the same time and timing cannot reveal whether the email exists.
    stored_hash = user["password_hash"] if user else DUMMY_PASSWORD_HASH
    password_matches = check_password_hash(stored_hash, password)

    # Success needs all three: a real account, the right password, and a status that may log in.
    if not (user and password_matches and user["status"] in LOGIN_STATUSES):
        # Record the failure, then show the one shared error message.
        record_failed_login(email, ip)
        return render_login(LOGIN_ERROR, email, next_url, 401)

    # --- Logged in ---
    start_logged_in_session(user["id"], remember)

    # Back to the page they were trying to reach (already checked as safe), or the normal landing page.
    return redirect(next_url or landing_page(user))


# A form submitted with a missing, wrong, or expired CSRF token. Tokens expire after an hour, so a login
# page left open too long ends up here. The request is still refused (400), but with a friendly page
# instead of a bare "Bad Request". error.description is not shown, so no internal detail reaches the page.
@app.errorhandler(CSRFError)
def form_expired(error):
    return render_template("form_expired.html"), 400


# ============================================================
# Permissions (milestone 4, step 5): who may see which page, and who may act for which student.
# ============================================================

def login_required(view):
    """Decorator: only logged-in people may use this page. Everyone else is sent to the login page.

    Usage, under the @app.route line:
        @app.route("/account")
        @login_required
        def account(): ...
    """
    # @wraps(view) copies the original function's name onto the wrapper. Without it, every protected
    # page would be called "wrapped" and Flask would mix them up.
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            # Remember the page (with its ?query) so login can send them back. full_path always ends
            # in "?" even with no query, so the stray "?" is trimmed. Only a GET page is remembered:
            # a form submission cannot be "returned to", and the form would be gone anyway.
            next_url = request.full_path.rstrip("?")
            if request.method == "GET" and is_safe_next(next_url):
                return redirect(url_for("login", next=next_url))
            return redirect(url_for("login"))
        # Logged in: run the real page.
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles):
    """Decorator: only logged-in people with one of these roles may use this page.

    Usage:
        @app.route("/admin")
        @role_required("admin")
        def admin_home(): ...

    Not logged in: sent to log in (same as login_required). Logged in with another role: 403 page.
    """
    # A decorator that takes its own arguments ("admin") is one layer deeper: role_required("admin")
    # first builds the real decorator, which then wraps the page function.
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user["role"] not in roles:
                # 403 Forbidden: "logged in, but this page is not for this kind of account".
                abort(403)
            return view(*args, **kwargs)

        # login_required goes on the outside, so the "not logged in" case is handled before g.user is read.
        return login_required(wrapped)

    return decorator


# The 403 page. It names no roles and no rules, so it gives nothing away about how the site is set up.
@app.errorhandler(403)
def forbidden(error):
    return render_template("forbidden.html"), 403


def can_act_for(student_id):
    """Return True only if the logged-in person may act for this student (book, cancel, view records).

    Every page that touches one particular student's data must ask this first, and answer 404 if it
    returns False, so someone changing a number in the address bar learns nothing.

    The rules:
      - admin:   any student (admins can do everything a student can, from the admin side),
                 including a deactivated one, so an admin can fix that account.
      - student: only themselves.
      - parent:  only children linked to them by an ACTIVE parent_students link.
      - tutor:   never. Tutors act on their own sessions, which is a separate check (milestone 7).
      - nobody but an admin acts for a deactivated student.
    """
    # Not logged in: no.
    if g.user is None:
        return False

    # The id may come from a URL or a form. Only a sensible whole number can be a real student id.
    # type(...) is int also refuses True/False, which Python otherwise treats as 1 and 0.
    if type(student_id) is not int or not 1 <= student_id <= SQLITE_MAX_INTEGER:
        return False

    # The account must exist and must be a student.
    student = db.query("SELECT id, status FROM users WHERE id = ? AND role = 'student'", (student_id,), one=True)
    if student is None:
        return False

    role = g.user["role"]

    if role == "admin":
        return True

    if student["status"] == "deactivated":
        return False

    if role == "student":
        return g.user["id"] == student_id

    if role == "parent":
        link = db.query(
            "SELECT 1 FROM parent_students WHERE parent_id = ? AND student_id = ? AND status = 'active'",
            (g.user["id"], student_id),
            one=True,
        )
        return link is not None

    # Tutors, and any role added later, get no access until a rule is written for them on purpose.
    return False


# Security headers (security pass, Budom's decisions), added to every response: pages, error pages, and files
# in static/. Each one tells the browser to refuse something the site never needs:
#   X-Frame-Options: DENY            no other website may show these pages inside a frame. This stops
#                                    "clickjacking", where an invisible framed page tricks someone into a click.
#   Content-Security-Policy          only this site's own styles and files load, and no scripts at all
#                                    (the site has none). Images may also come from https:// links, since a
#                                    tutor photo may live elsewhere (schema.sql allows https:// photo links).
#                                    frame-ancestors 'none' repeats the frame rule for newer browsers, and
#                                    form-action 'self' means a form can only send to this site.
#   X-Content-Type-Options: nosniff  the browser trusts the stated file type and never guesses, so an
#                                    uploaded text file can never be run as a script.
#   Referrer-Policy: same-origin     when a link leads to another site (like a meeting link), the browser
#                                    does not tell it which page here it came from.
SECURITY_HEADERS = {
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'none'; img-src 'self' https:; object-src 'none'; "
        "base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


@app.after_request
def add_security_headers(response):
    for name, value in SECURITY_HEADERS.items():
        response.headers[name] = value
    return response


# Pages for logged-in people show private details. Cache-Control: no-store tells the browser not to keep
# a copy, so on a shared computer the Back button after logging out cannot bring the page back.
@app.after_request
def no_caching_when_logged_in(response):
    # g.user may not exist if the request failed very early, so getattr gives None in that case.
    if getattr(g, "user", None) is not None:
        response.headers["Cache-Control"] = "no-store"
    return response


# Labels shown on the account page for each role code stored in the database.
ROLE_LABELS = {"student": "Student", "parent": "Parent or guardian", "tutor": "Tutor", "admin": "Admin"}


def account_intake_summary(student_id):
    """A student's welcome answers as friendly labels for the account page, or None if not answered yet."""
    values = current_intake(student_id)
    if not values["format"]:
        return None
    names = db.query(
        """
        SELECT subjects.name FROM student_intake_subjects
        JOIN subjects ON subjects.id = student_intake_subjects.subject_id
        WHERE student_intake_subjects.student_id = ? AND student_intake_subjects.status = 'active'
        ORDER BY subjects.name
        """,
        (student_id,),
    )
    return {
        "subjects": ", ".join(row["name"] for row in names),
        "format": FORMAT_CHOICES.get(values["format"], values["format"]),
        "goal": GOAL_CHOICES.get(values["goal"], values["goal"]),
    }


@app.route("/account")
@login_required
def account():
    # The logged-in person's own details. Only named columns, never the password hash.
    me = db.query(
        "SELECT id, role, first_name, last_name, email FROM users WHERE id = ?",
        (g.user["id"],),
        one=True,
    )

    # A student's own graduation year (if a profile exists) and welcome answers (if given).
    profile = None
    intake = None
    parents = []
    my_code_expires = None
    if me["role"] == "student":
        profile = db.query("SELECT graduation_year FROM student_profiles WHERE user_id = ?", (me["id"],), one=True)
        intake = account_intake_summary(me["id"])
        # The parents who can act for this student (active links only), so the student always knows who has access.
        parents = db.query(
            """
            SELECT users.id, users.first_name, users.last_name FROM parent_students
            JOIN users ON users.id = parent_students.parent_id
            WHERE parent_students.student_id = ? AND parent_students.status = 'active'
            ORDER BY parent_students.created_at, users.id
            """,
            (me["id"],),
        )
        my_code_expires = active_link_code_expiry(me["id"])

    # A parent's children: only ACTIVE links, oldest link first. Each child also passes can_act_for,
    # so this list can never show a child the parent is not allowed to act for.
    children = []
    if me["role"] == "parent":
        rows = db.query(
            """
            SELECT users.id, users.first_name, users.last_name, student_profiles.graduation_year,
                   student_intake.student_id IS NOT NULL AS has_intake,
                   users.email IS NULL AS no_login
            FROM parent_students
            JOIN users ON users.id = parent_students.student_id
            LEFT JOIN student_profiles ON student_profiles.user_id = users.id
            LEFT JOIN student_intake ON student_intake.student_id = users.id
            WHERE parent_students.parent_id = ? AND parent_students.status = 'active'
            ORDER BY parent_students.created_at, users.id
            """,
            (me["id"],),
        )
        # dict(row) makes each row editable, so the child's active link code (if any) can be added.
        children = [dict(row) for row in rows if can_act_for(row["id"])]
        for child in children:
            child["code_expires"] = active_link_code_expiry(child["id"]) if child["no_login"] else None
            child["setup_expires"] = active_setup_code_expiry(child["id"]) if child["no_login"] else None

    return render_template(
        "account.html",
        me=me,
        role_label=ROLE_LABELS.get(me["role"], me["role"]),
        profile=profile,
        intake=intake,
        parents=parents,
        my_code_expires=my_code_expires,
        children=children,
        can_add_child=can_add_child(me),
    )


# ============================================================
# Change password and "Log out everywhere else" (milestone 4 follow-up, Budom's decisions)
#   /account/password      its own page: current password, then the new one twice
#   /account/logout-others a button on Account that ends every other login without changing the password
# Both add 1 to session_version, which ends every other browser's login on its next click.
# ============================================================

CURRENT_PASSWORD_MISSING_ERROR = "Enter the current password."
CURRENT_PASSWORD_WRONG_ERROR = "The current password is incorrect."
NEW_PASSWORD_SAME_ERROR = "The new password must be different from the current one."


def end_other_logins(con, user_id):
    """Add 1 to this account's session_version and keep THIS browser logged in. Runs inside a transaction.

    Every other browser still carries the old number, so load_logged_in_user logs it out on its next click.
    """
    con.execute("UPDATE users SET session_version = session_version + 1 WHERE id = ?", (user_id,))
    new_version = con.execute("SELECT session_version FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    # This browser gets the new number, so it is the one login that survives.
    # session.permanent is left alone, so "Keep me signed in" carries on as it was.
    session["session_version"] = new_version


@app.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    def show(errors, status=200, lock_error=None):
        return render_template("change_password.html", errors=errors, lock_error=lock_error), status

    if request.method == "GET":
        return show({})

    # The logged-in account's email (for the lockout count) and its current hash. Never sent to the page.
    me = db.query("SELECT email, password_hash FROM users WHERE id = ?", (g.user["id"],), one=True)
    ip = client_ip()

    # Budom's decision: wrong current passwords count toward the login limits. Without this, someone who
    # finds a logged-in laptop could guess the password here forever. Once locked, nothing is checked at all.
    if login_is_locked(me["email"], ip):
        return show({}, 429, LOCKOUT_ERROR)

    current = request.form.get("current_password", "")
    new = request.form.get("new_password", "")
    confirm = request.form.get("confirm_password", "")
    errors = {}

    # The new password follows the same rules as sign-up (auth.password_problems).
    problems = password_problems(new)
    if problems:
        errors["new_password"] = problems
    if new != confirm:
        errors["confirm_password"] = [PASSWORD_MISMATCH_ERROR]

    # The current password. An empty box is a slip, not a guess, so it is not recorded.
    # A huge one is never hashed (hashing is slow on purpose) and simply counts as wrong.
    if not current:
        errors["current_password"] = [CURRENT_PASSWORD_MISSING_ERROR]
    elif len(current) > MAX_PASSWORD_LENGTH or not check_password_hash(me["password_hash"], current):
        errors["current_password"] = [CURRENT_PASSWORD_WRONG_ERROR]
        record_failed_login(me["email"], ip)
    elif not problems and check_password_hash(me["password_hash"], new):
        # Only checked once the current password is right, so this message never helps a guesser.
        errors["new_password"] = [NEW_PASSWORD_SAME_ERROR]

    if errors:
        # 400: nothing changed. No password is ever sent back to the page.
        return show(errors, 400)

    # Hash first (slow on purpose), then save the new hash and end other logins together:
    # if either write failed, neither would be saved.
    new_hash = generate_password_hash(new)
    with db.transaction() as con:
        con.execute("UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, g.user["id"]))
        end_other_logins(con, g.user["id"])

    flash("Password changed. Every other browser has been logged out.")
    return redirect(url_for("account"))


# POST only (a button in a small form), for the same reason as logout: a link could be triggered by
# another website. CSRFProtect checks its token.
@app.route("/account/logout-others", methods=["POST"])
@login_required
def logout_others():
    with db.transaction() as con:
        end_other_logins(con, g.user["id"])
    flash("Logged out of every other browser.")
    return redirect(url_for("account"))


# ============================================================
# Link codes (milestone 4 follow-up, Budom's decisions): linking a parent to a student who already exists,
# instead of "Add a child" making a duplicate.
#   POST /students/<id>/link-code         make a code (the student themself, or a parent of a child with no login)
#   POST /students/<id>/link-code/cancel  call off the active code
#   /children/link                        a parent types a code, sees who it links, and confirms
# A code works once, for LINK_CODE_HOURS. Only its scrambled form is stored, so it is shown exactly once.
# ============================================================

LINK_CODE_HOURS = 24

# Wrong codes allowed in LINK_CODE_WINDOW_MINUTES, per parent account and per computer.
MAX_WRONG_LINK_CODES_PER_PARENT = 10
MAX_WRONG_LINK_CODES_PER_IP = 50
LINK_CODE_WINDOW_MINUTES = 60

LINK_CODE_FORMAT_ERROR = "Enter the 8-character code, like K7QM-4XRP."
# One message for a code that never existed, expired, was used, or was cancelled, so a guesser learns nothing.
LINK_CODE_WRONG_ERROR = "That code doesn't work. Check it, or ask for a new one."
LINK_CODE_LOCKED_ERROR = "Too many wrong codes. Try again in an hour."
LINK_ALREADY_ERROR = "This child is already linked to this account."


def can_make_link_code(student_id):
    """True if the logged-in person may make (or cancel) a link code for this student. Budom's rule:

      - a student with their own login: only that student, so they agree to every parent who gets access.
      - a child with no login: a parent who manages them (can_act_for checks the active link).
      - nobody else, including admins (admin tools come in milestone 8).
    The database checks the same rule again (the link_codes_who_can_create trigger).
    """
    if not can_act_for(student_id):
        return False
    student = db.query("SELECT email FROM users WHERE id = ?", (student_id,), one=True)
    if g.user["role"] == "student":
        # can_act_for already made sure a student only reaches themself.
        return student["email"] is not None
    if g.user["role"] == "parent":
        return student["email"] is None
    return False


def active_link_code_expiry(student_id):
    """When this student's active, unexpired code stops working (UTC text), or None if there is none."""
    row = db.query(
        "SELECT expires_at FROM link_codes WHERE student_id = ? AND status = 'active' AND expires_at > ?",
        (student_id, utc_now().strftime(UTC_FORMAT)),
        one=True,
    )
    return row["expires_at"] if row else None


def find_usable_link_code(normalized_code):
    """The code's row joined with the student's details, or None if the code cannot be used right now.

    Usable means: the scrambled code matches, it is still active, it has not expired, the student is not
    deactivated, and the rule about who made it still holds today. (A parent's code for a child stops
    working if that parent's link ended, or if the child has since got a login of their own.)
    """
    row = db.query(
        """
        SELECT link_codes.id, link_codes.student_id, link_codes.created_by,
               users.first_name, users.last_name, users.email, users.status,
               student_profiles.graduation_year
        FROM link_codes
        JOIN users ON users.id = link_codes.student_id
        LEFT JOIN student_profiles ON student_profiles.user_id = users.id
        WHERE link_codes.code_hash = ? AND link_codes.status = 'active' AND link_codes.expires_at > ?
        """,
        (hash_link_code(normalized_code), utc_now().strftime(UTC_FORMAT)),
        one=True,
    )
    if row is None or row["status"] == "deactivated":
        return None
    if row["created_by"] == row["student_id"]:
        # Made by the student: still fine as long as they have a login.
        return row if row["email"] is not None else None
    # Made by a parent: only while the child has no login and that parent's link is still active.
    still_linked = db.query(
        "SELECT 1 FROM parent_students WHERE parent_id = ? AND student_id = ? AND status = 'active'",
        (row["created_by"], row["student_id"]),
        one=True,
    )
    return row if row["email"] is None and still_linked else None


def link_code_is_locked(parent_id, ip):
    """True if this parent account or this computer has typed too many wrong codes recently."""
    cutoff = (utc_now() - timedelta(minutes=LINK_CODE_WINDOW_MINUTES)).strftime(UTC_FORMAT)
    by_parent = db.query(
        "SELECT count(*) AS n FROM link_code_failures WHERE parent_id = ? AND created_at > ?", (parent_id, cutoff), one=True
    )["n"]
    by_ip = db.query(
        "SELECT count(*) AS n FROM link_code_failures WHERE ip = ? AND created_at > ?", (ip, cutoff), one=True
    )["n"]
    return by_parent >= MAX_WRONG_LINK_CODES_PER_PARENT or by_ip >= MAX_WRONG_LINK_CODES_PER_IP


def record_wrong_link_code(parent_id, ip):
    """Record one wrong code for the limit, then clean out old records."""
    now_text = utc_now().strftime(UTC_FORMAT)
    with db.transaction() as con:
        con.execute(
            "INSERT INTO link_code_failures (parent_id, ip, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (parent_id, ip, now_text, now_text),
        )
        delete_old_records(con)


@app.route("/students/<int:student_id>/link-code", methods=["POST"])
@login_required
def make_link_code(student_id):
    # 404 for anyone not allowed, so changing the number in the address reveals nothing.
    if not can_make_link_code(student_id):
        abort(404)

    code = new_link_code()
    now = utc_now()
    expires_at = (now + timedelta(hours=LINK_CODE_HOURS)).strftime(UTC_FORMAT)
    now_text = now.strftime(UTC_FORMAT)

    # One transaction: cancel any older active code, then save the new one (only ever one active code).
    with db.transaction() as con:
        con.execute("UPDATE link_codes SET status = 'cancelled' WHERE student_id = ? AND status = 'active'", (student_id,))
        con.execute(
            "INSERT INTO link_codes (student_id, created_by, code_hash, expires_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (student_id, g.user["id"], hash_link_code(normalize_link_code(code)), expires_at, now_text, now_text),
        )

    student = db.query("SELECT first_name, last_name FROM users WHERE id = ?", (student_id,), one=True)
    # The page is the response to the POST (not a redirect), because the code is not stored anywhere it
    # could be shown again. Reloading makes a fresh code, which cancels this one.
    return render_template(
        "link_code.html", code=code, student=student, expires_at=expires_at,
        for_self=g.user["id"] == student_id, student_id=student_id,
    )


@app.route("/students/<int:student_id>/link-code/cancel", methods=["POST"])
@login_required
def cancel_link_code(student_id):
    if not can_make_link_code(student_id):
        abort(404)
    with db.transaction() as con:
        con.execute("UPDATE link_codes SET status = 'cancelled' WHERE student_id = ? AND status = 'active'", (student_id,))
    flash("Link code cancelled.")
    return redirect(url_for("account"))


class LinkCodeAlreadyUsed(Exception):
    """Raised inside the linking transaction when the code was used by someone else a moment earlier."""


@app.route("/children/link", methods=["GET", "POST"])
@role_required("parent")
def link_child():
    def show_form(error=None, status=200, code=""):
        return render_template("link_child.html", error=error, code=code), status

    if request.method == "GET":
        return show_form()

    ip = client_ip()
    # Too many wrong codes: nothing is checked at all until the hour has passed.
    if link_code_is_locked(g.user["id"], ip):
        return show_form(LINK_CODE_LOCKED_ERROR, 429)

    typed = request.form.get("code", "")
    code = normalize_link_code(typed)
    if not code:
        # Not even the shape of a code (a typo, not a guess), so it is not recorded.
        return show_form(LINK_CODE_FORMAT_ERROR, 400, typed[:20])

    found = find_usable_link_code(code)
    if found is None:
        record_wrong_link_code(g.user["id"], ip)
        return show_form(LINK_CODE_WRONG_ERROR, 400, typed[:20])

    already = db.query(
        "SELECT 1 FROM parent_students WHERE parent_id = ? AND student_id = ? AND status = 'active'",
        (g.user["id"], found["student_id"]),
        one=True,
    )
    if already:
        return show_form(LINK_ALREADY_ERROR, 400)
    if active_child_count(g.user["id"]) >= MAX_CHILDREN:
        return show_form(CHILD_LIMIT_ERROR, 400)

    # First submit: show who the code links, with Confirm and Cancel (Budom's decision). Nothing is saved yet.
    if request.form.get("step") != "confirm":
        return render_template("link_confirm.html", student=found, code=code)

    # Confirmed. One transaction: use up the code, then make (or bring back) the link.
    now_text = utc_now().strftime(UTC_FORMAT)
    try:
        with db.transaction() as con:
            # "AND status = 'active'" means only one parent can ever use a code, even two at the same moment:
            # the second one updates no rows (rowcount 0), and everything is undone.
            used = con.execute(
                "UPDATE link_codes SET status = 'used', used_by = ?, used_at = ? WHERE id = ? AND status = 'active'",
                (g.user["id"], now_text, found["id"]),
            ).rowcount
            if used != 1:
                raise LinkCodeAlreadyUsed()
            # A link that was removed before is switched back on, since link rows are never deleted.
            con.execute(
                "INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?) "
                "ON CONFLICT (parent_id, student_id) DO UPDATE SET status = 'active'",
                (g.user["id"], found["student_id"]),
            )
    except LinkCodeAlreadyUsed:
        return show_form(LINK_CODE_WRONG_ERROR, 400)

    flash(f"Linked {found['first_name']}.")
    return redirect(url_for("account"))


# ============================================================
# A child's own login, and removing links (milestone 4 follow-up, Budom's decisions)
#   POST /students/<id>/setup-code          a parent makes a one-time setup code for a child with no login
#   POST /students/<id>/setup-code/cancel   call it off
#   /signup/setup                           the child types the code with their own email and password
#   /students/<id>/stop-managing            a parent removes their own link (if someone else remains)
#   /account/parents/<id>/remove            a student removes a parent from their account
# The child keeps the same users row, so every session, package, and answer stays theirs.
# ============================================================

SETUP_CODE_WRONG_ERROR = "That setup code doesn't work. Check it, or ask the parent for a new one."
# The other account might be a duplicate of this child (the TutorOcean problem), which only HSA can combine.
SETUP_EMAIL_TAKEN_ERROR = "An account with this email already exists. Contact HSA to combine the two accounts."
LAST_PARENT_ERROR = (
    "This child has no login of their own and no other parent, so nobody could reach their account. "
    "Set up a login for them first, or contact HSA."
)


def can_make_setup_code(student_id):
    """True if the logged-in person may make (or cancel) a setup code: a linked parent, for a child with no login."""
    if g.user is None or g.user["role"] != "parent" or not can_act_for(student_id):
        return False
    return db.query("SELECT email FROM users WHERE id = ?", (student_id,), one=True)["email"] is None


def active_setup_code_expiry(student_id):
    """When this child's active, unexpired setup code stops working (UTC text), or None."""
    row = db.query(
        "SELECT expires_at FROM login_setup_codes WHERE student_id = ? AND status = 'active' AND expires_at > ?",
        (student_id, utc_now().strftime(UTC_FORMAT)),
        one=True,
    )
    return row["expires_at"] if row else None


def find_usable_setup_code(normalized_code):
    """The code's row with the child's name, or None if it cannot be used right now.

    Usable means: active, not expired, the child still has no login and is not deactivated, and the parent
    who made it is still linked to the child.
    """
    row = db.query(
        """
        SELECT login_setup_codes.id, login_setup_codes.student_id, login_setup_codes.created_by,
               users.first_name, users.email, users.status
        FROM login_setup_codes
        JOIN users ON users.id = login_setup_codes.student_id
        WHERE login_setup_codes.code_hash = ? AND login_setup_codes.status = 'active' AND login_setup_codes.expires_at > ?
        """,
        (hash_link_code(normalized_code), utc_now().strftime(UTC_FORMAT)),
        one=True,
    )
    if row is None or row["status"] == "deactivated" or row["email"] is not None:
        return None
    still_linked = db.query(
        "SELECT 1 FROM parent_students WHERE parent_id = ? AND student_id = ? AND status = 'active'",
        (row["created_by"], row["student_id"]),
        one=True,
    )
    return row if still_linked else None


@app.route("/students/<int:student_id>/setup-code", methods=["POST"])
@login_required
def make_setup_code(student_id):
    if not can_make_setup_code(student_id):
        abort(404)

    code = new_link_code()
    now = utc_now()
    expires_at = (now + timedelta(hours=LINK_CODE_HOURS)).strftime(UTC_FORMAT)
    now_text = now.strftime(UTC_FORMAT)
    with db.transaction() as con:
        con.execute(
            "UPDATE login_setup_codes SET status = 'cancelled' WHERE student_id = ? AND status = 'active'", (student_id,)
        )
        con.execute(
            "INSERT INTO login_setup_codes (student_id, created_by, code_hash, expires_at, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (student_id, g.user["id"], hash_link_code(normalize_link_code(code)), expires_at, now_text, now_text),
        )

    student = db.query("SELECT first_name, last_name FROM users WHERE id = ?", (student_id,), one=True)
    # Shown once, as the response to the POST (the code is not stored anywhere it could be shown again).
    return render_template(
        "setup_code.html", code=code, student=student, expires_at=expires_at, student_id=student_id
    )


@app.route("/students/<int:student_id>/setup-code/cancel", methods=["POST"])
@login_required
def cancel_setup_code(student_id):
    if not can_make_setup_code(student_id):
        abort(404)
    with db.transaction() as con:
        con.execute(
            "UPDATE login_setup_codes SET status = 'cancelled' WHERE student_id = ? AND status = 'active'", (student_id,)
        )
    flash("Setup code cancelled.")
    return redirect(url_for("account"))


class SetupCodeAlreadyUsed(Exception):
    """Raised inside the setup transaction when the code or the child's login was used a moment earlier."""


@app.route("/signup/setup", methods=["GET", "POST"])
def setup_login():
    # Someone already logged in is not a child setting up a first login.
    if g.user:
        return redirect(landing_page(g.user))

    def show(values, errors, status=200, limit_error=None):
        return render_template("signup_setup.html", values=values, errors=errors, limit_error=limit_error), status

    if request.method == "GET":
        return show({}, {})

    ip = client_ip()
    # The sign-up limit (step 1) covers this page too: it creates a login, and wrong codes count toward it.
    if signup_is_limited(ip):
        return show({}, {}, 429, SIGNUP_LIMIT_ERROR)

    typed_code = request.form.get("code", "")
    values = {"code": typed_code[:20], "email": normalize_email(request.form.get("email", ""))}
    password = request.form.get("password", "")
    confirm = request.form.get("confirm_password", "")

    # The code is checked first. Until it works, nothing is said about the email, so this page
    # cannot be used to find out which emails have accounts.
    code = normalize_link_code(typed_code)
    if not code:
        # Not even the shape of a code: a typo, so it is not counted.
        return show(values, {"code": [LINK_CODE_FORMAT_ERROR]}, 400)
    found = find_usable_setup_code(code)
    if found is None:
        with db.transaction() as con:
            record_signup_attempt(con, "wrong_code", ip)
        return show(values, {"code": [SETUP_CODE_WRONG_ERROR]}, 400)

    # The child's own email and password, with the same rules as sign-up.
    errors = {}
    problem = email_problem(values["email"])
    if problem:
        errors["email"] = [problem]
    elif email_is_taken(values["email"]):
        errors["email"] = [SETUP_EMAIL_TAKEN_ERROR]
        record_email_taken()
    problems = password_problems(password)
    if problems:
        errors["password"] = problems
    if password != confirm:
        errors["confirm_password"] = [PASSWORD_MISMATCH_ERROR]
    if errors:
        return show(values, errors, 400)

    # Hash first (slow on purpose), then one transaction: use up the code, give the SAME users row its email and
    # password, and count it for the sign-up limit. "AND email IS NULL" and "AND status = 'active'" make sure
    # nothing happens twice if two people submit at the same moment (the second updates no rows).
    password_hash = generate_password_hash(password)
    try:
        with db.transaction() as con:
            used = con.execute(
                "UPDATE login_setup_codes SET status = 'used', used_at = ? WHERE id = ? AND status = 'active'",
                (utc_now().strftime(UTC_FORMAT), found["id"]),
            ).rowcount
            given = con.execute(
                "UPDATE users SET email = ?, password_hash = ? WHERE id = ? AND email IS NULL",
                (values["email"], password_hash, found["student_id"]),
            ).rowcount
            if used != 1 or given != 1:
                raise SetupCodeAlreadyUsed()
            record_signup_attempt(con, "created", ip)
    except SetupCodeAlreadyUsed:
        return show(values, {"code": [SETUP_CODE_WRONG_ERROR]}, 400)
    except sqlite3.IntegrityError:
        # The usual reason: someone took this email between the check above and this write.
        if email_is_taken(values["email"]):
            record_email_taken()
            return show(values, {"email": [SETUP_EMAIL_TAKEN_ERROR]}, 400)
        raise

    # Logged in straight away, like sign-up (until the browser closes).
    start_logged_in_session(found["student_id"], remember=False)
    flash(f"Welcome, {found['first_name']}. This account now has its own login.")
    return redirect(url_for("account"))


def can_stop_managing(parent_id, student_id):
    """True if removing this parent's link still leaves the child reachable: they have their own login,
    or another parent with an active link. (The database refuses the rest with parent_students_keep_last_parent.)"""
    student = db.query("SELECT email FROM users WHERE id = ?", (student_id,), one=True)
    if student["email"] is not None:
        return True
    other = db.query(
        "SELECT 1 FROM parent_students WHERE student_id = ? AND parent_id <> ? AND status = 'active'",
        (student_id, parent_id),
        one=True,
    )
    return other is not None


@app.route("/students/<int:student_id>/stop-managing", methods=["GET", "POST"])
@role_required("parent")
def stop_managing(student_id):
    # can_act_for is True only for a child this parent is actively linked to; anything else is a 404.
    if not can_act_for(student_id):
        abort(404)
    student = db.query("SELECT first_name, last_name FROM users WHERE id = ?", (student_id,), one=True)
    allowed = can_stop_managing(g.user["id"], student_id)

    def show(error=None, status=200):
        return render_template(
            "unlink_confirm.html",
            heading=f"Stop managing {student['first_name']} {student['last_name']}?",
            explanation=(
                f"This account will no longer see or manage {student['first_name']}'s tutoring. "
                f"{student['first_name']} keeps every session and package. Linking again needs a new link code."
            ),
            allowed=allowed, error=error, button="Stop managing",
            action=url_for("stop_managing", student_id=student_id),
        ), status

    if request.method == "GET":
        return show(None if allowed else LAST_PARENT_ERROR)
    if not allowed:
        return show(LAST_PARENT_ERROR, 400)

    try:
        with db.transaction() as con:
            con.execute(
                "UPDATE parent_students SET status = 'removed' WHERE parent_id = ? AND student_id = ? AND status = 'active'",
                (g.user["id"], student_id),
            )
    except sqlite3.IntegrityError:
        # The other parent left a moment earlier, so the database refused to leave the child unreachable.
        allowed = False  # show() reads this, so the page no longer offers the button
        return show(LAST_PARENT_ERROR, 400)

    flash(f"Stopped managing {student['first_name']}.")
    return redirect(url_for("account"))


@app.route("/account/parents/<int:parent_id>/remove", methods=["GET", "POST"])
@role_required("student")
def remove_parent(parent_id):
    # Only a parent actively linked to this student can be removed; any other number is a 404.
    parent = db.query(
        """
        SELECT users.first_name, users.last_name FROM parent_students
        JOIN users ON users.id = parent_students.parent_id
        WHERE parent_students.parent_id = ? AND parent_students.student_id = ? AND parent_students.status = 'active'
        """,
        (parent_id, g.user["id"]),
        one=True,
    )
    if parent is None:
        abort(404)
    name = f"{parent['first_name']} {parent['last_name']}"

    if request.method == "GET":
        return render_template(
            "unlink_confirm.html",
            heading=f"Remove {name}?",
            explanation=(
                f"{name} will no longer see or manage tutoring for this account. Every session and package stays here. "
                "Linking again needs a new link code."
            ),
            allowed=True, error=None, button="Remove",
            action=url_for("remove_parent", parent_id=parent_id),
        )

    # A student always has a login, so the database never needs to refuse this.
    with db.transaction() as con:
        con.execute(
            "UPDATE parent_students SET status = 'removed' WHERE parent_id = ? AND student_id = ? AND status = 'active'",
            (parent_id, g.user["id"]),
        )
    flash(f"Removed {name}.")
    return redirect(url_for("account"))


# ============================================================
# Sign-up (milestone 4, step 6)
#   /signup          choose: "I'm a student" or "I'm a parent or guardian"
#   /signup/student  a student creates their own account (with an optional parent contact)
#   /signup/parent   a parent creates their own account (children are added in the welcome step)
# Every form is checked twice: here in Python (friendly messages), then by the database rules (safety net).
# ============================================================

# Budom's decision: say plainly when an email is taken, with a way to log in instead.
# Known gap: this confirms the email has an account. The private fix needs email sending (a later milestone).
EMAIL_TAKEN_ERROR = "An account with this email already exists. Log in instead."
PASSWORD_MISMATCH_ERROR = "The two passwords don't match."
PARENT_CONTACT_ERROR = "Fill in the parent's first name, last name, and email, or leave all three empty."
PARENT_EMAIL_SAME_ERROR = "The parent's email must be different from the student's email."
GRADUATION_YEAR_ERROR = "Choose a graduation year from the list."
SIGNUP_LIMIT_ERROR = "Too many sign-ups from this network in the last hour. Try again later."


def boston_year():
    """The current year in Boston (on New Year's Eve evening, UTC is already in the next year)."""
    return utc_now().astimezone(BOSTON).year


def email_is_taken(email):
    """True if a login account already uses this (normalized) email."""
    return db.query("SELECT 1 FROM users WHERE email = ?", (email,), one=True) is not None


def read_account_fields(form):
    """Read and check the fields both sign-up forms share: names, email, and the password typed twice.

    Returns (values, password, errors). values holds the cleaned-up text to put back in the form.
    errors maps a field name to a list of messages. The password is returned separately so it can
    never end up in values (and so never be sent back to the page).
    """
    values = {
        # strip() removes spaces at the start and end, which the database rules do not allow.
        "first_name": form.get("first_name", "").strip(),
        "last_name": form.get("last_name", "").strip(),
        "email": normalize_email(form.get("email", "")),
    }
    password = form.get("password", "")
    confirm = form.get("confirm_password", "")
    errors = {}

    for field, label in [("first_name", "First name"), ("last_name", "Last name")]:
        problem = name_problem(values[field], label)
        if problem:
            errors[field] = [problem]

    problem = email_problem(values["email"])
    if problem:
        errors["email"] = [problem]
    elif email_is_taken(values["email"]):
        errors["email"] = [EMAIL_TAKEN_ERROR]
        # This answer reveals that the email has an account, so it counts toward the sign-up limit.
        record_email_taken()

    problems = password_problems(password)
    if problems:
        errors["password"] = problems
    if password != confirm:
        errors["confirm_password"] = [PASSWORD_MISMATCH_ERROR]

    return values, password, errors


def record_email_taken():
    """Count one "email already exists" answer toward this computer's sign-up limit."""
    with db.transaction() as con:
        record_signup_attempt(con, "email_taken", client_ip())


def create_account(role, values, password, extra_writes=None):
    """Create a login account (plus any extra rows) in ONE transaction, and return the new user id.

    extra_writes is an optional function that receives (con, user_id) and writes more rows, like the
    student profile. If anything fails, nothing is saved. Returns None if the email was taken in the
    meantime (two sign-ups at the same moment), so the form can say so.
    """
    # Hash before opening the transaction: hashing is slow on purpose, and the database should not wait on it.
    password_hash = generate_password_hash(password)
    try:
        with db.transaction() as con:
            user_id = con.execute(
                "INSERT INTO users (role, first_name, last_name, email, password_hash) VALUES (?, ?, ?, ?, ?)",
                (role, values["first_name"], values["last_name"], values["email"], password_hash),
            ).lastrowid
            if extra_writes:
                extra_writes(con, user_id)
            # Counted toward this computer's sign-up limit, saved together with the account.
            record_signup_attempt(con, "created", client_ip())
    except sqlite3.IntegrityError:
        # The usual reason: someone signed up with this email between the check above and this write.
        if email_is_taken(values["email"]):
            # The form is about to say the email is taken, so this counts like any other such answer.
            record_email_taken()
            return None
        # Any other refusal means the Python checks missed something the database caught.
        # Let it crash loudly (a 500 page with no details) so the tests and logs show the gap.
        raise
    return user_id


@app.route("/signup")
def signup():
    # Already logged in: no second account from the same browser session.
    if g.user:
        return redirect(landing_page(g.user))
    return render_template("signup.html")


@app.route("/signup/student", methods=["GET", "POST"])
def signup_student():
    if g.user:
        return redirect(landing_page(g.user))

    years = graduation_years(boston_year())

    if request.method == "GET":
        return render_template("signup_student.html", values={}, errors={}, years=years)

    # The sign-up limit is checked before anything typed, so a blocked computer cannot even learn
    # whether an email has an account. 429 is the standard "Too Many Requests" status.
    if signup_is_limited(client_ip()):
        return render_template(
            "signup_student.html", values={}, errors={}, years=years, limit_error=SIGNUP_LIMIT_ERROR
        ), 429

    values, password, errors = read_account_fields(request.form)

    # Graduation year: the form sends text, so it is turned into a number and must be one of the offered years.
    year_text = request.form.get("graduation_year", "").strip()
    values["graduation_year"] = year_text
    try:
        graduation_year = int(year_text)
    except ValueError:
        graduation_year = None
    if graduation_year not in years:
        errors["graduation_year"] = [GRADUATION_YEAR_ERROR]

    # The optional parent contact: all three fields, or none.
    for field in ["parent_first_name", "parent_last_name"]:
        values[field] = request.form.get(field, "").strip()
    values["parent_email"] = normalize_email(request.form.get("parent_email", ""))
    parent_fields = [values["parent_first_name"], values["parent_last_name"], values["parent_email"]]
    has_parent = any(parent_fields)
    if has_parent:
        if not all(parent_fields):
            errors["parent"] = [PARENT_CONTACT_ERROR]
        else:
            for field, label in [("parent_first_name", "Parent's first name"), ("parent_last_name", "Parent's last name")]:
                problem = name_problem(values[field], label)
                if problem:
                    errors[field] = [problem]
            problem = email_problem(values["parent_email"])
            if problem:
                errors["parent_email"] = [problem]
            elif values["parent_email"] == values["email"]:
                errors["parent_email"] = [PARENT_EMAIL_SAME_ERROR]

    if errors:
        # 400: the form had problems. Everything typed comes back except the passwords.
        return render_template("signup_student.html", values=values, errors=errors, years=years), 400

    def write_profile(con, user_id):
        # Empty parent fields are saved as NULL (None), which the database's all-or-nothing rule expects.
        con.execute(
            "INSERT INTO student_profiles (user_id, graduation_year, parent_first_name, parent_last_name, parent_email) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                user_id,
                graduation_year,
                values["parent_first_name"] if has_parent else None,
                values["parent_last_name"] if has_parent else None,
                values["parent_email"] if has_parent else None,
            ),
        )

    user_id = create_account("student", values, password, write_profile)
    if user_id is None:
        errors["email"] = [EMAIL_TAKEN_ERROR]
        return render_template("signup_student.html", values=values, errors=errors, years=years), 400

    # Budom's decision: a new account is logged in straight away (until the browser closes).
    start_logged_in_session(user_id, remember=False)
    # Next stop: the welcome questions (step 7). They can be skipped.
    return redirect(url_for("welcome"))


@app.route("/signup/parent", methods=["GET", "POST"])
def signup_parent():
    if g.user:
        return redirect(landing_page(g.user))

    if request.method == "GET":
        return render_template("signup_parent.html", values={}, errors={})

    # Same limit as student sign-up, checked before anything typed.
    if signup_is_limited(client_ip()):
        return render_template("signup_parent.html", values={}, errors={}, limit_error=SIGNUP_LIMIT_ERROR), 429

    values, password, errors = read_account_fields(request.form)
    if errors:
        return render_template("signup_parent.html", values=values, errors=errors), 400

    user_id = create_account("parent", values, password)
    if user_id is None:
        errors["email"] = [EMAIL_TAKEN_ERROR]
        return render_template("signup_parent.html", values=values, errors=errors), 400

    start_logged_in_session(user_id, remember=False)
    # Next stop: adding the first child (the parent version of the welcome step).
    return redirect(url_for("add_child"))


# ============================================================
# The welcome step (milestone 4, step 7)
#   /welcome                       sends each person to the right place
#   /students/<id>/welcome         a student's three questions (first time, or changing the answers later)
#   /children/new                  a parent adds a child: name, graduation year, and that child's answers
# The child's id is always in the address (Budom's decision), and every page checks can_act_for first.
# ============================================================

# The answers offered for each question. The keys are the short codes stored in the database
# (they match the CHECK rules on student_intake). The values are the labels people see.
FORMAT_CHOICES = {"online": "Online", "in_person": "In person", "either": "Either is fine"}
GOAL_CHOICES = {
    "test_prep": "Test prep (SAT, ACT, and similar)",
    "class_help": "Help with a class",
    "getting_ahead": "Getting ahead",
    "other": "Something else",
}

# A parent can have at most this many active children, so nobody can create thousands of fake child accounts.
MAX_CHILDREN = 10

SUBJECTS_MISSING_ERROR = "Pick at least one subject."
SUBJECTS_INVALID_ERROR = "Choose subjects from the list."
FORMAT_ERROR = "Choose online, in person, or either."
GOAL_ERROR = "Choose a main goal."
CHILD_LIMIT_ERROR = f"An account can have at most {MAX_CHILDREN} children. Contact HSA to add more."


def active_subjects():
    """The subjects offered as checkboxes: active ones only, A to Z."""
    return db.query("SELECT id, name FROM subjects WHERE status = 'active' ORDER BY name")


def read_intake_fields(form, subjects):
    """Read and check the three welcome questions. Returns (values, errors).

    values["subjects"] is a list of subject ids, in the same A to Z order as the checkboxes.
    Every id must be one of the active subjects on offer: an edited form cannot slip in a retired
    subject, a made-up id, or text.
    """
    offered_ids = [row["id"] for row in subjects]
    picked = set()
    invalid = False
    # getlist returns every value sent for "subjects" (one per ticked checkbox).
    for text in form.getlist("subjects"):
        try:
            subject_id = int(text.strip())
        except ValueError:
            invalid = True
            continue
        if subject_id in offered_ids:
            picked.add(subject_id)
        else:
            invalid = True

    values = {
        "subjects": [subject_id for subject_id in offered_ids if subject_id in picked],
        "format": form.get("format", ""),
        "goal": form.get("goal", ""),
    }

    errors = {}
    if invalid:
        errors["subjects"] = [SUBJECTS_INVALID_ERROR]
    elif not values["subjects"]:
        errors["subjects"] = [SUBJECTS_MISSING_ERROR]
    if values["format"] not in FORMAT_CHOICES:
        errors["format"] = [FORMAT_ERROR]
    if values["goal"] not in GOAL_CHOICES:
        errors["goal"] = [GOAL_ERROR]
    return values, errors


def save_intake(con, student_id, values):
    """Save one student's answers inside an open transaction (con), creating or updating them.

    Unpicked subjects are marked 'removed' and re-picked ones become 'active' again: rows are never deleted.
    """
    # "Upsert": insert the answers, or if this student already has a row, update it instead.
    # excluded.goal means "the goal from the row that was just attempted".
    con.execute(
        """
        INSERT INTO student_intake (student_id, format_preference, goal) VALUES (?, ?, ?)
        ON CONFLICT (student_id) DO UPDATE SET format_preference = excluded.format_preference, goal = excluded.goal
        """,
        (student_id, values["format"], values["goal"]),
    )

    # The subjects this student has picked at any time, with their current status.
    existing = {
        row["subject_id"]: row["status"]
        for row in con.execute(
            "SELECT subject_id, status FROM student_intake_subjects WHERE student_id = ?", (student_id,)
        ).fetchall()
    }
    picked = set(values["subjects"])

    for subject_id in picked:
        if subject_id not in existing:
            con.execute("INSERT INTO student_intake_subjects (student_id, subject_id) VALUES (?, ?)", (student_id, subject_id))
        elif existing[subject_id] == "removed":
            con.execute(
                "UPDATE student_intake_subjects SET status = 'active' WHERE student_id = ? AND subject_id = ?",
                (student_id, subject_id),
            )

    for subject_id, status in existing.items():
        if subject_id not in picked and status == "active":
            con.execute(
                "UPDATE student_intake_subjects SET status = 'removed' WHERE student_id = ? AND subject_id = ?",
                (student_id, subject_id),
            )


def current_intake(student_id):
    """A student's saved answers in the same shape read_intake_fields returns, or empty answers if none yet."""
    row = db.query("SELECT format_preference, goal FROM student_intake WHERE student_id = ?", (student_id,), one=True)
    if row is None:
        return {"subjects": [], "format": "", "goal": ""}
    subjects = db.query(
        "SELECT subject_id FROM student_intake_subjects WHERE student_id = ? AND status = 'active'", (student_id,)
    )
    return {
        "subjects": [r["subject_id"] for r in subjects],
        "format": row["format_preference"],
        "goal": row["goal"],
    }


def tutor_search_for(values):
    """The Find a tutor address filtered to match the answers: the first picked subject, plus the format.

    The directory filters by one subject at a time. "Either" means no format filter.
    """
    args = {}
    if values["subjects"]:
        args["subject"] = values["subjects"][0]
    if values["format"] in FORMAT_FILTERS:
        args["format"] = values["format"]
    return url_for("tutors", **args)


@app.route("/welcome")
@login_required
def welcome():
    # Students answer for themselves. Parents add a child. Tutors and admins have no welcome step.
    if g.user["role"] == "student":
        return redirect(url_for("student_welcome", student_id=g.user["id"]))
    if g.user["role"] == "parent":
        return redirect(url_for("add_child"))
    return redirect(url_for("account"))


@app.route("/students/<int:student_id>/welcome", methods=["GET", "POST"])
@login_required
def student_welcome(student_id):
    # The same 404 for "no such student" and "not allowed", so changing the number in the address reveals nothing.
    if not can_act_for(student_id):
        abort(404)

    # The answers belong to a student profile (made at sign-up). No profile: nothing to attach them to.
    student = db.query(
        """
        SELECT users.id, users.first_name FROM users
        JOIN student_profiles ON student_profiles.user_id = users.id
        WHERE users.id = ?
        """,
        (student_id,),
        one=True,
    )
    if student is None:
        abort(404)

    # True when a student answers for themselves; False when a parent (or admin) answers for them.
    is_self = g.user["id"] == student_id
    subjects = active_subjects()

    if request.method == "GET":
        return render_template(
            "welcome.html", student=student, is_self=is_self, subjects=subjects,
            values=current_intake(student_id), errors={},
            format_choices=FORMAT_CHOICES, goal_choices=GOAL_CHOICES,
        )

    values, errors = read_intake_fields(request.form, subjects)
    if errors:
        return render_template(
            "welcome.html", student=student, is_self=is_self, subjects=subjects,
            values=values, errors=errors,
            format_choices=FORMAT_CHOICES, goal_choices=GOAL_CHOICES,
        ), 400

    with db.transaction() as con:
        save_intake(con, student_id, values)

    # A student goes straight to matching tutors. A parent goes back to the account page.
    if is_self:
        return redirect(tutor_search_for(values))
    flash(f"Saved the answers for {student['first_name']}.")
    return redirect(url_for("account"))


def active_child_count(parent_id):
    """How many children this parent is actively linked to (the MAX_CHILDREN cap counts these)."""
    return db.query(
        "SELECT count(*) AS n FROM parent_students WHERE parent_id = ? AND status = 'active'", (parent_id,), one=True
    )["n"]


def can_add_child(user):
    """True if this logged-in user is a parent who is still under the MAX_CHILDREN cap (decides the Add a child links)."""
    return user["role"] == "parent" and active_child_count(user["id"]) < MAX_CHILDREN


@app.route("/children/new", methods=["GET", "POST"])
@role_required("parent")
def add_child():
    subjects = active_subjects()
    years = graduation_years(boston_year())
    at_limit = active_child_count(g.user["id"]) >= MAX_CHILDREN

    def show(values, errors, status=200):
        return render_template(
            "child_new.html", values=values, errors=errors, years=years, subjects=subjects,
            format_choices=FORMAT_CHOICES, goal_choices=GOAL_CHOICES, at_limit=at_limit,
            limit_message=CHILD_LIMIT_ERROR,
        ), status

    if request.method == "GET":
        # Pre-fill the last name with the parent's (Budom's decision). It can be changed.
        parent = db.query("SELECT last_name FROM users WHERE id = ?", (g.user["id"],), one=True)
        return show({"last_name": parent["last_name"], "subjects": [], "format": "", "goal": ""}, {})

    if at_limit:
        return show({"subjects": [], "format": "", "goal": ""}, {"limit": [CHILD_LIMIT_ERROR]}, 400)

    # The child's name and graduation year, checked with the same rules as sign-up.
    child = {
        "first_name": request.form.get("first_name", "").strip(),
        "last_name": request.form.get("last_name", "").strip(),
    }
    errors = {}
    for field, label in [("first_name", "First name"), ("last_name", "Last name")]:
        problem = name_problem(child[field], label)
        if problem:
            errors[field] = [problem]

    year_text = request.form.get("graduation_year", "").strip()
    try:
        graduation_year = int(year_text)
    except ValueError:
        graduation_year = None
    if graduation_year not in years:
        errors["graduation_year"] = [GRADUATION_YEAR_ERROR]

    # The child's three welcome answers.
    intake, intake_errors = read_intake_fields(request.form, subjects)
    errors.update(intake_errors)

    values = {**child, **intake, "graduation_year": year_text}
    if errors:
        return show(values, errors, 400)

    # Everything for the child in ONE transaction: the account (no email or password), the link to this
    # parent, the profile, and the answers. If any part fails, no half-made child is left behind.
    with db.transaction() as con:
        child_id = con.execute(
            "INSERT INTO users (role, first_name, last_name) VALUES ('student', ?, ?)",
            (child["first_name"], child["last_name"]),
        ).lastrowid
        con.execute("INSERT INTO parent_students (parent_id, student_id) VALUES (?, ?)", (g.user["id"], child_id))
        con.execute("INSERT INTO student_profiles (user_id, graduation_year) VALUES (?, ?)", (child_id, graduation_year))
        save_intake(con, child_id, intake)

    flash(f"Added {child['first_name']}.")

    # Two buttons share this form: "Save and add another child" and "Save and finish".
    if request.form.get("next_step") == "add_another":
        return redirect(url_for("add_child"))
    return redirect(url_for("account"))


# Logout only accepts POST (a button in a small form), never a plain link. A link could be triggered by
# a hidden image on another website and log people out without them clicking anything.
# Being a POST also means CSRFProtect checks its token.
@app.route("/logout", methods=["POST"])
def logout():
    # Throw away everything in the login cookie.
    session.clear()
    return redirect(url_for("index"))


# ============================================================
# Booking (milestone 5, Marcus's decisions)
#   /book/slot/<slot_id>                           who is this session for? (skipped for a student, or a parent with one child)
#   /students/<student_id>/book/<slot_id>          the booking form: length, package, online or in person
#   /students/<student_id>/sessions/<session_id>   one session's details (the confirmation page after booking)
# The student id is always in the address, and every page checks can_act_for first (404 if not allowed).
# The database checks everything again when the session is saved (who booked, open slots, hours, double booking).
# ============================================================

# A session must be booked at least this many hours ahead, so the tutor can see it and prepare.
BOOKING_NOTICE_HOURS = 12

# A student or parent can cancel (and get the minutes back) until this many hours before the start.
# After that, the Cancel button is gone and they contact HSA; an admin can still cancel (Marcus's decision).
CANCEL_CUTOFF_HOURS = 24

# The lengths a family can book, in minutes: one slot, or two back-to-back slots.
BOOKING_LENGTHS = (60, 120)

# Location for in-person sessions: the same limits as the database (1 to 200 characters).
MAX_LOCATION_LENGTH = 200

SLOT_GONE_ERROR = "That time is no longer open. Pick another time on the tutor's page."
NO_PACKAGE_ERROR = (
    "None of {name}'s packages cover this tutor with enough hours left. "
    "Buy more hours from HSA, then book again."
)
LENGTH_ERROR = "Choose one of the lengths offered."
PACKAGE_ERROR = "Choose one of the packages offered."
PACKAGE_TOO_SMALL_ERROR = "That package does not have enough hours left for this length."
FORMAT_ERROR_BOOKING = "Choose online or in person."
LOCATION_MISSING_ERROR = "Enter where to meet for an in-person session."
BOOKING_RACE_ERROR = "Someone just took that time, or the hours ran out. Nothing was booked. Pick again."
CANCEL_TOO_LATE_ERROR = (
    f"This session starts in less than {CANCEL_CUTOFF_HOURS} hours, so it can't be cancelled here. Contact HSA."
)
CANCEL_NOT_UPCOMING_ERROR = "This session is not upcoming, so there is nothing to cancel."

# The tutor's public name, the same rule as the profile page: the display name, or first name and last initial.
PUBLIC_NAME_SQL = "COALESCE(tutor_profiles.display_name, users.first_name || ' ' || substr(users.last_name, 1, 1))"


def minutes_label(minutes):
    """120 -> "2 hours", 60 -> "1 hour", 90 -> "1 hour 30 minutes", 45 -> "45 minutes"."""
    hours, extra = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if extra or not hours:
        parts.append(f"{extra} minute" + ("s" if extra != 1 else ""))
    return " ".join(parts)


# Lets templates write {{ session.minutes | minutes_label }}.
app.add_template_filter(minutes_label, "minutes_label")


def bookable_slot(slot_id):
    """The slot with its tutor's public details, or None if it cannot be booked right now.

    Bookable means: the slot exists and is open, it starts at least BOOKING_NOTICE_HOURS from now and within the
    AVAILABILITY_DAYS the profile page shows, and its tutor passes the same public rules as the profile page
    (active, approved, searchable), so a hidden tutor cannot be booked by guessing a slot number.
    """
    if type(slot_id) is not int or not 1 <= slot_id <= SQLITE_MAX_INTEGER:
        return None
    now = utc_now()
    earliest = (now + timedelta(hours=BOOKING_NOTICE_HOURS)).strftime(UTC_FORMAT)
    latest = (now + timedelta(days=AVAILABILITY_DAYS)).strftime(UTC_FORMAT)
    conditions = " AND ".join(PUBLIC_TUTOR_CONDITIONS)
    return db.query(
        f"""
        SELECT availability_slots.id, availability_slots.tutor_id, availability_slots.start_at, availability_slots.end_at,
               {PUBLIC_NAME_SQL} AS tutor_name,
               tutor_profiles.offers_online, tutor_profiles.offers_in_person
        FROM availability_slots
        JOIN users ON users.id = availability_slots.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = users.id
        WHERE availability_slots.id = ? AND availability_slots.status = 'open'
          AND availability_slots.start_at >= ? AND availability_slots.start_at < ?
          AND {conditions}
        """,
        (slot_id, earliest, latest),
        one=True,
    )


def booking_lengths(slot):
    """The lengths that fit: 1 hour always, 2 hours only when the tutor's very next hour is open too."""
    lengths = [BOOKING_LENGTHS[0]]
    next_hour = db.query(
        "SELECT 1 FROM availability_slots WHERE tutor_id = ? AND start_at = ? AND status = 'open'",
        (slot["tutor_id"], slot["end_at"]),
        one=True,
    )
    if next_hour:
        lengths.append(BOOKING_LENGTHS[1])
    return lengths


def usable_purchases(student_id, tutor_id, minutes_needed):
    """The student's packages that can pay for this tutor: active, assigned to the tutor, with enough minutes left.

    Oldest first (Marcus's decision), so the first one offered gets used up first. Minutes left is always
    worked out as purchased + adjusted - used, the same way the database's balance rule does.
    """
    return db.query(
        """
        SELECT purchases.id, packages.name AS package_name,
               purchases.minutes_purchased + purchases.minutes_adjusted - purchases.minutes_used AS minutes_left
        FROM purchases
        JOIN packages ON packages.id = purchases.package_id
        JOIN package_tutors ON package_tutors.package_id = purchases.package_id
        WHERE purchases.student_id = ? AND purchases.status = 'active'
          AND package_tutors.tutor_id = ? AND package_tutors.status = 'active'
          AND purchases.minutes_purchased + purchases.minutes_adjusted - purchases.minutes_used >= ?
        ORDER BY purchases.purchased_at, purchases.id
        """,
        (student_id, tutor_id, minutes_needed),
    )


def location_problem(location):
    """A friendly message if an in-person location cannot be saved, or None if it is fine."""
    if not location:
        return LOCATION_MISSING_ERROR
    if len(location) > MAX_LOCATION_LENGTH:
        return f"Keep the location under {MAX_LOCATION_LENGTH} characters."
    if has_hidden_characters(location):
        return "The location can't contain tabs, line breaks, or other hidden characters."
    # A location starting with = + or @ could run as a formula when an admin opens a spreadsheet export.
    if location[0] in "=+@":
        return "The location can't start with =, +, or @."
    return None


def bookable_student(student_id):
    """The student's name if the logged-in person may book for them right now, otherwise None.

    can_act_for covers who (the student, a linked parent, or an admin). The student must also be active,
    because the database only books sessions for active students.
    """
    if not can_act_for(student_id):
        return None
    return db.query(
        "SELECT id, first_name, last_name FROM users WHERE id = ? AND role = 'student' AND status = 'active'",
        (student_id,),
        one=True,
    )


@app.route("/book/slot/<int:slot_id>")
@login_required
def choose_student(slot_id):
    slot = bookable_slot(slot_id)
    if slot is None:
        return render_template("slot_gone.html", message=SLOT_GONE_ERROR), 404

    role = g.user["role"]
    if role == "student":
        return redirect(url_for("book_session", student_id=g.user["id"], slot_id=slot_id))

    if role == "parent":
        # The parent's children they can book for: active links, active students, oldest link first.
        rows = db.query(
            """
            SELECT users.id, users.first_name, users.last_name FROM parent_students
            JOIN users ON users.id = parent_students.student_id
            WHERE parent_students.parent_id = ? AND parent_students.status = 'active' AND users.status = 'active'
            ORDER BY parent_students.created_at, users.id
            """,
            (g.user["id"],),
        )
        children = [row for row in rows if can_act_for(row["id"])]
        # Marcus's decision: one child skips the question.
        if len(children) == 1:
            return redirect(url_for("book_session", student_id=children[0]["id"], slot_id=slot_id))
        return render_template("choose_student.html", slot=slot, children=children)

    # Tutors do not book sessions. Admins book from a student's own booking address (a student picker comes in
    # milestone 8 with the admin pages).
    abort(403)


@app.route("/students/<int:student_id>/book/<int:slot_id>", methods=["GET", "POST"])
@login_required
def book_session(student_id, slot_id):
    # Who first: anyone not allowed gets the same 404 as a student who does not exist.
    student = bookable_student(student_id)
    if student is None:
        abort(404)

    slot = bookable_slot(slot_id)
    if slot is None:
        return render_template("slot_gone.html", message=SLOT_GONE_ERROR), 404

    lengths = booking_lengths(slot)
    # Packages are listed if they can pay for at least the shortest length. The chosen length is checked on submit.
    purchases = usable_purchases(student_id, slot["tutor_id"], min(lengths))
    formats = [code for code, offered in (("online", slot["offers_online"]), ("in_person", slot["offers_in_person"])) if offered]

    def show(values, errors, status=200):
        return render_template(
            "book.html", student=student, slot=slot, lengths=lengths, purchases=purchases, formats=formats,
            values=values, errors=errors, no_package=NO_PACKAGE_ERROR.format(name=student["first_name"]),
        ), status

    if request.method == "GET":
        # Defaults: 1 hour, the oldest package, and the first format the tutor offers.
        return show({
            "minutes": str(lengths[0]),
            "purchase_id": str(purchases[0]["id"]) if purchases else "",
            "type": formats[0] if formats else "",
            "location": "",
        }, {})

    values = {
        "minutes": request.form.get("minutes", ""),
        "purchase_id": request.form.get("purchase_id", ""),
        "type": request.form.get("type", ""),
        "location": request.form.get("location", "").strip(),
    }
    errors = {}

    # Every choice must be one of the options this page offered. Numbers arrive as text, so they are compared as text.
    minutes = next((length for length in lengths if str(length) == values["minutes"]), None)
    if minutes is None:
        errors["minutes"] = [LENGTH_ERROR]
    purchase = next((row for row in purchases if str(row["id"]) == values["purchase_id"]), None)
    if purchase is None:
        errors["purchase_id"] = [PACKAGE_ERROR]
    elif minutes is not None and purchase["minutes_left"] < minutes:
        errors["purchase_id"] = [PACKAGE_TOO_SMALL_ERROR]
    if values["type"] not in formats:
        errors["type"] = [FORMAT_ERROR_BOOKING]
    location = None
    if values["type"] == "in_person":
        problem = location_problem(values["location"])
        if problem:
            errors["location"] = [problem]
        else:
            location = values["location"]
    if errors:
        return show(values, errors, 400)

    end_at = (datetime.strptime(slot["start_at"], UTC_FORMAT) + timedelta(minutes=minutes)).strftime(UTC_FORMAT)
    try:
        with db.transaction() as con:
            session_id = con.execute(
                """
                INSERT INTO sessions (tutor_id, student_id, purchase_id, booked_by, start_at, minutes, end_at, type, location)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (slot["tutor_id"], student_id, purchase["id"], g.user["id"], slot["start_at"], minutes, end_at,
                 values["type"], location),
            ).lastrowid
    except sqlite3.IntegrityError:
        # The database refused: usually someone took the time a moment ago, or the hours were used elsewhere.
        # Nothing was saved (the transaction was undone).
        return show(values, {"form": [BOOKING_RACE_ERROR]}, 409)

    flash("Booked.")
    return redirect(url_for("session_detail", student_id=student_id, session_id=session_id))


@app.route("/students/<int:student_id>/sessions/<int:session_id>")
@login_required
def session_detail(student_id, session_id):
    # can_act_for first. The session must also belong to THIS student, so changing either number in the
    # address can never show someone else's session.
    if not can_act_for(student_id) or session_id > SQLITE_MAX_INTEGER:
        abort(404)
    booked = db.query(
        f"""
        SELECT sessions.id, sessions.start_at, sessions.end_at, sessions.minutes, sessions.type, sessions.location,
               sessions.meeting_link, sessions.status, {PUBLIC_NAME_SQL} AS tutor_name, sessions.tutor_id,
               packages.name AS package_name,
               purchases.minutes_purchased + purchases.minutes_adjusted - purchases.minutes_used AS minutes_left,
               booker.first_name AS booked_by_first, booker.last_name AS booked_by_last,
               students.first_name AS student_first, students.last_name AS student_last
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        JOIN purchases ON purchases.id = sessions.purchase_id
        JOIN packages ON packages.id = purchases.package_id
        JOIN users AS booker ON booker.id = sessions.booked_by
        JOIN users AS students ON students.id = sessions.student_id
        WHERE sessions.id = ? AND sessions.student_id = ?
        """,
        (session_id, student_id),
        one=True,
    )
    if booked is None:
        abort(404)
    # The status in words. A session stored as 'upcoming' that has already ended reads "Ended" (the same label
    # as the dashboard's Past list), so the page never calls a finished session upcoming.
    status_label = booked["status"].capitalize()
    if booked["status"] == "upcoming" and booked["end_at"] <= utc_now().strftime(UTC_FORMAT):
        status_label = PAST_LABELS["upcoming"]
    return render_template(
        "session.html", session_row=booked, student_id=student_id, status_label=status_label,
        can_cancel=cancel_allowed(booked), too_late=booked["status"] == "upcoming" and not cancel_allowed(booked),
        too_late_message=CANCEL_TOO_LATE_ERROR,
    )


def cancel_allowed(session_row):
    """True if the logged-in person may cancel this session right now (Marcus's decision).

    Only an upcoming session that has not started can be cancelled. A student or parent must cancel at least
    CANCEL_CUTOFF_HOURS before the start; an admin can cancel any time before it starts. (can_act_for was already
    checked by the page, and the database checks who cancelled again.)
    """
    if session_row["status"] != "upcoming":
        return False
    now = utc_now()
    if g.user["role"] == "admin":
        return session_row["start_at"] > now.strftime(UTC_FORMAT)
    return session_row["start_at"] >= (now + timedelta(hours=CANCEL_CUTOFF_HOURS)).strftime(UTC_FORMAT)


@app.route("/students/<int:student_id>/sessions")
@login_required
def student_sessions(student_id):
    # The milestone 5 upcoming list now lives on the dashboard (Marcus's decision, milestone 6). The old address
    # keeps working by sending people there, so saved links and bookmarks do not break.
    # can_act_for first, so a stranger gets the same 404 as before and never a redirect that hints the id exists.
    if not can_act_for(student_id):
        abort(404)
    return redirect(url_for("student_dashboard", student_id=student_id))


@app.route("/students/<int:student_id>/sessions/<int:session_id>/cancel", methods=["GET", "POST"])
@login_required
def cancel_session(student_id, session_id):
    if not can_act_for(student_id) or session_id > SQLITE_MAX_INTEGER:
        abort(404)
    # The session must belong to the student in the address.
    booked = db.query(
        f"""
        SELECT sessions.id, sessions.start_at, sessions.minutes, sessions.status, {PUBLIC_NAME_SQL} AS tutor_name
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        WHERE sessions.id = ? AND sessions.student_id = ?
        """,
        (session_id, student_id),
        one=True,
    )
    if booked is None:
        abort(404)

    allowed = cancel_allowed(booked)
    error = None
    if not allowed:
        error = CANCEL_NOT_UPCOMING_ERROR if booked["status"] != "upcoming" else CANCEL_TOO_LATE_ERROR

    def show(message, status=200):
        return render_template(
            "unlink_confirm.html",
            heading=f"Cancel the session with {booked['tutor_name']}?",
            explanation=(
                f"{boston_time(booked['start_at'])} (Boston time), {minutes_label(booked['minutes'])}. "
                f"The {minutes_label(booked['minutes'])} go back to the package, and the time opens up for others."
            ),
            allowed=allowed, error=message, button="Cancel session",
            action=url_for("cancel_session", student_id=student_id, session_id=session_id),
        ), status

    if request.method == "GET":
        return show(error)
    if not allowed:
        # Checked again on submit: the confirm page may have been open past the 24-hour line.
        return show(error, 400)

    # A family member is labeled 'student' (the family side); an admin is labeled 'admin'.
    # cancelled_by_user says exactly which account it was. "AND status = 'upcoming'" means a double click
    # (or two people at once) cancels only once: the second update changes no rows.
    label = "admin" if g.user["role"] == "admin" else "student"
    with db.transaction() as con:
        changed = con.execute(
            """
            UPDATE sessions SET status = 'cancelled', cancelled_by = ?, cancelled_by_user = ?, cancelled_at = ?
            WHERE id = ? AND student_id = ? AND status = 'upcoming'
            """,
            (label, g.user["id"], utc_now().strftime(UTC_FORMAT), session_id, student_id),
        ).rowcount
    if changed != 1:
        allowed = False
        return show(CANCEL_NOT_UPCOMING_ERROR, 400)

    flash("Cancelled. The minutes went back to the package.")
    # Back to the dashboard, where the upcoming list now lives (milestone 6).
    return redirect(url_for("student_dashboard", student_id=student_id))


# ============================================================
# Student dashboard (milestone 6, Marcus's decisions)
#   /dashboard                       a student goes to their own dashboard; a parent picks a child
#                                    (one child skips the question, like booking does)
#   /students/<id>/dashboard         upcoming sessions with a Join button, and hours left per package
# Every query here is limited to ONE student and the page asks can_act_for first, so changing the number in
# the address never shows someone else's sessions or packages.
# ============================================================

# The Join button appears this many minutes before a session starts and stays until the session ends.
JOIN_OPENS_MINUTES = 15

# How many past sessions, and how many cancelled ones, the dashboard shows (Marcus's decision: the last 20, newest
# first; paging can come later).
DASHBOARD_HISTORY_LIMIT = 20

# The label shown for each finished session. A session that ended but is still stored as 'upcoming' has not been
# marked yet (tutors mark sessions in milestone 7), so it reads "Ended" instead of claiming it was completed.
PAST_LABELS = {"completed": "Completed", "missed": "Missed", "upcoming": "Ended"}

# Who cancelled, in family-friendly words (Marcus's decision: the side, never which person).
# A parent's cancellation is stored as 'student' (the family side).
CANCELLED_BY_LABELS = {"student": "the family", "tutor": "the tutor", "admin": "HSA"}


def join_state(session_row, now):
    """What the dashboard shows in place of a Join button for one upcoming session.

    Returns one of:
      "in_person"  an in-person session: no link at all, the location is shown instead
      "no_link"    online, but the tutor has not added a meeting link yet (tutors add links in milestone 7)
      "open"       online, has a link, and now is inside the window: JOIN_OPENS_MINUTES before the start until the end
      "not_yet"    online, has a link, but the window has not opened yet
    The link itself is only put in the page for "open", so it is not handed out days ahead.
    """
    if session_row["type"] != "online":
        return "in_person"
    if not session_row["meeting_link"]:
        return "no_link"
    # Stored times are UTC text in one fixed format, so comparing the text compares the times.
    opens_at = (now + timedelta(minutes=JOIN_OPENS_MINUTES)).strftime(UTC_FORMAT)
    now_text = now.strftime(UTC_FORMAT)
    # Open when the start is at most 15 minutes away (start <= now + 15 min) and the session has not ended.
    if session_row["start_at"] <= opens_at and now_text < session_row["end_at"]:
        return "open"
    return "not_yet"


def family_children(parent_id):
    """A parent's children linked by an active link, oldest link first, for the dashboard chooser.

    Unlike booking, an inactive child (taking a break) is kept, so the family can still see past sessions and
    packages. A deactivated child drops out through can_act_for, which every child here must pass, so this list
    can never include a child the parent may not act for.
    """
    rows = db.query(
        """
        SELECT users.id, users.first_name, users.last_name FROM parent_students
        JOIN users ON users.id = parent_students.student_id
        WHERE parent_students.parent_id = ? AND parent_students.status = 'active'
        ORDER BY parent_students.created_at, users.id
        """,
        (parent_id,),
    )
    return [row for row in rows if can_act_for(row["id"])]


@app.route("/dashboard")
@login_required
def my_dashboard():
    role = g.user["role"]

    # A student only ever has one dashboard: their own.
    if role == "student":
        return redirect(url_for("student_dashboard", student_id=g.user["id"]))

    if role == "parent":
        children = family_children(g.user["id"])
        # Marcus's decision: a parent with one child skips the question.
        if len(children) == 1:
            return redirect(url_for("student_dashboard", student_id=children[0]["id"]))
        # Zero or several children: a short list (zero shows how to add or link a child).
        return render_template("choose_dashboard.html", children=children, can_add_child=can_add_child(g.user))

    # Tutors have their own schedule page instead (milestone 7).
    if role == "tutor":
        return redirect(url_for("tutor_home"))
    # Admins have no student dashboard of their own. The admin home lists every student, each with a link to
    # that student's dashboard (milestone 8).
    if role == "admin":
        return redirect(url_for("admin_home"))
    # Any role added later goes home until a page is chosen for it on purpose.
    return redirect(url_for("index"))


@app.route("/students/<int:student_id>/dashboard")
@login_required
def student_dashboard(student_id):
    # can_act_for first: the student themself, a linked parent, or an admin. Anyone else gets 404.
    if not can_act_for(student_id):
        abort(404)

    # Named columns only (never the email or password hash).
    student = db.query("SELECT id, first_name, last_name FROM users WHERE id = ?", (student_id,), one=True)

    # Read the clock once, so every part of the page agrees on "now".
    now = utc_now()

    # Upcoming: not cancelled and not finished yet, soonest first. A session that has started but not ended is
    # still here, so its Join button works for the whole session.
    rows = db.query(
        f"""
        SELECT sessions.id, sessions.start_at, sessions.end_at, sessions.minutes, sessions.type, sessions.location,
               sessions.meeting_link, sessions.tutor_id, {PUBLIC_NAME_SQL} AS tutor_name
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        WHERE sessions.student_id = ? AND sessions.status = 'upcoming' AND sessions.end_at > ?
        ORDER BY sessions.start_at, sessions.id
        """,
        (student_id, now.strftime(UTC_FORMAT)),
    )
    # dict(row) makes each row editable, so the Join state can be added. The meeting link is removed unless
    # the Join window is open, so the page never carries a link the button does not show.
    upcoming = []
    for row in rows:
        item = dict(row)
        item["join"] = join_state(row, now)
        if item["join"] != "open":
            item["meeting_link"] = None
        upcoming.append(item)

    # Past: completed, missed, or ended but not marked yet, newest first. "end_at <= now" keeps a session that is
    # still running in Upcoming instead. Cancelled sessions have their own list below.
    past = db.query(
        f"""
        SELECT sessions.id, sessions.start_at, sessions.minutes, sessions.status, {PUBLIC_NAME_SQL} AS tutor_name
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        WHERE sessions.student_id = ? AND sessions.status IN ('completed', 'missed', 'upcoming') AND sessions.end_at <= ?
        ORDER BY sessions.start_at DESC, sessions.id DESC
        LIMIT ?
        """,
        (student_id, now.strftime(UTC_FORMAT), DASHBOARD_HISTORY_LIMIT),
    )

    # Cancelled: newest session time first. Only the side that cancelled is selected (cancelled_by), never
    # cancelled_by_user, so the page cannot show which parent or person it was.
    cancelled = db.query(
        f"""
        SELECT sessions.id, sessions.start_at, sessions.minutes, sessions.cancelled_by, {PUBLIC_NAME_SQL} AS tutor_name
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        WHERE sessions.student_id = ? AND sessions.status = 'cancelled'
        ORDER BY sessions.start_at DESC, sessions.id DESC
        LIMIT ?
        """,
        (student_id, DASHBOARD_HISTORY_LIMIT),
    )

    # My tutors (Marcus's decisions): every tutor this student has a past or upcoming session with. Tutors whose
    # only sessions were cancelled are left out. One row per tutor (GROUP BY), the most recent session first.
    #   last_at   the newest session that has ended or is marked completed or missed (NULL if none). Counting
    #             marked sessions even before their end time means every tutor here has a last_at or a next_at,
    #             so the page always has a date to show.
    #   next_at   the soonest session still to come or running (NULL if none)
    #   bookable  1 when the tutor passes the same public rules as the directory and profile page
    #             (PUBLIC_TUTOR_CONDITIONS), so "Book again" only links to a profile that will open.
    bookable_sql = " AND ".join(PUBLIC_TUTOR_CONDITIONS)
    my_tutors = db.query(
        f"""
        SELECT sessions.tutor_id, {PUBLIC_NAME_SQL} AS tutor_name, tutor_profiles.headline,
               MAX(CASE WHEN sessions.end_at <= ? OR sessions.status IN ('completed', 'missed')
                        THEN sessions.start_at END) AS last_at,
               MIN(CASE WHEN sessions.status = 'upcoming' AND sessions.end_at > ? THEN sessions.start_at END) AS next_at,
               ({bookable_sql}) AS bookable
        FROM sessions
        JOIN users ON users.id = sessions.tutor_id
        JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
        WHERE sessions.student_id = ? AND sessions.status <> 'cancelled'
        GROUP BY sessions.tutor_id
        ORDER BY MAX(sessions.start_at) DESC, sessions.tutor_id
        LIMIT ?
        """,
        (now.strftime(UTC_FORMAT), now.strftime(UTC_FORMAT), student_id, DASHBOARD_HISTORY_LIMIT),
    )

    # Packages: active purchases only (Marcus's decision: revoked packages stay hidden). The total counts admin
    # corrections, so "hours left of total" always adds up. Oldest first, the same order booking picks from.
    packages = db.query(
        """
        SELECT purchases.id, packages.name, purchases.purchased_at,
               purchases.minutes_purchased + purchases.minutes_adjusted AS minutes_total,
               purchases.minutes_purchased + purchases.minutes_adjusted - purchases.minutes_used AS minutes_left
        FROM purchases
        JOIN packages ON packages.id = purchases.package_id
        WHERE purchases.student_id = ? AND purchases.status = 'active'
        ORDER BY purchases.purchased_at, purchases.id
        """,
        (student_id,),
    )
    # Packages with time left go first; used-up ones get a smaller list below (Marcus's decision).
    # "<= 0" also covers an admin correction that took away more than was left.
    with_hours = [row for row in packages if row["minutes_left"] > 0]
    used_up = [row for row in packages if row["minutes_left"] <= 0]

    return render_template(
        "dashboard.html", student=student, upcoming=upcoming, with_hours=with_hours, used_up=used_up,
        join_opens_minutes=JOIN_OPENS_MINUTES, past=past, cancelled=cancelled, past_labels=PAST_LABELS,
        cancelled_by_labels=CANCELLED_BY_LABELS, history_limit=DASHBOARD_HISTORY_LIMIT, my_tutors=my_tutors,
        # A parent also gets a row to switch between their children and to add one. family_children only ever lists
        # this parent's own children, so an admin or a student viewing the page gets an empty list and no row.
        family=family_children(g.user["id"]) if g.user["role"] == "parent" else [],
        can_add_child=can_add_child(g.user),
    )


# ============================================================
# Tutor view (milestone 7, Budom's decisions)
#   /tutor    the logged-in tutor's upcoming sessions and profile status
# Tutors only ever see their OWN sessions and slots: every query here is limited to tutor_id = the logged-in
# tutor, and any page about one session or slot checks it belongs to them (404 otherwise), so changing a
# number in the address never shows another tutor's data.
# ============================================================

# The profile status line at the top of the tutor's page, in plain words.
def tutor_profile_status(profile):
    """'public', 'hidden', or 'pending' (or 'rejected'), from the tutor's own profile row."""
    if profile["approval_status"] != "approved":
        return profile["approval_status"]
    return "public" if profile["searchable"] else "hidden"


@app.route("/tutor")
@role_required("tutor")
def tutor_home():
    tutor_id = g.user["id"]

    # The tutor's own profile settings, only the two columns the status line needs.
    profile = db.query(
        "SELECT approval_status, searchable FROM tutor_profiles WHERE user_id = ?", (tutor_id,), one=True
    )

    # Upcoming: this tutor's sessions that are not cancelled and not finished yet, soonest first. A running
    # session stays until it ends. Student names only (Budom's decision): no emails or phone numbers, since many
    # students are minors and messaging comes in milestone 9.
    upcoming = db.query(
        """
        SELECT sessions.id, sessions.start_at, sessions.minutes, sessions.type, sessions.location,
               sessions.meeting_link IS NOT NULL AS has_link,
               sessions.start_at >= ? AS can_cancel,
               students.first_name AS student_first, students.last_name AS student_last,
               sessions.student_id, students.status <> 'deactivated' AS can_message
        FROM sessions
        JOIN users AS students ON students.id = sessions.student_id
        WHERE sessions.tutor_id = ? AND sessions.status = 'upcoming' AND sessions.end_at > ?
        ORDER BY sessions.start_at, sessions.id
        """,
        # can_cancel uses the same cutoff as tutor_cancel_allowed, so the Cancel link only shows when it will work.
        (tutor_cancel_cutoff(), tutor_id, utc_now().strftime(UTC_FORMAT)),
    )

    # Both lists carry student_id and can_message for the Message link (milestone 9). can_message uses the same rule
    # as message_pairs: a deactivated student's thread cannot be opened, so no link is shown for them.

    # To mark: this tutor's sessions that have ended within the last MARK_WINDOW_DAYS days and are still
    # 'upcoming' (not marked yet). Oldest first, because those are the closest to leaving the list.
    # mark_window_start gives the same window mark_allowed uses, so the list and the save always agree.
    now_text = utc_now().strftime(UTC_FORMAT)
    to_mark = db.query(
        """
        SELECT sessions.id, sessions.start_at, sessions.minutes,
               students.first_name AS student_first, students.last_name AS student_last,
               sessions.student_id, students.status <> 'deactivated' AS can_message
        FROM sessions
        JOIN users AS students ON students.id = sessions.student_id
        WHERE sessions.tutor_id = ? AND sessions.status = 'upcoming' AND sessions.end_at <= ? AND sessions.end_at > ?
        ORDER BY sessions.end_at, sessions.id
        """,
        (tutor_id, now_text, mark_window_start()),
    )

    return render_template(
        "tutor_home.html",
        profile_status=tutor_profile_status(profile) if profile else "pending",
        upcoming=upcoming,
        to_mark=to_mark,
        mark_labels=MARK_LABELS,
        mark_window_days=MARK_WINDOW_DAYS,
    )


# ============================================================
# Meeting links (milestone 7, Budom's decisions)
#   /tutor/sessions/<id>/link    the tutor adds, changes, or removes the link for one of their own online sessions
# Allowed any time before the session ends, for upcoming online sessions only. The link is what makes the
# family's Join button work (milestone 6).
# ============================================================

# The database allows links up to 500 characters (sessions.meeting_link).
MAX_MEETING_LINK_LENGTH = 500

LINK_NOT_ALLOWED_ERROR = "Links can only be added to upcoming online sessions that have not ended."


def meeting_link_problem(link):
    """A friendly message if a meeting link cannot be saved, or None if it is fine. An empty link is fine
    (it removes the link), so the caller handles that case first.

    The database already insists on https:// and no spaces. This adds checks a browser cares about:
    a real host name, and no "name@" part before the host. In https://zoom.example.com@evil.example everything before
    the @ is just a user name, so a browser goes to evil.example: a common phishing trick.
    """
    if len(link) > MAX_MEETING_LINK_LENGTH:
        return f"Keep the link under {MAX_MEETING_LINK_LENGTH} characters."
    if has_hidden_characters(link) or " " in link:
        return "The link can't contain spaces, tabs, or line breaks."
    # A backslash is read differently by different browsers, so it is never allowed.
    if "\\" in link:
        return "The link can't contain a backslash."
    parts = urlsplit(link)
    # Lowercase https only, so the database's https:// check and this one always agree.
    if not link.startswith("https://") or parts.scheme != "https":
        return "The link must start with https://"
    if "@" in parts.netloc:
        return "The link can't contain @ before the site name."
    # hostname is the site name without any port, like zoom.example.com. It must exist and contain a dot.
    if not parts.hostname or "." not in parts.hostname:
        return "Enter a full meeting link, like https://meet.google.com/abc-defg-hij"
    return None


def own_tutor_session(session_id):
    """The logged-in tutor's own session with what the link, mark, and cancel pages need, or None if it is not theirs.

    tutor_id = the logged-in tutor is part of the lookup, so another tutor's session is never found (404).
    """
    if session_id > SQLITE_MAX_INTEGER:
        return None
    return db.query(
        """
        SELECT sessions.id, sessions.start_at, sessions.end_at, sessions.minutes, sessions.type, sessions.status,
               sessions.meeting_link, students.first_name AS student_first, students.last_name AS student_last
        FROM sessions
        JOIN users AS students ON students.id = sessions.student_id
        WHERE sessions.id = ? AND sessions.tutor_id = ?
        """,
        (session_id, g.user["id"]),
        one=True,
    )


def link_allowed(session_row):
    """True while a link can still be added: an upcoming online session that has not ended (Budom's decision)."""
    return (
        session_row["type"] == "online"
        and session_row["status"] == "upcoming"
        and session_row["end_at"] > utc_now().strftime(UTC_FORMAT)
    )


@app.route("/tutor/sessions/<int:session_id>/link", methods=["GET", "POST"])
@role_required("tutor")
def session_link(session_id):
    booked = own_tutor_session(session_id)
    if booked is None:
        abort(404)

    allowed = link_allowed(booked)

    def show(error=None, typed=None, status=200):
        # typed: what the tutor just typed, shown again after a mistake so it does not have to be retyped.
        return render_template(
            "tutor_link.html", session_row=booked, allowed=allowed, error=error,
            value=(booked["meeting_link"] or "") if typed is None else typed,
            not_allowed_message=LINK_NOT_ALLOWED_ERROR,
        ), status

    if request.method == "GET":
        return show()
    if not allowed:
        # Checked again on submit: the session may have ended (or been cancelled) while the form was open.
        return show(status=400)

    # .strip() removes spaces copied by accident at either end. An empty box removes the link.
    link = request.form.get("meeting_link", "").strip()
    if link:
        problem = meeting_link_problem(link)
        if problem:
            return show(problem, link, 400)

    # tutor_id, status, type, and end time are all checked again inside the UPDATE, so a session that changed a
    # moment ago is never updated. rowcount says whether it really happened.
    with db.transaction() as con:
        changed = con.execute(
            """
            UPDATE sessions SET meeting_link = ?
            WHERE id = ? AND tutor_id = ? AND status = 'upcoming' AND type = 'online' AND end_at > ?
            """,
            (link or None, session_id, g.user["id"], utc_now().strftime(UTC_FORMAT)),
        ).rowcount
    if changed != 1:
        allowed = False
        return show(status=400)

    flash("Link saved." if link else "Link removed.")
    return redirect(url_for("tutor_home"))


# ============================================================
# Marking sessions (milestone 7, Budom's decisions)
#   /tutor/sessions/<id>/mark/<outcome>    GET shows a confirm page, POST saves the mark
# A tutor marks their own session Completed or Missed after it ends, within MARK_WINDOW_DAYS days.
# A mark is final for the tutor; an admin fixes a wrong one (milestone 8).
# A Missed session keeps its hours: marking never gives minutes back (decision 4).
# The database adds two guards of its own (schema.sql): only an 'upcoming' session can be marked, and a
# marked session can never be cancelled. The time rules live here, because the app's clock (utc_now) is the
# one tests can set.
# ============================================================

# How long after a session ends the tutor can still mark it (Budom's decision).
MARK_WINDOW_DAYS = 7

# The two marks a tutor can choose, as stored in sessions.status and as shown on the page.
# Any other word in the address is a 404, so the address can never set another status (like 'cancelled').
MARK_LABELS = {"completed": "Completed", "missed": "Missed"}

MARK_NOT_ALLOWED_ERROR = (
    f"Only sessions that ended in the last {MARK_WINDOW_DAYS} days and are not marked yet can be marked here. "
    "Contact HSA to fix an older session or a wrong mark."
)


def mark_window_start():
    """The oldest end time that can still be marked, as UTC text: a session must end AFTER this moment."""
    return (utc_now() - timedelta(days=MARK_WINDOW_DAYS)).strftime(UTC_FORMAT)


def mark_allowed(session_row):
    """True while the tutor can mark this session: still 'upcoming' (never marked or cancelled),
    already ended, and ended less than MARK_WINDOW_DAYS days ago."""
    return (
        session_row["status"] == "upcoming"
        and session_row["end_at"] <= utc_now().strftime(UTC_FORMAT)
        and session_row["end_at"] > mark_window_start()
    )


@app.route("/tutor/sessions/<int:session_id>/mark/<outcome>", methods=["GET", "POST"])
@role_required("tutor")
def mark_session(session_id, outcome):
    # An unknown outcome and another tutor's session both get the same plain 404.
    if outcome not in MARK_LABELS:
        abort(404)
    # The shared lookup for the tutor's own session: tutor_id = the logged-in tutor is part of it.
    booked = own_tutor_session(session_id)
    if booked is None:
        abort(404)

    allowed = mark_allowed(booked)

    def show(status=200):
        return render_template(
            "tutor_mark.html", session_row=booked, allowed=allowed, outcome=outcome,
            label=MARK_LABELS[outcome], not_allowed_message=MARK_NOT_ALLOWED_ERROR,
        ), status

    if request.method == "GET":
        return show()
    if not allowed:
        # Checked again on submit: the session may have been marked, cancelled, or left the window meanwhile.
        return show(400)

    # Every rule is repeated inside the UPDATE (own session, still upcoming, ended, inside the window), so a
    # double click or a second open tab can never mark the same session twice. rowcount says if it happened.
    with db.transaction() as con:
        changed = con.execute(
            """
            UPDATE sessions SET status = ?
            WHERE id = ? AND tutor_id = ? AND status = 'upcoming' AND end_at <= ? AND end_at > ?
            """,
            (outcome, session_id, g.user["id"], utc_now().strftime(UTC_FORMAT), mark_window_start()),
        ).rowcount
    if changed != 1:
        allowed = False
        return show(400)

    flash(f"Marked {MARK_LABELS[outcome]}.")
    return redirect(url_for("tutor_home"))


# ============================================================
# Tutor cancelling (milestone 7, Budom's decisions)
#   /tutor/sessions/<id>/cancel    GET shows a confirm page, POST cancels
# A tutor can cancel their own upcoming session up to TUTOR_CANCEL_CUTOFF_HOURS before it starts. The minutes go
# back to the family's package (the sessions_after_cancel trigger does that), the session is labeled 'tutor', and
# the freed hour is taken off the tutor's calendar instead of reopening, so no other family books a time the tutor
# just said they cannot do. The tutor can add the hour back when managing open times (step 4).
# No reason is asked for: families see "Cancelled by the tutor" (milestone 6), and messaging comes in milestone 9.
# ============================================================

# Budom's decision 5: the same 24-hour line families have. Kept as its own number so either side can change alone.
TUTOR_CANCEL_CUTOFF_HOURS = 24

TUTOR_CANCEL_TOO_LATE_ERROR = (
    f"This session starts in less than {TUTOR_CANCEL_CUTOFF_HOURS} hours, so it can't be cancelled here. Contact HSA."
)


def tutor_cancel_cutoff():
    """The earliest start time a tutor can still cancel, as UTC text: TUTOR_CANCEL_CUTOFF_HOURS from now."""
    return (utc_now() + timedelta(hours=TUTOR_CANCEL_CUTOFF_HOURS)).strftime(UTC_FORMAT)


def tutor_cancel_allowed(session_row):
    """True while the tutor can cancel: still upcoming and starting at least TUTOR_CANCEL_CUTOFF_HOURS from now."""
    return session_row["status"] == "upcoming" and session_row["start_at"] >= tutor_cancel_cutoff()


@app.route("/tutor/sessions/<int:session_id>/cancel", methods=["GET", "POST"])
@role_required("tutor")
def tutor_cancel_session(session_id):
    booked = own_tutor_session(session_id)
    if booked is None:
        abort(404)

    allowed = tutor_cancel_allowed(booked)
    error = None
    if not allowed:
        error = CANCEL_NOT_UPCOMING_ERROR if booked["status"] != "upcoming" else TUTOR_CANCEL_TOO_LATE_ERROR

    def show(message, status=200):
        # The same confirm page families and parents use; only the words differ.
        length = minutes_label(booked["minutes"])
        return render_template(
            "unlink_confirm.html",
            heading=f"Cancel the session with {booked['student_first']} {booked['student_last']}?",
            explanation=(
                f"{boston_time(booked['start_at'])} (Boston time), {length}. "
                f"The {length} go back to the family's package, and this time comes off the calendar."
            ),
            allowed=allowed, error=message, button="Cancel session",
            action=url_for("tutor_cancel_session", session_id=session_id),
        ), status

    if request.method == "GET":
        return show(error)
    if not allowed:
        # Checked again on submit: the confirm page may have been open past the 24-hour line.
        return show(error, 400)

    # Every rule is repeated inside the UPDATE (own session, still upcoming, 24 hours away), so a double click,
    # a second tab, or a page left open past the line never cancels. The database also checks that the account
    # cancelling as 'tutor' is this session's tutor (sessions_who_can_cancel).
    with db.transaction() as con:
        changed = con.execute(
            """
            UPDATE sessions SET status = 'cancelled', cancelled_by = 'tutor', cancelled_by_user = ?, cancelled_at = ?
            WHERE id = ? AND tutor_id = ? AND status = 'upcoming' AND start_at >= ?
            """,
            (g.user["id"], utc_now().strftime(UTC_FORMAT), session_id, g.user["id"], tutor_cancel_cutoff()),
        ).rowcount
        if changed == 1:
            # The cancel trigger just reopened this session's hours. Take them off the calendar instead.
            # Only 'open' hours that overlap this session: a slot still covered by another live session stays booked.
            con.execute(
                """
                UPDATE availability_slots SET status = 'removed'
                WHERE tutor_id = ? AND status = 'open' AND start_at < ? AND end_at > ?
                """,
                (g.user["id"], booked["end_at"], booked["start_at"]),
            )
    if changed != 1:
        allowed = False
        latest = own_tutor_session(session_id)
        return show(CANCEL_NOT_UPCOMING_ERROR if latest["status"] != "upcoming" else TUTOR_CANCEL_TOO_LATE_ERROR, 400)

    flash("Cancelled. The hours went back to the family, and the time came off the calendar.")
    return redirect(url_for("tutor_home"))


# ============================================================
# Open times (milestone 7, Budom's decisions 6 and 7)
#   /tutor/times           the next OPEN_TIMES_DAYS days in Boston time, each linking to its own page
#   /tutor/times/<date>    one day as one-hour boxes: checked means open. One Save adds and removes.
# Open hours can be removed any time; booked hours are locked (cancel the session instead); hours that have
# already started are hidden. Each hour is one availability_slots row, stored in UTC.
# ============================================================

# How far ahead a tutor can add open times: today plus the next 27 days, in Boston time (Budom's decision 6).
OPEN_TIMES_DAYS = 28

# The Boston start times that get a box: 7 AM up to 10 PM (the last hour ends at 11 PM). Budom's decision.
# These hours exist exactly once on every day, including the two daylight-saving change days
# (the skipped or repeated hour is always between 1 and 3 AM).
OPEN_TIME_HOURS = range(7, 23)

OPEN_TIMES_NO_PROFILE_ERROR = "Open times can be added once HSA has set up a tutor profile. Contact HSA."
OPEN_TIMES_BAD_FORM_ERROR = "Something in the form was not recognized, so nothing was saved. Try again."


def boston_today():
    """Today's date in Boston (not UTC: at 9 PM in Boston it is already tomorrow in UTC)."""
    return utc_now().astimezone(BOSTON).date()


def open_times_days():
    """The dates a tutor can manage, today first."""
    today = boston_today()
    return [today + timedelta(days=offset) for offset in range(OPEN_TIMES_DAYS)]


def hour_start_utc(day, hour):
    """The stored UTC text for `hour`:00 Boston time on `day`. ZoneInfo picks the right offset for that date."""
    return datetime(day.year, day.month, day.day, hour, tzinfo=BOSTON).astimezone(timezone.utc).strftime(UTC_FORMAT)


def hour_label(hour):
    """7 -> '7:00 AM', 16 -> '4:00 PM'. lstrip("0") turns "04" into "4" (avoids %-I, which only works on a Mac)."""
    return datetime(2000, 1, 1, hour).strftime("%I:00 %p").lstrip("0")


def tutor_has_profile(tutor_id):
    """True if HSA has created this tutor's profile row. Slots belong to a profile, so none can exist without it."""
    return db.query("SELECT 1 FROM tutor_profiles WHERE user_id = ?", (tutor_id,), one=True) is not None


def day_boxes(tutor_id, day):
    """The day's boxes that have not started yet, in order. Each is a dict:
    hour (7 to 22), label ('4:00 PM'), start_at (UTC text), and status: 'open', 'booked', or None (not offered).
    A 'removed' row counts as None: the tutor can offer that hour again."""
    now_text = utc_now().strftime(UTC_FORMAT)
    starts = [(hour, hour_start_utc(day, hour)) for hour in OPEN_TIME_HOURS]
    # Hours that have already started are hidden (Budom's decision 7).
    starts = [(hour, start) for hour, start in starts if start > now_text]
    if not starts:
        return []
    # One query for the whole day, limited to this tutor. The partial unique index means at most one
    # open-or-booked row per hour.
    rows = db.query(
        """
        SELECT start_at, status FROM availability_slots
        WHERE tutor_id = ? AND status IN ('open', 'booked') AND start_at >= ? AND start_at <= ?
        """,
        (tutor_id, starts[0][1], starts[-1][1]),
    )
    status_by_start = {row["start_at"]: row["status"] for row in rows}
    return [
        {"hour": hour, "label": hour_label(hour), "start_at": start, "status": status_by_start.get(start)}
        for hour, start in starts
    ]


@app.route("/tutor/times")
@role_required("tutor")
def tutor_times():
    tutor_id = g.user["id"]
    days = open_times_days()
    has_profile = tutor_has_profile(tutor_id)

    # Count open and booked hours per Boston day, from now to the end of the last day.
    counts = {}
    if has_profile:
        window_end = hour_start_utc(days[-1] + timedelta(days=1), 0)
        rows = db.query(
            """
            SELECT start_at, status FROM availability_slots
            WHERE tutor_id = ? AND status IN ('open', 'booked') AND start_at > ? AND start_at < ?
            ORDER BY start_at
            """,
            (tutor_id, utc_now().strftime(UTC_FORMAT), window_end),
        )
        for row in rows:
            # Group by the Boston date, after converting (late evening in Boston is the next day in UTC).
            local_day = datetime.strptime(row["start_at"], UTC_FORMAT).replace(tzinfo=timezone.utc).astimezone(BOSTON).date()
            day_counts = counts.setdefault(local_day, {"open": 0, "booked": 0})
            day_counts[row["status"]] += 1

    listed = [
        {"date": day.isoformat(), "label": day.strftime(f"%a, %b {day.day}"),
         "open": counts.get(day, {}).get("open", 0), "booked": counts.get(day, {}).get("booked", 0)}
        for day in days
    ]
    return render_template(
        "tutor_times.html", days=listed, has_profile=has_profile,
        no_profile_message=OPEN_TIMES_NO_PROFILE_ERROR, days_ahead=OPEN_TIMES_DAYS,
    )


@app.route("/tutor/times/<day_text>", methods=["GET", "POST"])
@role_required("tutor")
def tutor_times_day(day_text):
    tutor_id = g.user["id"]

    # The date must be written exactly as YYYY-MM-DD and be one of the days on the list; anything else is a 404.
    # Comparing with isoformat() rejects lookalikes such as 2026-1-5 that strptime would also accept.
    try:
        day = datetime.strptime(day_text, "%Y-%m-%d").date()
    except ValueError:
        abort(404)
    if day.isoformat() != day_text or day not in open_times_days():
        abort(404)

    has_profile = tutor_has_profile(tutor_id)
    boxes = day_boxes(tutor_id, day) if has_profile else []

    def show(error=None, status=200):
        return render_template(
            "tutor_times_day.html", day_label=day.strftime(f"%A, %B {day.day}"), day_text=day_text, boxes=boxes,
            has_profile=has_profile, error=error, no_profile_message=OPEN_TIMES_NO_PROFILE_ERROR,
        ), status

    if request.method == "GET":
        return show()
    if not has_profile:
        return show(OPEN_TIMES_NO_PROFILE_ERROR, 400)

    # hours: the boxes checked now. was_open: the hours that were open when the page loaded.
    # Only an hour that was open at load and is unchecked now gets removed, so saving an old copy of the page
    # never removes an hour added somewhere else in the meantime.
    chosen = request.form.getlist("hours")
    was_open = request.form.getlist("was_open")
    allowed_values = {str(hour) for hour in OPEN_TIME_HOURS}
    if any(value not in allowed_values for value in chosen + was_open):
        return show(OPEN_TIMES_BAD_FORM_ERROR, 400)
    chosen, was_open = set(chosen), set(was_open)

    # Only hours that have not started are changed (boxes was just rebuilt at this moment). An hour that started
    # while the page was open is skipped quietly rather than rejecting the whole save.
    added = removed = 0
    with db.transaction() as con:
        for box in boxes:
            hour = str(box["hour"])
            if hour in chosen and box["status"] is None:
                # Add it, unless an open or booked row for that hour appeared a moment ago (checked in the INSERT).
                added += con.execute(
                    """
                    INSERT INTO availability_slots (tutor_id, start_at, end_at)
                    SELECT ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', ?, '+1 hour')
                    WHERE NOT EXISTS (
                        SELECT 1 FROM availability_slots WHERE tutor_id = ? AND start_at = ? AND status <> 'removed'
                    )
                    """,
                    (tutor_id, box["start_at"], box["start_at"], tutor_id, box["start_at"]),
                ).rowcount
            elif hour not in chosen and hour in was_open:
                # Remove it only while it is still open: a booked hour is never touched (cancel the session instead).
                removed += con.execute(
                    "UPDATE availability_slots SET status = 'removed' WHERE tutor_id = ? AND start_at = ? AND status = 'open'",
                    (tutor_id, box["start_at"]),
                ).rowcount

    if added or removed:
        parts = []
        if added:
            parts.append(f"{minutes_label(added * 60)} added")
        if removed:
            parts.append(f"{minutes_label(removed * 60)} removed")
        flash("Saved: " + ", ".join(parts) + ".")
    else:
        flash("No changes.")
    # Back to the same day (a fresh GET), so a browser refresh never sends the form twice.
    return redirect(url_for("tutor_times_day", day_text=day_text))


# ============================================================
# Messaging (milestone 9, Marcus's decisions)
#   /messages                                  the inbox: every thread the person can see, newest first,
#                                              then everyone they could start a thread with
#   /messages/<student_id>/<tutor_id>          one conversation: GET shows it, POST sends a message
# A conversation belongs to one student and one tutor. The student, their actively linked parents, and the tutor
# all see the same thread. A thread can only exist after at least one booking between the two (any status).
# Messages are a permanent record: there is no edit or delete anywhere.
# The database enforces the same rules (schema.sql: conversations_need_booking, messages_who_can_send, and
# messages_never_edited), so a mistake here cannot let an outsider in.
# Admins get no messaging pages here; reading message logs belongs to the admin view (milestone 8).
# ============================================================

# A message can be at most this long. schema.sql has the same number.
MAX_MESSAGE_LENGTH = 2000

# The conversation page shows the newest this many messages (Marcus's decision), oldest at the top.
MESSAGES_SHOWN = 100

# How many messages one person can send per hour, across all threads (Marcus's decision). Stops floods
# from a stuck key or a script, while leaving plenty of room for real conversation.
MAX_MESSAGES_PER_HOUR = 30

# How many characters of the newest message the inbox shows under each thread.
PREVIEW_LENGTH = 80

MESSAGE_EMPTY_ERROR = "Write a message first."
MESSAGE_TOO_LONG_ERROR = f"A message can be at most {MAX_MESSAGE_LENGTH} characters."
MESSAGE_LIMIT_ERROR = f"The limit is {MAX_MESSAGES_PER_HOUR} messages an hour. Try again later."
MESSAGE_NOT_SENT_ERROR = "This message could not be sent. Reload the page and try again."

# Every student + tutor pair the logged-in person may message, with the names each page needs and the thread
# (if one exists). One row per pair, built from sessions, because a booking is what allows messaging.
# {where} is filled in by message_pairs() with one of two fixed conditions (never with anything a visitor typed).
# LEFT JOIN keeps pairs with no conversation yet: their conversation columns come back empty (NULL).
# The two inner SELECTs find the thread's newest message (by id, which only ever grows) for the inbox preview.
# has_new (step 3) is 1 when the thread has a message from someone else that is newer than this person's read
# marker (conversation_reads). No marker yet counts as 0, so every message from others is new. The two ? marks
# in it are the logged-in person's id, which is why message_pairs() puts that id first in the parameters.
MESSAGE_PAIRS_SQL = f"""
    SELECT sessions.student_id, sessions.tutor_id,
           students.first_name AS student_first, students.last_name AS student_last,
           {PUBLIC_NAME_SQL} AS tutor_name,
           conversations.id AS conversation_id, conversations.updated_at,
           (SELECT body FROM messages WHERE conversation_id = conversations.id ORDER BY id DESC LIMIT 1) AS last_body,
           (SELECT created_at FROM messages WHERE conversation_id = conversations.id ORDER BY id DESC LIMIT 1) AS last_at,
           EXISTS (
               SELECT 1 FROM messages
               WHERE messages.conversation_id = conversations.id AND messages.sender_id <> ?
                 AND messages.id > COALESCE(
                     (SELECT last_read_message_id FROM conversation_reads
                      WHERE conversation_reads.conversation_id = conversations.id AND conversation_reads.user_id = ?),
                     0)
           ) AS has_new
    FROM sessions
    JOIN users AS students ON students.id = sessions.student_id
    JOIN users ON users.id = sessions.tutor_id
    JOIN tutor_profiles ON tutor_profiles.user_id = sessions.tutor_id
    LEFT JOIN conversations
           ON conversations.student_id = sessions.student_id AND conversations.tutor_id = sessions.tutor_id
    WHERE {{where}}
    GROUP BY sessions.student_id, sessions.tutor_id
"""


def message_student_ids():
    """The students whose threads the logged-in student or parent may see and write in.

    A student: only themselves. A parent: every child with an active link (family_children already runs each one
    through can_act_for, so a deactivated child or an ended link drops out). Anyone else: none.
    """
    role = g.user["role"]
    if role == "student":
        return [g.user["id"]] if can_act_for(g.user["id"]) else []
    if role == "parent":
        return [child["id"] for child in family_children(g.user["id"])]
    return []


def message_pairs(student_id=None, tutor_id=None):
    """Every pair the logged-in person may message, or just the one pair asked for (an empty list if not allowed).

    A tutor: their own pairs, minus students whose accounts were deactivated.
    A student or parent: the pairs of the students from message_student_ids().
    Both pages use this one function, so the inbox and the conversation page can never disagree about access.
    """
    # The ? marks are filled in order: first the two in has_new (both the logged-in person's id), then WHERE's.
    me = g.user["id"]
    if g.user["role"] == "tutor":
        where = "sessions.tutor_id = ? AND students.status <> 'deactivated'"
        params = [me, me, me]
    else:
        ids = message_student_ids()
        if not ids:
            return []
        # One ? per student id, like "sessions.student_id IN (?, ?)". Only the count of ?s comes from Python.
        where = f"sessions.student_id IN ({', '.join('?' * len(ids))})"
        params = [me, me] + list(ids)

    # Narrow to one pair when the conversation page asks about it.
    if student_id is not None:
        where += " AND sessions.student_id = ? AND sessions.tutor_id = ?"
        params += [student_id, tutor_id]

    return db.query(MESSAGE_PAIRS_SQL.format(where=where), params)


def message_sender_label(sender):
    """How one message's writer is named on the conversation page (Marcus's decision for parents).

    The reader's own messages say "Me". A tutor shows their public name (the same one families see on the
    directory). A student shows their full name. A parent shows their full name and "(parent)".
    No email or phone number is ever shown.
    """
    if sender["id"] == g.user["id"]:
        return "Me"
    if sender["role"] == "tutor":
        return sender["tutor_name"]
    if sender["role"] == "parent":
        return f"{sender['first_name']} {sender['last_name']} (parent)"
    return f"{sender['first_name']} {sender['last_name']}"


def message_preview(body):
    """The start of a message for the inbox, on one line, cut at PREVIEW_LENGTH characters with "..." if longer."""
    # split() and join() turn every line break and run of spaces into a single space.
    one_line = " ".join(body.split())
    if len(one_line) <= PREVIEW_LENGTH:
        return one_line
    return one_line[:PREVIEW_LENGTH].rstrip() + "..."


def messages_sent_last_hour(user_id):
    """How many messages this person sent in the last hour, for the send limit."""
    since = (utc_now() - timedelta(hours=1)).strftime(UTC_FORMAT)
    row = db.query(
        "SELECT count(*) AS n FROM messages WHERE sender_id = ? AND created_at > ?", (user_id, since), one=True
    )
    return row["n"]


def mark_read(conversation_id, message_id):
    """Move the logged-in person's read marker in this thread up to message_id (never backwards).

    The first visit adds the marker. Later visits move it forward only when there is something newer, so an old
    page (or a second browser tab) can never make read messages count as new again. ON CONFLICT ... DO UPDATE is
    SQLite's "add it, or change the existing row" in one statement.
    """
    now = utc_now().strftime(UTC_FORMAT)
    db.execute(
        """
        INSERT INTO conversation_reads (conversation_id, user_id, last_read_message_id, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (conversation_id, user_id) DO UPDATE
            SET last_read_message_id = excluded.last_read_message_id, updated_at = excluded.updated_at
            WHERE excluded.last_read_message_id > conversation_reads.last_read_message_id
        """,
        (conversation_id, g.user["id"], message_id, now, now),
    )


# A "context processor" adds values to every page's template, so layout.html can show the nav count everywhere.
@app.context_processor
def unread_messages_count():
    """unread_threads: how many of the logged-in person's threads have something new (Marcus's decision: threads,
    not single messages). 0 for visitors and admins, who have no Messages link."""
    if g.get("user") is None or g.user["role"] not in ("student", "parent", "tutor"):
        return {"unread_threads": 0}
    return {"unread_threads": sum(1 for pair in message_pairs() if pair["has_new"])}


@app.route("/messages")
@role_required("student", "parent", "tutor")
def messages_inbox():
    pairs = message_pairs()

    # Threads with messages, newest first. Pairs with no thread yet go in the "start a conversation" list.
    # A thread only ever exists with at least one message (both are saved together in send_message below).
    threads = [pair for pair in pairs if pair["conversation_id"] is not None]
    threads.sort(key=lambda pair: (pair["last_at"] or "", pair["conversation_id"]), reverse=True)
    can_start = [pair for pair in pairs if pair["conversation_id"] is None]
    # Alphabetical, by the name this reader sees: the student's for a tutor, the tutor's for a family.
    if g.user["role"] == "tutor":
        can_start.sort(key=lambda pair: (pair["student_first"], pair["student_last"]))
    else:
        can_start.sort(key=lambda pair: (pair["tutor_name"], pair["student_first"]))

    return render_template(
        "messages_inbox.html",
        threads=[dict(pair, preview=message_preview(pair["last_body"] or "")) for pair in threads],
        can_start=can_start,
        # A parent sees each child's name next to the tutor, since several children can share a tutor.
        show_student=g.user["role"] != "student",
    )


@app.route("/messages/<int:student_id>/<int:tutor_id>", methods=["GET", "POST"])
@role_required("student", "parent", "tutor")
def conversation(student_id, tutor_id):
    # Numbers too big for SQLite can never be real ids, so they get the same 404 as any other unknown pair.
    if student_id > SQLITE_MAX_INTEGER or tutor_id > SQLITE_MAX_INTEGER:
        abort(404)

    # The access check: this pair must be one the logged-in person may message. Not allowed and not existing look
    # the same (404), so changing numbers in the address bar reveals nothing.
    found = message_pairs(student_id, tutor_id)
    if not found:
        abort(404)
    pair = found[0]

    def show(error=None, typed="", status=200):
        # typed: the message just written, shown again after a mistake so it does not have to be retyped.
        shown, has_older = [], False
        if pair["conversation_id"] is not None:
            # Newest MESSAGES_SHOWN + 1 messages: the extra one only says whether older messages exist.
            rows = db.query(
                f"""
                SELECT messages.id, messages.body, messages.created_at,
                       senders.id AS sender_id, senders.role, senders.first_name, senders.last_name,
                       COALESCE(tutor_profiles.display_name,
                                senders.first_name || ' ' || substr(senders.last_name, 1, 1)) AS tutor_name
                FROM messages
                JOIN users AS senders ON senders.id = messages.sender_id
                LEFT JOIN tutor_profiles ON tutor_profiles.user_id = senders.id
                WHERE messages.conversation_id = ?
                ORDER BY messages.id DESC
                LIMIT {MESSAGES_SHOWN + 1}
                """,
                (pair["conversation_id"],),
            )
            has_older = len(rows) > MESSAGES_SHOWN
            # Opening the thread counts as reading it, up to the newest message (always on the page, since the
            # page shows the newest ones).
            if rows:
                mark_read(pair["conversation_id"], rows[0]["id"])
            # Keep the newest MESSAGES_SHOWN, then flip them so the oldest is at the top, like a chat.
            for row in reversed(rows[:MESSAGES_SHOWN]):
                sender = dict(row, id=row["sender_id"])
                shown.append({
                    "body": row["body"], "created_at": row["created_at"],
                    "sender": message_sender_label(sender), "mine": row["sender_id"] == g.user["id"],
                })
        return render_template(
            "conversation.html", pair=pair, messages=shown, has_older=has_older, shown_limit=MESSAGES_SHOWN,
            error=error, typed=typed, max_length=MAX_MESSAGE_LENGTH, is_tutor=g.user["role"] == "tutor",
            show_student=g.user["role"] != "student",
        ), status

    if request.method == "GET":
        return show()

    # Browsers send line breaks as \r\n. They are stored as plain \n, so every message looks the same everywhere.
    # strip() then removes spaces and line breaks at either end, which the database also requires.
    body = request.form.get("body", "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        return show(MESSAGE_EMPTY_ERROR, status=400)
    if len(body) > MAX_MESSAGE_LENGTH:
        return show(MESSAGE_TOO_LONG_ERROR, body, 400)
    if "\x00" in body:
        # A hidden null byte never comes from a real keyboard. The database refuses it too.
        return show(MESSAGE_NOT_SENT_ERROR, status=400)
    if messages_sent_last_hour(g.user["id"]) >= MAX_MESSAGES_PER_HOUR:
        # 429 means "too many requests".
        return show(MESSAGE_LIMIT_ERROR, body, 429)

    now = utc_now().strftime(UTC_FORMAT)
    try:
        # The thread (if this is the first message) and the message are saved together, so a thread never exists
        # without a message. ON CONFLICT DO NOTHING: if the thread already exists (or someone else started it a
        # moment ago), the existing one is used instead of failing.
        with db.transaction() as con:
            con.execute(
                """
                INSERT INTO conversations (student_id, tutor_id, created_at, updated_at) VALUES (?, ?, ?, ?)
                ON CONFLICT (student_id, tutor_id) DO NOTHING
                """,
                (student_id, tutor_id, now, now),
            )
            thread_id = con.execute(
                "SELECT id FROM conversations WHERE student_id = ? AND tutor_id = ?", (student_id, tutor_id)
            ).fetchone()["id"]
            con.execute(
                "INSERT INTO messages (conversation_id, sender_id, body, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
                (thread_id, g.user["id"], body, now, now),
            )
    except sqlite3.IntegrityError:
        # The database refused it: for example, a parent's link ended between loading the page and pressing Send.
        # Nothing was saved (the transaction undid both writes).
        return show(MESSAGE_NOT_SENT_ERROR, body, 400)

    # Back to the same conversation as a fresh GET, so a browser refresh never sends the message twice.
    # #latest jumps to the bottom, where the new message is.
    return redirect(url_for("conversation", student_id=student_id, tutor_id=tutor_id, _anchor="latest"))


# ============================================================
# Admin view (milestone 8, Budom's decisions)
#   /admin    the admin home: every student account, with a search box
# Every admin page uses @role_required("admin"), so students, parents, and tutors get the 403 page and
# logged-out visitors are sent to log in.
# An admin acts for a student through the pages that already exist (dashboard, booking, cancelling), because
# can_act_for already lets an admin act for any student, including a deactivated one.
# ============================================================

# The student list shows at most this many students at once. The search box narrows it down.
ADMIN_STUDENTS_SHOWN = 100

# Labels for the account status codes stored in users.status (schema.sql allows exactly these three).
ACCOUNT_STATUS_LABELS = {"active": "Active", "inactive": "Inactive", "deactivated": "Deactivated"}

# The admin student search matches a first name, a last name, a full name ("Sam Lee"), or an email.
# Every ? gets the same escaped pattern, so a typed % or _ is a plain character (see escape_like).
# A student with no login has no email (NULL). NULL LIKE anything is never true, so only the names can match.
ADMIN_STUDENT_SEARCH_SQL = r"""
    (
        users.first_name LIKE ? ESCAPE '\'
        OR users.last_name LIKE ? ESCAPE '\'
        OR users.first_name || ' ' || users.last_name LIKE ? ESCAPE '\'
        OR users.email LIKE ? ESCAPE '\'
    )
"""

# How many ? marks the search has, counted from the SQL itself so the two can never disagree.
ADMIN_STUDENT_SEARCH_PLACEHOLDERS = ADMIN_STUDENT_SEARCH_SQL.count("?")


@app.route("/admin")
@role_required("admin")
def admin_home():
    # The search text from the URL (?q=...): spaces trimmed from both ends, then cut to MAX_SEARCH_LENGTH
    # characters, then trimmed again, because the cut can leave spaces at the end ("Sam" followed by many spaces
    # and more words would otherwise search for "Sam   " and find nothing). Empty means "every student".
    keyword = request.args.get("q", "").strip()[:MAX_SEARCH_LENGTH].strip()

    # Students only. The conditions are fixed SQL text; the visitor's words only ever go into the ? marks.
    conditions = ["users.role = 'student'"]
    params = []
    if keyword:
        conditions.append(ADMIN_STUDENT_SEARCH_SQL)
        # "%sam%" means "contains sam anywhere". LIKE ignores upper and lower case for plain English letters.
        params.extend(["%" + escape_like(keyword) + "%"] * ADMIN_STUDENT_SEARCH_PLACEHOLDERS)

    # Named columns only: never the password hash. Sorted by last name, then first name. id last, so two
    # students with the same name always come out in the same order.
    # One extra row is asked for (LIMIT shown + 1): it only says whether more students exist than are shown.
    rows = db.query(
        f"""
        SELECT users.id, users.first_name, users.last_name, users.email, users.status
        FROM users
        WHERE {" AND ".join(conditions)}
        ORDER BY users.last_name, users.first_name, users.id
        LIMIT {ADMIN_STUDENTS_SHOWN + 1}
        """,
        params,
    )
    has_more = len(rows) > ADMIN_STUDENTS_SHOWN

    # dict(row, ...) copies each row and adds the friendly status label for the page.
    students = [
        dict(row, status_label=ACCOUNT_STATUS_LABELS.get(row["status"], row["status"]))
        for row in rows[:ADMIN_STUDENTS_SHOWN]
    ]

    return render_template(
        "admin_home.html",
        students=students,
        keyword=keyword,
        has_more=has_more,
        shown_limit=ADMIN_STUDENTS_SHOWN,
        max_search_length=MAX_SEARCH_LENGTH,
        # Step 2: the newest admin changes, and how many tutors are waiting for approval.
        recent_actions=recent_admin_actions(),
        # Step 4: ended sessions nobody has marked yet, oldest first.
        to_mark=sessions_to_mark(),
        to_mark_limit=SESSIONS_TO_MARK_SHOWN,
        session_outcomes=SESSION_OUTCOMES,
        pending_tutors=db.query(
            "SELECT count(*) AS n FROM tutor_profiles JOIN users ON users.id = tutor_profiles.user_id "
            "WHERE tutor_profiles.approval_status = 'pending' AND users.status <> 'deactivated'",
            one=True,
        )["n"],
    )


# ============================================================
# Admin: tutors (milestone 8, step 2, Budom's decisions)
#   /admin/tutors                          every tutor, grouped by where they stand
#   /admin/tutors/<tutor_id>/<action>      GET shows a confirm page with a reason box, POST makes the change
# Actions: approve, reject, hide, show, deactivate, reactivate.
# Every change is saved in one transaction with its admin_actions record (schema.sql), so a change never happens
# without its record, and a record is never written for a change that did not happen.
# ============================================================

# Budom's decision 4: a reason is required for every action, at most this long. schema.sql has the same number.
MAX_ADMIN_REASON_LENGTH = 500

ADMIN_REASON_EMPTY_ERROR = "Write a short reason first."
ADMIN_REASON_TOO_LONG_ERROR = f"A reason can be at most {MAX_ADMIN_REASON_LENGTH} characters."
ADMIN_REASON_BAD_CHARACTER_ERROR = "Write the reason as one line of plain text."
ADMIN_ACTION_NOT_ALLOWED_ERROR = "This can't be done to this tutor right now. Go back to the tutor list to see where they stand."
ADMIN_DEACTIVATE_BLOCKED_ERROR = (
    "This tutor has sessions that have not ended yet. Cancel them first, or wait until they end."
)

# Each action: the button and heading label, the admin_actions code it is saved as, the message shown after it
# worked, and one sentence on the confirm page explaining what it does.
TUTOR_ACTIONS = {
    "approve": {
        "label": "Approve", "code": "approve_tutor", "done": "Approved. The tutor now shows in search.",
        # Budom's decision 2: approving also shows the tutor in search.
        "explain": "The tutor becomes approved and shows in search right away. Hide stays available.",
    },
    "reject": {
        "label": "Reject", "code": "reject_tutor", "done": "Rejected.",
        "explain": "The application is turned down. It can still be approved later.",
    },
    "hide": {
        "label": "Hide", "code": "hide_tutor", "done": "Hidden from search.",
        "explain": "The tutor stops showing in search and cannot be booked. Sessions already booked stay booked.",
    },
    "show": {
        "label": "Show", "code": "show_tutor", "done": "Shown in search again.",
        "explain": "The tutor shows in search again and can be booked.",
    },
    "deactivate": {
        "label": "Deactivate", "code": "deactivate_tutor", "done": "Deactivated. The tutor can no longer log in.",
        "explain": "The tutor is logged out on their next click, cannot log in, and does not show in search.",
    },
    "reactivate": {
        "label": "Reactivate", "code": "reactivate_tutor", "done": "Reactivated. The tutor can log in again.",
        "explain": "The tutor can log in again. Their approval and search setting are unchanged.",
    },
}

# The groups on /admin/tutors, in the order they are shown, with their headings.
TUTOR_GROUPS = [
    ("pending", "Waiting for approval"),
    ("public", "Shown in search"),
    ("hidden", "Hidden from search"),
    ("rejected", "Rejected"),
    ("no_profile", "No tutor profile yet"),
    ("deactivated", "Deactivated"),
]

# Every tutor account, with the profile columns the admin pages need (LEFT JOIN: a tutor may have no profile yet,
# and then the profile columns come back empty). upcoming_count counts sessions that have not ended yet, which
# block deactivating (Budom's decision 1). The ? is the current time. {where} is one fixed condition from Python.
ADMIN_TUTOR_SQL = """
    SELECT users.id, users.first_name, users.last_name, users.email, users.status,
           tutor_profiles.user_id IS NOT NULL AS has_profile, tutor_profiles.display_name,
           tutor_profiles.approval_status, tutor_profiles.searchable,
           (SELECT count(*) FROM sessions
            WHERE sessions.tutor_id = users.id AND sessions.status = 'upcoming' AND sessions.end_at > ?) AS upcoming_count
    FROM users
    LEFT JOIN tutor_profiles ON tutor_profiles.user_id = users.id
    WHERE {where}
"""


def tutor_group(tutor):
    """Which group of /admin/tutors this tutor belongs to (one of the codes in TUTOR_GROUPS)."""
    # A deactivated account goes in its own group whatever its profile says, since it cannot be used at all.
    if tutor["status"] == "deactivated":
        return "deactivated"
    if not tutor["has_profile"]:
        return "no_profile"
    if tutor["approval_status"] != "approved":
        # 'pending' or 'rejected', which are also group codes.
        return tutor["approval_status"]
    return "public" if tutor["searchable"] else "hidden"


def tutor_action_allowed(tutor, action):
    """True when this action makes sense for this tutor right now (Budom's decisions 1 to 3).

    The same rules are repeated inside each UPDATE in admin_tutor_action, so a page left open too long, a double
    click, or a second admin at the same moment can never make a change these rules forbid.

    On a deactivated tutor, actions that take something away (reject, hide) still work, so an admin can tidy up
    the account. Actions that give something (approve, show) wait until the tutor is reactivated.
    """
    deactivated = tutor["status"] == "deactivated"
    approved = tutor["has_profile"] and tutor["approval_status"] == "approved"
    if action == "approve":
        # Pending or rejected (decision 3: a rejection can be undone). A deactivated tutor is reactivated first.
        return bool(tutor["has_profile"]) and tutor["approval_status"] in ("pending", "rejected") and not deactivated
    if action == "reject":
        # Only a waiting application. An approved tutor is hidden or deactivated instead (decision 3).
        return bool(tutor["has_profile"]) and tutor["approval_status"] == "pending"
    if action == "hide":
        return bool(approved) and bool(tutor["searchable"])
    if action == "show":
        return bool(approved) and not tutor["searchable"] and not deactivated
    if action == "deactivate":
        # Decision 1: refused while any session has not ended yet.
        return not deactivated and tutor["upcoming_count"] == 0
    if action == "reactivate":
        return deactivated
    return False


def tutor_actions_for(tutor):
    """The actions offered as buttons for this tutor on /admin/tutors, in a fixed order.

    Deactivate is offered even while sessions block it, so the confirm page can explain why it cannot be done yet.
    """
    offered = [action for action in TUTOR_ACTIONS if action != "deactivate" and tutor_action_allowed(tutor, action)]
    if tutor["status"] != "deactivated":
        offered.append("deactivate")
    return offered


def admin_tutor(tutor_id):
    """One tutor account with the admin columns, or None if no tutor has this id."""
    return db.query(
        ADMIN_TUTOR_SQL.format(where="users.id = ? AND users.role = 'tutor'"),
        (utc_now().strftime(UTC_FORMAT), tutor_id),
        one=True,
    )


def clean_admin_reason(text):
    """Check a typed reason. Returns (reason, None) when it is fine, or (None, error message) when it is not."""
    # strip() removes spaces and line breaks at either end, which the database also requires.
    reason = text.strip()
    if not reason:
        return None, ADMIN_REASON_EMPTY_ERROR
    if len(reason) > MAX_ADMIN_REASON_LENGTH:
        return None, ADMIN_REASON_TOO_LONG_ERROR
    # Tabs, line breaks, null bytes and other control characters (codes below 32) never belong in a one-line
    # reason. The database refuses most of them too.
    if any(ord(character) < 32 for character in reason):
        return None, ADMIN_REASON_BAD_CHARACTER_ERROR
    return reason, None


@app.route("/admin/tutors")
@role_required("admin")
def admin_tutors():
    rows = db.query(
        ADMIN_TUTOR_SQL.format(where="users.role = 'tutor'")
        + " ORDER BY users.last_name, users.first_name, users.id",
        (utc_now().strftime(UTC_FORMAT),),
    )
    # One list per group, each tutor carrying the group, the buttons to show, and the status label.
    groups = {code: [] for code, _ in TUTOR_GROUPS}
    for row in rows:
        tutor = dict(row, status_label=ACCOUNT_STATUS_LABELS.get(row["status"], row["status"]))
        tutor["actions"] = tutor_actions_for(row)
        groups[tutor_group(row)].append(tutor)
    return render_template("admin_tutors.html", groups=groups, group_order=TUTOR_GROUPS, actions=TUTOR_ACTIONS)


@app.route("/admin/tutors/<int:tutor_id>/<action>", methods=["GET", "POST"])
@role_required("admin")
def admin_tutor_action(tutor_id, action):
    # An unknown action, a number too big to be an id, and an account that is not a tutor all get the same 404.
    if action not in TUTOR_ACTIONS or tutor_id > SQLITE_MAX_INTEGER:
        abort(404)
    tutor = admin_tutor(tutor_id)
    if tutor is None:
        abort(404)

    # The sessions that block deactivating, so the confirm page can list them with a link to each one.
    def blocking_sessions():
        return db.query(
            """
            SELECT sessions.id, sessions.student_id, sessions.start_at, sessions.minutes,
                   students.first_name AS student_first, students.last_name AS student_last
            FROM sessions
            JOIN users AS students ON students.id = sessions.student_id
            WHERE sessions.tutor_id = ? AND sessions.status = 'upcoming' AND sessions.end_at > ?
            ORDER BY sessions.start_at, sessions.id
            """,
            (tutor_id, utc_now().strftime(UTC_FORMAT)),
        )

    def show(error=None, typed="", status=200):
        allowed = tutor_action_allowed(tutor, action)
        blocked = action == "deactivate" and tutor["status"] != "deactivated" and tutor["upcoming_count"] > 0
        if not allowed and error is None:
            error = ADMIN_DEACTIVATE_BLOCKED_ERROR if blocked else ADMIN_ACTION_NOT_ALLOWED_ERROR
        return render_template(
            "admin_tutor_action.html", tutor=tutor, action=action, details=TUTOR_ACTIONS[action],
            allowed=allowed, error=error, typed=typed, max_length=MAX_ADMIN_REASON_LENGTH,
            sessions=blocking_sessions() if blocked else [],
        ), status

    if request.method == "GET":
        return show()

    if not tutor_action_allowed(tutor, action):
        # Checked again on submit: the tutor may have changed since the page loaded.
        return show(status=400)

    typed = request.form.get("reason", "")
    reason, error = clean_admin_reason(typed)
    if error:
        # The typed text goes back in the box (cut to the limit), so it does not have to be written again.
        return show(error, typed[:MAX_ADMIN_REASON_LENGTH], 400)

    now = utc_now().strftime(UTC_FORMAT)
    # Each UPDATE repeats the rules of tutor_action_allowed, so only a change that is still allowed happens.
    # The ? values come in the order of each statement's ? marks.
    not_deactivated = "(SELECT status FROM users WHERE id = tutor_profiles.user_id) <> 'deactivated'"
    updates = {
        "approve": (
            "UPDATE tutor_profiles SET approval_status = 'approved', approved_at = ?, searchable = 1 "
            f"WHERE user_id = ? AND approval_status IN ('pending', 'rejected') AND {not_deactivated}",
            (now, tutor_id),
        ),
        "reject": (
            "UPDATE tutor_profiles SET approval_status = 'rejected' WHERE user_id = ? AND approval_status = 'pending'",
            (tutor_id,),
        ),
        "hide": (
            "UPDATE tutor_profiles SET searchable = 0 WHERE user_id = ? AND approval_status = 'approved' AND searchable = 1",
            (tutor_id,),
        ),
        "show": (
            "UPDATE tutor_profiles SET searchable = 1 "
            f"WHERE user_id = ? AND approval_status = 'approved' AND searchable = 0 AND {not_deactivated}",
            (tutor_id,),
        ),
        "deactivate": (
            "UPDATE users SET status = 'deactivated' "
            "WHERE id = ? AND role = 'tutor' AND status <> 'deactivated' AND NOT EXISTS ("
            "SELECT 1 FROM sessions WHERE tutor_id = users.id AND status = 'upcoming' AND end_at > ?)",
            (tutor_id, now),
        ),
        "reactivate": (
            "UPDATE users SET status = 'active' WHERE id = ? AND role = 'tutor' AND status = 'deactivated'",
            (tutor_id,),
        ),
    }
    sql, params = updates[action]
    with db.transaction() as con:
        changed = con.execute(sql, params).rowcount
        # The record is written only when the change really happened. Same transaction: both or neither.
        if changed == 1:
            con.execute(
                "INSERT INTO admin_actions (admin_id, action, user_id, reason, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (g.user["id"], TUTOR_ACTIONS[action]["code"], tutor_id, reason, now, now),
            )
    if changed != 1:
        # Someone else changed this tutor first (or a session was booked meanwhile). Reload and explain.
        tutor = admin_tutor(tutor_id)
        return show(status=400)

    flash(f"{tutor['first_name']} {tutor['last_name']}: {TUTOR_ACTIONS[action]['done']}")
    return redirect(url_for("admin_tutors"))


# ============================================================
# Recent admin actions (milestone 8, Budom's decision 5): the newest records, shown on /admin.
# ============================================================

# How many records the admin home shows.
RECENT_ADMIN_ACTIONS_SHOWN = 20

# Each tutor action in words, for the lists. Purchase actions (step 3) are described by admin_action_words,
# because their words include the package name and the amount.
ADMIN_ACTION_WORDS = {
    "approve_tutor": "approved tutor", "reject_tutor": "rejected tutor", "hide_tutor": "hid tutor",
    "show_tutor": "showed tutor", "deactivate_tutor": "deactivated tutor", "reactivate_tutor": "reactivated tutor",
}


def admin_action_words(row):
    """The words between the admin's name and the account's name, like "added 1 hour to Math (10 hours) for"."""
    code = row["action"]
    if code in ADMIN_ACTION_WORDS:
        return ADMIN_ACTION_WORDS[code]
    package = row["package_name"]
    if code == "add_purchase":
        return f"added the package {package} for"
    if code == "adjust_minutes":
        change = row["minutes_change"]
        if change > 0:
            return f"added {minutes_label(change)} to {package} for"
        return f"removed {minutes_label(-change)} from {package} for"
    if code == "revoke_purchase":
        return f"revoked {package} for"
    if code == "restore_purchase":
        return f"restored {package} for"
    # Reading a thread (step 5) names the tutor on the other side of it.
    if code == "view_conversation":
        return f"read the messages with {row['thread_tutor_first']} {row['thread_tutor_last']}, for"
    # Session actions (step 4) name the session by its Boston start time and the tutor's full name.
    if code in SESSION_ACTION_WORDS:
        when = boston_time(row["session_start"])
        tutor = f"{row['session_tutor_first']} {row['session_tutor_last']}"
        return SESSION_ACTION_WORDS[code].format(when=when, tutor=tutor)
    # A code added to schema.sql later shows as itself until words are written for it.
    return code


def admin_action_rows(where="1 = 1", params=(), limit=RECENT_ADMIN_ACTIONS_SHOWN):
    """admin_actions records, newest first, with both people's names, the package name, and the words.

    where is one fixed condition from Python (never anything a visitor typed); its values go in params.
    """
    rows = db.query(
        f"""
        SELECT admin_actions.action, admin_actions.reason, admin_actions.created_at, admin_actions.minutes_change,
               admins.first_name AS admin_first, admins.last_name AS admin_last,
               targets.first_name AS target_first, targets.last_name AS target_last,
               packages.name AS package_name,
               acted_sessions.start_at AS session_start,
               session_tutors.first_name AS session_tutor_first, session_tutors.last_name AS session_tutor_last,
               thread_tutors.first_name AS thread_tutor_first, thread_tutors.last_name AS thread_tutor_last
        FROM admin_actions
        JOIN users AS admins ON admins.id = admin_actions.admin_id
        JOIN users AS targets ON targets.id = admin_actions.user_id
        LEFT JOIN purchases ON purchases.id = admin_actions.purchase_id
        LEFT JOIN packages ON packages.id = purchases.package_id
        LEFT JOIN sessions AS acted_sessions ON acted_sessions.id = admin_actions.session_id
        LEFT JOIN users AS session_tutors ON session_tutors.id = acted_sessions.tutor_id
        LEFT JOIN conversations AS read_threads ON read_threads.id = admin_actions.conversation_id
        LEFT JOIN users AS thread_tutors ON thread_tutors.id = read_threads.tutor_id
        WHERE {where}
        ORDER BY admin_actions.id DESC
        LIMIT {int(limit)}
        """,
        params,
    )
    return [dict(row, words=admin_action_words(row)) for row in rows]


def recent_admin_actions():
    """The newest RECENT_ADMIN_ACTIONS_SHOWN records from every admin, for the admin home."""
    return admin_action_rows()


# ============================================================
# Admin: one student's packages and hours (milestone 8, step 3, Budom's decisions)
#   /admin/students/<id>                                     the student, parents, purchases, and admin history
#   /admin/students/<id>/purchases/new                       give the student a package
#   /admin/students/<id>/purchases/<purchase_id>/adjust      add or remove hours
#   /admin/students/<id>/purchases/<purchase_id>/<action>    revoke or restore a purchase
# Minutes are whole numbers everywhere (schema.sql). Admins type hours in half-hour steps, turned into minutes here.
# Every change is saved in one transaction with its admin_actions record, like the tutor actions in step 2.
# ============================================================

# Budom's decision 2: at most this many hours added or removed in one change, to catch typos.
MAX_ADJUST_HOURS = 20
MAX_ADJUST_MINUTES = MAX_ADJUST_HOURS * 60

# Budom's decision 1: hours in half-hour steps, so every amount is a whole number of 30-minute blocks.
ADJUST_STEP_MINUTES = 30

# The shape a typed amount must have: up to three digits, optionally a dot and up to two more digits ("2", "1.5",
# "0.50", ".5"). [0-9] on purpose instead of \d, because \d also accepts digits from other alphabets.
HOURS_PATTERN = re.compile(r"[0-9]{1,3}(\.[0-9]{1,2})?|\.[0-9]{1,2}")

# Giving the same package to the same student twice within this many seconds is refused as a likely double click.
ADD_PURCHASE_REPEAT_SECONDS = 60

# A Shopify order number: optional, at most this long, no spaces (schema.sql has the same rules).
MAX_ORDER_ID_LENGTH = 100

HOURS_EMPTY_ERROR = "Enter how many hours."
HOURS_FORMAT_ERROR = "Enter hours as a number, like 1 or 1.5."
HOURS_STEP_ERROR = "Use half-hour steps, like 0.5, 1, or 2.5."
HOURS_ZERO_ERROR = "Enter more than 0 hours."
HOURS_TOO_MANY_ERROR = f"At most {MAX_ADJUST_HOURS} hours can be changed at once. Make bigger changes in steps."
DIRECTION_ERROR = "Choose whether to add or remove hours."
PURCHASE_NOT_ACTIVE_ERROR = "This package is revoked. Restore it first to change its hours."
PURCHASE_CHANGED_ERROR = "This package changed since the page loaded. Check the numbers and try again."
PACKAGE_CHOICE_ERROR = "Choose a package."
ORDER_ID_ERROR = f"An order number has no spaces and at most {MAX_ORDER_ID_LENGTH} characters."
ORDER_ID_TAKEN_ERROR = "That order number is already on another purchase."
ADD_PURCHASE_REPEAT_ERROR = (
    f"This package was just given to this student. To give a second one, wait {ADD_PURCHASE_REPEAT_SECONDS} "
    "seconds and try again."
)
ADJUST_REPEAT_ERROR = (
    f"This exact change was just made to this package. To make it again, wait {ADD_PURCHASE_REPEAT_SECONDS} "
    "seconds and try again."
)
REVOKE_BLOCKED_ERROR = "This package has sessions that have not ended yet. Cancel them first, or wait until they end."
PURCHASE_ACTION_NOT_ALLOWED_ERROR = "This can't be done to this package right now. Go back to the student to see where it stands."

# Revoke and restore: the button label, the admin_actions code, the message after it worked, and what it does.
PURCHASE_ACTIONS = {
    "revoke": {
        "label": "Revoke", "code": "revoke_purchase", "done": "Revoked. It can no longer be used to book.",
        "explain": "The package stops counting: it cannot be used to book and leaves the family's dashboard. "
                   "Nothing is deleted, and it can be restored.",
    },
    "restore": {
        "label": "Restore", "code": "restore_purchase", "done": "Restored. It can be used to book again.",
        "explain": "The package counts again: it can be used to book and shows on the family's dashboard.",
    },
}

# One student's purchases with every number the admin pages need. minutes_left is calculated, never stored.
# upcoming_count counts sessions on the purchase that have not ended yet, which block revoking (decision 4).
# The first ? is the current time. {where} is one fixed condition from Python.
ADMIN_PURCHASE_SQL = """
    SELECT purchases.id, purchases.student_id, purchases.status, purchases.purchased_at, purchases.external_order_id,
           purchases.minutes_purchased, purchases.minutes_adjusted, purchases.minutes_used,
           purchases.minutes_purchased + purchases.minutes_adjusted - purchases.minutes_used AS minutes_left,
           packages.name AS package_name,
           (SELECT count(*) FROM sessions
            WHERE sessions.purchase_id = purchases.id AND sessions.status = 'upcoming' AND sessions.end_at > ?)
               AS upcoming_count
    FROM purchases
    JOIN packages ON packages.id = purchases.package_id
    WHERE {where}
"""


def admin_student(student_id):
    """One student account (any status) with the columns admin pages show, or None. Never the password hash."""
    if student_id > SQLITE_MAX_INTEGER:
        return None
    return db.query(
        "SELECT id, first_name, last_name, email, status FROM users WHERE id = ? AND role = 'student'",
        (student_id,),
        one=True,
    )


def admin_purchase(student_id, purchase_id):
    """One purchase, only if it belongs to this student, or None. Checking both ids means changing either number
    in the address can never reach another student's package."""
    if purchase_id > SQLITE_MAX_INTEGER:
        return None
    return db.query(
        ADMIN_PURCHASE_SQL.format(where="purchases.id = ? AND purchases.student_id = ?"),
        (utc_now().strftime(UTC_FORMAT), purchase_id, student_id),
        one=True,
    )


def parse_hours(text):
    """Turn typed hours into whole minutes. Returns (minutes, None), or (None, error message).

    Accepts "1", "1.5", "0.50", ".5". Refuses anything else, amounts that are not whole half-hours, 0, and more than
    MAX_ADJUST_HOURS. Decimal keeps the math exact: Decimal("1.5") * 60 is exactly 90.
    """
    text = text.strip()
    if not text:
        return None, HOURS_EMPTY_ERROR
    if not HOURS_PATTERN.fullmatch(text):
        return None, HOURS_FORMAT_ERROR
    minutes = Decimal(text) * 60
    # Not a whole number of minutes (like 0.01 hours), or not a whole number of half-hours (like 0.25 hours).
    if minutes != minutes.to_integral_value() or int(minutes) % ADJUST_STEP_MINUTES != 0:
        return None, HOURS_STEP_ERROR
    minutes = int(minutes)
    if minutes == 0:
        return None, HOURS_ZERO_ERROR
    if minutes > MAX_ADJUST_MINUTES:
        return None, HOURS_TOO_MANY_ERROR
    return minutes, None


def clean_order_id(text):
    """Check an optional Shopify order number. Returns (order id or None, None), or (None, error message)."""
    text = text.strip()
    if not text:
        return None, None
    # No spaces, tabs, or line breaks inside, no other control characters, and not too long.
    if len(text) > MAX_ORDER_ID_LENGTH or any(character.isspace() or ord(character) < 32 for character in text):
        return None, ORDER_ID_ERROR
    return text, None


@app.route("/admin/students/<int:student_id>")
@role_required("admin")
def admin_student_page(student_id):
    student = admin_student(student_id)
    if student is None:
        abort(404)

    # Parents with an active link, so HSA knows who to contact about the packages.
    parents = db.query(
        """
        SELECT users.first_name, users.last_name, users.email
        FROM parent_students
        JOIN users ON users.id = parent_students.parent_id
        WHERE parent_students.student_id = ? AND parent_students.status = 'active'
        ORDER BY users.last_name, users.first_name, users.id
        """,
        (student_id,),
    )

    # Every purchase, revoked ones included (an admin needs to see them to restore them). Oldest first, the same
    # order booking picks from and the dashboard shows.
    purchases = db.query(
        ADMIN_PURCHASE_SQL.format(where="purchases.student_id = ?") + " ORDER BY purchases.purchased_at, purchases.id",
        (utc_now().strftime(UTC_FORMAT), student_id),
    )

    return render_template(
        "admin_student.html",
        student=dict(student, status_label=ACCOUNT_STATUS_LABELS.get(student["status"], student["status"])),
        parents=parents,
        purchases=purchases,
        # Step 4: ended sessions that were not cancelled, newest first, with their fix buttons.
        past_sessions=admin_past_sessions(student_id),
        # Step 5: this student's message threads (read-only, unlocked with a reason).
        threads=admin_student_threads(student_id),
        past_labels=PAST_LABELS,
        session_outcomes=SESSION_OUTCOMES,
        # Every admin change about this student, newest first.
        history=admin_action_rows("admin_actions.user_id = ?", (student_id,), limit=100),
    )


@app.route("/admin/students/<int:student_id>/purchases/new", methods=["GET", "POST"])
@role_required("admin")
def admin_add_purchase(student_id):
    student = admin_student(student_id)
    if student is None:
        abort(404)
    # Only packages that are for sale can be given. minutes_included is shown so the admin knows what it holds.
    packages = db.query("SELECT id, name, minutes_included FROM packages WHERE status = 'active' ORDER BY name, id")

    def show(error=None, form=None, status=200):
        # form: what was typed, put back after a mistake (package_id, order_id, reason).
        return render_template(
            "admin_purchase_new.html", student=student, packages=packages, error=error, form=form or {},
            max_reason_length=MAX_ADMIN_REASON_LENGTH, max_order_length=MAX_ORDER_ID_LENGTH,
        ), status

    if request.method == "GET":
        return show()

    # type=int turns "3" into 3, and anything else into None.
    package_id = request.form.get("package_id", type=int)
    typed = {
        "package_id": package_id,
        "order_id": request.form.get("order_id", "")[:MAX_ORDER_ID_LENGTH],
        "reason": request.form.get("reason", "")[:MAX_ADMIN_REASON_LENGTH],
    }
    if package_id not in {package["id"] for package in packages}:
        return show(PACKAGE_CHOICE_ERROR, typed, 400)
    order_id, error = clean_order_id(request.form.get("order_id", ""))
    if error:
        return show(error, typed, 400)
    reason, error = clean_admin_reason(request.form.get("reason", ""))
    if error:
        return show(error, typed, 400)

    now = utc_now()
    now_text = now.strftime(UTC_FORMAT)
    repeat_since = (now - timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS)).strftime(UTC_FORMAT)
    try:
        with db.transaction() as con:
            # A double click (or two admins at once) would give the same package twice. The same package for the
            # same student within the last minute is refused; a second one can be given after that.
            repeat = con.execute(
                """
                SELECT 1 FROM admin_actions
                JOIN purchases ON purchases.id = admin_actions.purchase_id
                WHERE admin_actions.action = 'add_purchase' AND admin_actions.user_id = ?
                  AND purchases.package_id = ? AND admin_actions.created_at > ?
                """,
                (student_id, package_id, repeat_since),
            ).fetchone()
            if repeat:
                purchase_id = None
            else:
                # The minutes are copied from the package at this moment (schema.sql: later price or size changes
                # never touch what was already given). INSERT ... SELECT adds nothing if the package was retired
                # since the page loaded.
                cursor = con.execute(
                    """
                    INSERT INTO purchases (student_id, package_id, minutes_purchased, external_order_id,
                                           purchased_at, created_at, updated_at)
                    SELECT ?, id, minutes_included, ?, ?, ?, ? FROM packages WHERE id = ? AND status = 'active'
                    """,
                    (student_id, order_id, now_text, now_text, now_text, package_id),
                )
                purchase_id = cursor.lastrowid if cursor.rowcount == 1 else None
                if purchase_id is not None:
                    con.execute(
                        "INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, reason, created_at, updated_at) "
                        "VALUES (?, 'add_purchase', ?, ?, ?, ?, ?)",
                        (g.user["id"], student_id, purchase_id, reason, now_text, now_text),
                    )
    except sqlite3.IntegrityError as error:
        # The order number is UNIQUE in schema.sql. Any other refusal is unexpected and goes on as a normal error.
        if "external_order_id" not in str(error):
            raise
        return show(ORDER_ID_TAKEN_ERROR, typed, 400)

    if repeat:
        return show(ADD_PURCHASE_REPEAT_ERROR, typed, 400)
    if purchase_id is None:
        # The package was retired between loading the page and sending it.
        return show(PACKAGE_CHOICE_ERROR, typed, 400)

    flash("Package added.")
    return redirect(url_for("admin_student_page", student_id=student_id))


@app.route("/admin/students/<int:student_id>/purchases/<int:purchase_id>/adjust", methods=["GET", "POST"])
@role_required("admin")
def admin_adjust_minutes(student_id, purchase_id):
    student = admin_student(student_id)
    purchase = admin_purchase(student_id, purchase_id) if student else None
    if purchase is None:
        abort(404)

    def show(error=None, form=None, status=200):
        # Hours can only change on an active purchase (restore a revoked one first).
        allowed = purchase["status"] == "active"
        if not allowed and error is None:
            error = PURCHASE_NOT_ACTIVE_ERROR
        return render_template(
            "admin_adjust.html", student=student, purchase=purchase, allowed=allowed, error=error,
            form=form or {"direction": "add"}, max_hours=MAX_ADJUST_HOURS, max_reason_length=MAX_ADMIN_REASON_LENGTH,
        ), status

    if request.method == "GET":
        return show()
    if purchase["status"] != "active":
        return show(status=400)

    direction = request.form.get("direction", "")
    typed = {
        "direction": direction,
        "hours": request.form.get("hours", "")[:20],
        "reason": request.form.get("reason", "")[:MAX_ADMIN_REASON_LENGTH],
    }
    if direction not in ("add", "remove"):
        return show(DIRECTION_ERROR, typed, 400)
    minutes, error = parse_hours(request.form.get("hours", ""))
    if error:
        return show(error, typed, 400)
    reason, error = clean_admin_reason(request.form.get("reason", ""))
    if error:
        return show(error, typed, 400)

    # Positive adds, negative removes. Removing more than is left would make the balance negative.
    change = minutes if direction == "add" else -minutes
    if purchase["minutes_left"] + change < 0:
        return show(
            f"Only {minutes_label(purchase['minutes_left'])} left on this package, so at most that can be removed.",
            typed, 400,
        )

    now_time = utc_now()
    now = now_time.strftime(UTC_FORMAT)
    repeat_since = (now_time - timedelta(seconds=ADD_PURCHASE_REPEAT_SECONDS)).strftime(UTC_FORMAT)
    with db.transaction() as con:
        # A double click would make the same change twice. The same amount on the same purchase within the last
        # minute is refused as a likely double click (the same rule as giving a package).
        repeat = con.execute(
            "SELECT 1 FROM admin_actions WHERE action = 'adjust_minutes' AND purchase_id = ? AND minutes_change = ? "
            "AND created_at > ?",
            (purchase_id, change, repeat_since),
        ).fetchone()
        if repeat:
            return show(ADJUST_REPEAT_ERROR, typed, 400)
        # The rules are repeated inside the UPDATE (this student's purchase, still active, balance stays at 0 or
        # more), so a booking made while the page was open can never push the balance below zero.
        # The purchases CHECK in schema.sql is a third lock on the same rule.
        changed = con.execute(
            """
            UPDATE purchases SET minutes_adjusted = minutes_adjusted + ?
            WHERE id = ? AND student_id = ? AND status = 'active'
              AND minutes_purchased + minutes_adjusted + ? - minutes_used >= 0
            """,
            (change, purchase_id, student_id, change),
        ).rowcount
        if changed == 1:
            con.execute(
                "INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, minutes_change, reason, "
                "created_at, updated_at) VALUES (?, 'adjust_minutes', ?, ?, ?, ?, ?, ?)",
                (g.user["id"], student_id, purchase_id, change, reason, now, now),
            )
    if changed != 1:
        purchase = admin_purchase(student_id, purchase_id)
        return show(PURCHASE_CHANGED_ERROR, typed, 400)

    flash(f"{'Added' if change > 0 else 'Removed'} {minutes_label(minutes)}.")
    return redirect(url_for("admin_student_page", student_id=student_id))


@app.route("/admin/students/<int:student_id>/purchases/<int:purchase_id>/<action>", methods=["GET", "POST"])
@role_required("admin")
def admin_purchase_action(student_id, purchase_id, action):
    if action not in PURCHASE_ACTIONS:
        abort(404)
    student = admin_student(student_id)
    purchase = admin_purchase(student_id, purchase_id) if student else None
    if purchase is None:
        abort(404)

    def allowed_now():
        # Revoke: active, with no session on it that has not ended (decision 4). Restore: revoked (decision 5).
        if action == "revoke":
            return purchase["status"] == "active" and purchase["upcoming_count"] == 0
        return purchase["status"] == "revoked"

    def blocking_sessions():
        return db.query(
            """
            SELECT sessions.id, sessions.start_at, sessions.minutes,
                   tutors.first_name AS tutor_first, tutors.last_name AS tutor_last
            FROM sessions
            JOIN users AS tutors ON tutors.id = sessions.tutor_id
            WHERE sessions.purchase_id = ? AND sessions.status = 'upcoming' AND sessions.end_at > ?
            ORDER BY sessions.start_at, sessions.id
            """,
            (purchase_id, utc_now().strftime(UTC_FORMAT)),
        )

    def show(error=None, typed="", status=200):
        allowed = allowed_now()
        blocked = action == "revoke" and purchase["status"] == "active" and purchase["upcoming_count"] > 0
        if not allowed and error is None:
            error = REVOKE_BLOCKED_ERROR if blocked else PURCHASE_ACTION_NOT_ALLOWED_ERROR
        return render_template(
            "admin_purchase_action.html", student=student, purchase=purchase, action=action,
            details=PURCHASE_ACTIONS[action], allowed=allowed, error=error, typed=typed,
            max_length=MAX_ADMIN_REASON_LENGTH, sessions=blocking_sessions() if blocked else [],
        ), status

    if request.method == "GET":
        return show()
    if not allowed_now():
        return show(status=400)

    typed = request.form.get("reason", "")
    reason, error = clean_admin_reason(typed)
    if error:
        return show(error, typed[:MAX_ADMIN_REASON_LENGTH], 400)

    now = utc_now().strftime(UTC_FORMAT)
    if action == "revoke":
        sql = (
            "UPDATE purchases SET status = 'revoked' WHERE id = ? AND student_id = ? AND status = 'active' "
            "AND NOT EXISTS (SELECT 1 FROM sessions WHERE sessions.purchase_id = purchases.id "
            "AND sessions.status = 'upcoming' AND sessions.end_at > ?)"
        )
        params = (purchase_id, student_id, now)
    else:
        sql = "UPDATE purchases SET status = 'active' WHERE id = ? AND student_id = ? AND status = 'revoked'"
        params = (purchase_id, student_id)
    with db.transaction() as con:
        changed = con.execute(sql, params).rowcount
        if changed == 1:
            con.execute(
                "INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, reason, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (g.user["id"], PURCHASE_ACTIONS[action]["code"], student_id, purchase_id, reason, now, now),
            )
    if changed != 1:
        purchase = admin_purchase(student_id, purchase_id)
        return show(status=400)

    flash(f"{purchase['package_name']}: {PURCHASE_ACTIONS[action]['done']}")
    return redirect(url_for("admin_student_page", student_id=student_id))


# ============================================================
# Admin: session fixes (milestone 8, step 4, Budom's decisions)
#   /admin/sessions/<session_id>/<outcome>    GET shows a confirm page with a reason box, POST makes the change
# Outcomes:
#   completed, missed   mark an ended, unmarked session (no 7-day limit, unlike tutors), or switch an existing mark
#   no-show             the tutor did not come: mark it Missed AND give the session's minutes back to its package
# A marked session never goes back to unmarked (decision 2), and a session that has not ended cannot be marked.
# Correcting a mark never changes hours by itself; the confirm page says so (decision 3).
# ============================================================

class UndoAdminChange(Exception):
    """Raised inside db.transaction() when one part of an admin change did not happen. db.transaction() then undoes
    every write already made in the block, so a change is saved completely or not at all."""


# Each outcome: the button label, the session status it sets, the done message, and what the confirm page says.
SESSION_OUTCOMES = {
    "completed": {
        "label": "Completed", "status": "completed", "done": "Marked Completed.",
        "explain": "The session counts as having happened. The hours stay used.",
    },
    "missed": {
        "label": "Missed", "status": "missed", "done": "Marked Missed.",
        "explain": "The session counts as missed by the family. The hours stay used.",
    },
    "no-show": {
        "label": "Tutor no-show", "status": "missed", "done": "Recorded as a tutor no-show. The hours went back to the package.",
        "explain": "The tutor did not come. The session is marked Missed and its hours go back to the package.",
    },
}

# What each session record says in the admin lists. {when} is the Boston start time, {tutor} the tutor's name.
SESSION_ACTION_WORDS = {
    "mark_completed": "marked the {when} session with {tutor} as Completed, for",
    "mark_missed": "marked the {when} session with {tutor} as Missed, for",
    "change_to_completed": "changed the {when} session with {tutor} to Completed, for",
    "change_to_missed": "changed the {when} session with {tutor} to Missed, for",
    "tutor_no_show": "recorded a tutor no-show for the {when} session with {tutor}, for",
}

# The admin home lists at most this many unmarked sessions, oldest first.
SESSIONS_TO_MARK_SHOWN = 50

# The student page lists at most this many past sessions, newest first.
ADMIN_PAST_SESSIONS_SHOWN = 50

SESSION_NOT_ENDED_ERROR = "This session has not ended yet, so it cannot be marked."
SESSION_ACTION_NOT_ALLOWED_ERROR = "This can't be done to this session right now. Go back to see where it stands."
NO_SHOW_ALREADY_ERROR = "A tutor no-show was already recorded for this session, so its hours were already given back."
NO_SHOW_REVOKED_ERROR = "This session's package is revoked. Restore it first, so the hours have somewhere to go."
SESSION_CHANGED_ERROR = "This session changed since the page loaded. Check where it stands and try again."

# Every column the admin session pages need. has_no_show is 1 when a tutor no-show was already recorded.
# {where} is one fixed condition from Python.
ADMIN_SESSION_SQL = """
    SELECT sessions.id, sessions.student_id, sessions.tutor_id, sessions.purchase_id, sessions.start_at,
           sessions.end_at, sessions.minutes, sessions.status,
           students.first_name AS student_first, students.last_name AS student_last,
           tutors.first_name AS tutor_first, tutors.last_name AS tutor_last,
           packages.name AS package_name, purchases.status AS purchase_status,
           EXISTS (SELECT 1 FROM admin_actions
                   WHERE admin_actions.action = 'tutor_no_show' AND admin_actions.session_id = sessions.id) AS has_no_show
    FROM sessions
    JOIN users AS students ON students.id = sessions.student_id
    JOIN users AS tutors ON tutors.id = sessions.tutor_id
    JOIN purchases ON purchases.id = sessions.purchase_id
    JOIN packages ON packages.id = purchases.package_id
    WHERE {where}
"""


def admin_session(session_id):
    """One session with the admin columns, or None."""
    if session_id > SQLITE_MAX_INTEGER:
        return None
    return db.query(ADMIN_SESSION_SQL.format(where="sessions.id = ?"), (session_id,), one=True)


def session_outcome_problem(session_row, outcome):
    """Why this outcome cannot be applied right now, as a message, or None when it can."""
    ended = session_row["end_at"] <= utc_now().strftime(UTC_FORMAT)
    status = session_row["status"]
    if status == "cancelled":
        return SESSION_ACTION_NOT_ALLOWED_ERROR
    if not ended:
        return SESSION_NOT_ENDED_ERROR
    if outcome == "no-show":
        if session_row["has_no_show"]:
            return NO_SHOW_ALREADY_ERROR
        if session_row["purchase_status"] != "active":
            return NO_SHOW_REVOKED_ERROR
        return None
    # Completed or Missed: from unmarked, or switching from the other mark. Setting the same mark again changes nothing.
    if status == SESSION_OUTCOMES[outcome]["status"]:
        return SESSION_ACTION_NOT_ALLOWED_ERROR
    return None


def session_outcomes_for(session_row):
    """The outcome buttons offered for a session in the admin lists, in a fixed order."""
    return [outcome for outcome in SESSION_OUTCOMES if session_outcome_problem(session_row, outcome) is None]


def sessions_to_mark():
    """Ended sessions nobody has marked yet, oldest first (decision 4), each with its buttons and whether the tutor
    can still mark it themselves (it ended less than MARK_WINDOW_DAYS days ago)."""
    now = utc_now().strftime(UTC_FORMAT)
    rows = db.query(
        ADMIN_SESSION_SQL.format(where="sessions.status = 'upcoming' AND sessions.end_at <= ?")
        + f" ORDER BY sessions.end_at, sessions.id LIMIT {SESSIONS_TO_MARK_SHOWN}",
        (now,),
    )
    window_start = mark_window_start()
    return [dict(row, outcomes=session_outcomes_for(row), tutor_can_mark=row["end_at"] > window_start) for row in rows]


def admin_past_sessions(student_id):
    """One student's ended sessions that were not cancelled, newest first, each with its buttons."""
    rows = db.query(
        ADMIN_SESSION_SQL.format(where="sessions.student_id = ? AND sessions.status <> 'cancelled' AND sessions.end_at <= ?")
        + f" ORDER BY sessions.start_at DESC, sessions.id DESC LIMIT {ADMIN_PAST_SESSIONS_SHOWN}",
        (student_id, utc_now().strftime(UTC_FORMAT)),
    )
    return [dict(row, outcomes=session_outcomes_for(row)) for row in rows]


@app.route("/admin/sessions/<int:session_id>/<outcome>", methods=["GET", "POST"])
@role_required("admin")
def admin_session_action(session_id, outcome):
    if outcome not in SESSION_OUTCOMES:
        abort(404)
    booked = admin_session(session_id)
    if booked is None:
        abort(404)

    def show(error=None, typed="", status=200):
        problem = session_outcome_problem(booked, outcome)
        return render_template(
            "admin_session_action.html", session_row=booked, outcome=outcome, details=SESSION_OUTCOMES[outcome],
            allowed=problem is None, error=error or problem, typed=typed, max_length=MAX_ADMIN_REASON_LENGTH,
            past_labels=PAST_LABELS,
            # Decision 3: switching a mark after a no-show refund leaves the hours as they are, so the page says so.
            switching_after_no_show=bool(booked["has_no_show"]) and outcome != "no-show",
        ), status

    if request.method == "GET":
        return show()
    if session_outcome_problem(booked, outcome) is not None:
        # Checked again on submit: the session may have changed since the page loaded.
        return show(status=400)

    typed = request.form.get("reason", "")
    reason, error = clean_admin_reason(typed)
    if error:
        return show(error, typed[:MAX_ADMIN_REASON_LENGTH], 400)

    now = utc_now().strftime(UTC_FORMAT)
    new_status = SESSION_OUTCOMES[outcome]["status"]
    old_status = booked["status"]
    try:
        with db.transaction() as con:
            if outcome == "no-show":
                # Missed, from any state but cancelled (an unmarked, Completed, or already Missed session), and only
                # if no no-show was recorded yet (schema.sql's admin_actions_one_no_show_per_session is a second lock).
                changed = con.execute(
                    "UPDATE sessions SET status = 'missed' WHERE id = ? AND status <> 'cancelled' AND end_at <= ? "
                    "AND NOT EXISTS (SELECT 1 FROM admin_actions "
                    "WHERE action = 'tutor_no_show' AND session_id = sessions.id)",
                    (session_id, now),
                ).rowcount
                if changed != 1:
                    raise UndoAdminChange()
                # The hours go back through the purchase's admin adjustment, the same column step 3 uses, so the
                # balance math stays purchased + adjusted - used everywhere. Only an active purchase gets them.
                if con.execute(
                    "UPDATE purchases SET minutes_adjusted = minutes_adjusted + ? WHERE id = ? AND status = 'active'",
                    (booked["minutes"], booked["purchase_id"]),
                ).rowcount != 1:
                    # The session already changed above. Raising undoes it too, so it is all or nothing.
                    raise UndoAdminChange()
                # Two records, one per change: the no-show on the session, and the hours on the purchase.
                con.execute(
                    "INSERT INTO admin_actions (admin_id, action, user_id, session_id, reason, created_at, updated_at) "
                    "VALUES (?, 'tutor_no_show', ?, ?, ?, ?, ?)",
                    (g.user["id"], booked["student_id"], session_id, reason, now, now),
                )
                con.execute(
                    "INSERT INTO admin_actions (admin_id, action, user_id, purchase_id, session_id, minutes_change, "
                    "reason, created_at, updated_at) VALUES (?, 'adjust_minutes', ?, ?, ?, ?, ?, ?, ?)",
                    (g.user["id"], booked["student_id"], booked["purchase_id"], session_id, booked["minutes"],
                     reason, now, now),
                )
            else:
                # Repeats the page's rules: ended, not cancelled, and still in the state the page saw.
                if con.execute(
                    "UPDATE sessions SET status = ? WHERE id = ? AND status = ? "
                    "AND status IN ('upcoming', 'completed', 'missed') AND end_at <= ?",
                    (new_status, session_id, old_status, now),
                ).rowcount != 1:
                    raise UndoAdminChange()
                # From unmarked it is a first mark; from the other mark it is a correction.
                code = ("mark_" if old_status == "upcoming" else "change_to_") + new_status
                con.execute(
                    "INSERT INTO admin_actions (admin_id, action, user_id, session_id, reason, created_at, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (g.user["id"], code, booked["student_id"], session_id, reason, now, now),
                )
        changed = 1
    except UndoAdminChange:
        # db.transaction() undid every write made inside the block before the exception got here.
        changed = 0
    if changed != 1:
        booked = admin_session(session_id)
        return show(SESSION_CHANGED_ERROR, typed[:MAX_ADMIN_REASON_LENGTH], 400)

    flash(f"{booked['student_first']} {booked['student_last']}, {boston_time(booked['start_at'])}: "
          f"{SESSION_OUTCOMES[outcome]['done']}")
    # Back to the student's admin page, where the session and the hours can be checked.
    return redirect(url_for("admin_student_page", student_id=booked["student_id"]))


# ============================================================
# Admin: message logs (milestone 8, step 5, Budom's decisions)
#   /admin/conversations/<conversation_id>    GET: the reason form, or the whole thread while unlocked
#                                             POST: record the reason, which unlocks the thread for a while
# Many students are minors, so reading their messages is on record every time (decision 2): an admin types a
# reason, which is saved as a view_conversation record, and that unlocks the thread for that admin for
# ADMIN_READ_ACCESS_MINUTES (decision 3). Admins can only read: no send form, and reading never moves anyone's
# read marker, so nobody's "New" count changes and nobody is notified (decision 4). The whole thread is shown,
# oldest first, with no cap (decision 5).
# ============================================================

# Decision 3: how long one reason unlocks one thread for one admin.
ADMIN_READ_ACCESS_MINUTES = 30

# How each writer is named in the admin log: full name and role, so it is always clear who wrote what.
ADMIN_SENDER_ROLE_WORDS = {"student": "student", "parent": "parent", "tutor": "tutor"}


def admin_student_threads(student_id):
    """One student's threads, newest activity first, with the tutor's name and the number of messages."""
    return db.query(
        """
        SELECT conversations.id, conversations.updated_at,
               tutors.first_name AS tutor_first, tutors.last_name AS tutor_last,
               (SELECT count(*) FROM messages WHERE messages.conversation_id = conversations.id) AS message_count
        FROM conversations
        JOIN users AS tutors ON tutors.id = conversations.tutor_id
        WHERE conversations.student_id = ?
        ORDER BY conversations.updated_at DESC, conversations.id DESC
        """,
        (student_id,),
    )


def admin_read_access_until(conversation_id):
    """When the logged-in admin's access to this thread ends, as UTC text, or None if it is locked.

    Access comes from this admin's own newest view_conversation record for this thread. Another admin's reason
    never unlocks it, so every admin who reads has their own reason on record.
    """
    row = db.query(
        "SELECT max(created_at) AS unlocked_at FROM admin_actions "
        "WHERE action = 'view_conversation' AND conversation_id = ? AND admin_id = ?",
        (conversation_id, g.user["id"]),
        one=True,
    )
    if row["unlocked_at"] is None:
        return None
    unlocked_at = datetime.strptime(row["unlocked_at"], UTC_FORMAT).replace(tzinfo=timezone.utc)
    until = unlocked_at + timedelta(minutes=ADMIN_READ_ACCESS_MINUTES)
    # Still open only while "now" is before the end.
    return until.strftime(UTC_FORMAT) if utc_now() < until else None


@app.route("/admin/conversations/<int:conversation_id>", methods=["GET", "POST"])
@role_required("admin")
def admin_conversation(conversation_id):
    if conversation_id > SQLITE_MAX_INTEGER:
        abort(404)
    thread = db.query(
        """
        SELECT conversations.id, conversations.student_id,
               students.first_name AS student_first, students.last_name AS student_last,
               tutors.first_name AS tutor_first, tutors.last_name AS tutor_last
        FROM conversations
        JOIN users AS students ON students.id = conversations.student_id
        JOIN users AS tutors ON tutors.id = conversations.tutor_id
        WHERE conversations.id = ?
        """,
        (conversation_id,),
        one=True,
    )
    if thread is None:
        abort(404)

    def show_locked(error=None, typed="", status=200):
        # The reason form. Nothing from the thread is shown, not even a preview, until a reason is on record.
        return render_template(
            "admin_conversation.html", thread=thread, unlocked=False, error=error, typed=typed,
            max_length=MAX_ADMIN_REASON_LENGTH, access_minutes=ADMIN_READ_ACCESS_MINUTES,
        ), status

    if request.method == "POST":
        typed = request.form.get("reason", "")
        reason, error = clean_admin_reason(typed)
        if error:
            return show_locked(error, typed[:MAX_ADMIN_REASON_LENGTH], 400)
        now = utc_now().strftime(UTC_FORMAT)
        db.execute(
            "INSERT INTO admin_actions (admin_id, action, user_id, conversation_id, reason, created_at, updated_at) "
            "VALUES (?, 'view_conversation', ?, ?, ?, ?, ?)",
            (g.user["id"], thread["student_id"], conversation_id, reason, now, now),
        )
        # Back to the same address as a fresh GET, so a browser refresh never records the reason twice.
        return redirect(url_for("admin_conversation", conversation_id=conversation_id))

    access_until = admin_read_access_until(conversation_id)
    if access_until is None:
        return show_locked()

    # Every message, oldest first (decision 5). Full names and roles, never emails or phone numbers.
    # Only reads: nothing here touches conversation_reads, so nobody's "New" marker moves (decision 4).
    rows = db.query(
        """
        SELECT messages.body, messages.created_at,
               senders.first_name, senders.last_name, senders.role
        FROM messages
        JOIN users AS senders ON senders.id = messages.sender_id
        WHERE messages.conversation_id = ?
        ORDER BY messages.id
        """,
        (conversation_id,),
    )
    messages = [
        {
            "body": row["body"], "created_at": row["created_at"],
            "sender": f"{row['first_name']} {row['last_name']} ({ADMIN_SENDER_ROLE_WORDS.get(row['role'], row['role'])})",
        }
        for row in rows
    ]
    return render_template(
        "admin_conversation.html", thread=thread, unlocked=True, messages=messages, access_until=access_until,
    )
