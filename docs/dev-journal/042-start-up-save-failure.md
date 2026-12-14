---
id: 042
title: Explain a users file that can't be saved at start-up
commit: "fix: explain a users file that can't be saved at start-up"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-02
tags: [error-handling, start-up, fail-fast, exit-codes, operator-messages, unittest-mock]
---

# Explain a users file that can't be saved at start-up

## What we did

`ensure_admin` writes `users.json` at start-up in two cases: it creates the first admin, or
(since [entry 039](039-protected-first-admin.md)) it marks an older file's admin as
protected. The second case runs on every start with an older file, so a server that
used to start fine with a read-only `users.json` would now crash with a traceback. The
pre-review found it, and a probe confirmed it.

Since [entry 041](041-failed-save-keeps-serving.md), a failed save raises `StorageError`.
Both entry points now catch it around `ensure_admin`: `server.main` (`server.py:444`)
exits with 1, and `run.start_server` (`run.py:177`) with `EXIT_LAUNCHER_FAILED` (2), before
any server starts. Each prints the error, which names the file and the OS error, and then
`SAVE_FAILED_HINT` (`admin_setup.py:13`): "Check that the server may write users.json and
the folder it is in, then start again." The hint lives in one place, so the two programs
can't drift apart. The path is shown on purpose. The reader is the operator at the
server's own terminal, unlike a client, who gets no path ([entry 041](041-failed-save-keeps-serving.md)).

`ensure_admin`'s docstring now says what it does when an admin already exists, that it may
write the file, and that it raises `StorageError` without asking again. That was the
pre-review's G1 finding. A real `python server.py` against an unwritable file printed the
two lines, exited with 1 and wrote nothing to stderr.

Two of the new tests passed at once, the ones checking that `ensure_admin` raises
`StorageError` and doesn't ask again. The previous commit already gave it that behaviour.
They stay as guards of the contract that the entry points now depend on. The two
entry-point tests failed first, with the bare `StorageError`.

## How it fits
- **Plan:** Step 20, the pre-review's Important finding plus its G1 docstring finding. Next
  in Step 20: the docs-drift commit, then a decision on `has_admin` and records that aren't
  objects.
- **Practice:**
  - **Fail fast with an actionable message.** Refusing to start, and saying what to check,
    beats a server that dies at its first `register`. It also beats one that starts and
    hides that it can't save anything.
  - **The same failure gets the same handling at every entry point.** Both programs already
    handled `RuntimeError`, `EOFError` and Ctrl+C from `ensure_admin`. `StorageError` joins
    them, with one shared hint.
  - **Exit codes are part of the interface.** A script or a supervisor reads 1 or 2, not
    the text. README's table now lists this cause.
  - **When you'd choose differently:** a service under a supervisor might start read-only
    and raise an alert. The Twelve-Factor App asks processes to start fast and be robust
    against sudden death, which a clear early exit respects.

## Commands used
- `grep -n "ensure_admin\|def test.*admin\|Admin setup cancelled\|RuntimeError" tests/test_server.py tests/test_run.py`:
  find how the entry points' existing failure paths are tested, to add one beside them
- `python <scratchpad>/edit_tests_startup.py .`, `python <scratchpad>/edit_code_startup.py .`:
  the edits as exact replacements, keeping CRLF line endings
- `python -m unittest discover tests 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK|Error:" | sort | uniq -c`:
  two entry-point tests fail with `users.StorageError` first, then 193 OK
