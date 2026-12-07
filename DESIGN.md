# Design

How HSA Tutoring is built, and why. Written for someone who knows CS50 (Flask, SQL, Jinja) but has never seen this code.

Budom Ezeani and I built it together. I owned milestones 3, 5, 6, and 9 (tutor profiles, booking, the student dashboard, and messaging). Budom owned 4, 7, and 8 (accounts and login, the tutor view, and the admin view). Each person made the design decisions on their own milestones, and this document credits each decision to the person who made it.

## Overview

The site is a Flask app on top of one SQLite database. There is no JavaScript framework and no separate API: every page is built on the server with Jinja, using only the fields that page needs.

| File | What it does |
|---|---|
| `app.py` | Every route (page), plus the rules for who may see and do what. The biggest file, grouped by milestone. |
| `auth.py` | Checks that do not need the database: `normalize_email()`, `password_problems()`, `name_problem()`, `is_safe_next()` (stops login redirects to other sites), and IP address handling for the login limits. |
| `db.py` | A small wrapper around Python's `sqlite3`: `query()` for reads, `execute()` for single writes, and `transaction()`, a context manager that saves several writes together or none of them. |
| `schema.sql` | All 23 tables and 99 triggers. The triggers are the database's own rules: hours can never go below zero, a booked session must sit inside the tutor's open hours, nothing is ever deleted, and more. |
| `seed.py` | Rebuilds `tutoring.db` with made-up sample data (21 tutors, 10 students, parents, packages, sessions, messages). |
| `templates/` | 45 Jinja pages, all extending `layout.html`. |
| `tests/` | 32 test files, 1,477 tests, run with `python -m unittest discover tests`. |

**How a request flows.** Before every request, `load_logged_in_user()` reads the signed login cookie (which holds only a user id and a session version) and loads that user into `g.user`. Routes are guarded by decorators: `login_required`, and `role_required("admin")` and the like. Pages about one student also call `can_act_for(student_id)`, which allows the student, a parent with an active link, or an admin, and nobody else. A failed ownership check returns 404, not 403, so guessing ids reveals nothing.

**The main paths through the site:**
- **Directory and profiles** (`/tutors`, `/tutors/<id>`): filters, keyword search, three sorts. Both pages share one list of public rules, `PUBLIC_TUTOR_CONDITIONS` in `app.py`, so a hidden or unapproved tutor can never show up on one page but not the other.
- **Booking** (`/book/slot/<id>`, then `/students/<id>/book/<slot>`): `bookable_slot()` checks the time, `usable_purchases()` finds packages that cover the tutor and still have hours, and the INSERT is checked again by the `sessions_check_booking` and `sessions_must_use_open_slots` triggers.
- **Dashboard** (`/students/<id>/dashboard`): upcoming, past, and cancelled sessions, hours left per package, and "My tutors".
- **Tutor view** (`/tutor`): schedule, meeting links, marking sessions, cancelling, and open times.
- **Messaging** (`/messages`): one thread per student and tutor pair. `message_pairs()` decides every access question.
- **Admin view** (`/admin`): student search, packages and hours, tutor approval, fixing marks, and message logs. Every admin change writes a row to `admin_actions`.

**Rules that apply everywhere:**
- Times are stored in UTC and shown in Boston time.
- Money is stored in cents and time in minutes, so all math is with whole numbers.
- Nothing is deleted. Every table has a status column instead, and a `_no_delete` trigger refuses DELETE. The one exception is the security logs (failed logins, sign-up attempts, and wrong link codes): they hold IP addresses, so `delete_old_records()` in `app.py` removes rows older than 30 days.
- Every form has a CSRF token (Flask-WTF), and every response carries security headers that stop other sites from framing the pages.

## Key design decisions

### 1. The database enforces the rules, not only Python (my decision, milestone 1 onward)

**What I chose:** Every rule that protects money or people lives in `schema.sql` as a CHECK or a trigger, and `app.py` checks the same rule again before writing. For example, `purchases` has `CHECK (minutes_used <= minutes_purchased + minutes_adjusted)`, so no code path can push a balance below zero, and `sessions_after_booking` and `sessions_after_cancel` move the minutes and reopen slots automatically.

