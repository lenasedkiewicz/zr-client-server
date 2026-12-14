---
id: 039
title: Mark the first admin as protected
commit: "feat: mark the first admin as protected"
step: 19 — user management, roles and private messages (plan 002, task 1.2)
date: 2026-12-02
tags: [security, authorization, data-migration, idempotence, json, deny-by-default, unittest]
---

# Mark the first admin as protected

## What we did

The first admin, the one created at the server's terminal, is now the **superadmin**: its
record in `users.json` has `"protected": true`. Nothing reads the flag to grant anything
yet. Batch 2 uses it so that only the superadmin may demote admins, and so that nobody can
demote or remove the superadmin.

`create_user` (`users.py:66`) takes a new keyword, `protected=False`. `ensure_admin` passes
`True` (`admin_setup.py:37`), so the account and its flag are written in one save, and no
crash can leave the first admin unmarked. `register` never passes the flag.
`is_protected` (`users.py:103`) answers true only for an admin whose `protected` is the JSON
value `true`. `"true"`, `1`, `null`, or the flag on a regular user all mean "not
protected".

Files made before this task have an admin without the flag. `mark_superadmin`
(`users.py:116`) upgrades them: if no account is protected, it marks the first admin in the
file and saves. If an account is already protected, it does nothing and doesn't write the
file, so running it on every start is safe. `ensure_admin` calls it whenever an admin
exists, and `report_marked_superadmin` (`admin_setup.py:45`) tells the operator what
happened. If several admins are unmarked, which only a hand-edited file can produce today,
the message is a warning naming the one chosen. `server.py` and `run.py` already call
`ensure_admin` at start, so neither changed.

In the tests, a new `SuperadminTest` first subclassed `EnsureAdminTest` to reuse its setup,
which ran the 9 older tests a second time. The shared setup now lives in `StoreTestCase`,
which holds no tests. README "User accounts" also still said "admin-only commands come in
a later step", which Task 1.1 should have changed, so it is fixed here.

## How it fits
- **Plan:** Step 19 → [plan 002](../plans/002-users-roles-messages.md), batch 1, task 1.2.
  It unblocks task 1.3 (`users` shows who is protected) and tasks 2.2 and 2.3, which ask
  `is_protected` before a demote or a remove.
- **Practice:**
  - **A flag, not a third role.** A `superadmin` role would change every role check from
    `== "admin"` to `in ("admin", "superadmin")`, and a check that's missed is a bug in
    access control. The flag adds one rule, "can't be demoted or removed", and leaves every
    existing check alone. Use a real role when it grants different *permissions*. Here it
    only adds *protection*.
  - **An idempotent migration on start-up.** Old data is upgraded in place, and running
    the upgrade again changes nothing. A separate migration script is the better choice
    when the change is large or risky, when several servers share the data, or when it must
    run exactly once at a known time.
  - **Fail closed on odd data.** `is True` accepts only the JSON `true`, so a value written
    by hand or by a bug never makes someone untouchable.
  - **Test classes and inheritance.** `unittest` runs every `test_*` method a class has,
    inherited ones included. A base class for shared fixtures should hold no tests.

## Commands used
- `cat admin_setup.py`, `sed -n 1,100p tests/test_admin_setup.py`, `sed -n 36,62p users.py`:
  read the setup, its tests and how the store loads
- `grep -n "ensure_admin\|has_admin" run.py server.py`: check that both entry points
  already call `ensure_admin`, so the start-up upgrade needs no new call
