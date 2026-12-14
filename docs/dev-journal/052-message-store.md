---
id: 052
title: Store private messages in their own file
commit: "feat: store private messages in their own file"
step: 19 — user management, roles and private messages
date: 2026-12-10
tags: [json, validation, trust-boundary, separation-of-concerns, fail-fast, file-permissions, unittest-mock]
---

# Store private messages in their own file

## What we did

This commit adds the store that private messages will live in. No command uses it yet:
`send` comes in task 3.2 and `inbox` in 3.3. Task 3.1 was split in two. This half is the
store and its file. The next half makes `remove` delete a removed user's messages and
cleans up inboxes left behind by a crash.

- **`messages.py` (new).** `MessageStore` (`messages.py:30`) keeps `self.inboxes`, a dict
  from username to inbox. Each inbox has `next_number`, an `unread` list and a `read`
  list, in the shape plan 002 describes. `_save` (`messages.py:98`) is one call to the
  shared `write_json_atomic` from the previous commit, with `MESSAGES_FILE_MODE`.
- **Loading checks everything once** (`messages.py:35`). A missing file is an empty store.
  An unreadable file, JSON that doesn't parse (including nesting so deep that `json.load`
  raises `RecursionError`), or an inbox of the wrong shape raises `MessagesFileError`. The
  error names the file and the bad inbox. `_is_valid_inbox` (`messages.py:76`) wants
  exactly three fields and a whole `next_number` of 1 or more (`True` is refused, though
  `bool` is an `int`). Every message must be flat, with string `from`, `sent` and `text`.
  Each read message needs a whole `number` from 1 to below `next_number`, different from
  the others. That last rule protects a promise from the plan: a number is never reused. A
  hand-edited file with `number: 3` and `next_number: 3` would make the next `read` hand
  out 3 a second time.
- **Start-up.** `server.main()` loads the store in its own `try` block, after `users.json`
  and before binding the port (`server.py:474`). A broken file prints the error plus
  `BROKEN_MESSAGES_HINT` and exits with 1. `run.py` loads it too (`run.py:183`), **before
  the admin prompt**, and exits with 2. Otherwise the error would appear in the server's
  new window, which closes before anyone can read it, and on a first start the user would
  type an admin password before hearing that the start is doomed. `Server(messages=...)`
  takes the store the way it takes `users` (`server.py:91`).
- **Config and git.** `MESSAGES_FILE` and `MESSAGES_FILE_MODE` (`config.py:38`). The
  mode's value is `USERS_FILE_MODE`, but it has its own name, so `messages.py` doesn't
  borrow a constant named after another file. `.gitignore` covers `messages.json*`, so the
  `.tmp` of a killed save is ignored too.
- **Tests.** `tests/test_messages.py`: a missing file, a valid file, a save and reload with
  Polish letters, 21 broken-file cases as subtests, and a folder in place of the file.
  `tests/test_server.py` and `tests/test_run.py` each get a broken-file start-up test, and
  their helpers now patch `MessageStore` too, so no test reads a real `messages.json`. The
  suite went from 251 to 258 tests.

## How it fits

- **Plan:** Step 19, batch 3, task 3.1, first half (`docs/plans/002-users-roles-messages.md`).
  Next comes 3.1b: `remove` deletes all data kept under the name, and the start-up drops
  inboxes whose owner no longer exists. Then `send` (3.2).
- **Practice:**
  - **Separate stores for separate data.** Messages change often and accounts rarely.
    Keeping them in their own file means a bug in messaging can't corrupt the password
    hashes, and each file has one owner. The cost shows up in the next commit: `remove`
    must change two files, and nothing makes the two writes atomic together. A database
    (`sqlite3` is in the standard library) would give a transaction that covers both. For a
    one-client server with tiny files, two JSON files plus a clean-up at start are simpler.
  - **Validate once, at the trust boundary.** A file this program wrote is still input when
    it's read back: a hand edit, an older version or a bad disk can change it. Checking the
    shape at load time means every later reader (`send`, `read`, `delete`) can index
    `inbox["unread"]` without defending itself. It also turns a bad file into one clear
    error at start-up instead of a `KeyError` in the middle of someone's request.
  - **Fail fast, and fail where the user is looking.** The launcher repeats the server's
    check so the error is printed in the terminal the user typed into.
  - **When not to:** a very large file is costly to check in full at every start, and a
    store shared by many processes can change after the check. Then you check each record
    as you read it, or let a database enforce the schema.

## Commands used

- `git log --oneline -15`, `git log master..HEAD --oneline`, `git branch -a`,
  `git show --stat HEAD`: find where the branch stood and what the last commit covered.
