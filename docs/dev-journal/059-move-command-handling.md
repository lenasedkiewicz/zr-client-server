---
id: 059
title: Move command handling out of server.py
commit: "refactor: move command handling out of server.py"
step: 23 — split long files for readability
date: 2026-12-15
tags: [python, refactoring, separation-of-concerns, composition, dependency-injection, logging, unittest-mock]
---

# Move command handling out of server.py

## What we did

`server.py` (569 lines) had one class doing two jobs: running connections and deciding what
each command does. The second job is now `CommandHandler` in `commands.py` (`commands.py:36`):
the access levels, the command table, `may_run` (`commands.py:91`), every `cmd_*` method and
`handle_request` (`commands.py:213`). `Server` (`server.py:66`) keeps the socket, TLS, the
read and reply loop, and start-up. `server.py` is now 353 lines and `commands.py` about 255.

`Server` creates the handler (`server.py:84`) and passes it each decoded request
(`server.py:150`). The methods moved verbatim, and clients see no difference. Two
connections between the halves needed a decision:

- **`stop`.** `cmd_stop` used to set `self.running = False`, which belongs to the server. The
  handler now gets a function, `stop=self.stop` (`server.py:241`), instead of the whole
  `Server`. It can end the server without knowing that sockets exist.
- **The logger.** `commands.py` logs to `server.commands` (`commands.py:26`), not to
  `commands`. Records travel up the dotted name, so anything listening to `server` still gets
  them. With a separate name, `test_logs_never_contain_passwords` would have stayed green
  while no longer seeing anything the command code logs.

**How it was checked:**
- The same 292 tests ran with the same results. Eight test lines and one docstring changed, all
  of them names of things that moved, and no assertion's meaning changed.
- The sorted lines of the old file were compared with those of the two new ones. Only the
  new class's wiring, imports and docstrings differ.
- Two deliberate mistakes were tried in a scratch copy. With `stop` not wired, 2 tests fail.
  With the logger named `commands`, 7 tests fail.
- The real `python server.py` was started in the scratch copy: login, `uptime`, a refused
  `stop`, a failed save (with its warning in the log) and `stop`, with exit code 0. The tests
  import `server`, so they never cover it running as a script.

## How it fits

- **Plan:** task 23.2 of Step 23. The next batch (reading messages) adds its commands in
  `commands.py` without touching the network code.
- **Practice:** this is *Extract Class*, for *separation of concerns*. Each file now has one
  reason to change: a new command, or a change in how connections work.
  - **Composition, not a mixin.** A mixin would also shorten the file, but both halves would
    still share one `self`, and nothing would stop a command from touching the socket. With
    composition, the constructor lists everything the commands need.
  - **The cost** is one more hop: to follow a request you open two files. In a server with
    three commands, that wouldn't be worth it.
  - **Why not stop at 150 lines?** Both files are longer, but each does one job. Cutting the
    handlers into smaller files would scatter one command table.

## Commands used
- `git status -sb`, `cat -n server.py`: check the branch, read the file with line numbers.
- `grep -rnoE "server\.(users|messages|…)\b|mock\.patch…" tests/*.py | sed -E '…' | sort | uniq -c`:
  how the tests reach into `server.py`.
- `python - <<'EOF' … EOF`: check that `assertLogs("server")` captures `server.commands`
  but not `commands`; later, the doc edits.
- `python -m unittest discover tests -v > "$S/before2.txt" 2>&1` (and `after2.txt`): the test
  lists, compared with `diff`.
- `cp server.py "$S/server.py.orig"`: keep the old file for the line comparison.
- `python "$S/split_server.py" .`: the move, by line ranges.
- `python "$S/check_names.py" commands.py server.py …`: unused imports and undefined names.
- `git diff -U0 tests | grep "^[+-]"`: only the changed test lines.
- `diff <(tr -d '\r' < "$S/server.py.orig" | sort) <(cat server.py commands.py | tr -d '\r' | sort)`:
  which lines were added or lost. Without `tr -d '\r'`, every line differed (CRLF against LF).
- `mkdir -p "$W/tests"`, `cp *.py "$W/"`, `cp -r tests/*.py tests/certs "$W/tests/"`: a scratch
  copy for the mutants and the real run.
