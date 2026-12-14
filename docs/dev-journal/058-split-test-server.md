---
id: 058
title: Split test_server.py into files by subject
commit: "refactor: split test_server.py into files by subject"
step: 23 — split long files for readability
date: 2026-12-14
tags: [python, unittest, refactoring, test-organisation, packages, imports]
---

# Split test_server.py into files by subject

## What we did

`tests/test_server.py` had grown to 1556 lines and 7 classes. Request handling, the admin
commands, messages, start-up errors, the listening socket and misbehaving clients were all
in one file. It is now nine files, each about one subject:

| File | Classes | What it tests |
|---|---|---|
| `tests/support.py` | `HandlerTestCase`, `NetworkTestCase` | nothing: the shared fixtures |
| `tests/test_requests.py` | `RequestTest`, `AccessTest`, `AccountRequestTest` | request shape, access levels, register and login handlers |
| `tests/test_admin_commands.py` | `UsersCommandTest`, `PromoteCommandTest`, `DemoteCommandTest`, `RemoveCommandTest` | the admin commands, without sockets |
| `tests/test_message_commands.py` | `MessageCommandsTest` | `send` and `inbox`, without sockets |
| `tests/test_server_accounts.py` | `AccountsOverNetworkTest` | accounts and the lockout over TLS |
| `tests/test_bad_clients.py` | `DroppedClientLoggingTest`, `BadClientTest` | bad lines, silent, vanished and non-TLS clients |
| `tests/test_server_lifecycle.py` | `ServerCloseTest`, `PortExclusivityTest` | the listening socket |
| `tests/test_server_main.py` | `ServerMainTest` | `server.main()` start-up errors |
| `tests/test_server.py` | `VersionTest`, `ServerTest` | the version, commands over TLS, `stop`, logging |

The old `HandleRequestTest.setUp` and its helpers (`handle`, `register`, `add_user`,
`break_saves`, …) became `HandlerTestCase` (`tests/support.py:29`). `ServerTest`'s server
thread, `connect`, `request`, `login_as` and `assert_server_still_serves` became
`NetworkTestCase` (`tests/support.py:68`). Each test class subclasses the one it needs. The
helpers used only by one subject (`promote`, `send`, `unread`, …) stay with their tests.

No test was rewritten. A script moved the old file's line ranges verbatim, and it refused
to write anything unless every non-blank line was used exactly once. The test list proves it.
Before and after, the suite ran 292 tests, and the sorted list of test names with their
results (`ok`, `skipped`) is identical. Only the module and class part of each test ID
changed. Every new file has between 117 and 293 lines.

Two decisions came up along the way:
- **Import as `tests.support`, not `support`.** `discover tests` puts `tests/` on
  `sys.path`, so a plain `import support` would work there. `python -m unittest
  tests.test_server` doesn't, and it would fail with `ModuleNotFoundError`. `tests` is a
  package (it has `__init__.py`), and the project root is on the path in both modes, so
  `from tests.support import …` works in both. Both were run.
- **Line endings: a false alarm.** The working copy of `test_server.py` is CRLF
  (`core.autocrlf`), and I expected the moved lines to keep their `\r` next to LF-only
  headers. They didn't: `open()` in text mode reads with *universal newlines* and turns
  `\r\n` into `\n`, and the script wrote with `newline="\n"`. A two-line test confirmed it,
  and `file` shows the new files as plain LF, as the index stores them.

## How it fits

- **Plan:** task 23.1 of the new Step 23 (split long files for readability). It comes first
  because it can't break the app, and because task 23.2 (moving the command handlers out of
  `server.py`) is easier to review when each server test already sits in a file named for
  what it covers.
- **Practice:** this is refactoring in Fowler's strict sense, a change of structure
  *without changing observable behaviour*. For a test suite, the observable behaviour is the
  set of tests and their results, so that is what was compared. The base classes are the
  usual `unittest` way to share fixtures (the docs suggest subclassing `TestCase` to group
  tests). `LauncherTestCase` in `test_run.py` already did this.
  **Trade-offs:** a base class hides `setUp` from the file that uses it, so you open two files
  to see a test's whole setup. That is why only the fixtures shared by several files moved.
  **When not to split:** a long file that does one job. `test_messages.py` (292 lines, one
  store) stays whole, and so do `users.py` and `messages.py`. Line count is a reason to look
  at a file, and the reason to split it is that it holds several subjects.

## Commands used
- `git switch -c refactor/split-long-files`: the new branch, stacked on `feat/messages-send`.
- `wc -l *.py tests/*.py | sort -n`: find the long files, shortest first.
- `grep -nE "^(class |def |    def |[A-Z_]+ = )" <file>`: an outline of each long module.
- `grep -rn "test_server\b\|HandleRequestTest\|…" --include=*.py --include=*.md .`: what
  refers to the old file or class names (docs, docstrings, other tests).
- `python -m unittest discover tests -v > "$S/before.txt" 2>&1`: the test list before the move.
- `python "$S/split_test_server.py" "D:/Programming/zr-client-server"`: the move itself,
  with its coverage check.
- `git ls-files --eol tests/test_server.py`: the old file is LF in the index, CRLF on disk.
- `python "$S/check_names.py" <files>`: an `ast` check for unused imports and undefined
  names in each new file. It found the missing `HOST`. (It also rewrote any CRLF as LF, but
  there was none to rewrite.)
- `python -c "…open(…, encoding='utf-8').read()…"`: proved that text mode had already turned
  `\r\n` into `\n`.
- `sed -i 's/…/…/; s/…/…/' tests/test_server.py`: add the missing `HOST` import and fix a
  comment that named the old class.