- `cat`, `sed -n`, `grep -n`, `ls`, `tail`: read the plan, the stores and the tests.
- `python - <<'EOF' … EOF`: scripted, exact text replacements in several files at once,
  with an `assert` that each target occurs once
  (see [heredoc](../commands.md#heredoc-multi-line-input-to-a-command)).
- `python -m unittest tests.test_messages`: watch the new tests fail (no `messages`
  module yet), then pass.
- `python -m unittest discover tests`: the whole suite, 258 tests, OK.
- `for k in "sed -n" "--stat" …; do printf '%s: ' "$k"; grep -c -- "$k" docs/commands.md; done`:
  count which commands `docs/commands.md` already explains. `--` stops `grep` from reading
  a pattern such as `--stat` as an option.
- `git status --short`, `git diff --stat`: check what the commit holds.

## Read more

- [json — JSON encoder and decoder](https://docs.python.org/3/library/json.html) — Python
  docs · `json.load`, and `JSONDecodeError` as a "Subclass of ValueError", which is why one
  `except ValueError` catches it
- [Built-in Exceptions](https://docs.python.org/3/library/exceptions.html) — Python docs ·
  `RecursionError` "is derived from RuntimeError", not `ValueError`, so deep JSON needs its
  own clause
- [Python Read JSON File – How to Load JSON from a File and Parse Dumps](https://www.freecodecamp.org/news/python-read-json-file-how-to-load-json-from-a-file-and-parse-dumps/)
  — freeCodeCamp · beginner walk-through of `open` + `json.load`, the pattern `_load` starts from
- [Input Validation Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html)
  — OWASP · syntactic vs semantic validation (our types vs our "unique number below
  `next_number`"), and validating "stored records when it crosses a trust boundary"
- [Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/)
  — Alexis King · deeper: do the checks "up-front, right on the boundary", so the rest of
  the program can rely on them
- [sqlite3 — DB-API 2.0 interface for SQLite databases](https://docs.python.org/3/library/sqlite3.html)
  — Python docs · the stdlib alternative to two JSON files: one database with transactions
- See also: [journal 051](051-shared-atomic-write.md) (the atomic write `_save` uses) and
  [journal 050](050-remove-a-user.md) (why a removed name must take its data with it)

## Quiz

### Revise
1. What does `MessageStore("missing.json").inboxes` return when the file doesn't exist,
   and why isn't that an error?
   <details><summary>Answer</summary>

   `{}`. A missing file is the normal state before anyone has received a message, so
   `_load` catches `FileNotFoundError` and returns an empty store. Only a file that exists
   but can't be used is an error.
   </details>
2. Which of these does `_load` refuse? a) `{"next_number": 1, "unread": [], "read": []}`
   b) `{"next_number": True, "unread": [], "read": []}` c) a read message with
   `"number": 2` and `"next_number": 3` d) two read messages with `"number": 1`
   <details><summary>Answer</summary>

   b and d. `True` is a `bool`, which is a subclass of `int`, so the check uses
   `type(...) is not int`. Duplicate numbers break "a number points at one message". a is
   an empty inbox, and c is fine because 2 is below 3.
   </details>
3. Why does `_load` catch `RecursionError` next to `ValueError`?
   <details><summary>Answer</summary>

   JSON nested deeply enough makes `json.load` exceed the recursion limit. That raises
   `RecursionError`, a `RuntimeError`, which an `except ValueError` would not catch, so a
   crafted file would end in a traceback instead of a clear message.
   </details>
4. Spot the problem: a test does `Server(port=0, users=users, tls_context=ctx)` without
   `messages=`. What file does the server read, and when could that hurt?
   <details><summary>Answer</summary>

   It builds `MessageStore()` with the default `messages.json` in the current directory,
   i.e. the developer's real file. A broken one there would fail unrelated tests, and a
   test that saves would write to it. Tests that touch messages pass a store with a
   temporary path, as they do for `users`.
   </details>
5. Why does `.gitignore` say `messages.json*` and not `messages.json`?
   <details><summary>Answer</summary>

   The atomic write creates `messages.json.tmp` first. A process killed mid-save can't
   delete it, and it holds the same private texts, so the pattern covers it (and any
   `.bak` copy an operator makes).
   </details>

### Defend the decision
1. Why keep messages in a separate file instead of adding them to each record in
   `users.json`?
   <details><summary>Model answer</summary>

   Every message save would rewrite the file with every password hash, so a messaging bug,
   or a crash mid-write, could damage accounts. Separate files keep failures contained, and
   the users file stays as rarely written as before. The trade-off is that removing a user
   now touches two files with no transaction across them, so a crash in between needs a
   clean-up at start-up (the next commit). With more data or more writers I'd move both to
   `sqlite3` and get that transaction from the database.
   </details>
2. The server checks `messages.json` at start-up. Why does `run.py` check it too, and why
   before the admin prompt?
   <details><summary>Model answer</summary>

   `run.py` starts the server in a new window that closes when the server exits, so its
   error would vanish before anyone read it. Checking in the launcher prints it where the
   user is looking, with the launcher's exit code 2. Before the admin prompt, because on a
   first start the user would otherwise choose and type an admin password, only to have
   the start refused right after. The cost is reading the file twice, which is negligible.
   </details>
3. Why validate the whole file at start-up rather than each inbox when a command uses it?
   <details><summary>Model answer</summary>

   One check at the boundary lets every command trust the data. Without it, each handler
   would need its own defensive code, and a bad file would surface as a `KeyError` in
   someone's request, long after the cause. Failing at start-up names the file and the
   inbox while the operator is present. I'd check lazily only if the file were too large
   to validate at every start, or if other processes could change it while we run.
   </details>
