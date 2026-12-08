---
id: 044
title: Refuse huge iterations and deep nesting in the users file
commit: "fix: refuse a users file with huge iterations or deep nesting"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-08
tags: [validation, limits, json, recursion, pbkdf2, denial-of-service, unittest, test-first]
---

# Refuse huge iterations and deep nesting in the users file

## What we did

Entry 043 made `UserStore._load` promise that a broken `users.json` stops the start-up and
never a later request. A second pre-review found two files that broke the promise, and
testing the fix found a third:

| `users.json` | Before |
|---|---|
| `"iterations": 2147483648` | loads, then `OverflowError` at that account's `login`, which stops the server |
| JSON 100,000 levels deep | `RecursionError` in `json.load`, which `_load` didn't catch |
| a field about 1,500 levels deep | loads, then `RecursionError` at the next save, which also escapes |

All three now raise `UsersFileError`:
- **Iterations need an upper limit** (`users.py:106`): `MAX_PBKDF2_ITERATIONS`, 6,000,000
  (`config.py:23`). Avoiding the overflow alone isn't enough. 2 billion iterations fit in a
  C `long`, but one login would hold the only client slot for many minutes. A hash at the
  limit took 4.4 s on the development machine, under the client's 10 s `REPLY_TIMEOUT`.
- **`_load` also catches `RecursionError`** (`users.py:76`). Its parent is `RuntimeError`,
  not `ValueError`. The wrapping matters twice: in `run.py`, `except RuntimeError` means "no
  terminal for the admin prompt", and it would have caught this one by accident.
- **A record must be flat** (`users.py:102`): no lists or objects as values. The third row
  is why. On Python 3.13, `json.load` parses in C and manages more levels than `json.dump`
  with an `indent`, which recurses in Python. So data can be shallow enough to load but too
  deep to save. Real records are flat, so this rule closes the gap at every depth.

The tests came first: six new rows in the broken-file table failed, then passed
(`tests/test_users.py:56`). One more test checks that the limit itself is accepted. The real
`server.py` and `run.py`, run on all three files, printed the error and the hint, exited
with 1 and 2, and left the file as it was.

## How it fits
- **Plan:** Step 20, findings 1 and 3 of the second pre-review. Findings 2 and 4–7 are next,
  then the batch 1 PR.
- **Practice:**
  - **The right type is not the right value.** MDN separates *syntactic* validation (the
    correct format) from *semantic* validation ("within expected bounds"). Entry 043 checked
    that `iterations` was a positive whole number. The question that matters is whether
    `pbkdf2_hmac` can finish with it in reasonable time.
  - **A range has two ends.** When you write a minimum, ask for the maximum too.
  - **Reading and writing can have different limits.** Data that came in isn't guaranteed to
    go out again. A round trip (load, then save) tests both.
  - **An accidental catch is a bug too.** A broad parent class such as `RuntimeError`
    catches children its handler was never written for.
  - **When you'd choose differently:** where rejecting the whole input costs more than one
    bad record, such as a bulk import, skip and report the bad rows instead.

