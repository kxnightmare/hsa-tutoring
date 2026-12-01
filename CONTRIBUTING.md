# Contributing

Rules for working on this repo as a two-person team (Marcus Knight and Budom Ezeani).
Anyone writing code or notes for this project follows these rules.
Who owns which milestone is recorded in PROGRESS.md (Session 5 work split).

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
- Each person commits only to their own branches. Never commit to, rebase, or delete the other person's branch.
- To pick up the other person's merged work while a branch is still open, merge `main` into it:
  ```
  git switch main
  git pull
  git switch milestone-N
  git merge main
  ```
  Use `git merge`, not `git rebase`. Merging never rewrites history that is already pushed.
- Never use `git push --force`, `git reset --hard` on a pushed branch, or `--no-verify`.

## Pull requests

- Every branch reaches `main` through a pull request on GitHub. Nothing merges without the other person's review.
- The person who opened the pull request merges it, but only after the other person approves it.
- Pull request description must cover:
  1. What changed and why.
  2. How to test it by hand (which URL, which seed user).
  3. Which new tests were added and what they check.
  4. Any change to `schema.sql` or `seed.py`, so the reviewer knows to rebuild the database.
- Milestone 4 (login) and milestone 5 (booking) touch passwords and money. Review them line by line.
- Keep pull requests small. A smaller pull request gets a better review and fewer merge conflicts.
- After a merge, delete the branch on GitHub and locally (`git branch -d milestone-N`).

## Shared files (ask first)

Both people depend on these files. Changing them on a milestone branch without warning breaks the other person's work.

| File | Rule |
|---|---|
| `schema.sql` | Message the other person before changing it. Update `seed.py` and the table tests in the same pull request. |
| `db.py` | Message the other person before changing it. |
| `templates/layout.html`, `static/styles.css` | Small additions are fine (a nav link, new CSS classes). Do not restyle or rename existing classes without asking. |
| `tests/` | Add tests freely. Never delete, skip, or weaken an existing test. If an old test seems wrong, raise it in the pull request. |
| `PROGRESS.md` | Add new dated entries at the end only. Never edit the other person's entries. |

Free to change without asking: new routes, templates, and tests inside the milestone being worked on, plus typo fixes anywhere.

After pulling a change to `schema.sql` or `seed.py`, rebuild the local database with `python seed.py`.

## Merge conflicts

A conflict means both people changed the same lines. Git stops and marks them in the file.
1. Read both versions. Keep whatever both people meant, not just one side.
2. If the other person's code is unclear, ask before deciding.
3. Run the full test suite before committing the merge.
4. PROGRESS.md conflicts are usually two new entries at the end. Keep both, in date order.

## Tests

- Every new feature gets new tests, including edge cases: bad input, injection attempts, hidden or inactive records.
- Before every commit and every push, the full suite must pass:
  ```
  python -m unittest discover tests
  ```
- The local pre-commit hook runs the suite automatically. Hooks do not come with a clone, so each laptop installs them once.

## Code and writing style

- Comment nearly every line: what it does and why. Both people are learning, and the comments are how the other person understands the code.
- Code comments use neutral voice that describes the code ("This checks..."), never first-person plural or second-person wording.
- PROGRESS.md entries are first person. Each heading names its author and milestone, like `## 2026-12-01 (Budom, milestone 4)`.
- No em dashes.
- Commit messages: short, present tense, describe the change ("Add login route and password check").

## Security (never break these)

- Use dummy data only. All seed emails use example.edu. No real HSA students, tutors, or records go into this repo.
- Never pull data from the current HSA platform or its data feed (see SECURITY.md).
- Never commit `.env`, `*.db` files, or passwords. Each laptop has its own `.env` and SECRET_KEY.
- Always use `?` placeholders in SQL. Never paste user input into a query string.
- Public pages show public tutor fields only: no emails, student numbers, full last names, or password hashes.
- This repo stays private.
