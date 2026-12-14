---
id: 043
title: Refuse to start with a broken users file
commit: "fix: refuse to start with a broken users file"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-02
tags: [validation, trust-boundary, json, error-handling, start-up, fail-fast, unittest]
---

# Refuse to start with a broken users file

## What we did

`UserStore._load` trusted `users.json`. It handled a missing file and nothing else. A probe
ran five damaged files through start-up and a login:

| File | Before |
|---|---|
| `{"bob": "oops"}` | `AttributeError` in `has_admin`, a start-up traceback |
| `{"bob": ` | `JSONDecodeError` traceback |
| bytes that aren't UTF-8 | `UnicodeDecodeError` traceback |
| `[]` | `AttributeError` traceback |
| an account without `hash` | starts, then a `KeyError` at that user's `login`, which stops the server |

Reading the code showed a sixth problem. An unreadable file (an `OSError`) was raised
inside `Server()`, and `main()` reported it as "Could not listen on 127.0.0.1:65432".

`_load` (`users.py:60`) now checks the file once, at load time. It raises
`UsersFileError` (`users.py:46`), chained to the original error, for each of these cases:
- the file can't be read;
- it isn't UTF-8 JSON (`JSONDecodeError` and `UnicodeDecodeError` are both `ValueError`s);
- it isn't an object;
- a record fails `_is_valid_record` (`users.py:88`): it needs hex strings `salt` and `hash`
  and a whole `iterations` of at least 1.

The check uses `type(iterations) is not int` (`users.py:98`), because `bool` is a subclass
of `int` and `true` would otherwise pass as 1. `role` and `protected` aren't checked: odd
values grant nothing, and admins see them as stored.

`server.main` builds the store in its own `try` before binding (`server.py:431`), so the
port's error handling no longer catches a file error. Both entry points print the error,
which names the file and the first bad account, and then `BROKEN_FILE_HINT`
(`admin_setup.py:17`). The server exits with 1, the launcher with 2. The real
`server.py` with `{"bob": "oops"}` printed both lines, exited with 1, and wrote nothing to
stderr. Your real `users.json` still loads. Concept 005's "Area 6", which described
exactly this, now says it is fixed.

## How it fits
- **Plan:** the last finding of Step 20. Batch 1 is now ready for its PR. Plan 002 Task 3.1
  builds `messages.json` the same way: checked on load, one error class, one message.
- **Practice:**
  - **A file you wrote is still input when you read it back.** OWASP: "Validate data from
    … stored records when it crosses a trust boundary". Hand edits, bugs and bad disks all
    happen.
  - **Check once, at the boundary.** As "Parse, don't validate" puts it, "once those checks
    have been performed, they never need to be checked again". Every later reader
    (`verify_password`, `has_admin`, `users`) can trust a record.
  - **Fail at start-up, with the data's name in the message.** "account 'bob' is not a valid
    record" is something an operator can fix. "'str' object has no attribute 'get'" isn't.
  - **Separate `try` blocks for separate causes.** One `except OSError` around "load the
    file and bind the port" can't tell the two apart.
  - **When you'd choose differently:** with a larger schema, JSON Schema or a dataclass with
    a `from_dict`. With a version field, a migration step on load.

## Commands used
- `python <scratchpad>/probe_broken_users.py`: five damaged files through `UserStore`,
  `ensure_admin` and `verify_password`, before and after the fix
- `python <scratchpad>/edit_tests_broken.py .`, `…/edit_code_broken.py .`,
  `…/edit_docs_broken.py .`: the edits as exact replacements. An inline heredoc version
  failed, because the shell changed `\\` before Python saw it, so the scripts live in files
- `python -m unittest discover tests 2>&1 | grep -E "^(FAIL|ERROR):|^Ran|^FAILED|^OK" | sort | uniq -c`:
  with only an empty `UsersFileError` class in place, 8 failures and 6 errors, one per
  table row and entry point. Then 200 OK
