---
id: 049
title: Let the superadmin demote an admin
commit: "feat: let the superadmin demote an admin"
step: 19 — user management, roles and private messages
date: 2026-12-09
tags: [authorization, roles, least-privilege, access-control, deny-by-default, unittest, test-first]
---

# Let the superadmin demote an admin

## What we did

The superadmin can now type `demote bob` to turn an admin back into a regular user. Nobody
else can demote anyone, and nobody can demote the superadmin, the superadmin included.

- **A fourth access level** (`server.py:48`). `ACCESS_SUPERADMIN` sits next to `public`,
  `user` and `admin`, and `may_run` grants it through `UserStore.is_protected`
  (`server.py:158`). That keeps the rule in the one place that decides access, so `help`
  hides `demote` from regular admins for free. A refusal says "Superadmin only"
  (`server.py:248`), like "Admin only". The plan's wording was "Only the superadmin can
  demote admins", but refusals follow the access level, not the command.
- **Store** (`users.py:273`). `UserStore.demote` refuses an unknown name or one that isn't
  text ("No such user"), the superadmin ("The superadmin can't be demoted"), and anything
  whose role isn't exactly `admin` ("bob is not an admin"). Then it saves through
  `_replace_record`, so a failed save puts the old record back. It also drops any
  `protected` field. On a regular admin the field can't be `true` (that would be the
  superadmin), so whatever is there is noise.
- **Client** (`client.py:24`): `demote` joins `USERNAME_COMMANDS`, the one-word change that
  entry 048 prepared for.

The 11 new tests (and 3 extended) were written first. Nine weakened versions of the code each failed at least one test, among
them "any admin may demote", "the superadmin can be demoted" and "a failed save isn't
undone".

## How it fits
- **Plan:** plan 002 Task 2.2, the second task of batch 2. It undoes Task 2.1's `promote`, so
  README's "edit `users.json` to undo a promotion" gap now covers only the superadmin. Next is
  Task 2.3, `remove`. Then comes the batch's pre-review and its PR.
- **Practice:**
  - **Least privilege, applied to admins too.** "Admin may do everything" covers what the
    app does, not taking power away from the other admins. If any admin could demote any
    other, one stolen admin account could demote the rest and be the only admin left, and
    the people who would fix it would lose the power to. Here a compromised admin can still
    *add* admins (a known gap), but can't *remove* anyone's power, and the superadmin can
    always demote the bad account.
  - **One decision point for access.** A finer rule became a new level that `may_run`
    knows, not an `if` inside `cmd_demote`. An `if` there would have worked for the request,
    but `help` couldn't see it, so the two would disagree.
  - **Deny by default, again.** `is_protected` counts only JSON `true` on an admin. A
    hand-edited `"protected": "true"` on a regular admin grants nothing, and a test checks
    that.
  - **When you'd choose differently:** with more than a handful of rules, adding levels
    stops scaling. Then you'd use a table of permissions per role (RBAC), or two-person
    approval for actions that remove power. The weak point that remains is the superadmin
    account itself. Nothing in the app can recover from losing it, so the fix happens
    outside the app (editing the file with the server stopped).

## Commands used
- `git log --oneline -15`, `git branch -a`, `git log master..HEAD --oneline`,
  `git status -sb`: find where batch 2 had stopped
- `sed -n 495,620p PLAN.md`, `sed -n 195,240p docs/plans/002-users-roles-messages.md`,
  `awk '/[Bb]atch 2/{f=1} f' … | head -90`: read Step 19 and Task 2.2
- `grep -n "promote\|protected\|superadmin\|…" users.py server.py`: find what `demote`
  mirrors