- `python <scratchpad>/probe_main_startup.py`: copies the server into a temporary folder
  with an older `users.json` and a `users.json.tmp` folder, then runs
  `subprocess.run([sys.executable, "server.py"], capture_output=True, text=True, timeout=30)`.
  The result was exit 1, the two lines, and empty stderr
  ([python &lt;file&gt;](../commands.md#python-file-run-a-script-file))
- `git diff -U0 -- '*.py' | awk '/^\+/ && length > 100'`: found the hint line too long,
  so it was wrapped ([awk](../commands.md#awk-print-lines-between-two-patterns))

## Read more
- [sys.exit](https://docs.python.org/3/library/sys.html#sys.exit): Python docs · "zero is
  considered “successful termination” and any nonzero value is considered “abnormal
  termination”", which is what a script calling `server.py` or `run.py` checks
- [Python Try and Except Statements](https://www.freecodecamp.org/news/python-try-and-except-statements-how-to-handle-exceptions-in-python/):
  freeCodeCamp · beginner level: "You should always mention the type of error that you
  intend to catch", which is why `main` catches `StorageError` and not `Exception`
- [IX. Disposability](https://12factor.net/disposability): The Twelve-Factor App · "Processes
  should strive to minimize startup time" and be "robust against sudden death". It's a
  deeper look at how services start and stop

The classic "Fail Fast" article (Jim Shore, IEEE Software, on martinfowler.com) is a PDF.
It loaded, but its text couldn't be read to check it, so it isn't listed.

## Quiz

### Revise
1. Why did Task 1.2 make this failure *more likely* than it was before?
   <details><summary>Answer</summary>

   Before, start-up only wrote `users.json` on the very first start, when it created the
   admin. Task 1.2 also writes it on the first start after upgrading, whenever an older
   file has an unmarked admin. So a server that ran happily with a read-only `users.json`
   would suddenly have hit the write.
   </details>

2. What exit code does each program use for this failure, and why are they different?
   <details><summary>Answer</summary>

   `server.py` exits with 1, like its other start-up failures. `run.py` exits with
   `EXIT_LAUNCHER_FAILED` (2), its own code for "couldn't start or reach a server". It's
   kept apart from 1, which `run.py` passes on from the client.
   </details>

3. Why is `SAVE_FAILED_HINT` a constant in `admin_setup.py` instead of a string in each
   entry point?
   <details><summary>Answer</summary>

   Two copies drift apart. One constant in the module that raises the situation keeps the
   message identical for both programs, and the tests of both check the same text.
   </details>

4. Two new tests passed before the fix. Are they useless?
   <details><summary>Answer</summary>

   No. They pin a contract the fix relies on: `ensure_admin` raises `StorageError` and
   doesn't ask again. Before entry 041 they would have failed. If someone later wrapped
   `StorageError` in a `ValueError`, the setup would loop on its prompt, and these tests
   would catch it.
   </details>

5. The client never sees file paths, but this message prints one. Is that a leak?
   <details><summary>Answer</summary>

   No. The reader is the operator at the server's terminal, who is trusted and needs the
   path to fix the problem. The rule is about replies to clients over the network, which
   still get a generic message.
   </details>

### Defend the decision
1. Why refuse to start instead of starting without the superadmin flag?
   <details><summary>Model answer</summary>

   A missing flag fails closed, so starting would be *safe*. But a server that can't save
   `users.json` can't register anyone or change roles either. It would fail at its first
   write, far from the cause. Refusing at start-up, with the file and the error named,
   turns a confusing later failure into a one-minute fix. Under a supervisor that restarts
   failed services, I might instead start read-only and raise an alert.
   </details>

2. Why catch `StorageError` in the entry points rather than inside `ensure_admin`?
   <details><summary>Model answer</summary>

   `ensure_admin` doesn't know how its caller ends: `server.py` exits with 1, `run.py` with
   2. It already lets `RuntimeError`, `EOFError` and `KeyboardInterrupt` propagate for the
   same reason. Deciding to exit belongs to the program's entry point, and the library
   function only reports what went wrong.
   </details>

3. How did you check this without a manual test on a read-only disk?
   <details><summary>Model answer</summary>

   In three layers. Unit tests mock `ensure_admin` to raise and check each entry point's
   output and exit code. Store tests make the real `os.open` fail with a folder named
   `users.json.tmp`. A probe ran the real `server.py` as a subprocess against such a
   folder and checked the exit code, stdout, and empty stderr. Each layer covers what the
   one before can't.
   </details>
