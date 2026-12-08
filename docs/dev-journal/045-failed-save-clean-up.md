---
id: 045
title: Don't leave password hashes behind after a failed save
commit: "fix: don't leave password hashes behind after a failed save"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-08
tags: [files, clean-up, exceptions, secrets, gitignore, defence-in-depth, unittest, test-first]
---

# Don't leave password hashes behind after a failed save

## What we did

`UserStore._save` writes every account to `users.json.tmp`, then swaps it in with
`os.replace`. When the write or the swap failed, the temporary file stayed behind with every
password hash. Only `users.json` was git-ignored, so `git add .` would have staged the copy.
The second pre-review showed it on Windows: make `users.json` read-only, register, and look
in the folder.

There are now two layers:
- **`_save` deletes its temporary file on any failure** (`users.py:139`). The inner `try`
  starts only after `os.open` has succeeded: before that, whatever is at that path isn't
  ours to delete. It catches `BaseException`, so Ctrl+C during the write cleans up too, and
  then re-raises. `contextlib.suppress(OSError)` (`users.py:142`) keeps a failed clean-up
  from hiding the error that caused it.
- **`.gitignore` covers `users.json*`**, for when no code gets to run (power loss, a killed
  process). It also covers a copy such as `users.json.bak`, which our own hint ("move it
  away") invites people to make.

Five tests (`FailedSaveTest` in `tests/test_users.py`) cover it. Four failed before the fix.
The fifth, "a file the save didn't create isn't deleted", guards behaviour that must not
change. As a check on the tests, four weakened versions of the fix each made at least one
fail.

## How it fits
- **Plan:** Step 20, finding 2 of the second pre-review. Plan 002 Task 3.1 will reuse this
  save code for `messages.json`, so private messages get the same clean-up.
- **Practice:**
  - **Whoever creates a resource cleans it up, on every path out.** The success path was
    always clean, because the swap uses up the temporary file. Only the failure paths leaked,
    and those are the ones nobody sees in a demo.
  - **Clean up after everything, handle only what you understand.** `except BaseException`
    is right here because it ends in `raise`: it doesn't decide anything. Without the `raise`
    it would swallow Ctrl+C.
  - **Defence in depth.** The ignore rule matters only when the first layer fails. Neither
    layer is enough alone: the code can't run after a power cut, and git can't stop another
    local user from reading the file.
  - **When you'd choose differently:** if the temporary file holds the only copy of
    someone's work (an editor's autosave), keep it and say where it is.

