# Security Notes

This is where I keep the security thinking for this project: the problem on the
current tutoring site that pushed me to rebuild it, and the choices I'm making so
the rebuild can't fail the same way.

---

## The problem on the current site (TutorOcean / QuadC)

The HSA tutor search page (tutors.tutoring.hsa.net) runs on TutorOcean's
software, which is built by a company called QuadC. When the page loads, it asks
TutorOcean's server for the list of tutors, and the server answers without
checking who's asking. A visitor doesn't need to be logged in and there's no
captcha, so anyone who opens the page can make that same request.

The bigger problem is what comes back. Instead of only sending what shows on
screen (a tutor's name, headline, subjects, and photo), the server sends every
tutor's entire account record. When I tested it, one request returned 48 full
records, and they included scrambled (hashed) passwords, login tokens, and
tutors' school emails, phone numbers, and student ID numbers. The page hides all
of that visually, but it's still sent to the browser, and anyone who knows where
to look can see it.

In short: TutorOcean's server trusts the page to decide what's safe to show,
instead of only sending what each person is allowed to see. I stopped testing as
soon as I saw what was in the response, and I didn't save it anywhere.

This is TutorOcean's code, not mine, so I can't fix it myself. It belongs to
QuadC. The rebuild is a separate system and doesn't depend on their endpoints.

## Why I treat this as urgent, not just a bug

- **The password hashes are the most serious part.** A hash is a scrambled
  version of a password. It can't be unscrambled directly, but someone can guess
  passwords, scramble each guess the same way, and check for a match. That used
  to take real skill; now a person can lean on AI tooling to set up the cracking
  software and make smart guesses from each tutor's name, school, and details,
  which were all in the same data. Strong unique passwords hold up, but simple
  ones could be cracked. The login emails were exposed too, so that's everything
  needed to sign in as that tutor and see their students, sessions, and messages.
- **Password reuse makes it worse.** Once someone has a working email/password
  pair, they can try it on Gmail, social media, banking, anything tied to that
  email. A leak here could spill into a tutor's personal accounts.
- **The rest of the data enables scams even without the passwords.** Name, school
  email, phone number, and student ID together is exactly what someone needs to
  run a convincing impersonation, e.g. texting a tutor as "HSA" about a pay issue
  and asking them to confirm their login. HSA has already seen gift-card
  impersonation attempts, so this isn't far-fetched. Student ID numbers are
  usually kept private because some offices use them to verify identity.

## What I suggested to HSA

1. Report it to TutorOcean/QuadC (support@tutorocean.com and tech@tutorocean.com)
   so they can fix it on their end. I offered to write up the technical details.
2. Once it's fixed, ask them to reset tutor passwords and sign everyone out.
3. Tell tutors: if they reused their TutorOcean password anywhere else, change it
   there too, turn on two-factor where they can, and be careful with any message
   claiming to be from HSA that asks for login or personal info.
4. Check with whoever handles legal/data privacy at HSA on whether HSA needs to
   formally notify tutors, since their personal information was exposed.
5. Until it's fixed, keep sensitive details like phone numbers and addresses out
   of TutorOcean profiles and messages where possible.

---

## How this rebuild prevents the same leak

The whole point is that I never let the page decide what's safe. The server
decides, and it only sends what the person asking is allowed to see.

- **Login info and public profiles are stored completely separately.** Login
  credentials (password hash, tokens) live in the `users` table. Public tutor
  info lives in `tutor_profiles`. A tutor search only ever touches the profile
  table, so a search literally can't reach a password hash. They're not even in
  the same place.
- **The server only sends the exact fields shown on the page.** Public routes
  select a named list of public columns (name, headline, subjects, photo). No
  `SELECT *` on a public route, so nothing extra rides along in the response.
- **Every request checks who's asking before returning anything private.** Public
  search returns public fields. Anything private means the requester has to be
  logged in and be that person (or an admin).
- **No unauthenticated bulk dumps.** No single request can walk the whole user
  table, and I plan to rate-limit so the database can't be drained.
- **Parameterized queries everywhere.** All input is bound, never pasted into SQL,
  so injection can't become a side door to the same data. There's a test for this
  in `tests/`.
- **These guarantees are tested, not assumed.** The test suite (schema,
  injection, edge cases) runs before every commit, so these rules stay true as
  the code grows.

## Why rebuild instead of waiting on fixes

After talking with Denise and Kaylee about the relationship with the company that
maintains the site, the cost of new features (around $7k each) and how long past
fixes have taken (months), the rebuild Budom and I are doing for CS50 and over
J-term is designed so this kind of leak can't happen in the first place, and so
that when something does need fixing, Budom and I can ship it right away instead
of waiting on a vendor.