**What else I considered:** Checking everything in Python only, which is simpler and what most CS50 projects do. Or an ORM like SQLAlchemy, which would hide the SQL.

**Why:** A Python check is only as fresh as the moment it ran. If a family books the last hour while an admin removes hours, both Python checks can pass, and only the database sees both writes. Database rules also hold for every future page, including ones written by Budom, without Budom or me having to remember them. On top of that, every UPDATE repeats its conditions in its WHERE clause and checks `rowcount`, so a double click or an out-of-date page changes nothing.

**Tradeoff:** Rules live in two places, and the triggers make `schema.sql` long (99 triggers). Triggers are SQLite-specific, so moving to PostgreSQL later means rewriting them. And they caused the hardest bug in the project (see "A challenge" below).

### 2. Public pages send only public fields (my decision, milestones 2 and 3)

**What I chose:** HSA's current platform builds its tutor directory in the browser from a data feed that also carries private fields (see SECURITY.md). This site renders every page on the server, and each query selects only what that page shows. Tutor emails, phone numbers, last names, and password hashes never reach a public page. Reviews are anonymous ("Student · March 2025") and the review query selects no student columns at all, since many students are minors. Keyword search covers first names, headlines, bios, and subjects, but not last names, so search cannot confirm who works here. A hidden tutor and an id that does not exist get the same 404.

**What else I considered:** A JSON API with a JavaScript front end, like the current platform. It would allow instant filtering without reloading the page.

**Why:** The bug that started this project is exactly what happens when an API sends more than the page shows. With server rendering, the browser only ever receives the finished page. The same idea carried into milestone 6: a meeting link is removed before the dashboard is drawn unless the Join window is open, so it cannot be found in the page source days early.

**Tradeoff:** Every filter change reloads the page. With no JavaScript at all, the site feels plainer than a modern app.

### 3. Booking is tied to the tutor's open hours, and hours are counted in minutes (my decision, milestone 5)

**What I chose:** Tutors publish one-hour open slots. A session of 1 or 2 hours must cover only open slots (the `sessions_must_use_open_slots` trigger counts them), at least 12 hours ahead. Families cancel up to 24 hours before and get the minutes back. Each booking records who booked it (`booked_by`) and each cancel who cancelled (`cancelled_by_user`), and neither can ever change.

**What else I considered:** Free-form booking requests that a tutor accepts by hand, the way HSA staff often arrange sessions today. Or 30-minute slots.

**Why:** Requests mean back-and-forth messages, which is the operational time HSA wants to cut. One-hour slots match how HSA sells packages (in hours). Recording who booked matters because parents book for children, and HSA needs to know which account did what.

**Tradeoff:** Less flexible: a tutor cannot offer a 90-minute session, and a family cannot book inside 12 hours without contacting HSA. The 15-minute free consultation package exists in the data but cannot be booked on the site yet.

### 4. Messaging opens only after a booking (my decision, milestone 9)

**What I chose:** A student and a tutor can message only after at least one booking together, even a cancelled one. There is one thread per student and tutor pair, and the student's linked parents read and write in the same thread. Messages can never be edited or deleted. Each person has their own read marker in `conversation_reads`, so a parent reading a reply does not hide it from the student.

**What else I considered:** Open messaging, so families could ask any tutor questions before booking. Separate threads for parents and students.

**Why:** Many students are minors, and the booking rule means a stranger can never start a conversation with one. The rule lives in the database (the thread cannot be created without a booking), not only on the page. One shared thread keeps the family side seeing everything, which is what parents of young students expect.

