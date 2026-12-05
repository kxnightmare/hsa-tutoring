# Security Notes

This is where I keep the security thinking for this project: the problem on the
current tutoring site that pushed me to rebuild it, and the choices I made so the
rebuild can't fail the same way.

---

## The problem on the current site

HSA's current tutoring site runs on a third-party platform. While looking at how
its tutor search page works, I found that it sends the browser more information
about tutors than the page shows, including private account details that should
never leave the server. The page hides those details on screen, but they still
arrive in the browser.

I stopped as soon as I saw what was there, saved none of it, and reported it to
HSA. I am leaving out the technical details on purpose until the problem is
confirmed fixed.

The lesson I took from it: a server should never trust the page to decide what
is safe to show. It should only send what the person asking is allowed to see.

---

## How this rebuild prevents the same leak

The server decides what each person sees, never the page.

- **Pages are built on the server.** There is no data feed for the browser to
  read. Each page is rendered with Jinja from a query that names exactly the
  columns that page shows. No public route uses `SELECT *`.
- **Public pages never select private columns.** The tutor directory and
  profiles read first names, last initials, headlines, bios, subjects, photos,
  and open times. Password hashes, emails, and full last names are never
  selected, so they cannot ride along by accident. The database stores no phone
  numbers at all. Both pages share one
  list of public rules (`PUBLIC_TUTOR_CONDITIONS` in `app.py`), so a hidden or
  unapproved tutor is hidden everywhere.
- **Every private page checks who is asking.** Pages about a student require a
  login and pass through `can_act_for()`, which allows only that student, a
  linked parent, or an admin. Anyone else gets a 404, so guessing ids reveals
  nothing.
- **Passwords are hashed with a vetted library** (`werkzeug.security`), and
  logins, sign-ups, and messages are rate-limited.
- **Every query uses `?` placeholders.** Input is never pasted into SQL, and the
  tests try injection on the search and forms.
- **Forms and responses are protected.** Every form carries a CSRF token, and
  every response carries security headers, so other sites cannot frame these
  pages or load scripts into them.
- **Secrets stay out of the code.** The secret key lives in `.env`, which is
  never committed, and the app refuses to start with the example key or a short
  one.
- **These guarantees are tested, not assumed.** The full test suite runs before
  every commit, so these rules stay true as the code grows.