- `names() { grep -aoE "…" "$1" | sed -E 's/^(test_[a-z0-9_]+) .* \.\.\. ([a-z]+)$/\1 \2/' | sort; }`:
  reduce a verbose run to `test_name result` lines.
- `diff "$S/b.txt" "$S/a.txt" && echo "same tests, same results"`: the before/after check.
- `python -m unittest tests.test_requests tests.test_server.VersionTest tests.test_server_accounts.AccountsOverNetworkTest.test_users_file_is_owner_only`:
  the module form, which imports `tests.support` differently from discovery.
- `file tests/support.py tests/test_bad_clients.py`: confirm the line endings.
- `git diff --stat`, `git diff --numstat docs/commands.md`: check that the doc edits
  changed only the lines intended, not every line ending.

## Read more
- [Definition Of Refactoring](https://martinfowler.com/bliki/DefinitionOfRefactoring.html), martinfowler.com · "without changing its observable behavior": why the test list is the check.
- [Large Class](https://refactoring.guru/smells/large-class), Refactoring Guru · the smell behind this step, and its treatments (Extract Class, and others).
- [Move Method](https://refactoring.guru/move-method), Refactoring Guru · the move used for each helper: put it where it is used, and check what it depends on first.
- [unittest: test discovery and organizing test code](https://docs.python.org/3/library/unittest.html), Python docs · `discover`'s `-s` and `-t`, and subclassing `TestCase` to share fixtures.
- [Modules: packages](https://docs.python.org/3/tutorial/modules.html#packages), Python tutorial · why `tests/__init__.py` makes `from tests.support import …` work.
- [Clean Code Explained](https://www.freecodecamp.org/news/clean-coding-for-beginners/), freeCodeCamp · small units that do one thing, and searchable names. The same idea applies at the file level.

## Quiz

### Revise
1. What makes a change a *refactoring* rather than just a change?
   <details><summary>Answer</summary>

   It changes the internal structure without changing observable behaviour. For a test
   suite, that means the same tests run with the same results. Here that was checked by
   comparing the sorted list of test names and results before and after.
   </details>
2. `tests/support.py` defines two `TestCase` subclasses. Why doesn't the run report extra
   tests for them, and why doesn't discovery load `support.py` on its own?
   <details><summary>Answer</summary>

   The base classes have no `test_*` methods, so even when a test module imports them into
   its namespace, the loader finds no tests in them. Discovery loads only files that match
   the pattern `test*.py` by default, and `support.py` doesn't.
   </details>
3. Which import works in both `python -m unittest discover tests` and
   `python -m unittest tests.test_server`?
   a) `import support`  b) `from . import support`  c) `from tests.support import NetworkTestCase`  d) `from support import *`
   <details><summary>Answer</summary>

   c. `discover tests` puts `tests/` on `sys.path`, so (a) works there only. The module form
   doesn't add it. `tests` is a package, and the project root is on the path in both modes, so
   the dotted import works in both. (b) is a relative import, which needs the module to be
   imported as part of the package. Under discovery it is imported as plain `test_server`,
   so (b) fails there.
   </details>
4. What does `diff b.txt a.txt && echo same` print when the files match, and why does it
   work as a check?
   <details><summary>Answer</summary>

   It prints only `same`. `diff` prints nothing and exits 0 when the files are identical, so
   `&&` runs `echo`. Any difference prints the lines and exits 1, and `echo` is skipped.
   </details>
5. A script reads a CRLF file with `open(path, encoding="utf-8").read().split("\n")` and
   copies some of its lines into a new file, written with `newline="\n"`. Do the copied
   lines keep their `\r`? And what if it opened the file with `newline=""`?
   <details><summary>Answer</summary>

   No. Text mode defaults to `newline=None`, *universal newlines*, which turns `\r\n` into
   `\n` while reading, on every OS. With `newline=""` no translation happens: each line
   keeps its `\r`, and the new file ends up with mixed endings (`\r\n` on the copied lines,
   `\n` on the rest).
   </details>

### Defend the decision
1. "Why not just split `test_server.py` into two halves, unit and end to end?"
   <details><summary>Model answer</summary>

   Each half would still be 600–700 lines of unrelated subjects. A reader looking for the
   `demote` tests wants a file named for it. Splitting by subject (requests, admin commands,
   messages, accounts over TLS, bad clients, lifecycle, `main`) gives every file a name that
   says what is inside, and it lines up with the coming split of `server.py`. The cost is
   more files and a shared `support.py`. The rule was that only fixtures used by several
   files move there, so each file still reads on its own.
   </details>
2. "How do you know the refactoring didn't drop or break a test?"
   <details><summary>Model answer</summary>

   Two checks. First, the script moved line ranges verbatim and refused to write unless every
   non-blank line of the old file was used exactly once. Second, the run before and after
   produced the same 292 test names with the same results, compared with `diff` on sorted
   lists (test IDs differ only in module and class). A green run alone wouldn't prove it:
   a test lost in the move simply doesn't run, and nothing fails.
   </details>
3. "Why leave `users.py` (321 lines) and `test_messages.py` (292) as they are, if the goal is
   readability?"
   <details><summary>Model answer</summary>

   Length is a signal, not the problem. The problem is several subjects in one place, which
   makes you scroll past code you don't need. `UserStore` is one class with one job, and its
   methods share private helpers (`_save`, `_replace_record`). Splitting it would make a
   reader jump between files to follow one save. A reason to extract later would be a second
   job appearing in it, such as password hashing used elsewhere.
   </details>
