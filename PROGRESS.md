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

---

## 2026-11-28 (Session 4, milestone 2 done)

**What I did**
- Worked on a branch for the first time (`milestone-2`), so `main` stays safe until the milestone works.
- Wrote the directory query myself in sqlite3, step by step: JOIN users to tutor_profiles, pick only public columns, filter with WHERE, then GROUP BY + GROUP_CONCAT to fit each tutor's subjects into one row.
- Built `/tutors`: one card per tutor with name (display name or first name + last initial), headline, subjects, rating, next opening in Boston time, and Online / In person tags.
- Filters: subject dropdown and format dropdown. Keyword search over first name, display name, headline, bio, and subject names.
- Sorting: Recommended, Soonest available, Name (A to Z).
- Added tests/test_directory.py (47 tests). Full suite: 179 passing, 1 expected failure.

**Concepts I learned**
- JOIN, LEFT JOIN (keeps tutors with no subjects), GROUP BY, GROUP_CONCAT, aggregates (COUNT, AVG, MIN), subqueries, EXISTS.
- SQL is written SELECT-first but runs FROM/JOIN, WHERE, GROUP BY, SELECT, ORDER BY.
- Status checks for a LEFT JOIN go inside ON, not WHERE, or the tutor disappears.
- Query strings (`?subject=3`) and `request.args`. Never trust URL values: check every one against a fixed list.
- `?` placeholders cannot be used for ORDER BY or column names, so visitors pick a key from a dictionary and the SQL always comes from my code.
- In LIKE, `%` and `_` are wildcards even inside a `?` value, so they need escaping.
- Jinja comments `{# #}` are stripped on the server. HTML comments `<!-- -->` are sent to every visitor, and Jinja still runs code inside them.

**Decisions**
- Privacy: the query never selects emails, student numbers, full last names, or password hashes. Last names are not searchable, so a guess cannot confirm someone's last name.
- "Recommended" = tutors with 3+ visible student reviews first, by average rating. Everyone else after, most reviews first. Ties by name.
- Format is one dropdown (Any / Online / In person) instead of two checkboxes, because two checked boxes are ambiguous.
- A tutor shows publicly only if approved AND searchable AND the account is active.

