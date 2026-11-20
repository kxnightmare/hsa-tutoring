# Progress Log

My running log for this project. Newest entries at the bottom.
Each entry: what I did, current state, what is next, decisions, and my to-dos.

---

## 2026-11-20 (Session 1)

**What I did**
- Wrote down the project goal and scope.
- Moved the project notes out of ~/Downloads into a dedicated project folder: ~/Projects/hsa-tutoring.
- Created this PROGRESS.md.

**Current state**
- No code yet. No git repository yet.

**Decisions**
- Project lives in ~/Projects/hsa-tutoring (keeps git away from unrelated personal files in Downloads).
- Progress is tracked in this PROGRESS.md and in git commits.
- Tech stack: Flask, SQLite via built-in sqlite3, Jinja + plain HTML/CSS/JS, werkzeug password hashing, Flask built-in sessions, python-dotenv for secrets.

**Next**
- Settle the tech stack.
- Write a milestone plan for the base case.
- Set up the project skeleton and git.

---

## 2026-11-20 (Session 1, milestone 0 done)

**What I did**
- Wrote the base case plan (milestones 0 to 9, see below).
- Built the skeleton: app.py (one route, "/"), templates/layout.html + index.html, static/styles.css, requirements.txt (Flask 3.1.3, python-dotenv 1.2.4), .gitignore, .env.example. Real .env created locally with a random SECRET_KEY.
- Created venv/ and installed packages into it.
- Ran git init and made my first commit. Checked that .env and venv/ are not tracked.
- Learned: the Terminal app, repository, staging (git add), commit (git commit -m).

**Current state**
- "Hello HSA" page runs with `source venv/bin/activate` then `flask run`, at http://127.0.0.1:5000.

**Decisions**
- Comment basically every part of the code, so I can come back later and understand it.

**Base case plan**
0. Skeleton and git (DONE)
1. Database schema and dummy data seed script
2. Tutor directory and search (public fields only)
3. Tutor profile page
4. Accounts and login (hashing, CSRF, login_required, roles)
5. Booking (deduct package hours, no double-booking)
6. Student dashboard
7. Admin view
8. Optional: simple reload-based messaging
9. Security pass, README, CS50 design notes

**To do**
- Decide with Budom how to split work (learn branches once GitHub is connected).

---

## 2026-11-20 (Session 1, GitHub connected)

**What I did**
- Created a private GitHub repo: https://github.com/kxnightmare/hsa-tutoring
- Ran `gh auth setup-git`, added remote `origin`, pushed `main` with `git push -u origin main`.
- Learned: remote, origin, push, pull (pull matters once Budom joins).
- Checked: repo is PRIVATE, .env is not on GitHub.

**To do**
- Add Budom as a collaborator: GitHub repo page > Settings > Collaborators > Add people.
- Agree with Budom on how to split work, and learn branches before we both start editing.

---

## 2026-11-20 (Session 1, plan revised after feature check)

**What I did**
- Compared my plan to the current HSA/TutorOcean features using public pages (tutoring.hsa.net, corp.tutorocean.com). The live tutor site is a JavaScript shell and could not be read; I did NOT touch its data feed.
- Designed the milestone 1 schema (users, tutor_profiles, subjects, tutor_subjects, availability_slots, packages, sessions, reviews). 1-hour slots, packages never expire.

**Decisions**
1. Keyword search (name, headline, bio, subject) added to milestone 2.
2. sessions table gets a `meeting_link` column (dashboard "Join" button).
3. Messaging is now REQUIRED (simple reload-based version), not optional.
4. New small tutor view: tutor sees upcoming sessions and adds/removes own time slots.

**Revised base case plan**
0. Skeleton and git (DONE)
1. Database schema and dummy data seed script
2. Tutor directory and search (filters, sort, keyword search; public fields only)
3. Tutor profile page
4. Accounts and login (hashing, CSRF, login_required, roles)
5. Booking (deduct package hours, no double-booking)
6. Student dashboard (with Join link)
7. Tutor view (upcoming sessions, manage own slots)
8. Admin view
9. Messaging (reload-based)
10. Security pass, README, CS50 design notes

---

## 2026-11-20 (Session 2, milestone 1 done)

**What I did**
- Studied the layout of the current HSA admin CRM (pages and columns only, no records opened, no data copied). Notes in CRM_LAYOUT.md.
- Designed the data so it can connect to a CRM later: rows are never deleted (status columns instead), every table has created_at/updated_at, all times are stored in UTC and shown in Boston time.
- Packages question answered by the CRM: hours belong to a purchase, not to the student. A student can have several purchases, each with its own balance.
- All time balances are stored as whole minutes (not decimal hours like 0.67) and prices as whole cents, to avoid rounding errors.
- Built all 10 tables in schema.sql: users, tutor_profiles, subjects, tutor_subjects, availability_slots, packages, package_tutors, purchases, sessions, reviews.
- The database itself enforces the booking rules: no double booking for a tutor or a student, minutes come out of the purchase when a session is booked and go back when it is cancelled, a balance can never go negative, only approved tutors assigned to the package can be booked, and availability slots switch between open and booked automatically.
- Built db.py (one place to open the database, foreign keys always on, query()/execute() helpers that require `?` parameters, `flask init-db` command).
- Built seed.py: rebuilds the database with fake dummy data (all emails use example.edu).
- Tests in tests/ cover every table rule, SQL injection, prompt and script injection stored as plain data, CSV formula injection, impossible dates, daylight saving time, db.py, the seed script, and repo safety. A local pre-commit hook runs them before every commit.

**Bugs the tests caught along the way**
- `flask init-db` crashed because the command ran without the app context.
- A null character inside a GLOB pattern silently switched off the line-break rule for session locations.
- Availability slots did not follow bookings (a cancelled session kept its slot booked, a 2-hour session only blocked one hour). Fixed with triggers.

**Current state**
- Milestone 1 is complete. `venv/bin/python seed.py` builds a full dummy database.
- One known gap: SQLite ignores capital letters only for A to Z, so `JOSÉ@` and `josé@` count as different emails. Fix in Python (lowercase every email) at milestone 4.

**Next**
- Study the whole schema, db.py, seed.py, and tests until I can explain every rule.
- Next session: practice with small exercises and trivia on what was built.
- Then milestone 2: tutor directory and search.

**Rules I follow**
- Every new feature gets new tests, and new edge-case tests get added before each commit.
- Always use `?` placeholders in SQL. Never paste user input into a query.
