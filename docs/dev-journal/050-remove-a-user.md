---
id: 050
title: Let admins remove user accounts
commit: "feat: let admins remove user accounts"
step: 19 — user management, roles and private messages
date: 2026-12-09
tags: [authorization, account-deletion, data-lifecycle, identity, deny-by-default, rollback, dict-order, unittest, mutation-testing]
---

# Let admins remove user accounts

## What we did

An admin can now type `remove bob` to delete a regular user's account. Admins and the
superadmin can't be removed. The caller is always an admin, so nobody can remove themselves
either. This is the last task of batch 2.

- **The store** (`users.py:292`). `UserStore.remove` refuses an unknown name, an admin and
  an unknown role from a hand-edited file ("No such user", "Admins can't be removed", "…only
  a regular user can be removed"). It checks the type first, as `promote` and `demote` do,
  so a list or `None` as the name gets "No such user" instead of a `TypeError`. A record
  with no `role` at all counts as a user, as everywhere else. Then it builds a **new** dict
  without the account (`users.py:311`), swaps it in and saves. If the save fails it swaps
  the old dict back (`users.py:315`), so memory matches the file again.
- **Why swap rather than `del`:** undoing a `del` means putting the record back, and
  Python puts a re-added key at the *end*. The file order matters here, because
  `mark_superadmin` protects the *first* admin in `users.json`. A failed save shouldn't
  quietly reorder the accounts. Swapping two dicts makes the undo exact.
- **The lockout counter** (`throttle.py:50`). A new `LoginThrottle.forget` drops a name's
  failure count and lockout. `record_success` now calls it, because it did the same two
  `pop`s. `cmd_remove` (`server.py:229`) calls `forget` only *after* the account is gone.
  If the save fails, the account stays and so does its lockout: an attacker can't use a
  failing `remove` to reset a lockout.
- **The client** (`client.py:24`). `remove` joins `USERNAME_COMMANDS`, so `remove bob`
  sends `{"username": "bob"}` and `remove` alone gets a usage line.
- **Tests:**
  - `tests/test_users.py:265`: the removal is saved and keeps the others in order. Admins,
    unknown roles and unknown names are refused. A failed save is undone with the order
    kept.
  - `tests/test_server.py:487`: refusals cover the superadmin and an admin removing
    themselves.
  - `tests/test_server.py:511`: a locked-out name that is removed and registered again can
    log in at once.
  - `tests/test_server.py:1218`: a removed user can't log in over the network.
  - I also changed the code 9 ways on purpose (mutation testing). The tests caught 8. The
    ninth did the same thing a different way, a control that should pass.

The question for this task was: the removed name can be registered again, so what could go
wrong once that user has messages? The owner's answer when briefed: the data is keyed by the
name, so anything left under it goes to whoever registers it next. Removing an account must
remove all of its data. There's a second case: messages the removed user *sent* name them
as the sender, so after a new `register` they look as if the new owner wrote them. Both are
now in task 3.1 of `docs/plans/002-users-roles-messages.md`. Today, the account and its
login count are all there is per user, and `remove` deletes both.

## How it fits

- **Plan:** Step 19, task 2.3, the last task of batch 2 (account management). Next comes a
  `pre-review` of the branch, the batch 2 pull request, and then batch 3. There, task 3.1
  makes `remove` delete the user's messages too.
- **Practice:**
  - **Deleting an identity means deleting everything keyed by it.** If any data outlives
    the account, a new account with the same name inherits it. That's
    [CWE-459, Incomplete Cleanup](https://cwe.mitre.org/data/definitions/459.html). GitHub
    has the same problem with renamed accounts: the old name "becomes available for anyone
    else to claim", and links that still point to it reach the new owner. The usual
    defences are a key that never changes (a numeric ID or UUID, with the name as just a
    label), or never handing a name out again. This project keys by name, and it's small
    enough that one `remove` can clean up everything.
  - **Undo on failure, exactly.** "Build a new value, then swap it in" (from entry 048) also
    gives a clean undo here: keep a reference to the old dict and put it back. You don't
    rebuild the old state, so there's nothing to get wrong.
  - **Deny by default, again.** An unknown role can't be removed, just as it can't be
    promoted. A hand-edited `"Admin"` might have been meant as an admin.
  - **When you'd do it differently:** many real systems *soft-delete*. They mark the row
    `deleted_at` and keep it for audits and undo. brandur.org argues it's rarely worth it,
    because every query must filter it out and undelete is almost never used. Privacy law
    (the "right to erasure") often pushes toward hard deletion anyway. The task asks for
    deletion, so this is a hard delete.
  - **One client at a time keeps this simple.** A removed user can't be logged in at the
    same moment, because only the admin's connection is open. With concurrent sessions,
    `remove` would also have to end the removed user's open sessions. `may_run` checks
    only that `session["user"]` is set for user-level commands, so it would not notice.

## Commands used
- `git log --oneline -15`, `git log --oneline master..HEAD | wc -l`, `git branch -a`,
  `git status -sb`: see where batch 2 stood and how far the branch is ahead of `master`
- `grep -n "^## \|^### \|TODO\|\[ \]\|next\|Next" PLAN.md`, `sed -n 501,572p PLAN.md`,
  `sed -n 195,242p docs/plans/002-users-roles-messages.md`: find Step 19 and task 2.3
- `grep -n "def \|promote\|demote" users.py server.py throttle.py client.py config.py`: find
  what `remove` mirrors
- `git show --stat cd1ac82`, `git show cd1ac82 -- docs/plans PLAN.md README.md`: which docs
  the `demote` commit updated, and how
- `python -m unittest discover tests 2>&1 | tail -5`: 248 tests, one failure (a `help` test
  that lists every admin command), then OK after adding `remove` to it
- `sed -i 's/…("promote", "demote"):/…("promote", "demote", "remove"):/' tests/test_client.py`:
  add `remove` to two client test loops
  ([sed -i](../commands.md#sed--i-edit-a-file-in-place))
- `awk 'length > 100 {print FILENAME": "FNR": "length}' users.py server.py …`: find lines
  that are too long ([awk](../commands.md#awk-print-lines-between-two-patterns))
- `git ls-files --eol server.py users.py …`: check line endings after git warned "LF will be
  replaced by CRLF". The index holds LF for all of them, so the commit is unaffected
- `git diff --stat --ignore-cr-at-eol`: the size of the change without line-ending noise
  ([git diff](../commands.md#git-diff-show-unstaged-changes))
- `python <scratchpad>/docs_edit.py`: README, PLAN and plan-doc edits as exact replacements
  that must match once, keeping each file's line endings
- `python <scratchpad>/mutate.py`: weaken the code nine ways, run three test modules each
  time, and put the file back
- `git add -A`, then `git diff --cached --numstat`: stage the chunk and look at the size
  per file. `docs/commands.md` showed about 1,600 lines changed, because my edit script had
  rewritten every line ending
  ([git diff](../commands.md#git-diff-show-unstaged-changes))
- `git show HEAD:docs/commands.md | od -c | grep -c '\r'`, `git ls-files --eol …`: confirm
  the committed file is LF only ([od -c](../commands.md#od--c-show-the-exact-characters-in-a-file))
- `git restore --staged --worktree docs/commands.md`: drop the bad edit, staged and on disk
  ([git restore](../commands.md#git-restore-discard-changes-to-a-file))
- `python <scratchpad>/commands_edit.py`: redo the edit from the committed bytes, written
  back with `newline="\n"`. It's a script file, not a heredoc, so the backslashes reach
  Python as typed
- `git diff --cached docs/commands.md`: check that the diff is now only the new lines

## Read more
- [Dictionary Comprehension in Python – Explained with Examples](https://www.freecodecamp.org/news/dictionary-comprehension-in-python-explained-with-examples/):
  freeCodeCamp · building a new dict from an existing one with an `if` filter, the shape of
  `users.py:311`
- [Mapping types — dict](https://docs.python.org/3/library/stdtypes.html#mapping-types-dict):
  Python docs · "Dictionaries preserve insertion order… Keys added after deletion are
  inserted at the end." That's why undoing a `del` would reorder the accounts
- [CWE-459: Incomplete Cleanup](https://cwe.mitre.org/data/definitions/459.html): MITRE ·
  supporting data not removed after use. A removed account's messages would be this
- [Username changes](https://docs.github.com/en/account-and-profile/concepts/username-changes):
  GitHub Docs · a freed name "becomes available for anyone else to claim", and old links
  can reach the new owner: name reuse in the real world
- [Soft Deletion Probably Isn't Worth It](https://brandur.org/soft-deletion): brandur.org ·
  the case against `deleted_at` flags, and the alternative of a deleted-records table
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · "deny access by default" and "validate the permissions on every request", the two
  rules `remove` reuses

## Quiz

### Revise
1. What does this print?
   ```python
   d = {"root": 1, "bob": 2, "carol": 3}
   record = d.pop("bob")
   d["bob"] = record
   print(list(d))
   ```
   <details><summary>Answer</summary>

   `['root', 'carol', 'bob']`. A key added again after deletion goes to the end. Dicts keep
   insertion order (guaranteed since Python 3.7), and re-adding counts as a new insertion.
   </details>
2. Which callers can remove which accounts? (a) any admin can remove any account (b) any
   admin can remove a regular user; nobody can remove an admin (c) only the superadmin can
   remove (d) a user can remove their own account
   <details><summary>Answer</summary>

   (b). `remove` is at admin level, and `UserStore.remove` refuses any account whose role is
   `admin`, protected or not. So an admin can't remove themselves either.
   </details>
3. Why does `cmd_remove` call `login_throttle.forget` *after* `users.remove`, not before?
   <details><summary>Answer</summary>

   If the save fails, `users.remove` raises and the account stays. Clearing the count
   first would then wipe a real lockout on an account that still exists. That would give an
   attacker a way to reset the lockout.
   </details>
4. Spot the bug in this undo:
   ```python
   record = self.users.pop(username)
   try:
       self._save()
   except StorageError:
       self.users[username] = record
       raise
   ```
   <details><summary>Answer</summary>

   It restores the account at the end of the dict, so a failed save changes the order of
   the accounts. That order is what `mark_superadmin` uses to pick "the first admin". The
   repo keeps the old dict and puts it back whole.
   </details>
5. `{"username": ["bob"]}` reaches `UserStore.remove`. What happens, and why not a crash?
   <details><summary>Answer</summary>

   "No such user". The method checks `isinstance(username, str)` before the lookup. A list
   isn't hashable, so `self.users.get(["bob"])` would raise `TypeError`. That isn't a
   `ValueError`, so `handle_request` wouldn't catch it.
   </details>

### Defend the decision
1. "Your data is keyed by username and anyone can register a free name. What goes wrong
   when you delete accounts, and how would you fix it properly?"
   <details><summary>Model answer</summary>

   Whatever is still stored under the old name goes to the next person who registers it:
   inboxes, read messages, even a half-finished lockout. Messages the old user sent also
   look as if the new owner wrote them. Here `remove` deletes everything kept per user:
   today the account and its login count, and from batch 3 the messages (task 3.1). The
   robust fix is to key data by an ID that never changes and keep the name as a label.
   Another option is to never release a name. GitHub's renamed-account docs show the same
   problem: old links reach whoever claims the name next.
   </details>
2. "Why a hard delete instead of a `deleted` flag?"
   <details><summary>Model answer</summary>

   The task asks for deletion, and the data is a JSON file with no audit requirement. A
   soft delete would mean every lookup (`login`, `role_of`, `users`, `register`) has to
   skip flagged rows. Miss one and a deleted account works again. It would also keep
   password hashes nobody needs. Soft deletes pay off when you need undo, an audit trail,
   or other rows point at the account. A real system with those needs might choose it, or
   copy deleted records into a separate table.
   </details>
3. "Why can't an admin remove another admin, or themselves?"
   <details><summary>Model answer</summary>

   Same reason only the superadmin can demote: one stolen admin account shouldn't be able
   to wipe out the others, or lock out the owner. Refusing all admins also covers
   self-removal with no extra rule. That matters because removing your own account
   mid-session would leave a session that belongs to no account. The cost is that the
   superadmin has to `demote` an admin before anyone can remove them. That's two steps for
   a rare, risky action, which is reasonable.
   </details>