## Commands used
- `git status -sb`, `git diff`: check the branch and the uncommitted changes
  ([git status](../commands.md#git-status-show-the-working-tree-state))
- `file users.py config.py …`: check line endings before editing with a script
  ([file](../commands.md#file-show-a-files-type-and-line-endings))
- `python <scratchpad>/probe/probe.py`, `…/probe/live.py`: reproduce the crashes, the second
  one against a live server
- `python <scratchpad>/probe/depth.py`: load and save JSON at 12 nesting depths (this found
  the third file), and time a hash at 600,000 and 6,000,000 iterations
- `python -m unittest tests.test_users 2>&1 | grep -E "^(FAIL|ERROR|OK|Ran|FAILED)|Error:"`:
  watch the new cases fail, 5 failures and 1 error
- `python <scratchpad>/edit_code.py`, `…/edit_docs.py`: the edits as exact replacements that
  keep the CRLF line endings
- `python -m unittest discover tests 2>&1 | tail -4`: the whole suite, 201 tests OK (1 skipped)
- `python <scratchpad>/e2e.py <scratchpad>/app`: the real `server.py` and `run.py` in a
  scratch copy, against each broken file
- `nl -ba users.py | sed -n 60,122p`: line numbers for this entry
  ([nl](../commands.md#nl-number-lines))
- `rm -rf <scratchpad>/app`: ⚠️ delete the scratch copy
  ([rm](../commands.md#rm-delete-files))
- `python -c "from users import UserStore; print(len(UserStore().users))"`: check that the
  real `users.json` still loads
  ([python -c](../commands.md#python--c-run-a-one-line-program))

## Read more
- [Input validation](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Input_validation):
  MDN · beginner-friendly: syntactic validation checks the format, semantic validation
  "checks that the content of the input is within expected bounds"
- [Recursion in Python](https://www.freecodecamp.org/news/recursion-in-python-intro-for-beginners/):
  freeCodeCamp · beginner level: "Python sets a default recursion limit of 1000 calls", and
  what happens past it
- [CWE-1284: Improper Validation of Specified Quantity in Input](https://cwe.mitre.org/data/definitions/1284.html):
  MITRE · the name for our `iterations` bug. One listed impact is "DoS: Resource Consumption
  (CPU)"
- [json: Implementation Limitations](https://docs.python.org/3/library/json.html#implementation-limitations):
  Python docs · the module sets no nesting limit "beyond those of the relevant Python
  datatypes themselves or the Python interpreter itself", so ours has to
- [RecursionError](https://docs.python.org/3/library/exceptions.html#RecursionError): Python
  docs · "This exception is derived from RuntimeError", which is why `except ValueError`
  missed it
- [hashlib.pbkdf2_hmac](https://docs.python.org/3/library/hashlib.html#hashlib.pbkdf2_hmac):
  Python docs · iterations "should be chosen based on the hash algorithm and computing power"

## Quiz

### Revise
1. `json.load` fails on JSON nested 100,000 levels deep. Which clause catches the error?
   - a) `except ValueError`
   - b) `except OSError`
   - c) `except RecursionError`
   - d) `except json.JSONDecodeError`
   <details><summary>Answer</summary>

   c. The JSON is valid, so it isn't a `JSONDecodeError` (a `ValueError`). The parser runs
   out of stack and raises `RecursionError`, a subclass of `RuntimeError`.
   </details>

2. What does `type(iterations) is not int or not 1 <= iterations <= MAX_PBKDF2_ITERATIONS`
   do for `"1000"`, and why does the order matter?
   <details><summary>Answer</summary>

   It's true, so the record is refused. The type check comes first and `or` stops there. The
   other way round, comparing `1 <= "1000"` would raise `TypeError`.
   </details>

3. Which values of `iterations` would you test for a range of 1 to 6,000,000, and which does
   the suite have?
   <details><summary>Answer</summary>

   The edges and their neighbours outside: 0, 1, 6,000,000 and 6,000,001. The suite has 0,
   6,000,000 and 6,000,001, plus `2**31`, the value that really crashed. It has no test for
   exactly 1.
   </details>

4. Spot the bug. How can this stop the server, even though the file loaded without an error?
   ```python
   users = json.load(f)                # at start-up
   ...
   json.dump(users, f, indent=2)       # at the next register
   ```
   <details><summary>Answer</summary>

   Loading and saving have different depth limits. On Python 3.13 a field 1,500 levels deep
   loads, but the indented dump raises `RecursionError`. `_save` turns only `OSError` into
   `StorageError`, so it escapes `handle_request` and stops the server.
   </details>

5. Before the fix, what would `run.py` have done with the 100,000-level file?
   <details><summary>Answer</summary>

   Its `except RuntimeError`, meant for "no terminal to ask in", would have caught the
   `RecursionError` and printed only "maximum recursion depth exceeded…", without naming
   `users.json`. The right exit code, for the wrong reason.
   </details>

### Defend the decision
1. Why a limit of 6,000,000 iterations, when `pbkdf2_hmac` accepts far more?
   <details><summary>Model answer</summary>

   The technical maximum only avoids the crash. The server handles one client at a time, so
   the real limit is how long a login may block everyone else. Ten times today's default
   leaves room to raise it as hardware gets faster, and the 4.4 s it takes stays under the
   client's 10 s timeout. The cost is a number to revisit if the default grows tenfold or
   the server runs on slower hardware.
   </details>

2. Why not wrap `handle_request` in `except Exception`, so that no bug can stop the server?
   <details><summary>Model answer</summary>

   It's a reasonable last line of defence if it logs the traceback, and it may come later as
   its own change. It isn't a fix for this: the bad account would stay broken and nobody
   would know until that user tried to log in. Checking at start-up reports the cause, with
   the account's name, to the person who can fix it.
   </details>

3. Why refuse every nested value, instead of only those that are too deep?
   <details><summary>Model answer</summary>

   "Too deep" depends on the Python version, the platform and how much stack is already in
   use, so any number would be a guess. Records are flat by design, so "no lists or objects"
   is simpler, needs no number and is stricter. The cost is that adding a nested field one
   day means changing this rule on purpose.
   </details>
