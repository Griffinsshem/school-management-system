# Security notes

This file records security decisions and known findings as the project
evolves. It describes what is actually implemented. It is not a compliance
statement.

## Decisions in place

- **Secrets come only from environment variables.** `.env` files are excluded
  from Git; `.env.example` files contain placeholders only.
- **The backend refuses to start with unsafe configuration.** A missing or
  short (under 32 characters) `SECRET_KEY`, or a missing `DATABASE_URL`, stops
  startup. If `APP_ENV` is unset, production checks apply.
- **Errors never expose internals.** All API errors are JSON. Unexpected
  errors return a generic message; details go only to the server log.
- **Request bodies are limited to 1 MB.** Larger requests receive `413`.
- **The health endpoint reveals nothing internal.** It returns only
  `{"status": "ok"}`.
- **Dev servers listen on 127.0.0.1 only.** They are not reachable from other
  devices on the network unless explicitly overridden for one session.
- **Least-privilege database users.** The API connects as `sms_app`, which can
  only read and write rows. Only `sms_migrator` can change the schema, and it
  is used only by migrations. Neither is a superuser. Tests verify that
  `sms_app` is refused when it tries to create a table.
- **Database access is restricted to the project's users.** Other users on
  the PostgreSQL server cannot connect to `sms_dev` or `sms_test`.
- **Database passwords are never displayed or typed.** They are generated
  into `backend/.env` (mode 600) and PostgreSQL receives only SCRAM-SHA-256
  hashes.
- **Tests cannot touch a non-test database.** The app refuses to start in
  testing mode unless every database name ends in `_test`.
- **The readiness check reveals nothing internal.** It returns only
  `{"status": "ok"}` or `{"status": "unavailable"}`; details go to the log.
- **Every request has an ID, and logs leave out personal data.** The ID is
  returned in `X-Request-ID`, included in error bodies and stamped on every
  log line. An incoming ID is reused only if it is 8 to 64 letters, digits,
  `-` or `_`, so it cannot forge log lines or tamper with headers. The
  per-request summary records method, path, status and duration only: never
  query strings, bodies, headers, cookies or IP addresses. Control characters
  in the path are escaped so a crafted URL cannot fake a log line.
- **Passwords are stored only as Argon2id hashes** (19 MiB memory,
  2 iterations, 1 thread: one of OWASP's recommended configurations, chosen
  to fit a 512 MB server). Passwords must be 12 to 128 characters; there are
  no composition rules. Hash parameters can be raised later, and old hashes
  are detected for upgrade.
- **Platform administrators can only be created from the terminal.** No API
  endpoint can grant the role, and the command never accepts the password as
  an argument or prints it.
- **Emails are unique regardless of letter case**, enforced by a database
  check constraint as well as application code.
- **Login sessions are server-side and revocable.** The browser holds a
  random 256-bit token in an `HttpOnly`, `SameSite=Lax` cookie (`Secure` with
  the `__Host-` prefix in production); the database holds only its SHA-256
  hash, so a leaked database cannot be turned into working cookies. Every
  login issues a new token (no session fixation). Sessions end after
  30 minutes idle or 8 hours in total; logout deletes the session, and a
  deactivated user's sessions are deleted on their next request.
- **Failed logins reveal nothing.** Wrong password, unknown email and
  deactivated account all return the same `401` message, and an unknown
  email still runs a full Argon2id check so response times match.
- **Login attempts are rate-limited** to 10 failures per account and 50 per
  IP address within 15 minutes (`429` with `Retry-After`). There is no
  permanent lockout, so an attacker cannot lock a real user out for long.
- **Cross-site request forgery (CSRF) is blocked in three layers**, following
  OWASP: `SameSite=Lax` cookies, JSON-only request bodies (an HTML form on
  another site cannot send JSON), and a check that any `Origin` header on a
  state-changing request matches `FRONTEND_ORIGIN`.
- **Request bodies are validated with Pydantic.** Unknown fields are refused,
  and validation errors name the field without repeating the submitted value,
  so passwords are never echoed or logged.
- **A request's school comes only from the server-side session.** The
  active school is set only after checking for an active membership in an
  active school, and that check is repeated on every request, so revoking a
  membership or deactivating a school takes effect immediately. Every
  inaccessible school gets the same `403`, so other schools' IDs cannot be
  probed. Code that touches school data must use `current_school()` or
  `school_required`, never an ID from the request.
