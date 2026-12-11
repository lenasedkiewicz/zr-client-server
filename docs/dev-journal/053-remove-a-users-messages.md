---
id: 053
title: Remove a user's messages with their account
commit: "feat: remove a user's messages with their account"
step: 19 — user management, roles and private messages
date: 2026-12-11
tags: [consistency, atomicity, crash-recovery, idempotence, error-handling, privacy, unittest-mock]
---

# Remove a user's messages with their account

## What we did

This is the second half of task 3.1. A removed username can be registered again, so
anything left under it would go to a stranger. `remove` now takes the user's messages with
the account, and the server repairs at start-up what a crash left half done.

- **`MessageStore.forget_user`** (`messages.py:105`) drops the user's inbox. Messages the
  user *sent* stay with the people who received them, marked `"sender_removed": true`.
  Without the mark, the next person to register `bob` would seem to have written them.
- **`MessageStore.drop_orphans`** (`messages.py:117`) does the same for every name that has
  data but no account. `server.main()` calls it before serving (`server.py:524`) and prints
  the names. If the clean-up can't be saved, the server exits with code 1.
- **`cmd_remove`** (`server.py:238`) saves `users.json` first, then `messages.json`. If the
  second save fails, the reply is still `ok`, with a warning that the messages are not off
  the disk yet. The general error reply says "Nothing was changed", which would be false.
- **Memory is not put back after a failed save**, unlike in `UserStore`. The account is
  already gone, so restoring the inbox would keep it for the next owner of the name.
- **Loading** accepts `sender_removed` only as `true`. The log line for a failed save no
  longer says "the users file", because there are two files now.
- **Tests.** The suite went from 258 to 269. The server tests now use a temporary
  `messages.json`, so `remove` can't touch a real one. We also ran the real `main()` in a
  temporary folder with a leftover inbox for `bob`: it was dropped, and his message to
  `alice` was marked.

**An unexplained test error.** One full run ended with 1 error and took 52 s instead of
about 10 s. Its output had been cut by `tail -3`, so we don't know which test it was. The
next 52 runs of the same code passed, 24 of them six at a time. The computer had not slept
during the run. Journal 049 notes a similar one-off before this code existed. The lesson:
save the full output to a file and look at the end of that file.

## How it fits

- **Plan:** Step 19, batch 3, task 3.1, done. Next is `send` (3.2). Tasks 3.3 and 4.1 must
  pass `sender_removed` on, so the client can show `bob (removed)`.
- **Practice:**
  - **Order the writes so a crash is harmless.** Each file is replaced atomically, but the
    pair is not. With `users.json` first, a crash leaves an inbox nobody can open. With
    `messages.json` first, it would destroy the messages of an account that still exists.
  - **Repair at start-up.** `drop_orphans` needs no record of what was interrupted: it
    compares the two files. It is idempotent, so a second run finds nothing and writes
    nothing.
  - **Roll back or go forward?** Undoing a failed step is the usual choice. Here the first
    step can't sensibly be undone, so the code finishes the job in memory and lets the next
    successful save catch up.
  - **When to choose differently:** with a database, put both deletes in one transaction
    and none of this is needed.
