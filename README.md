# HSA Tutoring

A tutoring website for Harvard Student Agencies (HSA), built by Marcus Knight and Budom Ezeani as a CS50 final project.

Video: https://youtu.be/Bp7ZVlR3ER8

## What it is

HSA Tutoring connects families with Harvard student tutors. HSA's current platform exposed private user data on public pages (see SECURITY.md), so this is a rebuild from scratch, written to keep private fields private.

The site has four kinds of accounts:

- **Students and parents** browse tutors, book and cancel sessions with the hours in their packages, see upcoming and past sessions on a dashboard, and message their tutors. A parent manages one or more children, and a young child can have no login at all.
- **Tutors** see their schedule, add meeting links, mark sessions Completed or Missed, cancel when needed, and set the hours they are open.
- **Admins** (HSA staff) approve and hide tutors, give packages and change hours, fix session marks, record tutor no-shows (which give the hours back), and read message logs after recording a reason.

Every person and email in the sample data is made up (all emails use example.edu).

## Requirements

- Python 3 (built and tested on Python 3.14)
- macOS or Linux with a terminal. Windows works too, with the Windows versions of the commands below.

No other software is needed. The database is SQLite, which comes with Python.

## Setup (once)

From the project folder:

1. Create a virtual environment and install the three packages in requirements.txt:
   ```
   python3 -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```
2. Make the settings file. Copy the template:
   ```
   cp .env.example .env
   ```
   Then make a secret key:
   ```
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
   Open `.env` and replace `replace-me-with-a-long-random-string` with the key that command printed.
3. Build the database with the sample data:
   ```
   python seed.py
   ```
   This creates `tutoring.db` and prints how many rows each table got. The database file is never committed, so this step is needed on every new copy. Running it again wipes the database and starts fresh.

## Running the site

```
source venv/bin/activate
flask run
```

Then open http://127.0.0.1:5000 in a browser. Stop the server with Control-C.

`flask run --debug` reloads the site after every code change, which helps while building. Debug mode is for a laptop only, never a real server.

## Sample logins

Every sample account uses the same password: `dev-password-123`

| Account | Email | Good for trying |
|---|---|---|
| Admin | `admin@example.edu` | Admin home (`/admin`): student search, the To mark list (empty until a session ends without a mark), tutor approvals (Morgan Hayes is waiting), packages and hours, message logs |
| Tutor | `avery.lin@example.edu` | My schedule (`/tutor`): meeting links, marking, cancelling, open times (`/tutor/times`), messages |
| Student | `ella.brooks@example.edu` | Dashboard, booking from a tutor's page, a message thread with Avery |
| Student | `noah.kim@example.edu` | A package with one extra hour on top of what was bought |
| Parent | `paula.rivera@example.edu` | Two children (Sofia and Diego) with no logins of their own, booking for a child, a message thread as a parent |
| Parent | `marco.rivera@example.edu` | A parent with no children linked yet, for trying link codes |
| Pending tutor | `morgan.hayes@example.edu` | A tutor whose profile is not public until an admin approves it |

The sample data has 21 approved tutors (some online only, some in person only, with different open hours) and 10 students. Every other sample account logs in the same way: `first.last@example.edu` in lowercase (for example `hannah.park@example.edu`, or `liam.oneil@example.edu` for Liam O'Neil). Public pages hide tutors' full last names, so the admin pages are the place to look them up.

New accounts can also be made at `/signup`.

## A short tour

1. Without logging in, open **Find a tutor** (`/tutors`). Filter by subject or format, search by keyword, and open a tutor's profile to see reviews and open times.
2. Log in as Ella. Pick an open time on Avery's profile, choose a package, and book. The session shows up on the dashboard, and the package's hours go down. Cancel it (more than 24 hours ahead) and the hours come back.
3. Open **Messages**. Ella and Avery already have a thread.
4. Log out and log in as Avery. My schedule shows Ella's session. Add a meeting link, and open **Open times** to add or remove hours.
5. Log in as the admin. Look up a student, give a package, add or remove hours, and see every change in the record with its reason.

## Running the tests

```
source venv/bin/activate
python -m unittest discover tests
```

The last line should say `OK`. On a fresh clone it says `OK (skipped=7)`: those 7 tests check the local git hooks, which a fresh clone does not have installed yet. The tests build their own temporary databases, so they never touch `tutoring.db`.

## Files

- `app.py`: every page (route) and the rules for who can see and do what
- `auth.py`: password, email, and name checks, plus login helpers
- `db.py`: the database connection, queries, and all-or-nothing transactions
- `schema.sql`: every table, plus database rules (triggers) for booking, hours, marking, and messages
- `seed.py`: builds the database with the sample data
- `templates/`: the HTML pages
- `static/styles.css`: the site's styles
- `tests/`: the test suite
- `DESIGN.md`: how it was built and why
- `PROGRESS.md`: a dated log of every work session
- `CONTRIBUTING.md`: the rules Budom and I follow as a two-person team
- `SECURITY.md`: the problem with the current platform, and how this rebuild avoids it
- `CRM_LAYOUT.md`: notes on the layout of HSA's current admin pages (no real data)