- **Platform administrators have no automatic access to school data.** They
  can create and list schools, but reading a school's records needs a
  membership in that school. This limits the damage if an administrator
  account is compromised.
- **Schools and memberships are deactivated, never deleted.** The database
  refuses to delete a user or school that has memberships, so records cannot
  be lost by accident.
- **Permissions are explicit and checked on the server.** Each role maps to
  a list of permissions in code, with nothing granted by default, and every
  school endpoint declares the permission it needs. An unknown permission
  name stops the app from starting. The permissions sent to the browser in
  `/me` are for display only.
- **IDs in URLs are looked up only inside the active school.** A record from
  another school gets the same `404` as one that does not exist.
- **A school cannot lose its last school admin.** Membership changes in a
  school are serialized by locking the school's row, so two simultaneous
  requests cannot remove each other.
- **The audit trail is append-only for the API.** The migration removes
  `sms_app`'s UPDATE, DELETE and TRUNCATE rights on `audit_events`, and tests
  prove the database refuses them. Successful changes are recorded in the
  same transaction as the change; refusals (wrong school, missing
  permission, platform access) are recorded on their own. Events hold IDs
  only, never names or emails.
- **Students are isolated by the database itself.** PostgreSQL Row-Level
  Security limits `sms_app` to the rows of the school set for the current
  transaction, for reads and for writes, independently of the application's
  own school filter. With no school set, no rows are visible. The setting is
  transaction-local, so pooled connections carry nothing between requests,
  and `sms_app` cannot disable the policy. Tests run directly against the
  database as `sms_app`, and the endpoints were shown to stay isolated with
  the application's filter removed.
- **Children's data is kept to a minimum.** Student records hold an admission
  number, a name and an optional date of birth. Teachers have no access to
  students until classes exist, so they will only see the children they
  teach. Responses, logs and audit events never include a child's details
  beyond what the endpoint is for; validation errors never echo them.
- **People join only by invitation.** Invitation tokens are random 256-bit
  values stored only as SHA-256 hashes, used once, valid for 7 days and
  revocable. The link carries the token after `#`, so it never reaches
  server logs, and the API receives it only in a JSON body. Every unusable
  link gets the same `404`. Accepting locks the invitation, so it cannot be
  used twice concurrently. An existing account gains a role only when its
  owner is logged in; a different logged-in user is refused.
- **One narrow, tested exception to Row-Level Security.** Invitations are
  under Row-Level Security, but someone accepting one has no school yet.
  The database function `invitation_by_token_hash` runs as the schema owner
  and returns only the invitation whose token hash matches exactly; it
  cannot list or search. Only `sms_app` may call it, and its `search_path`
  is fixed. Tests probe it with empty, wildcard, partial and injected input.
- **The browser talks only to the frontend's own address.** Next.js forwards
  `/api/...` to Flask, so the `HttpOnly` session cookie is first-party and
  never visible to page scripts. Flask's address (`API_ORIGIN`) is a
  server-only setting, never `NEXT_PUBLIC_`.
- **Every page is sent with security headers**: `X-Frame-Options: DENY`
  (no embedding, against clickjacking), `X-Content-Type-Options: nosniff`, a
  strict `Referrer-Policy` (`no-referrer` on the invitation and password
  reset pages) and a
  `Permissions-Policy` turning off camera, microphone and location.
  `X-Powered-By` is not sent.
- **After login, only addresses on this site are followed.** `?next=` must
  be a path on this site, so the login page cannot send people elsewhere.
- **A new account must prove it owns the invited email.** Holding the
  invitation link is not enough: links are passed on by hand, and without
  this anyone who saw one (including another school's administrator who
  invited the same address) could create the account for someone else's
  email and lock them out of every school. The invitee asks for a six-digit
  code sent to the invited address and types it in. Codes last 15 minutes,
  5 wrong tries cancel a code, an invitation sends at most 5 codes and one a
  minute, and codes are stored only as an HMAC keyed with `SECRET_KEY` (a
  plain hash of six digits could be reversed by trying them all). Wrong
  tries are audited; codes never reach logs or responses. An existing
  account proves itself by logging in, as before. `users.email_verified_at`
  records when the address was proved.