- `python -c "from users import UserStore; …"`: check that the real `users.json` still
  loads, printing only a count ([python -c](../commands.md#python--c-run-a-one-line-program))
- `python <scratchpad>/probe_main_broken.py`: the real `server.py` as a subprocess with a
  broken file: exit 1, two lines, empty stderr
- `git grep -n -E "_load|invalid one|not valid JSON|broken file|KeyError" -- '*.md' ':!docs/dev-journal'`:
  find docs that described the old behaviour (concept 005, Area 6)
  ([git grep](../commands.md#git-grep-search-tracked-files))

## Read more
- [Input Validation Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Input_Validation_Cheat_Sheet.html):
  OWASP · "Validate data from internal APIs, partner feeds, queues, and stored records when
  it crosses a trust boundary"
- [Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/):
  Alexis King · checks belong "right on the boundary between a program and the outside
  world". The article is about types in Haskell, but the idea carries over
- [Python Read JSON File](https://www.freecodecamp.org/news/python-read-json-file-how-to-load-json-from-a-file-and-parse-dumps/):
  freeCodeCamp · beginner level: `json.load(file)` "creates and returns a new Python
  dictionary". That's true only when the file holds an object, which is why we check
- [json.JSONDecodeError](https://docs.python.org/3/library/json.html#json.JSONDecodeError):
  Python docs · "Subclass of ValueError", so one `except ValueError` covers it and a
  `UnicodeDecodeError`
- [bool](https://docs.python.org/3/library/functions.html#bool): Python docs · "The bool
  class is a subclass of int", hence `type(x) is int` rather than `isinstance`

## Quiz

### Revise
1. Why does `_is_valid_record` use `type(iterations) is not int` instead of
   `not isinstance(iterations, int)`?
   <details><summary>Answer</summary>

   `bool` is a subclass of `int`, so `isinstance(True, int)` is true and `"iterations":
   true` would pass as 1. `type(x) is int` accepts only a real integer.
   </details>

2. Which exceptions does `except ValueError` in `_load` catch, and why is that enough?
   <details><summary>Answer</summary>

   `json.JSONDecodeError` (bad JSON) and `UnicodeDecodeError` (bytes that aren't UTF-8,
   raised while the text file is read). Both are subclasses of `ValueError`.
   </details>

3. Why does `server.main` load the store in its own `try`, before `Server()`?
   <details><summary>Answer</summary>

   An unreadable file raises an `OSError`, and binding the port raises `OSError` too. In
   one `try`, the file problem was reported as "Could not listen on …". Separate blocks
   give each cause its own message. Loading first also means a broken file is reported
   before the port is taken.
   </details>

4. A record has `"role": "superadmin"`. Does the server start?
   <details><summary>Answer</summary>

   Yes. `role` isn't checked on load, because an unknown role grants nothing: access
   compares with `ROLE_ADMIN`. `users` shows the value to the admin as stored, so it can be
   fixed.
   </details>

5. What did the `KeyError` row of the probe do before the fix, and why was it the worst?
   <details><summary>Answer</summary>

   The server started normally, then crashed at the first `login` of that account. The
   `KeyError` isn't a `ValueError`, so it escaped `handle_request` and stopped the server.
   It was the worst because it failed late, far from the cause, and could be triggered by
   anyone who knew the username.
   </details>

### Defend the decision
1. Why validate the whole file at start-up instead of handling bad records where they're
   used?
   <details><summary>Model answer</summary>

   Checking where records are used needs a check in every reader (`verify_password`,
   `has_admin`, `list_accounts`, and every batch 2 command), and one forgotten check is a
   crash. Checking once at load gives every reader a guarantee. The cost is that one bad
   record stops the whole server. For a single local users file, a loud start-up error the
   operator fixes in a minute is better than a server that runs with damaged data.
   </details>

2. Why not skip a bad record and start anyway?
   <details><summary>Model answer</summary>

   A skipped record is an account that silently disappeared. The next save would write the
   file without it, so the data would really be lost. Skipping only makes sense when the
   data can be rebuilt. Here the operator should look at the file first.
   </details>

3. Why is the hint "move it away to start with no accounts" safe to give?
   <details><summary>Model answer</summary>

   Moving keeps the file, so nothing is lost, and the server then asks for a new admin at
   the terminal, the same trusted path as a first start. Deleting it would be the
   dangerous version of the same advice.
   </details>
