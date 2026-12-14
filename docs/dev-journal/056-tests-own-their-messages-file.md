---
id: 056
title: Tests own their messages file
commit: "test: keep every test server off the real messages.json"
step: 22 — fixes from the batch 3 pre-review
date: 2026-12-12
tags: [unittest, test-isolation, dependency-injection, tempfile, pre-review]
---

# Tests own their messages file

## What we did

Task 3.1 gave `Server` a new parameter, `messages`. Like `users`, it falls back to a default
store when a caller leaves it out: `MessageStore()`, which opens `messages.json` in the current
folder (`server.py:98`). Seven tests built a server without passing it. They gave the server a
`users.json` in a temporary folder but not a `messages.json`, so they read the real one: the
file with your private messages, in the project folder the suite runs from. A broken file there
failed 21 unrelated tests with `MessagesFileError`, and any later test in those classes that ran
`send` or `remove` would have written to it.

Now every test that builds a server passes a `MessageStore` in the temporary folder it already
had for `users.json`:
- `ServerCloseTest` and `PortExclusivityTest` create `self.messages` in `setUp`
  (`tests/test_server.py:697`, `tests/test_server.py:756`), and `make_server()` passes it.
- `DroppedClientLoggingTest` does the same in its `setUp` (`tests/test_server.py:914`).
- The uptime test and the listening test each create their own (`tests/test_server.py:192`,
  `tests/test_server.py:1077`).
- `start_our_server()` in `tests/test_run.py:380` does too.

The tests of `server.main()` and `run.start_server()` already replaced the `MessageStore` class
with a mock, so they needed nothing. No test was added. The proof is running the suite from a
scratchpad folder that holds a broken `messages.json`: before the change 21 errors, after it all
292 tests pass.

## How it fits

- **Plan:** Step 22, the fixes from the batch 3 pre-review, before the `feat/messages-send` PR.
  This is finding 1 of 4. The other three follow as their own commits.
- **Practice:**
  - **Test isolation.** A test owns everything it reads and writes, so its result doesn't depend
    on the machine or folder it runs on, and it can't damage real data. Here the tests passed
    on every machine where `messages.json` was missing or valid, so the problem stayed hidden.
  - **Dependency injection.** `Server` takes its stores as constructor arguments, so a test can
    give it the store it wants. Injection only isolates a test if the test uses it: a parameter
    with a default that reads from disk is convenient in production and a trap in tests. Every
    new parameter of that kind needs a look at each place the class is built.
  - **When not to inject:** when the default itself is what's being tested. `ServerMainTest`
    checks what `main()` does with the stores it builds, so it replaces the classes with mocks
    (`mock.patch("server.MessageStore", …)`) instead.
  - **Why not run the whole suite in a temporary folder** (`os.chdir` in `setUpModule`)? That
    would make all of these tests pass, but it hides any test that relies on a default path
    instead of naming its own files. It also changes what relative paths mean for every test,
    the defaults in `config.py` included.

## Commands used