- **Forgotten passwords are reset by email.** Asking always gets the same
  answer, whether or not the address has an account, and the email is sent
  in the background so timing does not reveal it either. Requests are
  limited to 3 per address and 20 per IP an hour, counted for every address
  alike. The link carries a random 256-bit token after `#` (never in request
  logs), stored only as a SHA-256 hash, and works once for 30 minutes; only
  the newest link works. Choosing the new password signs the account out on
  every device and marks the address as verified, so a real owner can take
  back an account whose password someone else knew.
- **Email is plain text, sent only over TLS.** `EMAIL_BACKEND=smtp`
  requires STARTTLS or implicit TLS and refuses to start with incomplete
  settings. The development and test backends (`console`, `outbox`,
  `memory`) write codes where others could read them, so production refuses
  them. Without email settings, production sends nothing and the features
  that need email answer `503`. Logs record the type of a mail failure only,
  never the address or the message.
- **Invitation and reset tokens stay out of addresses.** The page removes `#token=...`
  from the address bar as soon as it loads and keeps the token only in that
  tab's session storage until it is used. It is sent to the API only in a
  JSON body.
- **Invitation links are shown once.** The People page shows a new link
  only until "Done" or a reload; it is never stored in the browser. Lost
  links are replaced by inviting the person again.
- **Nothing private stays in the browser tab.** Next.js keeps recently
  visited pages hidden in the tab. Password fields are cleared as soon as
  they are used, and logging out (or a session ending) loads the login page
  afresh, so the previous person's pages are gone even on a shared computer.
  A browser test checks both.
- **Student searches stay out of the browser history.** The Students page
  keeps the search text in memory and sends it only to the API; the page's
  address stays `/students`. Searches run on Enter or "Search", not on every
  keystroke. Dates of birth are shown as calendar dates, never shifted by
  time zones.
- **The interface hides what a person cannot do, but the API decides.** A
  principal sees no invite or remove buttons, and a browser test also
  confirms the API refuses them directly.
- **Forwarded client IPs are trusted only from configured proxies.**
  `X-Forwarded-For` is ignored unless `TRUSTED_PROXY_COUNT` is set, so
  clients cannot fake their IP to dodge rate limits.
- **CI runs with read-only permissions and no secrets.** Third-party GitHub
  Actions are pinned to exact commit IDs, so their code cannot change without
  a reviewed commit here. Checkout does not keep Git credentials.
- **CI blocks known high-severity vulnerabilities in production
  dependencies** (`npm audit --omit=dev`).
- **Commits use a GitHub no-reply email** so personal email addresses are not
  published in this public repository.

## Rules for future work

- **Caching (frontend):** never cache per-user or per-school data with
  `"use cache"` unless the cache is keyed to that user and school.
- **Never commit real student, parent or staff data.** Seed data must be
  clearly fake and labelled as such.
- **Every new school-owned table gets Row-Level Security in its own
  migration**, with the same `school_isolation` policy as `students`, and
  tests in the style of `tests/test_row_level_security.py` that query the
  database directly as `sms_app`.

## Known findings

### `braces` advisory GHSA-vfj7-8cjw-p6xm (recorded 2026-10-18)

- **Where:** `frontend` development dependencies only, via
  `eslint-config-next` → `@next/eslint-plugin-next` → `fast-glob` →
  `micromatch` → `braces`.
- **Risk:** a crafted glob pattern can crash the linter process. The linter
  only runs on patterns we write, and `npm audit --omit=dev` reports
  0 vulnerabilities, so nothing affected ships to users.
- **Why not fixed:** no patched `braces` version exists, and npm's suggested
  fix downgrades `eslint-config-next` to 14.x, two major versions behind our
  Next.js 16.
- **Action:** re-run `npm audit` whenever dependencies are updated.

### ESLint 9 is deprecated

The Next.js 16.4.2 template installs ESLint 9. It is kept until Next.js's
template and plugins support ESLint 10. No vulnerability is reported for it.

### Local database users share passwords across dev and test

`sms_app` and `sms_migrator` each use one password for both `sms_dev` and
`sms_test`. This is acceptable on a single developer machine. Production will
use separate users and credentials; staging already does (on Neon, with
generated passwords; see [deployment.md](deployment.md)).

### `sms_app` can write to `alembic_version`

Default privileges give `sms_app` row access to every table `sms_migrator`
creates, including Alembic's `alembic_version` bookkeeping table. The API
never touches it. To be tightened if a later review finds it worthwhile.