**Bugs found along the way**
- The directory ignored `searchable` (the CRM's "Hide from search" switch), so a hidden tutor would still show. Seed data hid it because every approved tutor is searchable. Fixed and tested (removing the fix makes 28 tests fail).
- Template notes were HTML comments, readable through View Page Source, and one had `{{ value }}` inside that Jinja rendered as blank. Switched every template to Jinja comments and added a test that no `<!--` reaches the page.

**Next**
- Merge `milestone-2` into `main` and push.
- Milestone 3: tutor profile page (`/tutors/<id>`), and make each card link to it.

---

## 2026-11-30 (Session 5, work split with Budom)

**What I did**
- Started the `milestone-3` branch for the tutor profile page.
- Helped Budom set up the project on his laptop: clone, venv, his own `.env` and SECRET_KEY, seed database, tests, and the local git hooks.
- Agreed with Budom on how to split the remaining milestones.

**Work split (agreed with Budom)**

| Milestone | Owner |
|---|---|
| 3. Tutor profile page | Marcus |
| 4. Accounts and login | Budom |
| 5. Booking | Marcus |
| 6. Student dashboard | Marcus |
| 7. Tutor view | Budom |
| 8. Admin view | Budom |
| 9. Messaging | Whoever is free first |
| 10. Security pass, README, CS50 design notes | Both |

**Why this split**
- Milestones 5 to 9 all need login, so milestone 4 starts now, at the same time as milestone 3.
- I take the student path (profile, booking, student dashboard). Booking runs on the database triggers I built in milestone 1.
- Budom takes login plus the tutor and admin views, which build straight on top of roles and login checks.

**How Budom and I share one repo**
- Nobody commits straight to `main`. Every task gets its own branch.
- Before starting a branch: `git switch main`, then `git pull`.
- When a branch is done: push it, open a pull request on GitHub, and the other person reviews it before it merges.
- Login (milestone 4) and booking (milestone 5) get an extra careful review, since they touch passwords and money.
- Keep branches small and merge often, since Budom and I both edit `app.py`.

**Next**
- Me: milestone 3, step 1 (the `/tutors/<id>` route and the lookup query).
- Budom: milestone 4 on the `milestone-4` branch.

---

## 2026-11-30 (Marcus, milestone 3 done)

**What I did**
- Built the tutor profile page at `/tutors/<id>`: photo, name, headline, rating, online / in person, subjects, bio, reviews, and open times.
- Made every directory card link to its tutor's profile. The whole card is clickable, but there is still only one real link per card for screen readers.
- Moved the three public rules (active account, approved, searchable) into one shared list, `PUBLIC_TUTOR_CONDITIONS`, used by both `/tutors` and `/tutors/<id>`.
- Added tests/test_profile.py (93 tests). Full suite: 272 passing, 1 expected failure.

**Concepts I learned**
- URL variables: `<int:tutor_id>` puts the number from the URL into the function. Non-numbers never reach the code.
- `abort(404)` stops a route early with a "Not Found" page.
- `url_for` builds links from the route's function name, so links stay right if a URL pattern changes.
- Grouping times by day has to happen after converting to Boston time. Midnight UTC is still the evening before in Boston.
- Putting "now" in its own small function (`utc_now()`) lets tests freeze the clock with `patch`.
- A sabotage check: break a rule on purpose and confirm the tests fail. Tests that cannot fail prove nothing.
- `flask run` without `--debug` keeps the old templates until a restart, while CSS updates right away. `--debug` reloads automatically, but its error page can run code, so it is for my laptop only.

**Decisions**
- A hidden tutor and an id that does not exist get the exact same 404 page, so guessing numbers reveals nothing.
- Reviews are anonymous ("Student · March 2025"). Many students are minors, and a name on a review proves that person was tutored. The query selects no student columns at all.
- Only `student_to_tutor` reviews that are visible show. A tutor's notes about a student are never public.
- Open times show only open slots in the next 14 days. Booked slots are left out, because they would reveal when another student has a session.
- Bios and review comments keep their line breaks with CSS (`white-space: pre-line`), never with `|safe`. The profile page has no `|safe` at all.

**Bugs found along the way**
- A huge number in the URL (`/tutors/99999999999999999999`) crashed the page with a 500, because SQLite cannot hold numbers that big. Now it is a normal 404.
- Flask accepts full-width digits (`/tutors/１`) and leading zeros (`/tutors/004`). Harmless, because they still pass through the public rules, and tests now prove a hidden tutor cannot be reached that way.

**Known gaps (later)**
- "All tutors" on a profile goes back to the full list and drops any filters. The browser Back button keeps them.
- On the autumn clock-change day, two different slots can both read "1:00 AM".
- Production must run with debug off (add to the milestone 10 security pass).

**Next**
- Merge milestone 3 into `main` through a pull request.
- Milestone 5 (booking) once Budom's login (milestone 4) is merged.

---

## 2026-11-30 (Session 6, new way of working with Budom)

**What changed**
- After talking with the CS50 TF, Budom and I agreed on a new setup: all work happens on my laptop. On Budom's milestones (4, 7, 8), Budom sits at the laptop and drives.
- Design choices on Budom's milestones are Budom's. Design choices on mine (3, 5, 6) are mine. For the shared ones (9, 10), the split gets agreed and written down before starting.
- Every commit on Budom's milestones lists Budom as a co-author, so GitHub credits both accounts. Progress entries for those milestones name both Budom and me in the heading.
- Only one milestone branch is open at a time, since there is only one laptop.
- Updated CONTRIBUTING.md to match. The milestone split from Session 5 stays the same.
- Correction to Session 5: the setup on Budom's laptop was planned but never finished, and is no longer needed.

**Why**
- One laptop means one repo, one database, and one set of git hooks, with no setup to repeat and no merge conflicts between two copies.
- Budom still owns his milestones and the credit for them, and the git history shows it.

**Next**
- Milestone 4 (accounts and login), with Budom driving and making the design calls.

---

## 2026-12-01 (Budom and Marcus, milestone 4)

Milestone 4 was mine (Budom). I drove and made the design calls, and Marcus was with me for the parts that touch his milestones.

**What I did**
- CSRF protection on every form with Flask-WTF. A form without a valid token is refused, with a friendly "This form expired" page.
- Emails are lowercased and normalized in Python (`auth.normalize_email`), which fixed the milestone 1 known gap (`JOSÉ@` and `josé@` counted as two emails). The old expected-failure test now passes normally.
- Parent accounts: a new `parent` role and a `parent_students` table, so one parent manages several children. A child added by a parent has no email or password; the parent logs in for them.
- New tables: `student_profiles` (graduation year, optional parent contact), `student_intake` and `student_intake_subjects` (welcome answers), and `failed_logins` (rate limiting).
- Login and logout (`/login`, `/logout`), with a "Keep me signed in" option and rate limiting.
- Permissions: `login_required`, `role_required`, and `can_act_for(student_id)`, plus an `/account` page.
- Sign-up for students and parents (`/signup`), then a welcome step: students answer three questions, parents add each child (`/children/new`).
- `db.transaction()` in `db.py`, so an account and its profile are saved together or not at all.
- Tests: 280 at the start, 604 now. Every step ran the full suite before and after, added edge-case tests, and had a sabotage check (break each rule, confirm a test fails, put it back).

**Decisions (mine)**
- Flask-WTF for CSRF instead of writing it by hand.
- Sign-up includes graduation year and an optional parent contact (first name, last name, email: all three or none).
- Real parent accounts with linked children, because siblings are common at HSA. Marcus agreed, since booking (milestone 5) and the student dashboard (milestone 6) will use `can_act_for`.
- The child being acted for is always in the page address (like `/students/18/welcome`), never hidden in the login cookie, so two tabs for two kids can't get mixed up.
- Graduation years from this year up to 13 years ahead, so a kindergartner starting in the fall fits. The range moves forward every year. The database only blocks nonsense years (outside 2000 to 2100).
- Passwords: at least 10 characters, at least one number, and at least one symbol (a space doesn't count). Typed twice at sign-up.
- Rate limiting built with a small table: 5 failed logins for one email locks it for 15 minutes, the same way for emails with and without an account.
- Login lasts until the browser closes, or 30 days with "Keep me signed in".
- `inactive` accounts can log in; `deactivated` ones get the same "Email or password is incorrect" as everyone else.
- After login, students and parents land on Find a tutor; tutors and admins on the home page. A safe "next" page wins.
- Not logged in: sent to log in, then back. Wrong role: a 403 page. Someone else's record: a 404 that looks exactly like "not found".
- Who can act for a student: the student, a parent with an active link, or an admin (even for a deactivated student). Tutors can't.
- A taken email at sign-up says so plainly, with a link to log in.
- The welcome step can be skipped (the account page reminds them). Afterward, Find a tutor opens filtered to the first subject and the format.
- A child's last name is filled in from the parent's. At most 10 children per parent.

**Concepts I learned**
- CSRF: a hidden token proves a form came from this site, not another one riding on the login cookie.
- Signed cookies: the login cookie holds only the user id, and editing it breaks the signature.
- Hashing: passwords are only ever stored scrambled, and `check_password_hash` compares without unscrambling.
- Same message and same timing for "no account" and "wrong password", so login reveals nothing.
- Session fixation: wipe the session right before logging someone in.
- Open redirects: only follow "next" addresses that stay on this site.
- Decorators: one `@login_required` line protects a whole page.
- Transactions: several writes saved together, or none at all.
- SQLite type affinity: an INTEGER column turns the text "2031" into the number 2031 before checking it.
- Checking every form twice: in Python for friendly messages, in the database as the safety net.

**Bugs found along the way**
- A forged cookie with a huge or odd user id crashed every page. Now it is treated as logged out.
- Browsers check `type="email"` boxes with old rules that reject accents, so `josé@example.edu` couldn't even submit the login form. Every email form now leaves the checking to the server.
- Several of my own tests could never fail (the sabotage check found them), so I fixed the tests.

**Shared files changed (for the pull request)**
- `schema.sql` and `seed.py`: new tables and a sample family (Paula Rivera with Sofia and Diego).
- `db.py`: the new `transaction()` helper.
- `templates/layout.html` and `static/styles.css`: additions only (login/sign-up links, account link, one-time messages, form styles).
- `tests/test_schema.py`: the expected-failure email test now goes through `normalize_email`. `tests/test_tables.py`: the table count became the list of table names.
- `tests/test_signup.py`: after sign-up, the page now goes to the welcome step instead of Find a tutor or Account (on purpose, in step 7).

**Known gaps (later)**
- The "email already exists" message at sign-up confirms that an account exists. The private fix needs email sending.
- Anyone can lock someone else's login for 15 minutes by typing their email wrong 5 times.
- The lockout is per email, so trying one password against many emails is not slowed down. A per-computer (IP) limit belongs in milestone 10.
- No limit on how many accounts one computer can create (same milestone 10 fix).
- Changing a password won't log out other browsers. Matters once password reset exists.
- No email verification and no password reset yet (both need email sending).
- A student who signed up alone can't be linked to a parent yet. Linking safely needs an invite email.
- `failed_logins` never deletes rows, so it keeps growing. Fine for now; an archive step could come in milestone 10.
- The welcome questions need checking with Denise and Kaylee.
- Production must set `SESSION_COOKIE_SECURE=1` and run with debug off.

**Next**
- Marcus and I read the pull request line by line before merging, since it touches passwords.
- Marcus: milestone 5 (booking), using `can_act_for` before every booking action.

---

## 2026-12-01 (Budom and Marcus, milestone 4 follow-up: closing the gaps)

Before milestone 5, Marcus and I closed every milestone 4 gap that did not need email sending. Branch `milestone-4-gaps`, four steps, one commit each. Tests went from 604 to 835, all passing.

**What I did**
1. Login limits (gaps 6, 7, 9). Failed logins now count per computer (IP address), sign-ups have a limit, and old records are deleted after 30 days.
2. Change password and "Log out everywhere else" (gap 8). A `session_version` counter on each account ends every other login.
3. Link codes (gaps 1 and 11, and duplicate students). A parent links to a student who already has an account with a one-time code, instead of "Add a child" making a second copy.
4. A child's own login, and removing links (gaps 10 and 12). A parent makes a setup code, the child sets up their own login on the same account, and parents and students can end a link.

**Decisions (mine)**
- Login lockout counts per email AND computer: 5 failures for one email from one computer in 15 minutes. Two wider limits stay: 50 per email from anywhere, 100 per computer across all emails. (This replaces my milestone 4 rule of 5 per email from anywhere, which let anyone lock someone out.)
- Sign-up limit: 10 per computer per hour, counting created logins, "email already exists" answers, and wrong setup codes.
- Failed logins, sign-up attempts, and wrong link codes are deleted after 30 days, automatically, whenever a new one is recorded.
- Change password is its own page. Wrong current passwords count toward the login limits. The browser that changed it stays logged in; every other one is logged out.
- A "Log out everywhere else" button on Account.
- Link codes last 24 hours, look like K7QM-4XRP (8 characters, no 0/O/1/I/L), and work once.
- Only a student with their own login can make a code for their account. For a child with no login, the parent who manages them makes it.
- A confirm step shows who a code links before anything is saved.
- A child with no login gets their own login through a setup code, so the parent never knows the child's password. The parent stays linked afterwards.
- A parent can stop managing a child if the child still has their own login or another parent.
- A student can remove a parent.

**Concepts I learned**
- IP addresses and proxies: behind a proxy, every visitor looks like the proxy. The real address arrives in a header anyone can fake, so it is only trusted for the number of proxies set in `TRUSTED_PROXY_COUNT`.
- IPv6: one connection usually owns a whole /64 block of addresses, so the limits count the block, not single addresses.
- A signed cookie cannot be taken back. A counter on the account (`session_version`) that every page compares with the cookie is how old logins are ended.
- Hashing one-time codes with SHA-256: fast hashing is fine for random codes, unlike passwords people choose.
- Partial unique indexes: "only one ACTIVE code per student" as a database rule.
- Defense in depth: Python checks give friendly messages, and the same rules in the database catch anything Python misses.
- `rowcount` after an UPDATE: if two people use the same code at the same moment, the second one changes no rows, so only one wins.

**Bugs and test gaps found along the way**
- `"²".isdigit()` is True in Python, but `int("²")` crashes, so the proxy setting now uses `int()` with a clear error.
- Sabotage checks found tests that could not fail: a logged-out test that CSRF refused before the login check ran, a code with one fixed character that still looked random, the 24 hours checked against the setting instead of my number, and a remove query that forgot which student. All fixed.
- Three old cookie tests would have passed for the wrong reason once cookies needed `session_version`, so they now carry a valid one.

**Shared files changed (for the pull request)**
- `schema.sql` and `seed.py`: an `ip` column on `failed_logins`, a `session_version` column on `users`, and new tables `signup_attempts`, `link_codes`, `link_code_failures`, and `login_setup_codes`. Two new sample parents with no children (Marco Rivera, Grace Brooks) for trying link codes.
- `templates/layout.html` was not changed. `static/styles.css`: additions only.
- `.env.example`: the `TRUSTED_PROXY_COUNT` setting.
- `tests/test_tables.py`: the new tables in the table list. `tests/test_failed_logins.py`: test inserts include an IP, and the sign-up outcomes test lists three outcomes. `tests/test_login.py`: the cookie test expects `session_version`, and three cookie tests carry a valid one.

**Milestone 4 gaps now closed**
- Lockout abuse (6), no per-computer limits (7), failed logins growing forever (9), password change not ending other logins (8), linking a student who signed up alone (1), a second parent (11), a child getting their own login (10), removing links (12).
- Partly closed: "email already exists" at sign-up (5) is now limited to 10 answers per computer per hour, and a blocked computer gets the limit message before any email is checked.

**Still open (later)**
- Email sending: email verification, password reset, and a fully private "email already exists" message. No milestone covers email yet; Marcus and I need to decide where it goes and which service to use.
- `booked_by` on sessions, so a removed parent's bookings can be traced. Belongs in milestone 5, since sessions are built there.
- Combining two accounts for one student (an old duplicate), and migrating TutorOcean families. Both are admin work, from HSA's authorized export only.
- The welcome questions still need checking with Denise and Kaylee.
- Production must set `SESSION_COOKIE_SECURE=1`, `TRUSTED_PROXY_COUNT` to the real number of proxies, and run with debug off.

**Designs for later (not decided yet)**
- Shopify and twins: pick the child on this site before checkout and pass a signed token through Shopify, so the order lands on the right student. Orders without a token wait in a holding table for an admin to assign. A self-serve "claim this order" only after emails are verified.
- Notifications: send to the student's own login email and every parent with an active link. Never to the unverified parent contact typed at sign-up.
- Migration: a staff-reviewed list matching each TutorOcean account to a student here, so parent-held hours land on the right child.

**Next**
- Marcus and I read this pull request line by line before merging, since it touches logins and passwords.
- Marcus: milestone 5 (booking), with `can_act_for` before every booking action and `booked_by` on sessions.

---

## 2026-12-02 (Marcus, milestone 5 done)

Booking. Branch `milestone-5`, three steps, one commit each. Tests went from 835 to 940, all passing.

**What I did**
1. Database rules for booking: `booked_by` (who booked), `cancelled_by_user` (who cancelled), and a rule that a new future session must sit inside the tutor's open slots.
2. Booking pages: open times on a tutor's profile link to booking, parents pick which child, then a form for length, package, and online or in person, ending on a confirmation page.
3. Each student's upcoming sessions, and cancelling.

**Decisions**
- Sessions are 1 or 2 hours. 2 hours is only offered when the tutor's next hour is open too.
- Book at least 12 hours ahead. Sooner times still show on the profile, without a link.
- Families cancel up to 24 hours before, and the minutes go back. After that they contact HSA. Admins can cancel any time before the start. Nobody cancels a session that has started.
- The family picks the package, oldest selected first, from the packages that cover this tutor and have hours left.
- In-person sessions need a location the family types (up to 200 characters, a public place).
- Every booking records which account booked it, and every cancellation which account cancelled.
- Admins use the same booking and cancel pages (a student picker comes with the admin pages in milestone 8).
- Logged-out visitors who click a time log in and come straight back to it.
- A parent with one child skips "Who is this session for?".
- After booking, a confirmation page. After cancelling, back to the upcoming list.
- No package that fits: the page explains and shows no form. A store link waits for the Shopify work.
- The sessions page lists upcoming sessions only, linked from Account. Past and cancelled sessions wait for the milestone 6 dashboard.

**Concepts I learned**
- Hours touched: dividing seconds since 1970 by 3600 gives the hour number, so a session's hours can be counted and matched against one-hour slots in SQL.
- Checking twice: the page checks the 12-hour notice and the 24-hour cancel line when the form opens AND when it is submitted, because time passes in between.
- `rowcount` after an UPDATE stops a double click from cancelling twice and refunding minutes twice.
- A test helper can be kept but taught a new shape (the profile times became links, so the helper reads the visible text).

**Bugs found along the way**
- The new open-slot rule caught a real bug in my own sample data: a 2-hour session from 7 to 9 PM, when tutors were only open until 8 PM. Moved to 6 to 8 PM.
- `booked_by` was not covered by "a booked session cannot be changed", so who booked could have been rewritten. Added to that rule.
- Sabotage checks found tests that could not fail: a parent of a different child booking or cancelling, a held slot with no session, the 12-hour notice checked against the setting instead of my number, and the 2-hour option looking at another tutor's next hour. All fixed.

**Shared files changed (for the pull request)**
- `schema.sql`: `sessions.booked_by` (required, never changes), `sessions.cancelled_by_user`, and three rules (who can book, open slots only for future upcoming sessions, who can cancel with a matching label).
- `seed.py`: sessions name who booked and who cancelled; one sample session moved inside the tutors' open hours.
- `static/styles.css`: additions only. `templates/layout.html`: not changed.
- `tests/test_tables.py`: the fixed test times moved from 2030 to 2025, so the old session tests keep testing their own rules instead of the new slot rule (which has its own tests). Bookings name `booked_by`, cancels name the account, and the two admin cancels became tutor cancels (that test world has no admin).
- `tests/test_directory.py`: its two session inserts name `booked_by`. `tests/test_profile.py`: the open-times helper reads the visible text now that times are links.

**Known gaps (later)**
- Bringing a cancelled session back (only possible straight in the database for now) does not check the tutor's slots again.
- 15-minute "Free Consultation" sessions are not bookable on the site yet (the database allows them inside one slot, for admins later).
- Online sessions show "the tutor adds the link" until tutors can add meeting links (milestone 7).
- No emails or reminders for bookings and cancellations (waits for email sending).
- Admins need a student picker to book from the tutor's page (milestone 8).

**Next**
- Budom and I read this pull request line by line before merging, since it touches money (package hours).
- Milestone 6 (Marcus): the student dashboard, with past and cancelled sessions and hours left per package.
- Milestone 7 (Budom): the tutor view, including meeting links.

## 2026-12-03 (Marcus, milestone 6 done)

The student dashboard. Branch `milestone-6`, three steps, one commit each. Tests went from 949 to 1022, all passing.

**What I did**
1. The dashboard page: `/dashboard` sends a student to their own page and a parent to a child chooser, and `/students/<id>/dashboard` shows upcoming sessions with a Join button and hours left per package. Students and parents now land there after logging in.
2. Past and cancelled sessions, the newest 20 of each.
3. My tutors: every tutor the student has had a past or upcoming session with, with a Book again link.

**Decisions**
- Students and parents land on the dashboard after logging in (it used to be Find a tutor). A parent with one child skips the chooser, the same as booking. A parent with no children sees how to add or link one.
- Join shows only for online sessions with a meeting link, from 15 minutes before the start until the end. Before that the page says when it opens, and the link is not even sent to the browser.
- Packages show hours left of the total (admin corrections included), oldest first. Used-up packages go in a smaller list. Revoked packages are hidden.
- Past and cancelled lists show the newest 20 each. Paging can come later.
- Cancelled sessions say which side cancelled (the family, the tutor, HSA), never which person.
- Missed sessions show in Past, labeled Missed. A session that ended but is not marked yet reads Ended, on the dashboard and on its own page.
- The old `/students/<id>/sessions` address redirects to the dashboard (strangers still get 404).
- My tutors leaves out tutors whose only sessions were cancelled, puts the most recent first, and shows Next session or Last session. A tutor who is no longer public keeps only the name, with "Not taking bookings right now" and no link.
- My tutors sits between Upcoming and Past.

**Concepts I learned**
- Sending only what the page needs: the meeting link is removed before the page is drawn unless the Join window is open, so it cannot be found in the page source days ahead.
- GROUP BY turns many sessions into one row per tutor, and MAX or MIN over a CASE picks the newest finished session or the soonest upcoming one (CASE gives NULL for the rest, and MAX and MIN skip NULL).
- A Flask signal (`template_rendered`) lets a test see exactly what data a template was given, not just the finished page.
- Two locks on one rule: a sabotage check cannot catch breaking one of them, because the other still holds. That is fine on purpose.

**Bugs found along the way**
- My own test expected "February 2030" for a purchase stored at midnight UTC on Feb 1, which is still Jan 31 in Boston. The page was right.
- A session marked completed before its end time would have left a tutor with no last or next date and crashed My tutors. Completed and missed sessions now always count as the last session.
- Sabotage checks found a test that could not fail (the meeting link removal), fixed with the template signal test.

**Shared files changed (for the pull request)**
- `templates/layout.html`: a Dashboard nav link for students and parents (addition only).
- `static/styles.css`: additions only (Join button, package and tutor lists, session labels).
- `templates/sessions.html` removed: the upcoming list now lives on the dashboard.
- Old tests updated to my new decisions, none deleted: 6 checks in `tests/test_login.py` and `tests/test_signup.py` now expect landing on `/dashboard` instead of `/tutors`. The 4 upcoming-list tests in `tests/test_cancelling.py` check the same things at the dashboard address, and the two that check cancelled sessions are left out now read only the Upcoming section (the dashboard has a Cancelled section too). The cancel test now expects the redirect back to the dashboard.

**Known gaps (later)**
- Sessions are only marked completed or missed straight in the database until tutors can mark them (milestone 7).
- The Join button needs tutors to add meeting links (milestone 7).
- No paging past the newest 20 sessions.
- The 15-minute Free Consultation package shows on the dashboard but cannot be booked on the site yet.
- No "buy more hours" link until the Shopify work.

**Next**
- Budom and I read this pull request before merging.
- Milestone 7 (Budom): the tutor view, including meeting links and marking sessions.

---

## 2026-12-03 (Budom and Marcus, milestone 7)

Milestone 7 was mine (Budom): the tutor view. I drove and made the design calls. Branch `milestone-7`, five commits (step 3 was split into 3a and 3b). Tests went from 1022 to 1159, all passing.

**What I did**
1. My schedule (`/tutor`): the tutor's own upcoming sessions and a line saying whether the profile is public, hidden, waiting for approval, or not approved. Tutors land here after logging in, and the nav has a My schedule link.
2. Meeting links (`/tutor/sessions/<id>/link`): add, change, or remove the link on an upcoming online session. This is what makes the family's Join button work (milestone 6).
3. (3a) Marking (`/tutor/sessions/<id>/mark/<outcome>`): a To mark section lists sessions that ended in the last 7 days and are not marked yet, each with Completed and Missed. A confirm page comes first, because a mark is final.
4. (3b) Cancelling (`/tutor/sessions/<id>/cancel`): a Cancel link on upcoming sessions that start 24 or more hours from now, with a confirm page.
5. Open times (`/tutor/times` and `/tutor/times/<date>`): a list of the next 28 days, and a page per day with a box for each hour. One Save adds and removes.

**Decisions (mine)**
- Tutors see a student's first and last name only. No emails or phone numbers, since many students are minors and messaging comes in milestone 9.
- Meeting links can be added any time before the session ends, on online sessions only. A link must start with `https://`, name a real site, and have no `@` before the site name (a common phishing trick). An empty box removes the link.
- Sessions are marked Completed or Missed only after they end, within 7 days, and a mark is final for the tutor. HSA fixes a wrong mark (milestone 8).
- Missed keeps the hours used: no refund. If the tutor was the one who missed, HSA fixes it by hand.
- Tutors can cancel up to 24 hours before the start, the same line families have. The hours go back to the family and the session reads "Cancelled by the tutor". No reason is asked for.
- When a tutor cancels, the freed hour comes off the calendar instead of reopening, so no other family books a time the tutor just said is not possible. It can be added back on the open times page.
- Open times: pick a day in the next 4 weeks, then check one-hour boxes in Boston time. Boxes run from 7 AM to 10 PM (the last hour ends at 11 PM).
- One form per day: open hours start checked, booked hours are checked and locked, unchecking removes, checking adds. Hours that have already started are hidden.
- Open hours can be removed any time. Booked hours cannot (cancel the session instead).
- Step order: schedule, links, marking, cancelling, open times.
- The database guards marks without looking at the clock (see the bug below). The time rules live in `app.py`.

**Concepts I learned**
- Checking ownership inside the lookup: every query has `tutor_id = ?` for the logged-in tutor, so another tutor's session is simply not found (404). Changing a number in the address shows nothing.
- Repeating every rule inside the UPDATE itself (own session, still upcoming, the time line). A double click, a second tab, or a page left open too long changes nothing, and `rowcount` says whether the change really happened.
- Database triggers as a second lock: a marked session can never be cancelled, so used hours can never be refunded by mistake, from any page or script.
- Time zones: a Boston date and hour become UTC with `ZoneInfo`, which knows daylight saving time. Hours from 7 AM to 10 PM exist exactly once on every day, even on the two clock-change days.
- Remembering what the page showed: the day form sends back which hours were open when it loaded, so an old copy of the page never removes an hour added somewhere else.
- Sabotage checks can miss on purpose when two locks guard one rule. Breaking one still leaves the other holding, and that is fine.

**Bugs found along the way**
- Two clocks. The database trigger I first wanted ("only mark a session after it ends") used the database's clock, which is always the real time. The tests set the app's clock to June 2030 so dates never go stale, which means a "past" test session is years in the future to the database. The trigger refused every marking test. The fix: the database keeps the rules that need no clock, and `app.py` checks the time with `utc_now()` and repeats it inside the UPDATE.
- A flaky test: one privacy check looked for the name "Dee" anywhere in a page, and the random CSRF token spelled "Dee" once in a few thousand runs. The test now blanks the token values before checking.
- The commit check treats the ending of Zoom's real web address as one of its banned words, so examples use `meet.google.com` and `zoom.example.com` instead.
- Sabotage checks found a test that never read the real page (the open times form), so it missed a broken hidden field. Two tests now load the page like a browser and send it back.

**Shared files changed (for the pull request)**
- `schema.sql`: two new triggers, `sessions_mark_only_from_upcoming` and `sessions_marked_cannot_be_cancelled`. Nothing else changed.
- `templates/layout.html`: a My schedule nav link for tutors (addition only).
- `app.py`: tutors land on `/tutor` after login, and `/dashboard` sends tutors there too.
- Old tests updated to my decisions, none deleted:
  - `tests/test_login.py` and `tests/test_dashboard.py`: tutors land on `/tutor` instead of the home page.
  - `tests/test_permissions.py`: CSRF token values are blanked before the "Dee" check (the flaky test above).
  - `tests/test_dashboard.py`: five tests used to add a past session as completed and then cancel it, which the database now refuses. They use a new helper, `add_cancelled_session`, that adds the same cancelled row directly.
  - `tests/test_tutor_view.py`: one link test used to switch a session straight from cancelled to completed. It now brings the session back to upcoming first.

**Known gaps (later)**
- A session that ends without a mark for 7 days stays "Ended" for the family until HSA marks it (milestone 8).
- Families are not told when a tutor cancels, beyond the dashboard. That needs email.
- The tutor's cancel confirm page has a "Back to Account" link (it shares a page with family cancelling) where "Back to my schedule" would fit better.
- The family cancel save (milestone 5) checks the status again inside its UPDATE but not the 24-hour line. The tutor cancel save checks both. Worth matching.
- Open times are one day at a time. No weekly repeating pattern yet.
- The seed data has no ended, unmarked sessions, so trying To mark needs one added by hand.

**Next**
- Marcus and I read the pull request before merging.
- Milestone 8 (mine): the admin view, including fixing wrong marks and the tutor no-show case.

---

## 2026-12-03 (Marcus, milestone 9 started)

**Who owns it**
- Milestone 9 (messaging) is mine. The split table says "whoever is free first", and my milestones 3, 5, and 6 are done while Budom works on milestone 8.
- Milestone 10 gets split into owned pieces once 8 and 9 are merged.

**Decisions**
- A student and a tutor can only message each other after at least one booking, so strangers cannot message students (many are minors). Any booking counts, even a cancelled one, since that is when a family most needs to reschedule.
- One thread per student and tutor. Parents read and write in their child's threads while their link is active.
- Messages are a permanent record: never edited or deleted.

**Plan**
1. Database tables and rules (`conversations`, `messages`).
2. A Messages inbox and a conversation page with a send form.
3. Unread counts in the nav, and Message links from the dashboard and the tutor schedule.

---

## 2026-12-03 (Marcus, milestone 9 done)

Messaging, reload-based. Branch `milestone-9`, three steps, one commit each. Tests went from 1162 to 1244, all passing.

**What I did**
1. Database tables and rules: `conversations` (one thread per student and tutor) and `messages`. A thread can only start after a booking, only the people in it can write, and messages can never be edited or deleted.
2. The pages: `/messages` (the inbox, newest thread first, plus a "Start a conversation" list) and `/messages/<student_id>/<tutor_id>` (one conversation with a send form). A Messages link in the nav for students, parents, and tutors.
3. Unread counts and Message links: a `conversation_reads` table keeps how far each person has read, the nav shows "Messages (N)", the inbox marks threads New, and Message links sit on the dashboard's My tutors list and on the tutor schedule.

**Decisions**
- Messaging opens only after at least one booking between the student and the tutor, so strangers cannot message students (many are minors). Any booking counts, even a cancelled one, since that is when a family most needs to reschedule.
- One thread per student and tutor. The student's parents read and write in the same thread while their link is active, so the family side always sees everything.
- Messages are a permanent record: no editing or deleting, enforced by the database.
- The conversation address is the pair itself, so a thread that does not exist yet still has a page. The first message creates the thread and the message together, or neither.
- New threads start from the inbox's "Start a conversation" list, and from the Message links.
- Tutors see a parent as "Name (parent)". The reader's own messages say "Me". Tutors appear by their public name, the same as on the directory. No emails or phone numbers anywhere.
- A conversation shows the newest 100 messages, oldest at the top, with a note when older ones exist.
- At most 30 messages per hour per person, counted across all threads.
- The nav counts threads with something new, not single messages. Each person has their own read marker, so a parent reading a reply does not hide it from the student.
- Admins get no messaging pages: reading message logs belongs to the admin view (milestone 8).

**Concepts I learned**
- LEFT JOIN keeps rows that have no match (pairs with no thread yet) and fills the missing columns with NULL.
- `ON CONFLICT ... DO NOTHING` and `DO UPDATE` ("upsert"): add a row, or use or change the one already there, in one statement. Two people starting the same thread at once both end up in one thread.
- A context processor gives every template a value, which is how the nav count shows on every page.
- Jinja escapes message text automatically, and `white-space: pre-line` keeps line breaks without ever allowing HTML.
- HTTP 429 means "too many requests", used for the send limit.

**Bugs found along the way**
- `schema.sql` drops every table before rebuilding, and the new tables were missing from that list, so reseeding crashed. The seed test caught it.
- The usual "touch updated_at" trigger would have overwritten a thread's time with the real clock, so threads could have sorted by when they were touched instead of by their newest message. `conversations` has no touch trigger; the newest message sets the time.
- The commit check blocked a second-person label for the reader's own messages (and some sample chat lines), since committed files stay in my voice. The label became "Me".
- Tests met the two clocks again: the database only allows a future session in an open slot by the real clock, and test time is 2030. Those tests book real open slots and move the test clock forward instead.
- Sabotage checks found three tests too weak to fail: the per-person send limit (the flood happened to be in thread 1), marking read (only one message, so oldest and newest were the same), and moving the read marker forward (never re-opened after a new reply). All three now fail when the code breaks.
- Two sabotage survivors are left on purpose as two locks on one rule: the student-role trigger (the booking rule already implies it) and the app's null-byte check (the database refuses it too).

**Shared files changed (for the pull request)**
- `schema.sql`: three new tables (`conversations`, `messages`, `conversation_reads`), their triggers, and their DROP lines. Nothing else changed.
- `seed.py`: Sofia has a package and a past session with Avery, plus two sample threads and read markers.
- `templates/layout.html`: a Messages nav link with the unread count (addition only).
- `templates/dashboard.html`: a Message link in My tutors (addition only).
- `templates/tutor_home.html` (milestone 7): a Message link on each upcoming and To mark session (addition only).
- `static/styles.css`: additions only.
- `tests/test_tables.py`: the list of every table now includes the three new ones.

**Known gaps (later)**
- No email when a message arrives, so someone only sees it on their next visit. Needs email.
- Admins cannot read message logs yet (milestone 8).
- Families and tutors cannot scroll back past the newest 100 messages.
- A family can still write to a tutor whose account was deactivated, and nobody will read it.
- Opening a thread counts as reading it, even without scrolling down.
- No way to report or block someone from a thread.
- The send limit is per account, not per computer.

**Next**
- Budom and I read this pull request before merging.
- Milestone 10 (security pass, README, CS50 design notes) gets split into owned pieces once milestones 8 and 9 are merged.

---

## 2026-12-04 (Marcus, milestones 9 and two-laptop rules merged)

**What I did**
- Merged pull request #9 (team rules for two laptops) into `main`. The rules in CONTRIBUTING.md now apply: own branches only, merge `main` into an open branch (never rebase), the other person approves on GitHub, then the owner merges.
- Merged `main` into `milestone-9` (a merge, not a rebase), rebuilt the database, and ran every test (1247 passing) before pushing.
- Budom approved pull request #10 (milestone 9 messaging) from his own GitHub account, the first approval recorded on GitHub. Then I merged it.
- Deleted the `two-laptops` and `milestone-9` branches on GitHub and on my laptop, rebuilt the database from `main`, and ran every test: 1247 passing.

**Where things stand**
- Done and on `main`: milestones 0 to 7 and 9.
- Milestone 8 (admin view) is Budom's. He waited for #10 to merge before starting it, since it touches files milestone 9 changed.
- No open pull requests. `main` is the only branch on GitHub.

**Bugs found along the way**
- Switching from `milestone-9` back to `main`, `python seed.py` crashed with a FOREIGN KEY error. The old `tutoring.db` still had the messaging tables, which `main`'s schema did not know to drop, and they still pointed at `users`. Fix: delete `tutoring.db` and run `python seed.py` again. Now that milestone 9 is on `main`, this only comes back when a branch adds tables and `main` does not have them yet.

**Milestone 10 split (proposed, waiting on Budom's OK)**

| Piece | What it covers | Owner |
|---|---|---|
| A. Production settings | Debug off, `SESSION_COOKIE_SECURE=1`, refuse to start without real settings, security headers | Marcus |
| B. Route check | Every page's login, role, and ownership rules, with tests for anything missing. Each person checks the other's milestones. | Marcus checks 4, 7, 8. Budom checks 3, 5, 6, 9. After milestone 8 merges. |
| C. Small gap fixes (no email needed) | Family cancel save rechecks the 24-hour line, no messaging a deactivated tutor, "Back to my schedule" on the tutor cancel page | Each person fixes the gaps in their own milestones |
| D. README.md | Setup, `.env`, seed, run, seeded logins, video link | Marcus |
| E. DESIGN.md | Key decisions, hardest problem, looking back, AI disclosure | Each writes the sections for their own milestones. Marcus puts it together. |
| F. Video | Up to 3 minutes for CS50 | Both, at the end |

- Already done in the milestone 4 follow-up, so not part of milestone 10: per-computer login limits, the sign-up limit per computer, and the 30-day cleanup of `failed_logins`.
- Anything that needs email sending stays out, since no milestone owns email yet.

**Next**
- Budom: milestone 8 on branch `milestone-8`.
- Me: once Budom agrees to the split, start piece A on a new branch.
- Not code: tell Noah (TF) about the two-laptop change, check the welcome questions with Denise and Kaylee, and get HSA ownership and liability in writing.

---

## 2026-12-04 (Budom, new laptop and the milestone 9 review)

**What I did**
- Set up the project on my own laptop with Marcus's setup kit: command line tools, Homebrew, Python 3.15, and the GitHub command-line tool, logged in as budomezeani. Then the clone, my own `.env` and SECRET_KEY, the dummy database, both git hooks, and my private notes file. All 1162 tests passed on the fresh setup.
- Pulled the merged two-laptop rules (pull request #9). 1165 tests, all passing.
- Reviewed Marcus's milestone 9 pull request (#10, messaging): read the "Files changed" tab, ran all 1247 tests on the branch, and tried it in the browser (Avery and Paula each saw "Messages (1)"). Approved it from my account. Marcus merged it.
- Started the `milestone-8` branch from the new `main`.

**Things worth knowing**
- On this Mac, port 5000 belongs to AirPlay Receiver, so `http://127.0.0.1:5000` shows an empty 403 page instead of the site. I run the site with `flask run --debug --port 5001`. Turning off AirPlay Receiver (System Settings, General, AirDrop and Handoff) frees port 5000 again.
- The review checked the parts that matter most for minors: only the student, actively linked parents, and the tutor can open a thread (anything else is a 404), the database repeats that rule, and message text is always escaped.
- One gap noted in the review, already in Marcus's known gaps: a family can still write to a deactivated tutor, and nobody reads it.

---

## 2026-12-05 (Budom, milestone 8)

Milestone 8 was mine: the admin view. I made the design calls. Branch `milestone-8`, five commits, one per step (steps 1 to 4 on December 4, step 5 just after midnight). Tests went from 1247 to 1465, all passing.

**What I did**
1. Admin home (`/admin`): admins land here after logging in, and the nav has an Admin link. It lists every student with search by name or email, up to 100 at a time, each with Manage and Dashboard links.
2. Tutors (`/admin/tutors`): every tutor grouped as waiting for approval, shown in search, hidden, rejected, no profile yet, or deactivated, with Approve, Reject, Hide, Show, Deactivate, and Reactivate. Every admin change goes into a new permanent record, `admin_actions`, with a required reason. The admin home shows the newest 20.
3. Packages and hours (`/admin/students/<id>`): one page per student with parents, every purchase (bought, adjusted, used, left), and that student's admin history. Change hours, Add package, Revoke, and Restore.
4. Session fixes: a "Sessions to mark" list on the admin home and a "Past sessions" list on each student page. Admins mark Completed or Missed, switch a mark, or record a tutor no-show.
5. Message logs (`/admin/conversations/<id>`): each student page lists their threads. A thread opens read-only only after a reason is recorded.

**Decisions (mine)**
- Step 1: admins see student emails (as in the CRM), at most 100 students per page with search instead of page numbers, and only unusual account statuses are written out.
- One admin role, all admins equal. No separate manager role.
- Every admin change is saved together with its `admin_actions` record in one transaction, and the record can never be edited or deleted. A short reason (one line, at most 500 characters) is required for every action.
- Tutors: approving also shows the tutor in search. A rejected tutor can still be approved, and a deactivated tutor can be reactivated. An approved tutor never goes back to pending (hide or deactivate instead). Deactivating is refused while the tutor has a session that has not ended, and those sessions are listed. On a deactivated tutor, actions that take something away (reject, hide) still work; approve and show wait for reactivation.
- Hours: typed in half-hour steps, stored as minutes, at most 20 hours per change, chosen with Add or Remove buttons instead of a minus sign. Removing more than is left is refused. Revoking is refused while a session on that package has not ended. A revoked package can be restored.
- Add package: any package that is for sale, with an optional Shopify order number. This is the only way a new student gets hours in the prototype.
- Double clicks: the same package for the same student, or the same hours change on the same package, is refused for 60 seconds.
- Sessions: admins can mark any ended, unmarked session with no 7-day limit, and switch between Completed and Missed. A marked session never goes back to unmarked, because a past session either happened or did not, and unmarking would reopen it for the tutor (whose mark is final, milestone 7).
- Tutor no-show is one action: Missed plus the session's minutes back to its package, with two records (the no-show and the hours). Only one no-show per session. Correcting a mark later leaves the hours alone, and the page says so.
- Message logs: found from the student's page, not a site-wide search. A reason unlocks one thread for one admin for 30 minutes. Read-only, the whole thread with no cap, full names and roles, no emails. Reading moves nobody's read marker and notifies nobody, but every reading is in the student's admin history.

**Concepts I learned**
- `@role_required("admin")` on every admin page: other roles get 403, logged-out visitors go to log in.
- LIKE search with `escape_like`, so a typed `%` or `_` is a plain character, and asking for one extra row to know whether "more" exists.
- An append-only table: triggers refuse every UPDATE and DELETE, so the record can be trusted.
- Two locks on every rule: the page checks when the form arrives, and the UPDATE repeats the rule, with `rowcount` saying whether the change really happened. The database's own CHECKs and triggers are a third lock on the most important rules.
- Undo by raising: when one part of a change fails inside `db.transaction()`, raising an exception undoes every write already made in the block.
- Whole minutes and `Decimal` instead of floats, so 1.5 hours is exactly 90 minutes. `[0-9]` instead of `\d`, because `\d` also accepts digits from other alphabets.
- GET for pages, POST with a CSRF token for every change, and a redirect after each POST so a refresh never repeats it.

**Bugs found along the way**
- The search trimmed spaces and then cut the text to 100 characters, which could leave spaces at the end and find nothing. It now trims again after the cut.
- A double click on "Add 1 hour" would have added 2 hours. Found in the hand-check, fixed with the 60-second rule.
- Several tests read the CSRF token from the nav's Log out form, so they could not notice a confirm form that lost its own token. Tests now read the token from inside each form.
- One test switched on a Flask setting and cleaned up by deleting it instead of restoring it, which broke 6 unrelated tests in other files. `patch.dict` now puts it back exactly.
- Sabotage checks found the UPDATE-level rules untested, since the page check always stopped the tests first. New tests feed the page check an old copy of the record, so each UPDATE must refuse on its own.
- A cancelled session's confirm page would have shown a form that then failed. It now explains instead.
- The 30-minute window was tested with the constant, so changing it to 60 passed. A test now uses a plain 30.
- Test mistakes worth remembering: digits sort before letters (test students named "001" pushed the real ones out of the first 100), Jinja writes `'` as `&#39;`, and parent links can never be deleted (by design), so an empty test database is built from scratch instead.
- The two clocks again: session tests use sessions dated 2025, which have ended by both the app's test clock (2030) and the database's real clock.

**Shared files changed (for the pull request)**
- `schema.sql`: one new table, `admin_actions`, with its triggers and DROP line. Steps 3 to 5 added action codes and the `purchase_id`, `minutes_change`, `session_id`, and `conversation_id` columns. No existing table changed.
- `seed.py`: `admin_actions` added to the summary printed at the end.
- `templates/layout.html`: an Admin nav link for admins (addition only).
- `app.py`: admins land on `/admin`, and `/dashboard` sends admins there.
- `tests/test_tables.py`: the list of every table includes `admin_actions`.
- Old tests updated to my decisions, none deleted: `tests/test_login.py` and `tests/test_dashboard.py` (admins land on `/admin` instead of the home page).
- `styles.css` and `db.py`: not changed.

**Known gaps (later)**
- Students cannot be deactivated or reactivated from the admin view (only tutors).
- Admins cannot create tutors or packages, edit tutor profiles, assign packages to tutors, or hide reviews yet.
- No charts or counts (sessions per week, cancellations, popular packages). Postponed until after the base case.
- Giving the same package twice on purpose needs a one-minute wait.
- "Recent admin actions" shows the newest 20, and each student page the newest 100. There is no full log page with filters.
- Admins follow Marcus's cancel rule: any time before a session starts, never after.
- The seed data has no ended, unmarked sessions, so "Sessions to mark" is empty after `python seed.py`.
- The known gap from milestone 9 remains: a family can still write to a deactivated tutor.

**Next**
- Push `milestone-8` and open the pull request. Marcus reads it (step 3 touches hours, so line by line) and approves before I merge.
- Milestone 10: split into owned pieces with Marcus once milestone 8 is merged.