- `sed -i 's/stop=self.stop, clock/stop=lambda: None, clock/' server.py` and
  `sed -i 's/getLogger("server.commands")/getLogger("commands")/' commands.py`: the two mutants.
- `timeout 200 bash -c "$(declare -f fails); fails"`: run the tests with a limit, because a
  server that can't stop might hang them.
- `sed -i -E 's/^PORT = .*/PORT = 50917/' config.py`, `python smoke.py`: the real server on
  another port, driven by a small client.
- `git diff --numstat`: check that the doc edits changed only the intended lines.

## Read more
- [Extract Class](https://refactoring.guru/extract-class), Refactoring Guru · the refactoring used here: one class doing the work of two.
- [Presentation Domain Data Layering](https://martinfowler.com/bliki/PresentationDomainDataLayering.html), martinfowler.com · why layers help: you can think about one at a time.
- [Composition over inheritance](https://en.wikipedia.org/wiki/Composition_over_inheritance), Wikipedia · a class that holds another object, compared with inheritance and mixins.
- [Logging guide](https://docs.python.org/3/howto/logging.html), Python docs · dotted logger names, and how records reach the handlers of parent loggers.
- [unittest.mock: where to patch](https://docs.python.org/3/library/unittest.mock.html#where-to-patch), Python docs · why one test now patches `commands.MAX_LISTED_USERS`.
- [The SOLID Principles Explained in Plain English](https://www.freecodecamp.org/news/solid-principles-explained-in-plain-english/), freeCodeCamp · single responsibility: one reason to change.

## Quiz

### Revise
1. Which file do you open to change the idle timeout's behaviour, and which to add a command?
   <details><summary>Answer</summary>

   `server.py` for the idle timeout, because it is about the connection. `commands.py` for
   a new command: one `cmd_*` method and one line in the table.
   </details>
2. `logging.getLogger("server.commands").warning("x")` runs inside `assertLogs("server")`. Is
   it captured? What about `logging.getLogger("commands")`?
   <details><summary>Answer</summary>

   The first is captured: `server.commands` is a child of `server`, and records propagate up
   to the parent's handlers. The second isn't: `commands` and `server` are unrelated names.
   </details>
3. A test patches `server.MAX_LISTED_USERS` to 2. Why can't that work after the move?
   a) the constant was renamed  b) `cmd_users` looks the name up in `commands`  c) constants can't be patched  d) the limit is read only once
   <details><summary>Answer</summary>

   b. `from config import MAX_LISTED_USERS` gives each module its own name, and you patch
   the one the code looks up. Here the old patch fails loudly, because `server` no longer
   has that name.
   </details>
4. What does the client see, and what does the server do, if `Server` passes
   `stop=lambda: None`?
   <details><summary>Answer</summary>

   The client gets `"Server stopping"`, but `running` stays `True`, so the server keeps
   serving. `test_stop` catches it by waiting for the server thread to end.
   </details>
5. Why does `commands.py` not import `server.py`?
   <details><summary>Answer</summary>

   It doesn't need to: everything it uses is passed to its constructor. `server.py` imports
   `commands.py`, so an import back would also be circular.
   </details>

### Defend the decision
1. "Why pass a `stop` function instead of the `Server` object?"
   <details><summary>Model answer</summary>

   The handler needs one action, so it gets one action. With the whole `Server` it could
   reach the socket or the TLS context, the two classes would depend on each other, and a
   test would need a server to build a handler. If it needed many server operations, passing
   an object with a small, clear interface would be better than five separate functions.
   </details>
2. "Why a second class and not a mixin, or plain functions?"
   <details><summary>Model answer</summary>

   A mixin splits the text but not the responsibilities: both halves share one `self`. Plain
   functions would each need the stores, the throttle and the clock as arguments. A class
   holds those once and keeps the command table next to the methods it lists.
   </details>
3. "The tests passed before and after. Why also start the real server?"
   <details><summary>Model answer</summary>

   The tests import `server` as a module. Run as a script its name is `__main__`, which also
   changes its logger's name, and only then is logging configured. The run showed that the
   warning from `commands.py` still reaches the log. A shared `server` logger for both
   modules would also work, but the child name tells you which half logged something.
   </details>