### The development server logs query strings and IPs

Flask's built-in development server prints its own access line for each
request, including the query string and client IP. It is used only locally.
The production web server (set up with deployment) must have its access log
disabled or configured to the same rules as the app's summary line.

This matters more since the Students page: a search sends part of a child's
name in the query string (`/api/v1/school/students?q=...`). The page never
puts it in its own address, so it stays out of browser history, but the
development server's access line shows it.

On staging, gunicorn's access log is off, and Render's attempt to turn it
back on is blocked (checked 2026-10-24; see [deployment.md](deployment.md)).
Vercel's own request logs have not been checked yet. If they keep query
strings, move the search into a request body (a small API change) before
real schools use the system.

### Rate limiting stores only hashed emails and IPs

Failed logins are counted per account and per IP address. Neither the email
nor the IP is stored: each is replaced by an HMAC keyed with `SECRET_KEY`,
and only the last 15 minutes count. A successful login deletes that
account's records; older records are deleted by `flask prune-sessions`, which
must be scheduled when the app is deployed (until then they accumulate as
meaningless hashes). This is data minimisation with Kenya's Data Protection
Act in mind, not a legal review. Changing `SECRET_KEY` simply resets the
counters.

### Rate limiting can let a few extra attempts through

Counting and recording failures are separate database steps, so many
simultaneous requests can exceed the limits by a small number. This does not
meaningfully help a password-guessing attacker. A stricter version is
possible later if monitoring shows a need.

### No breached-password check yet