- `python - <<'EOF' … EOF`: add `from unittest import mock`, keeping the file's CRLF line
  endings ([python -](../commands.md#python---run-a-script-from-stdin))
- `python -m unittest tests.test_admin_setup 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK|Error:" | sort | uniq -c`:
  watch the new tests fail (12 errors, all `AttributeError` or `KeyError`). The count of
  25 tests showed the inherited tests running twice
  ([sort / uniq -c](../commands.md#sort--uniq--c-count-repeated-lines))
- `python -m unittest discover tests`: 178 tests, OK (1 skipped)
- `git ls-files --eol users.py admin_setup.py tests/test_admin_setup.py` and
  `git diff -U0 | awk '/^\+/ && length > 100'`: line endings unchanged, no new long lines
- `python <scratchpad>/edit_docs_12.py .`: the README and `PLAN.md` edits as exact
  replacements

## Read more
- [Idempotent](https://developer.mozilla.org/en-US/docs/Glossary/Idempotent): MDN glossary
  · "the intended effect … of making a single request is the same as the effect of making
  several identical requests". Our start-up upgrade has the same property
- [Parallel Change](https://martinfowler.com/bliki/ParallelChange.html): martinfowler.com ·
  expand, migrate, contract. "The migrate phase is the transition period between the
  original and the new schema", which is where a `users.json` without the flag sits
- [JSON to Python conversion table](https://docs.python.org/3/library/json.html#json-to-py-table):
  Python docs · JSON `true` becomes Python `True` and an object becomes a `dict`, which is
  why `is True` accepts only a real JSON `true`
- [Mapping types: dict](https://docs.python.org/3/library/stdtypes.html#dict): Python docs ·
  dictionaries keep insertion order, so `json.load` gives the accounts in file order and
  "the first admin in the file" is well defined
- [Identity comparisons](https://docs.python.org/3/reference/expressions.html#is-not):
  Python docs · `is` compares objects, not values. That's the difference between
  `x is True` and `x == True`, which also accepts `1`
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · deny by default applies to stored data as much as to requests (see entry
  [038](038-access-levels.md))

## Quiz

### Revise
1. Which of these `protected` values make `is_protected("root")` true for an admin?
   a) `true` (JSON)  b) `"true"`  c) `1`  d) `[true]`
   <details><summary>Answer</summary>

   Only a. `json.load` turns `true` into Python `True`, and `is True` accepts that one
   object. `"true"` is a string, `1 == True` but `1 is not True`, and a list is a list.
   </details>

2. What does "idempotent" mean for `mark_superadmin`, and how does the test check it?
   <details><summary>Answer</summary>

   Running it a second time has no further effect. Once an account is protected, it
   returns `None` without writing the file. `test_marking_is_done_once` patches
   `UserStore._save` and asserts that it wasn't called.
   </details>

3. Why does `create_user` set the flag in the same save as the account, instead of
   `ensure_admin` calling `create_user` and then a separate "protect" method?
   <details><summary>Answer</summary>

   Two saves leave a moment where the admin exists without the flag. A crash then would
   leave it unmarked. One save is all or nothing, because `_save` swaps the file in with
   `os.replace`.
   </details>

4. `SuperadminTest(EnsureAdminTest)` made the run go from 16 to 25 tests. Why?
   <details><summary>Answer</summary>

   `unittest` collects every `test_*` method a class has, inherited ones included, so the
   9 tests of `EnsureAdminTest` ran once in each class. Shared fixtures belong in a base
   class with no tests (`StoreTestCase`).
   </details>

5. A hand-edited file has `alice` (user, `"protected": true`) and `root` (admin, no flag).
   What happens at the next start?
   <details><summary>Answer</summary>

   `is_protected("alice")` is false, because she isn't an admin, so no account counts as
   protected. `mark_superadmin` marks `root`, and the operator sees "Marked admin 'root' as
   protected (superadmin)". Alice's stray flag stays in the file but grants nothing.
   </details>

### Defend the decision
1. The task asks for two roles. Why mark the superadmin with a flag instead of adding a
   `superadmin` role?
   <details><summary>Model answer</summary>

   The superadmin has the same permissions as any admin. What's different is that it can't
   be demoted or removed, and only it can demote. A third role would make every
   `role == "admin"` check also accept `"superadmin"`, and missing one would quietly take
   rights away or break a check. The flag keeps two roles, as the task asks, and its rule
   lives in the two commands that need it (demote, remove). If the superadmin someday got
   permissions admins don't have, a real role would be the honest model.
   </details>

2. Why upgrade old files automatically at start-up instead of with a migration script?
   <details><summary>Model answer</summary>

   The change is tiny (one field), one server owns the file, and the upgrade is idempotent
   and safe to run on every start. A script is one more step the operator could forget, and
   until it ran the protection would be missing. A separate, versioned migration is better
   for large or risky changes, for data shared by several servers, or when a rollback plan
   is needed.
   </details>

3. Why mark the *first* admin in the file when several exist, instead of refusing to start?
   <details><summary>Model answer</summary>

   Refusing would be the stricter fail-closed choice, but it locks the operator out over
   something that can only come from editing the file by hand. Marking the first admin is
   predictable, because JSON keeps file order. The warning names the account, so the
   operator can check, and fix the file if the choice is wrong. The flag only *protects*
   an account. It grants no new permission, so a wrong pick doesn't open anything.
   </details>