- `sed -n "$(grep -n 'def add_user' tests/test_server.py | cut -d: -f1),+12p" tests/test_server.py`:
  print a helper wherever it now is
  ([sed -n](../commands.md#sed--n-print-selected-lines), [cut](../commands.md#cut-keep-part-of-each-line))
- `python -m unittest discover tests 2>&1 | tail -3`: the baseline. The first run had 1 error,
  and the five runs after it passed
- `for i in 1 2 3 4; do python -m unittest discover tests > run$i.txt 2>&1; tail -1 run$i.txt; done`,
  then `grep -l "errors=" run*.txt | head -1 | xargs -r grep -A30 "^ERROR:"`: try to catch the
  intermittent error. It didn't happen again
  ([for loop](../commands.md#for-loop--sleep-retry-and-wait), [grep](../commands.md#grep-search-text),
  [xargs](../commands.md#xargs-turn-input-lines-into-arguments))
- `python -m unittest tests.test_users tests.test_client tests.test_server 2>&1 | tail -4`:
  watch the new tests fail first (22 failures, 15 errors)
- `python - <<'EOF' … EOF`: server, README and plan edits as exact replacements that must
  match once ([heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `sed -i 's/^USERNAME_COMMANDS = (…)/…/' client.py`: the one-line client change
  ([sed -i](../commands.md#sed--i-edit-a-file-in-place))
- `awk 'length > 100 {print FILENAME": "FNR": "length}' server.py users.py client.py tests/…`:
  find lines that are too long ([awk](../commands.md#awk-print-lines-between-two-patterns))
- `python -m unittest discover tests 2>&1 | tail -3`: 236 tests OK (1 skipped)
- `python <scratchpad>/mutate.py`: weaken the code nine ways, run the three test modules each
  time, and put the file back
- `git diff --stat`: check the size of the change

## Read more
- [Principle of least privilege](https://developer.mozilla.org/en-US/docs/Glossary/Principle_of_least_privilege):
  MDN · beginner-friendly, two paragraphs: everyone "should be granted the minimum amount of
  access that they need in order to do their jobs"
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · least privilege, "deny access by default", and "Permission should be validated
  correctly on every request". That last one is why `may_run` reads the role every time
- [Separation of duties](https://wiki.owasp.org/index.php/Separation_of_duties): OWASP (archived
  wiki) · short. The idea behind "one admin can't undo the others": split power so no single
  account holds all of it
- [CWE-269: Improper Privilege Management](https://cwe.mitre.org/data/definitions/269.html):
  MITRE · the weakness class for failing to "assign, modify, track, or check privileges",
  which a demote command can get wrong in both directions

## Quiz

### Revise
1. Which accounts see `demote` in `help`, and why doesn't this need any code in `cmd_help`?
   <details><summary>Answer</summary>

   Only the superadmin. `cmd_help` lists the commands for which `may_run(level, session)` is
   true, and `may_run` grants `ACCESS_SUPERADMIN` only through `is_protected`. Access and
   `help` share that one decision.
   </details>

2. The superadmin types `demote root`, their own name. What is the reply, and which check
   gives it?
   <details><summary>Answer</summary>

   "The superadmin can't be demoted", from `UserStore.demote`. `may_run` lets the request
   through, because the caller *is* the superadmin. The store then refuses because the
   target is protected.
   </details>

3. `boss` is an admin whose record has `"protected": "true"` (a string). Can `boss` demote
   another admin?
   <details><summary>Answer</summary>

   No, "Superadmin only". `is_protected` accepts only the JSON value `true` (`is True`), so a
   string, `1` or `null` grants nothing. That is deny by default.
   </details>

4. `boss` is logged in when the superadmin demotes them. `boss` then types `stop`. What
   happens?
   <details><summary>Answer</summary>

   "Admin only", and the server keeps running. `may_run` reads the role from the store on
   every request, so the change counts at once, without a new login.
   </details>

5. Multiple choice: which check in `UserStore.demote` stops the superadmin being demoted?
   a) `record is None`. b) `self.is_protected(username)`. c) `record.get("role") != ROLE_ADMIN`.
   d) `may_run` in the server.
   <details><summary>Answer</summary>

   b. The superadmin's role *is* `admin`, so (c) lets it through, and `may_run` (d) has just
   allowed the request because the caller is the superadmin. Without (b), the superadmin
   could demote themself and leave the app with no one able to demote.
   </details>

6. Spot the bug:
   ```python
   if level == ACCESS_SUPERADMIN:
       return self.users.role_of(user) == ROLE_ADMIN and self.users.users[user].get("protected")
   ```
   <details><summary>Answer</summary>

   Two bugs. `.get("protected")` is truthy for `"true"`, `1` or `"no"`, so a hand-edited value
   would grant superadmin. And `self.users.users[user]` raises `KeyError` for a session whose
   account is gone. `is_protected` handles both: `is True`, and `.get` on the store.
   </details>

### Defend the decision
1. Why can't a regular admin demote another admin? The requirement says an admin may do
   everything.
   <details><summary>Model answer</summary>

   Because of what a stolen admin account could do. If admins could demote each other, one
   compromised account could demote every other admin and be the only admin left. The
   people able to fix it would have lost the power to. With only the superadmin able to
   demote, a bad admin can't take power from anyone, and the superadmin can always remove
   theirs. The cost is that demotions go through one person, which is fine for an app this
   size. The remaining risk is the superadmin account itself, which is recovered outside the
   app.
   </details>

2. Why a new access level instead of `if not self.users.is_protected(session["user"])` inside
   `cmd_demote`?
   <details><summary>Model answer</summary>

   The `if` would protect the command, but `help` would still list `demote` to every admin,
   and the decision would live in two places. A level keeps `may_run` as the only place that
   decides access, so `handle_request` and `help` can't disagree, and the refusal message
   comes from the same place for every command. Past a few levels I'd switch to a
   permission table per role instead of more `if level == …` branches.
   </details>

3. The plan said "Only the superadmin can demote admins". Why ship "Superadmin only"?
   <details><summary>Model answer</summary>

   Refusals in `handle_request` are chosen by access level, not by command, the same way
   "Admin only" covers `stop`, `users` and `promote`. A command-specific message would have
   needed a special case there, or a check moved into the handler. The generic message is
   just as clear, and it stays correct when a second superadmin-only command is added. I
   agreed the change with the owner before coding, and the plan records it.
   </details>