## Commands used
- `git ls-files 'users.json*'`: check that no tracked file matches the new ignore rule
  ([git ls-files](../commands.md#git-ls-files-list-tracked-files))
- `python <scratchpad>/edit_tests45.py`, `…/edit_code45.py`, `…/edit_docs45.py`: the edits as
  exact replacements that keep each file's line endings
- `python -m unittest tests.test_users 2>&1 | grep -E "^(FAIL|ERROR|OK|Ran|FAILED)|Error:"`:
  watch the new tests fail, 4 failures
- `python -m unittest discover tests 2>&1 | tail -4`: the whole suite, 206 tests OK (1 skipped)
- `for f in users.json users.json.tmp users.json.bak; do git check-ignore -v $f; done`: all
  three match the new rule
  ([git check-ignore](../commands.md#git-check-ignore-why-is-a-file-ignored))
- `git diff .gitignore | cat -A | grep '^[+-]'`: check that only two lines changed, with no
  stray line endings ([cat](../commands.md#cat-print-or-append-to-files))
- `python <scratchpad>/probe/probe.py`: the pre-review's trigger again, a read-only
  `users.json`. Now only `users.json` is left in the folder
- `python -B <scratchpad>/mutate45.py <scratchpad>/mut`: weaken the fix four ways in a scratch
  copy and check that the tests fail each time
  ([python -B](../commands.md#python--b-dont-write-bytecode))
- `rm -rf <scratchpad>/mut`: ⚠️ delete the scratch copy
  ([rm](../commands.md#rm-delete-files))

## Read more
- [.gitignore File](https://www.freecodecamp.org/news/gitignore-file-how-to-ignore-files-and-folders-in-git/):
  freeCodeCamp · beginner level: the `*` wildcard, and why some files stay out "for security
  reasons"
- [gitignore](https://git-scm.com/docs/gitignore): Git docs · "An asterisk "*" matches
  anything except a slash", and "Files already tracked by Git are not affected", so a rule
  added after a leak doesn't undo it
- [CWE-459: Incomplete Cleanup](https://cwe.mitre.org/data/definitions/459.html): MITRE · the
  name for this bug: a product that doesn't "remove temporary or supporting resources after
  they have been used"
- [contextlib.suppress](https://docs.python.org/3/library/contextlib.html#contextlib.suppress):
  Python docs · only for "very specific errors where silently continuing with program
  execution is known to be the right thing to do"
- [KeyboardInterrupt](https://docs.python.org/3/library/exceptions.html#KeyboardInterrupt):
  Python docs · it "inherits from BaseException so as to not be accidentally caught by code
  that catches Exception"
- [os.replace](https://docs.python.org/3/library/os.html#os.replace): Python docs · the swap
  that makes a save all-or-nothing

## Quiz

### Revise
1. Why did a *successful* save never leave `users.json.tmp` behind?
   <details><summary>Answer</summary>

   `os.replace` renames the temporary file to `users.json`, so nothing is left at the old
   name. Only a failure before or during the rename left it.
   </details>

2. Which of these does `except Exception` **not** catch?
   - a) `OSError`
   - b) `KeyboardInterrupt`
   - c) `ValueError`
   - d) `RecursionError`
   <details><summary>Answer</summary>

   b. `KeyboardInterrupt` inherits directly from `BaseException`. That's why the clean-up
   catches `BaseException`: Ctrl+C during the write must delete the file too.
   </details>

3. Spot the bug:
   ```python
   except BaseException:
       with contextlib.suppress(OSError):
           os.remove(tmp_path)
   ```
   <details><summary>Answer</summary>

   There's no `raise`. The failed save would look successful: `register` would report that
   the account is ready although it was never saved, and Ctrl+C would be ignored.
   </details>

4. Why is the file closed before `os.remove` runs, and why does that matter here?
   <details><summary>Answer</summary>

   The `with os.fdopen(…)` block closes the file as the exception leaves it, before the
   `except` runs. Windows refuses to delete an open file, so without that the clean-up would
   fail there, and `suppress` would hide it.
   </details>

5. `users.json.tmp` was committed last week. Does adding `users.json*` to `.gitignore` fix
   that?
   <details><summary>Answer</summary>

   No. Ignore rules don't affect files git already tracks, and the hashes would stay in the
   history. You'd have to untrack the file, treat the passwords as exposed and change them,
   and rewrite the history if it had been pushed.
   </details>

### Defend the decision
1. `except BaseException` is usually a code smell. Why is it right here?
   <details><summary>Model answer</summary>

   The danger is swallowing Ctrl+C or a system exit. This block doesn't handle anything: it
   deletes a file and re-raises the same exception. Clean-up has to run whatever went wrong,
   so the widest class is the correct one. A `finally` would also work, but it runs after a
   success too, where the file is already gone, so it would need a flag or would always try
   a pointless delete.
   </details>

2. Why use `suppress` around the delete? Doesn't it hide a real problem?
   <details><summary>Model answer</summary>

   If the delete fails, there are two errors, and the first one explains the cause (a full
   disk, a read-only file). Without `suppress`, the operator would see the second. The cost
   is that a leftover file isn't reported. The ignore rule covers the worst consequence, and
   the next successful save replaces the file.
   </details>

3. Why both the clean-up code and the ignore rule?
   <details><summary>Model answer</summary>

   They cover different failures. The code handles errors the program survives long enough
   to see. The ignore rule handles the rest: power loss, a killed process, a failed delete,
   or a copy made by hand. It costs one character and protects against the mistake that
   can't be undone, pushing password hashes to a remote.
   </details>
