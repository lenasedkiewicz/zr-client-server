---
id: 038
title: Check an access level for every command; stop is admin-only
commit: "feat: check an access level for every command; stop is admin-only"
step: 19 — user management, roles and private messages (plan 002, task 1.1)
date: 2026-12-02
tags: [security, authorization, access-control, rbac, deny-by-default, dispatch-dict, unittest]
---

# Check an access level for every command; stop is admin-only

## What we did

Until now each command in `self.commands` (`server.py:112`) carried a yes/no
`requires_login` flag, and the `role` saved in `users.json` since Step 13 was never read.
So any logged-in user could `stop` the server, and with open registration that meant
anyone who could connect. README listed it as a known gap.

The flag is now an **access level**, one of three module constants (`server.py:44`):
`ACCESS_PUBLIC` (anyone), `ACCESS_USER` (any logged-in account) and `ACCESS_ADMIN` (a
logged-in account whose stored role is `admin`). One method, `may_run` (`server.py:128`),
decides access, and it ends with `return False`, so a level it doesn't recognise grants
nothing. `handle_request` (`server.py:198`) calls it before any handler runs, and
`cmd_help` (`server.py:157`) uses it to list commands. `help` and the access check
therefore can't disagree. For the admin level, `may_run` asks the store for the role on
every request through the new `UserStore.role_of` (`users.py:91`). It returns the stored
value, or `None` for an unknown account. Only a value equal to `"admin"` passes: a typo,
`null` or a list does not.

A refusal is a normal error reply, so the session goes on. Logged out, every refusal says
"Login required" because logging in is the useful advice. Logged in, an admin command says
"Admin only", and a command with an unknown level says "Permission denied". The client
needed no change: it exits only when `stop` replies `ok`. Two older tests sent a `stop`
that must never run, one smuggled behind an oversized line and one with no final newline.
They now log in as an admin, because a user's `stop` is refused anyway, and they would
otherwise pass even if the bug came back.

## How it fits
- **Plan:** Step 19 → [plan 002](../plans/002-users-roles-messages.md), batch 1, task 1.1.
  It removes the README gap "Any logged-in user can `stop`", and every admin command in
  batches 1–2 (`users`, `promote`, `demote`, `remove`) only needs `ACCESS_ADMIN` in its
  dict entry.
- **Practice:**
  - **Deny by default (fail closed).** Access is granted only by an explicit match.
    A typo such as `"Admin"` locks a command instead of opening it. The test
    `test_unknown_access_level_denies` covers exactly that typo.
  - **One enforcement point.** Checking in the dispatcher means a new command can't forget
    the check. It isn't enough when access depends on the *data*: "your own messages"
    (batch 4) has to be checked inside the handler, because the dispatcher only knows the
    command name.
  - **Check on every request.** Copying the role into the session at login would be a
    cache: a demoted admin would keep their power until they logged out. A dict lookup
    costs nothing. A large web app might put the role in a signed token instead, to save
    a database call, and would then need short expiry or revocation.
  - **Login required vs admin only, like HTTP 401 vs 403.** 401 means "who are you?" and
    logging in can fix it. 403 means "I know who you are, and the answer is no". The two
    messages follow the same split.
  - **Single source of truth.** `help` is generated from the same check, but hiding a
    command from `help` is only convenience. The check in `handle_request` is what
    protects it.

## Commands used
- `git status -sb`, `git log --oneline master..HEAD`, `gh pr list --state all --limit 6`:
  see which work wasn't merged yet before starting the batch
- `sed -n 74,182p tests/test_server.py` (and other ranges), `grep -n "def \|role" users.py`:
  read the test fixtures and the user store API
