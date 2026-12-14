---
id: 041
title: Keep serving when the users file can't be saved
commit: "fix: keep serving when the users file can't be saved"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-02
tags: [error-handling, exceptions, fault-isolation, consistency, logging, security, unittest]
---

# Keep serving when the users file can't be saved

## What we did

A probe found that one failed save stopped the whole server. `UserStore._save` raised
`PermissionError` when it couldn't write `users.json` (a read-only folder, a full disk, a
file held by antivirus). `handle_request` only caught `ValueError`, and `handle_client`
calls it in the `else:` of its `try` (`server.py:286`). Python's rule is that "exceptions
in the else clause are not handled by the preceding except clauses". So the error went
past `handle_client` into `serve_forever`, whose `finally` closed the listening socket.
The client got no reply, and nobody else could connect. It existed before batch 1, but
batch 2 adds three more commands that write the file.

Now `_save` (`users.py:59`) turns any `OSError` into `StorageError` (`users.py:37`) with
`raise … from error`, so the original stays as `__cause__`. `StorageError` is deliberately
not a `ValueError`: handlers turn a `ValueError`'s message into the reply, and this
message contains the file path. `create_user` and `mark_superadmin` undo their change in
memory when the save fails (`users.py:112`, `users.py:154`). Without that, a failed
`register` would still let you log in until the next restart, and then the account would
be gone. `handle_request` catches `StorageError` (`server.py:234`). It logs a warning with
the command name and the error, but never the request, because `register` carries a
password. Then it replies "The server could not save the change. Nothing was changed; try
again later". The session and the server go on.

One gap is written down in README: while saves fail, `register` answers a taken name as
usual (nothing needs saving) and a free name with the error. Replying "the account is
ready" for an account that wasn't saved would be wrong.

## How it fits
- **Plan:** opens the new **Step 20 — fixes from the batch 1 pre-review** in `PLAN.md`. The
  pre-review itself missed this crash because it reviewed only the diff. A probe written
  while looking at a related finding (the start-up save) showed it. Next in Step 20: a clear
  message when the start-up save fails.
- **Practice:**
  - **Wrap low-level errors at a layer boundary.** The store says "storage failed", not
    "`os.open` failed". The server needs no file knowledge and can't mistake it for a
    network `OSError`. `raise … from` keeps the detail for the log.
  - **Change, save, undo on failure.** This is a minimal transaction: memory and disk agree
    after every request. A database gives you this for free. With several processes
    writing, you would also need to re-read before writing, or use a lock.
  - **Fault isolation.** A failed request ends neither the session nor the server.
  - **Log details, reply generically.** OWASP: "the error details are logged server side for
    investigation, and not returned to the user".
  - **A probe beats a review.** A ten-line script against the real server turned a
    suspicion into a fact before any fix was written.

## Commands used
- `python <scratchpad>/probe_startup.py`: show the start-up save failing with a
  `PermissionError` traceback, and `has_admin` crashing on a broken record
- `python <scratchpad>/probe_register_write.py`: a real TLS client registers while saves
  fail. Before the fix: no reply and `server thread alive: False`. After: an error reply
  and `True`
- `os.mkdir(path + ".tmp")` (inside the probes and tests): a folder where the temporary
  file goes makes the real `os.open` fail on Windows and Linux, so no mock is needed
