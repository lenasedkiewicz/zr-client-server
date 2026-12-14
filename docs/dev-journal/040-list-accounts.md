---
id: 040
title: Let admins list accounts and roles
commit: "feat: let admins list accounts and roles"
step: 19 — user management, roles and private messages (plan 002, task 1.3)
date: 2026-12-02
tags: [security, authorization, data-exposure, allowlist, least-privilege, message-size, unittest-mock]
---

# Let admins list accounts and roles

## What we did

A new admin-only command, `users` (`server.py:127`, handler at `server.py:198`). For each
account it returns its username, role, and whether it is protected. The reply is
`{"total": <n>, "users": [...]}` in file order. A user gets "Admin only" and a logged-out
client "Login required", both from the access check of [entry 038](038-access-levels.md).
The client needed no change, because typing `users` already sends
`{"command": "users"}`.

`UserStore.list_accounts` (`users.py:132`) builds each entry **from an allowlist**: a new
dict with exactly three keys. It never copies the record and deletes `hash`, `salt` and
`iterations`. That way a field added to the record later stays out until someone decides
to show it. `protected` comes from `is_protected`, so it follows the deny-by-default rule
of [entry 039](039-protected-first-admin.md). A record that isn't a JSON object (a
hand-edited file) is skipped instead of crashing the handler.

The reply is capped at `MAX_LISTED_USERS = 200` (`config.py:30`), and `total` still counts
every account. Registration is open, so there's no limit on how many accounts exist, but
the client refuses any message over `MAX_MESSAGE_SIZE` (64 KiB) and disconnects. Without
the cap, about 800 accounts would make `users` end the admin's own session. 200 entries
with 32-character names measure 17,271 bytes. A test builds that exact worst case and
checks it against the limit, so raising the cap too far fails a test instead of a session.

## How it fits
- **Plan:** Step 19 → [plan 002](../plans/002-users-roles-messages.md), batch 1, task 1.3,
  the last task of the batch. Next come `pre-review` and the batch PR. In batch 2, an
  admin uses `users` to find the names for `promote`, `demote` and `remove`.
- **Practice:**
  - **Allowlist the output.** OWASP's "Excessive Data Exposure" is about APIs that return
    whole objects and "rely on clients to perform the data filtering". Choosing the fields
    on the server, and testing the exact key set, is the fix.
  - **Least privilege for information too.** `login` and `register` hide which accounts
    exist from everyone. `users` shows them only to the role that manages accounts.
  - **Bounded replies.** A server must not build a reply its own protocol can't carry. A cap
    with a total is the simplest bound. Paging (`users <page>` or a cursor) is the complete
    answer when the whole list matters. It was left out because the task doesn't ask for it.
  - **Test the limit itself.** The guard test turns "200 fits" from a comment into a check.