- `git switch -c feat/roles`, `git switch docs/plan-users-messages`, `git branch -d feat/roles`:
  create the branch, step back when asked to wait, then create it again with the uncommitted
  changes carried over ([git checkout / git switch](../commands.md#git-checkout-switch-branches))
- `python <scratchpad>/edit_tests.py tests/test_server.py`: apply the test edits as exact
  string replacements that fail unless the old text occurs once
  ([python &lt;file&gt;](../commands.md#python-file-run-a-script-file))
- `python -m unittest tests.test_server 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK"`:
  watch the new tests fail first (6 failures, 5 errors), the old ones still passing
- `python -m unittest tests.test_server.HandleRequestTest.test_account_missing_from_the_store_is_not_an_admin`:
  confirm an error failed for the right reason (`KeyError: 'message'`: `stop` succeeded)
- `awk 'length > 99 {print FILENAME":"FNR": "length}' server.py users.py tests/test_server.py`:
  find lines this change made too long ([awk](../commands.md#awk-print-lines-between-two-patterns))
- `git diff -U0 server.py | awk '/^\+/ && length > 100'`: check whether a long line was
  new or already there
- `git ls-files --eol server.py tests/test_server.py`: the scripts had saved these with LF
  where the working tree uses CRLF. `python -c "…"` with `sys.argv` turned them back to CRLF
- `python -m unittest discover tests`: 171 tests, OK (1 skipped)

## Read more
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · "an application should be configured to deny access by default", and the
  section "Validate the Permissions on Every Request"
- [A01 Broken Access Control](https://top10.owasp.org/2021/A01_2021-Broken_Access_Control/index.html):
  OWASP Top 10 · the number one risk lists "acting as an admin when logged in as a user",
  which is the `stop` gap this commit closes
- [How to Create Role-Based Access Control (RBAC) with Custom Claims Using Firebase Rules](https://www.freecodecamp.org/news/firebase-rbac-custom-claims-rules/):
  freeCodeCamp · beginner introduction to roles: "not all users should have the same level
  of access". Skip the Firebase details
- [403 Forbidden](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status/403)
  and [401 Unauthorized](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status/401):
  MDN · the split behind "Admin only" and "Login required": authenticated but not allowed,
  against not authenticated at all
- Concept [005: reviewing a Python server](../concepts/005-reviewing-a-python-server.md),
  which first listed "any logged-in user can stop the server" as an assumption to write down

## Quiz

### Revise
1. What does "deny by default" mean, and where in `may_run` does it show?
   <details><summary>Answer</summary>

   Access is refused unless a rule explicitly grants it. In `may_run` every branch that
   grants access compares against a known constant, and the method ends with
   `return False`, so any other level, such as a typo, is refused.
   </details>

2. A logged-in user runs `stop`. Which reply do they get, and does the client exit?
   a) `ok`, and the client exits
   b) `{"status": "error", "command": "stop", "message": "Admin only"}`, and the session goes on
   c) "Login required", and the connection is closed
   d) "Unknown command: stop"
   <details><summary>Answer</summary>

   b. The refusal is an ordinary error reply. The client exits only on a `stop` reply with
   status `ok`.
   </details>

3. Spot the bug:
   ```python
   def may_run(self, level, session):
       if level == ACCESS_ADMIN:
           return self.users.role_of(session["user"]) == ROLE_ADMIN
       if level == ACCESS_USER:
           return session["user"] is not None
       return True
   ```
   <details><summary>Answer</summary>

   It allows by default. The last line grants every level it doesn't know, so a command
   marked `"Admin"` (a typo) would be open to anyone, even logged out. Only `ACCESS_PUBLIC`
   should return `True` without a check, and the fall-through must be `return False`.
   </details>

4. Why does `role_of` return the stored value as is, instead of defaulting to `"user"`
   like `has_admin` does with `record.get("role", ROLE_USER)`?
   <details><summary>Answer</summary>

   The caller only grants admin when the value equals `"admin"`, so any other value, a
   missing one included, already means "not admin". Returning `None` for an unknown
   account also lets a caller tell "no such account" apart from "a user". A made-up
   default would hide that.
   </details>

5. Why do the "smuggled `stop`" and "`stop` without a final newline" tests now log in as an
   admin?
   <details><summary>Answer</summary>

   They check that a `stop` which must never run doesn't stop the server. As a user, the
   `stop` would now be refused by the access check anyway, so the tests would pass even if
   the framing bug came back. As an admin, only the framing protection keeps the server up.
   </details>

### Defend the decision
1. Why check permissions in `handle_request` instead of inside each handler?
   <details><summary>Model answer</summary>

   One enforcement point: every command passes through the dispatcher, so a new command
   gets the check by declaring its level and can't forget it. The level sits next to the
   handler in the dict, so a reviewer sees who may run what in one place. Checks inside
   handlers are still needed when access depends on the data, for example "only your own
   messages", because the dispatcher knows only the command name. The two layers work
   together: the coarse check by command, then the fine check by object.
   </details>

2. Why look the role up on every request instead of saving it in the session at login?
   <details><summary>Model answer</summary>

   A role in the session is a cache that can go stale. If an admin is demoted (task 2.2),
   they would keep admin rights until they logged out. OWASP asks for permissions to be
   validated on every request. Here the lookup is a dict access in memory, so it costs
   nothing. In a system with a remote database you might cache the role or put it in a
   signed token for speed. Then you need short expiry or a revocation list, and that's
   the trade-off.
   </details>

3. Why two different messages, "Login required" and "Admin only"? Doesn't that tell an
   attacker something?
   <details><summary>Model answer</summary>

   It follows HTTP's 401 and 403. Logged out, the useful advice is to log in. Logged in,
   it's that this account isn't allowed. The difference reveals nothing secret: which
   commands are admin-only is in the README, and the caller already knows whether they
   are logged in. That's unlike login, where a different message would reveal whether an
   account exists. An unknown level gets "Permission denied" rather than "Admin only",
   because claiming an admin could run it would be wrong.
   </details>

4. The task asks for two roles. Why are there three access levels?
   <details><summary>Model answer</summary>

   Roles describe accounts (`user`, `admin`). Access levels describe commands, and
   `public` is needed for `login`, `register` and `help`, which must work before there is
   an account. Mixing the two would mean pretending a logged-out client has a role. Keeping
   them apart lets the role stay a plain value in `users.json` while the command table says
   who may run what.
   </details>