- `python <scratchpad>/edit_tests_save.py .`, `python <scratchpad>/edit_code_save.py .`:
  apply the edits as exact replacements, keeping CRLF line endings
  ([python &lt;file&gt;](../commands.md#python-file-run-a-script-file))
- `python -m unittest discover tests 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK|Error:" | sort | uniq -c`:
  watch the new tests fail first (`ImportError` and `PermissionError`), then 189 OK
- `git grep -n -E "requires_login|any logged-in|…" -- '*.md' '*.py' ':!docs/dev-journal' ':!docs/plans' ':!tests'`:
  the pre-review's docs-drift search
  ([git grep](../commands.md#git-grep-search-tracked-files))

## Read more
- [The try statement](https://docs.python.org/3/reference/compound_stmts.html#the-try-statement):
  Python docs · "Exceptions in the else clause are not handled by the preceding except
  clauses", which is the line that explains the crash
- [Exception chaining](https://docs.python.org/3/tutorial/errors.html#exception-chaining):
  Python docs · "the raise statement allows an optional from clause" to say one exception
  is a direct consequence of another
- [How to Handle Errors in Python](https://www.freecodecamp.org/news/how-to-handle-errors-in-python/):
  freeCodeCamp · beginner level: the `else` block "executes when no error is raised from the
  `try` code block"
- [Error Handling Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Error_Handling_Cheat_Sheet.html):
  OWASP · details are "logged server side for investigation, and not returned to the user"
- [Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html):
  OWASP · lists authentication passwords among the data that "should usually not be recorded
  directly in the logs"

## Quiz

### Revise
1. What does this print?
   ```python
   try:
       x = 1
   except ValueError:
       print("caught")
   else:
       raise ValueError("from else")
   ```
   a) `caught`  b) nothing, and a `ValueError` propagates  c) nothing, and no error
   d) `caught`, then a `ValueError`
   <details><summary>Answer</summary>

   b. An exception raised in `else` is not handled by the `except` clauses of the same
   `try`. That's exactly why a failing handler escaped `handle_client`.
   </details>

2. Why is `StorageError` not a subclass of `ValueError`, unlike `UserExistsError`?
   <details><summary>Answer</summary>

   `handle_request` turns a `ValueError`'s message into the reply, so its message must be
   written for the user. `StorageError`'s message names the file path and the OS error,
   which belong in the log, not in a reply to a stranger.
   </details>

3. Spot the bug:
   ```python
   self.users[username] = record
   self._save()          # raises StorageError
   ```
   <details><summary>Answer</summary>

   If `_save` raises, the account stays in memory but not in the file. The user can log in
   until the next restart, and then the account is gone. The fix is to undo the change
   (`del self.users[username]`) before re-raising.
   </details>

4. What does `raise StorageError(...) from error` add, compared with a plain `raise`
   inside `except OSError as error`?
   <details><summary>Answer</summary>

   It sets `__cause__` to the original `OSError`, and the traceback says the new exception
   was the *direct cause* of the old one. A plain raise inside `except` still records the
   old one as `__context__`, but as "during handling … another exception occurred".
   </details>

5. Why does the test make saves fail with a folder named `users.json.tmp` instead of
   `mock.patch("os.open", side_effect=OSError)`?
   <details><summary>Answer</summary>

   It's the real failure: `os.open` can't create a file where a folder is, on Windows and
   Linux alike. A mock would also hit every other `os.open` in the process, and it would
   test what we think `_save` does rather than what it does.
   </details>

### Defend the decision
1. Why catch `StorageError` in `handle_request` rather than a broad `except Exception` in
   `handle_client`, which would also catch future bugs?
   <details><summary>Model answer</summary>

   Because a storage failure has a known outcome: nothing changed, tell the client, carry
   on. A broad catch would also swallow programming errors (`KeyError`, `TypeError`) and
   keep serving in a state nobody reasoned about. A last-resort catch that logs the
   traceback and ends only that session can still be worth adding, but as its own decision,
   with its own test. It isn't a replacement for handling the expected failure precisely.
   </details>

2. Why undo in memory instead of re-reading the file after a failed save?
   <details><summary>Model answer</summary>

   Re-reading can fail for the same reason the write did (a disk problem), and it would
   throw away every other in-memory change if the file were stale. Undoing exactly the one
   change is local, can't fail, and is easy to test. With several processes writing the
   file, I'd switch to re-read-and-merge under a lock, or to a database.
   </details>

3. The fault makes `register` reveal which names are taken. Why accept that?
   <details><summary>Model answer</summary>

   The alternative is to tell a new user "the account is ready" when it wasn't saved: a lie
   with a real cost to them. The leak only lasts while the disk is broken, the operator sees
   the warning in the log, and the README records it. Hiding account existence matters, but
   not more than telling a user the truth about their own account.
   </details>
