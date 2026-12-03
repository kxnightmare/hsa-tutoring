# Contributing

Rules for working on this repo as a two-person team (Marcus Knight and Budom Ezeani).
Anyone writing code or notes for this project follows these rules.
Who owns which milestone is recorded in PROGRESS.md (Session 5 work split).

## How Budom and Marcus work (two laptops, from 2026-12-03)

- Each person works on their own laptop, with their own copy of the repo, their own `.env` (own `SECRET_KEY`), their own dummy database, and their own git hooks. Nothing private is shared through the repo.
- Both people can work at the same time, each on their own milestone branch.
- Design choices on a milestone belong to its owner: what the page shows, how it behaves, how the code is shaped, what gets tested. The other person can suggest, but the owner decides.
- Owners: Marcus 3, 5, 6. Budom 4, 7, 8. Milestone 9 (messaging) and 10 (security pass, README, design notes) are shared. Before starting a shared one, split it into pieces, agree who owns each piece, and write it in PROGRESS.md.

## Setting up a laptop

- Clone the repo, create the virtual environment (`python3 -m venv venv`, then `pip install -r requirements.txt`), copy `.env.example` to `.env` with a new random `SECRET_KEY`, and run `python seed.py`.
- Set git to the person's own name and GitHub no-reply email for this repo (`git config --local user.name` and `user.email`), so commits are credited to the right account.
- Install both git hooks (`pre-commit` and `commit-msg`) in `.git/hooks/`. Git never copies hooks with a clone, so both laptops must use the same versions. The tests in `tests/test_repo_safety.py` check the commit-msg hook whenever it is installed.
- The full test suite must pass on a fresh setup before any work starts.

## Credit

- Commits are credited to whoever makes them: each laptop's git is set up with that person's GitHub account.
- When one person works with the other at their laptop, the commit lists the visitor as a co-author: a GitHub co-author line at the end of the message (after a blank line) with the visitor's full name and GitHub no-reply email, written exactly as the commit-msg hook expects:
  - Budom Ezeani, `316354000+budomezeani@users.noreply.github.com`
  - Marcus Knight, `164438892+kxnightmare@users.noreply.github.com`
- PROGRESS.md entries name the people who did the work in the heading, like `## 2026-12-05 (Budom, milestone 8)` or `## 2026-12-01 (Budom and Marcus, milestone 4)`, and say whose decisions they were.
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
- Each person has at most one milestone branch open at a time, so up to two can be open at once.
- Each person commits only to their own branches. Never commit to, rebase, or delete the other person's branch.
- Say when a branch starts, and say before changing a shared file (see Shared files below), since the other branch may be changing it too.
- To pick up the other person's merged work while a branch is still open, merge `main` into it, then rebuild the database if `schema.sql` or `seed.py` changed:
  ```
  git switch main
  git pull
  git switch milestone-N
  git merge main
  python seed.py
  ```
  Use `git merge`, not `git rebase`. Merging never rewrites history that is already pushed.
- If the merge stops with a conflict, stop and resolve it with the other person: keep both people's work, then run every test before committing the merge.
- Never use `git push --force`, `git reset --hard` on a pushed branch, or `--no-verify`.

## Pull requests

- Every milestone branch reaches `main` through a pull request on GitHub.
- Before merging, the other person reads the "Files changed" tab and approves the pull request from their own GitHub account. Then the milestone's owner clicks Merge.
- Before merging, bring in the latest `main` (see Branches) and make sure every test still passes.
- Pull request description must cover:
  1. What changed and why.
  2. How to test it by hand (which URL, which seed user).
  3. Which new tests were added and what they check.
  4. Any change to `schema.sql` or `seed.py`, so the database gets rebuilt.
  5. The design choices the milestone's owner made.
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
| `PROGRESS.md` | Add new dated entries at the end only. Never rewrite an older entry. If both branches add an entry, a merge keeps both, in date order. |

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