- `git diff --stat feat/user-management..feat/messages-send`: the files the batch changed (the
  pre-review's scope)
- `git diff feat/user-management..feat/messages-send -- '*.py' ':!tests/*' .gitignore`: the code
  change without the tests
  ([exclude pathspec](../commands.md#git-diff-show-unstaged-changes))
- `grep -n "Server(" tests/*.py`: find every test that builds a server
  ([grep](../commands.md#grep-search-text))
- `gh pr list --state all --limit 10`: see which batches already have a PR
  ([gh pr list](../commands.md#gh-pr-list-list-pull-requests))
- `echo "not json" > "$S/cwd/messages.json"`: a broken messages file in a scratchpad folder,
  not in the project ([echo](../commands.md#echo-print-text-or-write-it-to-a-file))
- `python "$S/probe.py" <repo> <folder>`: a scratchpad script that builds a server the way the
  tests did, from that folder: `MessagesFileError`
  ([python <file>](../commands.md#python-file-run-a-script-file))
- `PYTHONPATH="D:/Programming/zr-client-server" python -m unittest discover -s "D:/Programming/zr-client-server/tests" > ../isolation-red.txt 2>&1`:
  the whole suite from the scratchpad folder: 21 errors before the change
  ([PYTHONPATH](../commands.md#pythonpath-extra-folders-to-import-from),
  [`discover -s`](../commands.md#python--m-unittest-run-the-test-suite))
- The same command into `isolation-green.txt`: 292 tests, OK (1 skipped)
- `python - <<'EOF' … EOF`: the exact replacements in the two test files
  ([heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `git diff -U0 | grep "^+" | awk 'length > 101'`: added lines over 100 characters (none)
- `python -m unittest discover tests`: 292 tests from the project folder, OK (1 skipped)

## Read more

- [A quick intro to Dependency Injection: what it is, and when to use it](https://www.freecodecamp.org/news/a-quick-intro-to-dependency-injection-what-it-is-and-when-to-use-it-7578c84fa88f/)
  — freeCodeCamp · beginner level: what injection is, and that it "helps in unit testing"
- [Eradicating Non-Determinism in Tests](https://martinfowler.com/articles/nonDeterminism.html)
  — Martin Fowler · the "Lack of Isolation" section: "Keep your tests isolated from each other"
  applies just as much to a test and your real data
- [Inversion of Control Containers and the Dependency Injection pattern](https://martinfowler.com/articles/injection.html)
  — Martin Fowler · deeper: constructor injection, the form `Server(users=…, messages=…)` uses
- [tempfile.TemporaryDirectory](https://docs.python.org/3/library/tempfile.html#tempfile.TemporaryDirectory)
  — Python docs · the folder each test gets, removed by `cleanup()`
- [unittest: test discovery and addCleanup](https://docs.python.org/3/library/unittest.html#test-discovery)
  — Python docs · `discover -s`, and `addCleanup`, which these tests use for the temporary folder
  and the server

## Quiz

### Revise
1. Why did these seven tests pass on your machine and in CI, although they read the wrong file?
   <details><summary>Answer</summary>

   Neither had a `messages.json` in the folder the suite ran from, or it was valid. A missing
   file means "no messages yet", so the store loaded empty. The tests depended on the machine's
   state and happened to pass.
   </details>
2. What does `Server(port=0, users=users, tls_context=ctx)` use for `messages`, and which file
   does that open?
   <details><summary>Answer</summary>

   `messages` defaults to `None`, so the constructor builds `MessageStore()`. That uses
   `MESSAGES_FILE`, the relative path `messages.json`, resolved against the current folder. When
   you run the suite from the project folder, that's your real file.
   </details>
3. Which of these makes a test isolated from the real `messages.json`?
   a) running the suite with `-v`;
   b) passing `messages=MessageStore(os.path.join(tmp_dir.name, "messages.json"))`;
   c) adding `messages.json` to `.gitignore`;
   d) patching `server.MessageStore` in a test that never builds a `Server`.
   <details><summary>Answer</summary>

   b. `.gitignore` only keeps the file out of commits, `-v` only prints more, and a patch helps
   only while the code under test builds the store itself.
   </details>
4. How did this chunk show "red, then green" without a new test?
   <details><summary>Answer</summary>

   It ran the whole suite from a scratchpad folder holding a broken `messages.json`, with
   `PYTHONPATH` pointing at the repo and `discover -s` at its `tests` folder. Before the change
   21 tests failed with `MessagesFileError`; after it all passed. The project folder was never
   touched.
   </details>
5. Spot the trap: `self.addCleanup(tmp_dir.cleanup)` is registered right after
   `tempfile.TemporaryDirectory()`, before the stores are built. Why there, and not at the end
   of `setUp`?
   <details><summary>Answer</summary>

   If building a store or the server raises, `setUp` stops and `tearDown` never runs, but
   cleanups registered so far still do. Registered last, the folder would be left behind on
   exactly the runs that failed.
   </details>

### Defend the decision
1. "Why not just run the test suite inside a temporary folder, so no default path can ever reach
   the project?"
   <details><summary>Model answer</summary>

   It would work, and it's a reasonable safety net in a big suite. But it hides the real fault:
   a test that relies on a default instead of naming its own files. It also changes what every
   relative path means for every test, `server.crt` and the other defaults in `config.py` for
   example. Here there were seven
   places, and passing the store explicitly makes each test say which files it uses. If the list
   kept growing, I'd add a shared helper that builds a server with all its stores in one
   temporary folder.
   </details>
2. "`Server` reads from disk when you don't pass a store. Isn't that default the real bug?"
   <details><summary>Model answer</summary>

   For the program, the default is right: `python server.py` should use the real files, and
   `main()` passes them explicitly anyway. A required argument would push the paths into every
   caller. The cost is that a test can forget the argument and still pass. The answer is
   discipline at each place the class is built, plus the pre-review checklist item on two
   writers of one file (K4), which found this. If it happened again, I'd make the stores
   required arguments.
   </details>
3. "Why do the `main()` tests use `mock.patch` while these tests use real stores in a temporary
   folder?"
   <details><summary>Model answer</summary>

   `main()` builds its stores itself: there's no argument to inject, and what's under test is
   how it reacts to a broken or unsavable file. A mock can raise exactly that error. These tests
   are about sockets, logging and closing, and they need a working store, so a real one in a
   temporary folder is simpler and closer to production than a mock.
   </details>
