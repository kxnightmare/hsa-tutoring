# Contributing

Rules for working on this repo as a two-person team (Marcus Knight and Budom Ezeani).
Anyone writing code or notes for this project follows these rules.
Who owns which milestone is recorded in PROGRESS.md (Session 5 work split).

## How Budom and Marcus work (agreed with the CS50 TF)

- All work happens on one laptop: Marcus's. There is one copy of the repo, one `.env`, one database, and one set of git hooks.
- On a milestone Budom owns (4, 7, 8, and any shared ones), Budom sits at the laptop and drives.
- Design choices on Budom's milestones are Budom's to make: what the page shows, how it behaves, how the code is shaped, what gets tested. Marcus can suggest, but Budom decides.
- Design choices on Marcus's milestones (3, 5, 6) are Marcus's.
- Milestone 9 (messaging) and 10 (security pass, README, design notes) are shared. Before starting one, agree who decides what, and write it in PROGRESS.md.

## Credit

- Every commit made during one of Budom's milestones lists Budom as a co-author, using a GitHub co-author line at the end of the commit message with Budom's GitHub no-reply email. GitHub then shows the commit on both accounts.
- Commits during Marcus's milestones list only Marcus.
- PROGRESS.md entries for Budom's milestones name both people in the heading, like `## 2026-12-01 (Budom and Marcus, milestone 4)`, and say which decisions were Budom's.
- No other co-author lines, ever. In particular, no tool or assistant is ever credited.

## Branches

- Never commit straight to `main`. `main` must always run and pass every test.
  - Exception: a tiny notes-only change (like a PROGRESS.md entry) can go on `main` if it is pushed right away.
- One branch per milestone or smaller task. Name it after the work: `milestone-4`, `milestone-5-cancel-button`.
- Before starting a branch, get the latest `main`:
  ```
  git switch main
  git pull
  git switch -c milestone-N
  ```
- Finish and merge one milestone before starting the next, so only one milestone branch is open at a time.
- Never use `git push --force`, `git reset --hard` on a pushed branch, or `--no-verify`.

## Pull requests

- Every milestone branch reaches `main` through a pull request on GitHub.
- Before merging, both people read the "Files changed" tab together. The milestone's owner clicks Merge.
- Pull request description must cover:
  1. What changed and why.
  2. How to test it by hand (which URL, which seed user).
  3. Which new tests were added and what they check.
  4. Any change to `schema.sql` or `seed.py`, so the database gets rebuilt.
  5. For Budom's milestones: the design choices Budom made.
- Milestone 4 (login) and milestone 5 (booking) touch passwords and money. Read them line by line before merging.
- After a merge, delete the branch on GitHub and locally (`git branch -d milestone-N`).

## Shared files

Both people's milestones depend on these. Change them carefully and say so in the pull request.

| File | Rule |
|---|---|
| `schema.sql` | Update `seed.py` and the table tests in the same pull request, then rebuild with `python seed.py`. |
| `db.py` | Only change it with a clear reason written in the pull request. |
| `templates/layout.html`, `static/styles.css` | Small additions are fine (a nav link, new CSS classes). Do not restyle or rename existing classes without the other person agreeing. |
| `tests/` | Add tests freely. Never delete, skip, or weaken an existing test. If an old test seems wrong, raise it in the pull request. |
| `PROGRESS.md` | Add new dated entries at the end only. Never rewrite an older entry. |

## Tests

- Every new feature gets new tests, including edge cases: bad input, injection attempts, hidden or inactive records.
- Before every commit and every push, the full suite must pass:
  ```
  python -m unittest discover tests
  ```
- The local pre-commit hook runs the suite automatically.
- After adding tests for a new rule, break the rule on purpose once and confirm the tests fail. Tests that cannot fail prove nothing.

## Code and writing style

- Comment nearly every line: what it does and why. Both people are learning, and the comments are how the other person understands the code.
- Code comments use neutral voice that describes the code ("This checks..."), never first-person plural or second-person wording.
- PROGRESS.md entries are written by the people named in the heading. Use names ("Budom and I") rather than first-person plural.
- No em dashes.
- Commit messages: short, present tense, describe the change ("Add login route and password check").

## Security (never break these)

- Use dummy data only. All seed emails use example.edu. No real HSA students, tutors, or records go into this repo.
- Never pull data from the current HSA platform or its data feed (see SECURITY.md).
- Never commit `.env`, `*.db` files, or passwords.
- Always use `?` placeholders in SQL. Never paste user input into a query string.
- Public pages show public tutor fields only: no emails, student numbers, full last names, or password hashes.
- `flask run --debug` is for the laptop only. Any real deployment runs with debug off.
- This repo stays private.
