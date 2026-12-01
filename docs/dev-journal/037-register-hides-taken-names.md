---
id: 037
title: Give the same register reply whether or not the name is taken
commit: "fix: give the same register reply whether or not the name is taken"
step: 18 — register doesn't reveal existing usernames
date: 2026-12-01
tags: [security, user-enumeration, authentication, timing-attack, pbkdf2, exceptions, unittest-mock]
---

# Give the same register reply whether or not the name is taken

## What we did

`pre-review` on batch 9 found that `login` and `register` disagreed. `login` gives one
error for an unknown user and a wrong password, and even hashes a dummy password for an
unknown user so the timing matches (`users.py`, `verify_password`). But `register`
answered `User already exists: alice`. Anyone who could connect could test a list of names
and then aim the lockout, or a password-guessing run, at the real ones. A protection that
one endpoint keeps and another gives away is worth nothing.

Now `create_user` (`users.py:66`) hashes the password **before** it checks whether the name
is taken, so both cases cost the same PBKDF2 work. A taken name raises
`UserExistsError` (`users.py:29`), a subclass of `ValueError`. `cmd_register`
(`server.py:133`) catches that one class and returns the reply a new account gets:
`If 'alice' was free, the account is ready. Log in to continue.` The existing account is
left untouched. Errors for a malformed name or a short password stay as they were, because
they don't depend on which accounts exist. `admin_setup.py` is unchanged: the operator at
the server's own terminal is trusted, and catches the error as a plain `ValueError`, so it
still shows "User already exists".

What stays open is written down in README "Security assumptions". Usernames are chosen and
must be unique, so uniqueness can always be tested: register `admin` with a random
password, then log in with it, and a failed login means the name was taken. That costs one
login failure per name, which the lockout counts. A new account also writes `users.json`,
which a taken name skips: milliseconds, against the much longer hashing time.

## How it fits
- **Plan:** new Step 18 in `PLAN.md`, found by checklist item J1 of the `pre-review` skill.
  It is the last chunk of batch 9 before its PR. Concept 005 had listed the same leak as
  "Area 3" and now points here.
- **Practice:**
  - **Consistency across endpoints.** Account existence must be hidden everywhere or it is
    hidden nowhere: login, registration, password reset and any "is this name free?"
    check. OWASP says the same about registration.
  - **Equal work, not only equal words.** The same message with a faster path still leaks
    through timing. Doing the expensive step first (the hash) makes both paths cost the same.
  - **An exception subclass for a case one caller treats differently.** `UserExistsError`
    is still a `ValueError`, so the old caller (`admin_setup.py`) needed no change, while
    the server can single it out. Batch 3 removed exception classes nobody distinguished;
    this one exists because a caller does.
  - **When you'd choose differently:** with email sign-up, both cases answer "check your
    inbox", which hides existence fully. PortSwigger's other option is that the app assigns
    usernames itself. Where a friendly "name taken, try another" matters more than hiding
    accounts (a public forum, where usernames are visible anyway), the leak is accepted.

## Commands used
- `grep -n 'create_user\|register\|already exists' admin_setup.py client.py tests/*.py`:
  find every caller of `create_user` and every test of the old reply
- `sed -n 1,95p tests/test_admin_setup.py`, `sed -n 1,135p tests/test_server.py`: read the
  socket-free test classes the new tests join
- `python - <<'EOF' … EOF`: apply the edits as exact string replacements that fail if the
  old text isn't found once ([python -](../commands.md#python---run-a-script-from-stdin))
- `python -m unittest tests.test_server.HandleRequestTest tests.test_admin_setup 2>&1 | grep -E '^(FAIL|ERROR)|Error:|^Ran|^OK|FAILED'`:
  watch the three new tests fail before the fix (2 failures, 1 import error)
