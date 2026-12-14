---
id: 048
title: Let admins promote a user to admin
commit: "feat: let admins promote a user to admin"
step: 19 — user management, roles and private messages
date: 2026-12-08
tags: [authorization, roles, privilege-escalation, validation, client-server, unittest, test-first]
---

# Let admins promote a user to admin

## What we did

An admin can now type `promote bob`. It took a change in three places:
- **Client** (`client.py:27`): `build_request` used to send any line except `register` and
  `login` as the command name, so the server would have looked for a command called
  `promote bob`. Commands that take one username are now listed in `USERNAME_COMMANDS`
  (`client.py:24`) and share one check. `demote` and `remove` will need only their name added.
- **Server** (`server.py:206`): `promote` has the access level `admin`, so the check from
  entry 038 refuses everyone else before the handler runs.
- **Store** (`users.py:254`): `UserStore.promote` refuses an unknown name, a name that isn't
  text, an admin, and an unknown role. Then it saves through `_replace_record`
  (`users.py:148`), which puts the old record back if the save fails. `mark_superadmin` now
  uses it too.

**The trap:** the superadmin is "an admin whose `protected` is true". A hand-edited file can
have that flag on a regular user, where it does nothing. Changing only the role would have
turned that user into a second superadmin, so `promote` drops the flag.

The 16 new tests were written first. The real client, run against a real server, behaved as
expected from the first refusal to the new admin stopping the server. Nine weakened versions
of the code each failed at least one test.

## How it fits
- **Plan:** plan 002 Task 2.1, the first of batch 2. Task 2.2 (`demote`) undoes a promotion.
  Until then, that takes editing `users.json` with the server stopped.
- **Practice:**
  - **Validate on the side that enforces.** The client's usage line only saves a round trip.
    Anyone can write another client, so the server checks everything again.
  - **Adding power to an account is when old data wakes up.** The flag was harmless until the
    role changed. When you grant a privilege, look at everything that is combined with it.
  - **Build a new value, then swap it in.** `_replace_record` gets a new dict and keeps the
    old one, so undoing is one assignment. Changing the record in place would need a copy
    made in time.
  - **Different callers, different messages.** `login` hides whether a name exists.
    `promote` says "No such user", because an admin can list every account anyway.
  - **When you'd choose differently:** with many permissions, a table of rights per role. In
    a larger team, a second person's approval or a log entry for every promotion.

## Commands used
- `git checkout -q -b feat/user-management`: the branch for batch 2, started from `feat/roles`
  because its PR was still open
  ([git checkout](../commands.md#git-checkout-switch-branches))
- `python <scratchpad>/edit_tests48.py`, `…/edit_code48.py`, `…/edit_docs48.py`: the edits as
  exact replacements
- `python -m unittest discover tests 2>&1 | grep -E "^(FAIL|ERROR|OK|Ran|FAILED)|^[A-Za-z]*Error:"`:
  watch the new tests fail, 17 failures and 10 errors
- `py -3.10 -B -m unittest discover tests` (then `-3.12`, `-3.13`): 225 tests OK (1 skipped) on
  each ([py](../commands.md#py-the-windows-python-launcher))
- `timeout 60 python <scratchpad>/probe/promote_live.py`: the real client against a real
  server. The first run had no time limit: the script crashed, its server thread kept it
  alive, and it hung ([timeout](../commands.md#timeout-stop-a-command-that-runs-too-long))
- `Get-CimInstance Win32_Process …` (PowerShell): check that nothing was left running
  ([Get-CimInstance](../commands.md#get-ciminstance-find-a-process-by-its-command-line))
- `timeout 280 python -B <scratchpad>/mutate48.py <scratchpad>/mut`: weaken the code nine ways
  in a scratch copy and check that the tests fail each time
- `rm -rf <scratchpad>/mut`: ⚠️ delete the scratch copy
  ([rm](../commands.md#rm-delete-files))

## Read more
- [Client-side form validation](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Form_validation):
  MDN · beginner-friendly, about web forms but true of any client: "Never trust data passed to
  your server from the client"
- [Role-Based Access Control with Firebase Rules](https://www.freecodecamp.org/news/firebase-rbac-custom-claims-rules/):
  freeCodeCamp · beginner level: why "not all users should have the same level of access". The
  Firebase details don't apply here
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · "deny access by default", and "Developers must never rely on client-side access
  control checks"
- [CWE-266: Incorrect Privilege Assignment](https://cwe.mitre.org/data/definitions/266.html):
  MITRE · the name for the trap: a privilege that creates "an unintended sphere of control"

## Quiz

### Revise
1. Before this commit, what did the server receive when an admin typed `promote bob`?
   <details><summary>Answer</summary>

   `{"command": "promote bob"}`. The whole line was the command name, so even with a
   `promote` command on the server, the reply would have been "Unknown command".
   </details>

2. A modified client sends `{"command": "promote", "args": {"username": ["bob"]}}`. What
   happens, and what would happen without the `isinstance` check?
   <details><summary>Answer</summary>

   The reply is "No such user". Without the check, `self.users.get(["bob"])` raises
   `TypeError`, because a list can't be a dict key. `handle_request` doesn't catch that, so it
   would stop the server.
   </details>

3. Bob is logged in when he is promoted. Must he log in again?
   <details><summary>Answer</summary>

   No. The role is read from the store on every request (`may_run`), not kept in the session.
   </details>

4. `bob`'s record has `"role": "user", "protected": true`. What may he do before and after
   `promote bob`?
   <details><summary>Answer</summary>

   Before: only what a user may, because the flag counts only on an admin. After: what any
   admin may. `promote` removes the flag, so he isn't a superadmin.
   </details>

5. Spot the bug:
   ```python
   previous = self.users[username]
   previous["role"] = ROLE_ADMIN
   try:
       self._save()
   except StorageError:
       self.users[username] = previous
       raise
   ```
   <details><summary>Answer</summary>

   `previous` isn't a copy: it's the same dict that was changed, so the "undo" puts back the
   changed record. The user would be an admin in memory although the save failed.
   `_replace_record` avoids this by taking a new dict.
   </details>

### Defend the decision
1. The client already checks for exactly one username. Why check again on the server?
   <details><summary>Model answer</summary>

   The two checks have different jobs. The client's gives quick feedback. The server's is the
   one that protects, because anyone can connect with their own program and send any JSON.
   If I could keep only one, it would be the server's.
   </details>

2. Any admin can create more admins. Isn't that dangerous?
   <details><summary>Model answer</summary>

   It's a trade-off. The requirement says an admin may do everything, and needing the
   superadmin for every promotion would be a bottleneck. The danger is a compromised admin
   account making more. The design limits it: only the superadmin can demote, so a new admin
   can't push out the old ones, and the superadmin can clean up. A log of promotions would be
   the next step.
   </details>

3. Why does the client list the commands that take a username, instead of splitting every line
   and sending the words as arguments?
   <details><summary>Model answer</summary>

   Arguments have names in the protocol (`"username"`), so something has to know what each
   word means. It is also not always one word: `send <name> <text>` will need the rest of the
   line in one piece. The cost is that a new command has to be added in two places. If that
   grew, the server could describe its commands to the client, through `help` for example.
   </details>