## Commands used
- `grep -n "receive_message\|MAX_MESSAGE_SIZE\|MAX_REPLY\|def build_request" -A2 client.py`:
  check whether the client limits reply size (it does: `MAX_MESSAGE_SIZE`), which led to
  the cap ([grep](../commands.md#grep-search-text))
- `cat config.py`: find where the new constant belongs and how its neighbours are commented
- `python <scratchpad>/edit_tests_13.py tests/test_server.py`: add the tests as exact
  replacements, keeping CRLF line endings
- `python -m unittest tests.test_server 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK|Error:" | sort | uniq -c`:
  watch the new tests fail with "Unknown command: users"
- `python - <<'EOF' … EOF`: add the command to `server.py` and the docs to README and
  `PLAN.md` ([python -](../commands.md#python---run-a-script-from-stdin))
- `python -c "import json; …; print(len(json.dumps(r).encode()))"`: measure the worst-case
  reply (17,271 bytes) instead of trusting an estimate. The first comment said "about
  15 KiB", which was wrong ([python -c](../commands.md#python--c-run-a-one-line-program))
- `python -m unittest discover tests`: 185 tests, OK (1 skipped)
- `git ls-files --eol …`, `git diff -U0 | awk '/^\+/ && length > 100'`: line endings
  unchanged, and no new long lines in the code

## Read more
- [API3:2019 Excessive Data Exposure](https://api-security.owasp.org/editions/2019/en/0xa3-excessive-data-exposure):
  OWASP API Security Top 10 · "APIs rely on clients to perform the data filtering". This
  is the mistake the allowlist avoids
- [API3:2023 Broken Object Property Level Authorization](https://api-security.owasp.org/editions/2023/en/0xa3-broken-object-property-level-authorization):
  OWASP API Security Top 10 · the 2023 name for the same risk: an endpoint "exposes
  properties of an object that are considered sensitive"
- [Principle of least privilege](https://developer.mozilla.org/en-US/docs/Glossary/Principle_of_least_privilege):
  MDN glossary · users get "the minimum amount of access that they need in order to do
  their jobs". Here that's knowing which accounts exist
- [Lists (Python tutorial)](https://docs.python.org/3/tutorial/introduction.html#lists):
  Python docs · "All slice operations return a new list", and `accounts[:200]` is safe
  when there are fewer than 200
- [unittest.mock: patch.object](https://docs.python.org/3/library/unittest.mock.html#unittest.mock.patch.object):
  Python docs · how the cap test lowers `MAX_LISTED_USERS` to 2 for one call (verified for
  [entry 037](037-register-hides-taken-names.md))

## Quiz

### Revise
1. Why does `list_accounts` build a new dict per account instead of
   `{k: v for k, v in record.items() if k not in ("hash", "salt")}`?
   <details><summary>Answer</summary>

   The second is a denylist: any field added to the record later (an email, a reset token)
   would be shown automatically. An allowlist shows only what was chosen, and the test
   that checks the exact key set catches a change to it.
   </details>

2. The test patches `server_module.MAX_LISTED_USERS`, not `config.MAX_LISTED_USERS`. Why?
   <details><summary>Answer</summary>

   `server.py` does `from config import MAX_LISTED_USERS`, which copies the name into
   `server`'s namespace. `cmd_users` looks it up there at call time, so that's the name to
   patch. Patching `config` would change a name `cmd_users` never reads.
   </details>

3. What happens without the cap once there are about 800 accounts with long names?
   a) the server crashes  b) the client refuses the reply as too long and disconnects
   c) TLS splits the reply, so nothing goes wrong  d) the server truncates the JSON
   <details><summary>Answer</summary>

   b. The client reads with `MAX_MESSAGE_SIZE` (64 KiB) and raises `MessageTooLong` for a
   longer line. TLS records don't matter, because the limit applies to the decoded line.
   </details>

4. A hand-edited `users.json` has `"broken": "not a record"`. What does `users` do?
   <details><summary>Answer</summary>

   It skips that entry. `list_accounts` keeps only records that are dicts, so the handler
   doesn't crash with `AttributeError` on `.get`, and the other accounts are still listed.
   </details>

5. What does `test_a_full_users_reply_fits_in_one_message` protect against?
   <details><summary>Answer</summary>

   Someone raising `MAX_LISTED_USERS`, or adding fields to each entry, until the worst-case
   reply no longer fits in `MAX_MESSAGE_SIZE`. It builds 200 entries with 32-character names
   and checks the encoded reply size.
   </details>

### Defend the decision
1. `login` and `register` work hard to hide which usernames exist. Isn't `users` a leak?
   <details><summary>Model answer</summary>

   Hiding them is about *who* may know, not about nobody knowing. Admins manage accounts
   and need the names to promote, demote or remove them, so the list is behind the admin
   level and checked on the server. A user or a logged-out client gets the same refusal
   as for any other admin command, which tells them nothing about accounts. README
   "Security assumptions" records that only admins can list accounts.
   </details>

2. Why cap at 200 with a total instead of paging?
   <details><summary>Model answer</summary>

   The cap is one line and keeps every reply under the message limit. `total` tells the
   admin when the list is incomplete. Paging needs an argument, its validation, and a stable
   order across pages, which only matters with hundreds of accounts. The task doesn't need
   that. If it did, I'd add `users <page>`, or a cursor (the last name seen), which stays
   correct when accounts are added between pages.
   </details>

3. Why return the role exactly as stored, even an odd value, instead of mapping unknown
   values to `"user"`?
   <details><summary>Model answer</summary>

   The list is for an admin who looks after the data, and they should see what's really in
   the file. Showing `"Admin"` (a typo) lets them spot and fix it. Showing `"user"` would
   hide the problem. Displaying a value grants nothing: access decisions compare with
   `ROLE_ADMIN` elsewhere, so an odd value is harmless here.
   </details>