Passwords are not yet checked against lists of known breached passwords, as
NIST recommends. People now choose their own passwords when accepting an
invitation, so this matters more. It needs either an external service (such
as Have I Been Pwned's range API) or a bundled list, and is deferred until
one of those is approved.

### Invitation links are shared by hand

The inviter still copies the link and sends it, for example by WhatsApp or
SMS. Since email verification, someone who obtains the link cannot create
the account without the code sent to the invited address, but can see which
school and role it is for (the preview). Single use, 7-day expiry,
revocation and the audit trail limit the rest.

### Accounts created before email verification

Accounts made before verification existed (and by the
`create-platform-admin` command) have `email_verified_at` empty: nobody has
proved they own that address. If one of them was created by someone else
for a real person's email, the real person can take it back with a password
reset, which signs out every session and marks the address as verified.
Their memberships stay as they were and should be reviewed by the school.

### Email is sent by the request

Verification codes are sent while the person waits (a few seconds at most,
`EMAIL_TIMEOUT_SECONDS`), so a failure can be shown. Reset emails are sent
in a background thread so timing does not reveal whether an account exists;
a gunicorn worker that restarts at that moment could drop one, and the
person simply asks again. A queue can replace this if volumes grow.

### Password reset requests for unknown addresses do less work

An address with an account writes a reset link and an audit event; an
unknown one does not. The difference is a few database writes, far smaller
than network noise, and the mail itself is sent in the background.

### Unknown invitation tokens are logged, not audited

The preview and accept endpoints need no login. Refused reuse of a real
invitation is audited, but made-up tokens are only logged as warnings: the
audit trail is never pruned, so recording them would let anyone fill the
database. These endpoints are not rate-limited; guessing a 256-bit token is
not feasible, and password hashing only runs for a valid token.

### Audit trail limits

- The audit table cannot be changed through the API, but the schema owner
  (`sms_migrator`) and the database superuser can still alter it. Shipping
  events to separate storage is a later step.
- How long audit events are kept has not been decided. They contain IDs,
  which are still personal data under Kenya's Data Protection Act; a
  retention period is to be set before real schools use the system.
- Logins, logouts and the automatic choice of school at login are not
  audited; only explicit school switches are. Failed logins are counted for
  rate limiting but not audited.
- The migration names the runtime user `sms_app`. A production database
  must use the same name, or the REVOKE must be adjusted.

### Only the frontend may call the API (B11)

Every request reaches gunicorn from `127.0.0.1` (Render's proxy inside the
container), and Render's address is public, so the API could not tell
visitors apart: one person could have blocked logins for everyone. Since B11
the frontend adds a shared secret (`PROXY_SHARED_SECRET`) and the visitor's
address to every API request; the API refuses requests without the secret
(`403`, health checks excepted, constant-time comparison) and trusts the
address only with it. Measured on staging on 2026-10-26: each visitor is
counted separately, forged headers are ignored, and direct requests to Render
are refused ([deployment.md](deployment.md#client-ip-addresses)).

What remains:

- Anyone who learns the secret can call the API directly and choose the
  address it counts. It lives only in Vercel's and Render's settings; change
  it if it may have leaked.
- The address comes from Vercel's `X-Forwarded-For`, which Vercel replaces.
  A self-hosted Next.js server passes on whatever the visitor sent (checked
  2026-10-22), so `src/proxy.ts` uses it only on Vercel or where
  `TRUST_X_FORWARDED_FOR=1` is set deliberately.
- In development no secret is set, the API accepts direct requests, and
  every request comes from 127.0.0.1 anyway.

### Requests without an `Origin` header pass the CSRF check

The API refuses data-changing requests whose `Origin` is another site, but
lets requests with no `Origin` through, so tools such as curl work. Browsers
send `Origin` on these requests, and the session cookie is `SameSite=Lax`,
so a page on another site still cannot act with a visitor's session.

### No Content Security Policy yet

A Content Security Policy would limit the damage of any script-injection
bug, which matters because the invitation page keeps a token in session
storage. React escapes all text it displays and the app adds no HTML of its
own, which removes the common causes. A policy with per-request nonces, as
Next.js recommends, is planned as a separate change.

### Row-Level Security covers students, invitations, academic years, terms, classes, class teachers, enrolments, attendance, guardians, subjects, assessments, marks, grade boundaries, report comments, fees, bills, payments and receipt counters only

`memberships` and `audit_events` carry a `school_id` but are not under
Row-Level Security: memberships must be read across schools to list a user's
own schools at login, and audit events include refusals that belong to no
school. Both are protected by the application layer (and the audit trail is
append-only). `users`, `sessions` and `schools` are not school-owned.

### Attendance corrections: the last save wins

Two people correcting the same register at the same moment are handled one
after the other (the register row is locked while it is saved), and the
second save replaces the first. Both are recorded in the audit trail, mark
by mark. Taking a new register twice at once cannot happen: the database
keeps one register per class per day and the second save is refused.

### Guardians' contact details are personal data

Guardians' names, phone numbers and emails are adults' personal data linked
to children. Only school administrators and registrars change them and
principals read them; teachers get none. Numbers and emails stay out of
URLs, logs and the audit trail, and staging holds made-up guardians only.
Before real schools use this, the school's notice to parents under Kenya's
Data Protection Act 2019 (what is kept and why) should be reviewed with
someone qualified; that is the school's responsibility, not the software's.

### Subject teachers see names, not records

A subject teacher sees the class list of each class they teach a subject
to: names and admission numbers only, like a class teacher, and no student
records, guardians or registers (decision of 2026-10-28). Only school
administrators choose subject teachers, and a teacher loses the class as
soon as they are removed or their membership is deactivated.

### Marks are children's personal data

Marks are information about children's school performance. Only the
people who need them see them (decisions of 2026-10-29): the subject's
teachers, the class teacher, principals and school administrators;
registrars and other staff get none, and anyone else gets the same `404` as
for a class that does not exist. Scores stay out of URLs, logs and the
audit trail, which records only which student's mark changed and who
changed it. Staging holds made-up marks for made-up students only.

### Mark sheets: the last save wins, per student

A mark sheet is locked while it is saved, so two teachers saving at the
same moment take turns, and a change of maximum cannot slip in between.
Each save only changes the students it sends, and the later save wins for a
student both sent. Every change is in the audit trail.

### Grades are worked out, never stored

Grades are computed from marks whenever they are shown (D5), so there is no
second copy of children's results to fall out of step or to protect
separately; they reach only the people who can already see the marks. The
only stored grading data is each school's KCSE boundaries, which are not
personal data. Changing them regrades every Form mark in the school at
once, so only school administrators can do it and each change is in the
audit trail. The KJSEA bands are fixed in code and change only with a
release.

### Class positions are off by default

Ranking children can do harm, and Kenya stopped ranking candidates in
national exams, so results pages show no positions unless a school
administrator switches them on for the school (D6). The switch is audited,
and positions reach only the people who can already see the class's
results: administrators, principals and the class teacher. Subject-only
teachers cannot read a class's results at all (`404`, audited as
`results.read`). Results, like grades, are worked out each time and never
stored.

### Report card comments are children's personal data

Class teachers' comments (D7) are free text about a child, so they get the
same care as marks: Row-Level Security keeps them inside their school;
only administrators and the class teacher can write them, and principals
read them; every write is audited without the text; and the text never
goes into logs (a test captures the logs to prove it). Comments are
limited to 500 characters of plain text, shown as text, never as HTML.
Once a report card is printed or saved as a PDF, it leaves the system's
protection: who receives it is the school's responsibility. Comments stay
editable after printing; there is no "final" lock yet.

### Fees are personal financial information

What a family owes (E1) gets the same care as marks: Row-Level Security
keeps fee structures and bills inside their school; only administrators
and finance officers change them, and principals read them; teachers and
registrars get `403`. Every change is audited with ids only, and names and
amounts never go into logs (a test captures the logs to prove it).

- Bills cannot be rewritten, even by a bug in the API: its database user
  has no `UPDATE` or `DELETE` on `bills` and `bill_lines`, so a correction is
  always a new, visible line with a reason, who added it and when. The
  staging check (`scripts/staging_database.py check`) confirms this on the
  real database. The schema owner (`sms_migrator`) could still change them:
  its password stays with the people who run migrations.
- That a structure is not changed once bills are issued, that a bill's
  total never goes below 0 and that a structure has at most 30 items are
  checked by the API, not the database.
- Guardians' contacts on bills: a finance officer sees the name,
  relationship, phone and email of a billed student's guardians, for fee
  follow-up only (decision of 2026-11-04). It is the smallest access that
  serves that purpose: read-only, only for students with a bill, and
  without the guardian pages' search by phone, which would reveal every
  student linked to a number. If reminders are sent from the system later,
  this note must be revisited.
- Amounts are whole shillings sent as JSON integers; decimals, text and
  booleans are refused, so nothing is guessed or rounded.

### Money received cannot be silently changed

Payments (E2) are kept the way a cash book is: only added to.

- The API's database user has no `UPDATE` or `DELETE` on `payments` and
  `payment_cancellations`, and cannot delete a `receipt_counters` row; the
  staging check confirms this on the real database. A mistake becomes a
  visible cancellation with a reason, who cancelled and when; the payment
  and its receipt number stay.
- Receipt numbers have no gaps and are never reused: each comes from the
  school's counter row in the same transaction as the payment. Setting a
  counter lower (the API never does) could not reuse a number either: the
  database's unique receipt number per school would refuse the next save.
- Separation of duties (decision of 2026-11-06): finance officers record
  payments but only school administrators cancel them, so the person who
  takes the money cannot also quietly remove the record of it.
- The same M-Pesa code, bank reference or cheque number is refused a second
  time in a school (a unique index, ignoring case), the commonest way the
  same money gets entered twice.
- Payers' names are optional and phone numbers are not stored. Payments are
  personal financial information: Row-Level Security keeps them inside
  their school, and names, amounts and references never go into logs (a
  test captures the logs to prove it).
- Printed or saved receipts leave the system's protection, like report
  cards: what happens to them is the school's responsibility. The same
  holds for printed bills and fee statements (E3), which therefore carry no
  guardian phone numbers or emails.
- The list of students owing (E4) shows each student's primary guardian's
  name and phone to the same people who already see them on bills
  (`fees.read`), and nobody else; it adds no new access. Its printout does
  carry phone numbers, because calling families is what it is for: it says
  "Confidential: guardian contacts for fee follow-up only." at the top and
  the bottom. There is no CSV export, so a full list of phone numbers
  cannot be downloaded in one go.
- The schema owner (`sms_migrator`) could still change payments, as for
  bills: its password stays with the people who run migrations.

### Student search is not indexed for large schools

Search matches part of a name with `ILIKE`, which scans the school's
students. That is fast for thousands of students per school; a trigram index
can be added if a school grows far beyond that.

### The school list is not paginated

`GET /api/v1/platform/schools` returns every school. This is fine for
hundreds of schools; pagination will be added before it could grow large.

### `psycopg[binary]` in production

The backend uses psycopg's pre-built binary package. psycopg's documentation
suggests a locally built package for production. Staging on Render uses the
binary package; to be reviewed before production.