- **Known gaps:** if the `messages.json` save fails, the name is registered again, and the
  server stops before a later save works, the new owner gets the old inbox (README, "Known
  gaps"). Also, `run.py` doesn't run the clean-up itself, so if the clean-up can't be saved,
  the error appears only in the server's own window.

## Commands used

- `git commit -q -F - <<'EOF' … EOF`: commit the previous chunk
  ([git commit](../commands.md#git-commit-record-a-commit))
- `grep -n`, `sed -n`, `awk 'length > 100 {…}'`: find the code and docs to change, and long lines
- `python - <<'EOF' … EOF`: exact replacements that must match once
  ([heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `python -m unittest tests.test_messages 2>&1 | tail -3`: the new tests fail, then pass
- `mkdir -p`, `cp`, then `PYTHONPATH=<repo> python run_orphan_check.py`: run the real `main()`
  in a temporary folder with test certificates
- `for n in 1 2 3 4 5 6; do python -m unittest discover tests > … & done; wait`: run the suite
  under load ([background process](../commands.md#background-process-run-without-waiting))
- `for i in $(seq 25); do python -m unittest discover -v tests > …; if grep -a -q …; then …; break; fi; done`:
  repeat until an error appears. `-v` goes after `discover`; before it, unittest takes
  `discover` for a module name
- `grep -a -h -E "^(OK|FAILED)" … | sort | uniq -c`: count the results of all runs
- `Get-WinEvent -FilterHashtable @{…}`: check whether the computer slept
  ([Get-WinEvent](../commands.md#get-winevent-read-the-windows-event-log))
- `python -m unittest discover tests`: 269 tests, OK (1 skipped)

## Read more

- [ACID Databases – Atomicity, Consistency, Isolation & Durability Explained](https://www.freecodecamp.org/news/acid-databases-explained/)
  — freeCodeCamp · beginner introduction to what our two files lack: "all queries in a
  transaction must succeed for the transaction to succeed"
- [Atomic Commit In SQLite](https://www.sqlite.org/atomiccommit.html) — SQLite · deeper: how
  a database keeps a transaction whole even when the system crashes in the middle
- [Compensating Transaction Pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/compensating-transaction)
  — Microsoft Learn · what to do when one operation "spans multiple data stores"
- [Idempotent](https://developer.mozilla.org/en-US/docs/Glossary/Idempotent) — MDN · the HTTP
  meaning of the property that makes `drop_orphans` safe to run at every start
- [unittest.mock](https://docs.python.org/3/library/unittest.mock.html) — Python docs ·
  `side_effect` raises the failed save in our tests
- See also: [journal 050](050-remove-a-user.md) (a freed name inherits leftovers) and
  [journal 052](052-message-store.md) (the store itself)

## Quiz

### Revise
1. The server crashes after `users.json` is saved but before `messages.json` is. What is on
   disk, and what happens at the next start?
   <details><summary>Answer</summary>

   The account is gone, but its inbox is still there and the messages it sent are unmarked.
   `drop_orphans` finds names with no account, drops the inbox, marks the messages, saves
   and prints the names.
   </details>
2. Why are the messages a removed user sent marked, and not left as they are?
   <details><summary>Answer</summary>

   A message names its sender by username, and the name is free again. Without the mark, old
   messages would look as if the new owner of the name had written them.
   </details>
3. What does `drop_orphans` write when it runs twice in a row?
   a) the same file twice b) nothing the second time c) an empty file d) it raises an error
   <details><summary>Answer</summary>

   b. After the first run no inbox lacks an account and every such sender is marked, so
   nothing changes and `_save` isn't called. That makes it idempotent.
   </details>
4. Spot the bug: `python -m unittest discover tests | tail -3` is your only record of a test
   run that fails once in fifty.
   <details><summary>Answer</summary>

   The traceback is thrown away, and you may not see the failure again. Redirect everything
   to a file (`> run.txt 2>&1`), then run `tail` on the file.
   </details>

### Defend the decision
1. `remove` replies `ok` although saving `messages.json` failed. Why not an error?
   <details><summary>Model answer</summary>

   The admin asked for the account to be removed, and it is. An error would suggest a retry,
   which would answer "No such user". The general save error even says that nothing was
   changed. So the reply is `ok` with a plain warning about what is left, and the log has the
   cause. The trade-off: a script that checks only `status` misses the warning.
   </details>
2. `UserStore` undoes a change when the save fails. Why does `MessageStore.forget_user` not?
   <details><summary>Model answer</summary>

   In `UserStore` the undo makes memory match the file, and nothing else has happened yet.
   Here the account is already deleted. Restoring the inbox would leave private messages
   waiting for whoever registers the name. Keeping them out of memory is the safer state, and
   the next successful save brings the file in line.
   </details>
3. Why not use `sqlite3`, which is in the standard library, and delete both in one transaction?
   <details><summary>Model answer</summary>

   It would be the better tool if more operations had to change accounts and messages
   together: no write order to think about, no clean-up at start. Today only `remove` does,
   the files are small, and one client is served at a time. The safe order plus a short
   start-up check covers it, apart from one narrow gap that README records. A second
   operation like this would be my signal to move.
   </details>