- `python -m unittest discover tests`: 163 tests, OK (1 skipped) after the fix
- `git grep -n -E 'User created|already exists|reveal|enumerat' -- '*.md' '*.py' ':!docs/dev-journal' ':!docs/plans'`:
  find docs that still promised the old reply. It found `PLAN.md` Verification step 6,
  README "User accounts" and concept 005
  ([exclude pathspec](../commands.md#git-diff-show-unstaged-changes))
- `python probe_register_leak.py` (in the scratchpad, during the pre-review): register
  `alice` twice and print the reply. This showed the leak before any code changed

## Read more
- [Authentication Cheat Sheet: Authentication and Error Messages](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-and-error-messages):
  OWASP · "The account registration feature should also be taken into consideration", and a
  warning that processing time differs between success and failure
- [Preventing username enumeration](https://portswigger.net/blog/preventing-username-enumeration):
  PortSwigger · the two ways to register without enumeration: the app assigns usernames, or
  usernames are email addresses with a one-time link. Ours is neither, hence the known gap
- [Username Enumeration](https://guides.codepath.org/websecurity/Username-Enumeration):
  CodePath Guides · beginner level: "Response timing can also leak account existence", and
  the dummy-hash fix we use in both `login` and `register`
- [hashlib.pbkdf2_hmac](https://docs.python.org/3/library/hashlib.html#hashlib.pbkdf2_hmac):
  Python docs · the slow hash whose cost has to be paid on both paths
- [unittest.mock: patch.object](https://docs.python.org/3/library/unittest.mock.html#unittest.mock.patch.object):
  Python docs · with `wraps`, "calling the Mock will pass the call through to the wrapped
  object", so the test counts real hash calls instead of timing them
- [Built-in exception hierarchy](https://docs.python.org/3/library/exceptions.html#exception-hierarchy):
  Python docs · why a `ValueError` subclass is still caught by `except ValueError`

The preferred beginner sources didn't work this time: Real Python refused the fetch (403),
and MDN has no page on enumeration. CodePath stands in as the beginner-level link.

## Quiz

### Revise
1. What is user enumeration, and why does it matter if passwords are still secret?
   <details><summary>Answer</summary>

   Learning which usernames exist. It turns a blind attack into an aimed one: guessing
   passwords, credential stuffing or lockout attacks then target only real accounts.
   </details>
2. The register reply is now the same for a taken and a free name. Why was the reply alone
   not enough?
   <details><summary>Answer</summary>

   A taken name used to return before hashing, so it answered much faster than a new one
   (PBKDF2 with 600,000 iterations). The timing told the two apart even with equal words.
   Hashing first makes both paths do the same expensive work.
   </details>
3. `class UserExistsError(ValueError)`. Which of these handlers catch it when
   `create_user("alice", …)` hits a taken name?
   a) `except ValueError` in `admin_setup.py` · b) `except UserExistsError` in
   `cmd_register` · c) `except ValueError` in `handle_request` · d) `except OSError`
   <details><summary>Answer</summary>

   a, b and c can all catch it, since a subclass matches its parent's `except`. In the
   server, b catches it first, inside `cmd_register`, so it never reaches c. d can't: it's
   a different branch of the hierarchy.
   </details>
4. What does this test check, and why isn't it timing anything?
   ```python
   with mock.patch.object(UserStore, "_hash", wraps=UserStore._hash) as hashed:
       self.register("alice", "other-pass1")
   hashed.assert_called_once()
   ```
   <details><summary>Answer</summary>

   That registering a taken name still runs the password hash, once. `wraps` passes the
   call through to the real `_hash`, so the behaviour is unchanged and the mock only counts.
   Timing would be slow and flaky on a busy CI machine. Counting the expensive call proves
   the same property exactly.
   </details>
5. Spot the leak: a server answers `register` with the same message either way, but for
   a taken name it returns before saving the file, and for a new name it writes
   `users.json`. Is this still a leak, and how big?
   <details><summary>Answer</summary>

   Yes, a small one: the file write takes a few milliseconds that the taken path skips.
   It's much smaller than the hashing time and noisy, so it's harder to measure. Our README
   records it rather than faking a write.
   </details>

### Defend the decision
1. "Your register says 'If alice was free, the account is ready'. Isn't that a worse user
   experience than 'name taken'?"
   <details><summary>Model answer</summary>

   Yes, a little: someone who picks a taken name finds out at login instead of at once.
   We chose that because login already hid which accounts exist, and one endpoint that
   tells undoes the others. It's a trade-off we wrote down. On a site where usernames are
   public anyway, I'd keep the friendly message, since there's nothing left to hide.
   </details>
2. "Can an attacker still find out whether `admin` exists?"
   <details><summary>Model answer</summary>

   Yes: register `admin` with a random password and log in with it. If the login fails,
   the name was taken. With chosen, unique usernames that can't be avoided. The full fixes
   are email sign-up with a one-time link, or usernames the app assigns. What we gained is
   that the leak now costs one counted login failure per name and can't be done with a
   cheap register loop, and it's written in README "Security assumptions".
   </details>
3. "Why a new exception class instead of having `create_user` return `False`?"
   <details><summary>Model answer</summary>

   A return value would silently change the meaning for `admin_setup.py`, which relies on
   an exception to show the message and ask again. Forgetting to check a `False` creates a
   bug with no error. A `ValueError` subclass keeps every old caller correct and lets the
   one caller that needs the difference catch it by name. It's the narrowest-class rule
   from batch 3, applied from the other side.
   </details>