**Tradeoff:** A family with a question before booking has to use the free consultation or contact HSA. Admins can read message logs, but only by recording a reason first (Budom's milestone 8).

### 5. Login lockout counts per email AND per computer (Budom's decision, milestone 4)

**What Budom chose:** 5 failed logins for one email from one computer within 15 minutes locks that pair. Two wider limits sit behind it: 50 failures per email from anywhere, and 100 per computer across all emails. Failed attempts are deleted after 30 days, since they hold IP addresses.

**What else he considered:** Per email only, which was his first version. Per computer only, counting failures by IP address. A CAPTCHA after a few failures.

**Why:** His first version had a hole he wrote down as a known gap: anyone could lock someone else out for 15 minutes just by typing their email wrong 5 times. Per computer only has the opposite hole: one password can be tried against many emails without slowing down. Counting the pair means a stranger only locks out their own computer, and the two wider limits still catch an attacker spreading attempts around. A CAPTCHA needs an outside service, which was too much for a prototype.

**Tradeoff:** Three limits instead of one, plus handling proxies (`TRUSTED_PROXY_COUNT`) and IPv6 (counting a whole /64 block, since one connection usually owns one). An attacker with many computers can still make more guesses than one person could, just not unlimited ones.

### 6. A tutor's mark is final, and HSA fixes mistakes (Budom's decision, milestones 7 and 8)

**What Budom chose:** Tutors mark a session Completed or Missed only after it ends and within 7 days, and the mark is final for them. Admins can mark any ended session with no time limit, switch between Completed and Missed, or record a tutor no-show (Missed, plus the hours back to the family). Nobody can set a marked session back to unmarked.

**What else he considered:** Letting tutors change their own marks any time. No 7-day window. An Unmark button for admins.

**Why:** Hours are money, and a session marked Missed keeps the hours used. If tutors could change marks later, a tutor could quietly turn a session they missed into Completed without the family ever seeing it. A final mark puts every correction in the hands of HSA staff, and every correction is recorded with a reason. He left out Unmark because a past session either happened or did not, and unmarking would reopen it for the tutor's 7-day window.

**Tradeoff:** More work for HSA: an honest tutor who clicks the wrong button has to ask an admin. Sessions nobody marks within 7 days pile up, which is why the admin home has a "Sessions to mark" list.

### 7. Every admin change is recorded permanently, with a reason (Budom's decision, milestone 8)

**What Budom chose:** A table, `admin_actions`. Every admin change (approving or hiding a tutor, changing hours, revoking a package, fixing a mark) is saved in the same transaction as one record in it: who, what, which student, and a required one-line reason. Triggers refuse every edit and delete. Reading a family's messages works the same way: the admin types a reason, which is recorded and opens that one thread, for that admin only, for 30 minutes.

**What else he considered:** No log at all. A notes field on each student that admins could edit. A log file instead of the database.

**Why:** Admins can change hours, which are money, and read messages involving minors. If something looks wrong later ("why does this student have 3 extra hours?"), the record answers who did it and why. A notes field could be changed after the fact, and a log file could drift out of step with the database if one write failed. One transaction means a change can never happen without its record.

**Tradeoff:** Admins type a reason for every action, even small ones. A mistake can never be erased, only fixed with a second action and its own record. The table only grows, which is fine at HSA's size.

## A challenge: the two clocks

Budom hit this first in milestone 7, and I hit it again in milestone 9.

**The symptom:** Budom added a trigger for marking: "a session can only be marked after it ends". As soon as it was in, every marking test failed, including tests that had passed minutes before, even though the sessions in them had clearly ended.

**Finding the cause:** The tests freeze the app's clock at June 2030 (`utc_now()` in `app.py` is patched in tests), so test dates never go stale. But the trigger checked the time with SQLite's own clock, `'now'`, and SQLite always uses the real time. A test session that ended in 2030 had ended for the app but was still years in the future for the database. The two clocks disagreed.

**The fix:** The database keeps only rules that need no clock. For example, a marked session can never be cancelled, so used hours can never be refunded by mistake. Rules about time live in `app.py`, which uses `utc_now()`, and they are repeated inside the UPDATE itself, so an out-of-date page cannot get around them.

**It came back in milestone 9.** My `sessions_must_use_open_slots` rule from milestone 5 only applies to sessions that are in the future by the real clock. My messaging tests needed a booking before a thread could exist, and their test sessions sat in the faked 2030, which the database saw as a real future booking with no open slot, so it refused them. Knowing about the two clocks, I found the cause quickly: those tests now book through real open slots first, then move the test clock forward past the session.

**What I took from it:** a rule in the database is stronger, but only if it does not depend on something the tests fake. Before adding a trigger, I now ask whether it reads the clock.

## Looking back

**What I would do differently:**
- **Split `app.py` early.** It grew to almost 5,000 lines. Flask blueprints (one file per area: directory, booking, tutor, admin, messages) would make it easier to read and would have meant fewer shared-file warnings between Budom and me.
- **Decide on one clock from day one.** Either keep every time rule out of the database from the start, or let tests set the database's clock too.
- **Plan email earlier.** Password reset, email verification, booking reminders, and message alerts all wait on sending email, and several known gaps in PROGRESS.md come back to it.

**What I would add with more time:**
- Email sending, then password reset, reminders, and "a new message is waiting".
- Buying hours through HSA's Shopify store, linked to packages.
- A weekly repeating pattern for tutor open hours, instead of one day at a time.
- Paging for long session and message lists.
- Moving real tutor data in through an authorized export from HSA (never from the current platform's data hole).
- The features from my original notes: tutor matching from the welcome questions, session notes, and charts for HSA managers.
- Running on a real server with HTTPS, debug off, and `SESSION_COOKIE_SECURE=1`.

## AI disclosure

Both Budom and I used Claude (Anthropic's AI assistant) through Claude Code, a tool that runs in the terminal and can read the project, run commands, and edit files. I used it on my laptop for my milestones. Budom used it the same way for his: milestones 4 and 7 on my laptop, with Budom driving and making the decisions, and milestone 8 on his own laptop.

**How I used it.** I am a beginner, so I set it up to teach first. Before each step it explained the concepts involved (branches, JOINs, transactions, CSRF), asked me the design questions with a recommendation for each, and waited for my answer. I made every design decision credited to me above. It wrote most of the code and tests for my milestones, and I read the code, tried every step in the browser, and approved each commit. It also ran a "sabotage check" on every step: breaking each rule in the code on purpose and confirming a test fails. I used it to review Budom's pull requests too, and to draft the README and this document, which I then checked and edited.

**Example 1: writing the directory query myself (used as teaching, not as code).** In milestone 2 I asked to write the tutor directory SQL myself instead of having it written for me. It explained JOINs and GROUP BY and let me build the query in `sqlite3` one piece at a time. I got stuck because I thought SELECT had to run before JOIN. It explained that the order SQL is written in is not the order it runs in (FROM and JOIN first, SELECT near the end), which made it click. The query I wrote became the base of `DIRECTORY_SELECT` in `app.py`.

**Example 2: weak tests caught by sabotage checks (changed).** In milestone 9, the first tests it wrote for messaging all passed, but the sabotage check showed three could never fail: the per-person send limit (the test flood happened to sit in one thread, so a per-thread limit also passed), marking a thread read (the test thread had one message, so oldest and newest were the same), and moving the read marker forward (the test never opened the thread again after a reply). The tests were rewritten until each one failed when its rule broke. The code itself did not change. This taught me that passing tests prove nothing until something has tried to break them.

**Example 3: a wrong number (rejected).** At the end of milestone 4 it reported 607 passing tests, but the real test output said 604. Since then the rule is that test counts in my notes and pull requests come only from actual test output, never from memory or a summary.

**Budom's examples** (milestone 8): when he asked why a marked session could never go back to unmarked, Claude explained it was a recommendation, not a database limit, offered an Unmark button, and gave the reason against it; Budom kept the rule, now knowing why. And its first tests for the 30-minute message log window used the same setting as the code, so changing 30 to 60 still passed; the fix was a test that writes the number 30 itself. Claude also once described one of my existing rules wrongly (when admins can cancel a session), then corrected itself after checking the code. Since then he checks claims like that against the code and tests instead of taking them as given.
