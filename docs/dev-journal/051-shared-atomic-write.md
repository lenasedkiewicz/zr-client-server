---
id: 051
title: Share the atomic JSON write between stores
commit: "refactor: share the atomic JSON write between stores"
step: 19 — user management, roles and private messages
date: 2026-12-10
tags: [refactoring, dry, rule-of-three, atomic-write, file-permissions, unittest-mock, where-to-patch]
---

# Share the atomic JSON write between stores

## What we did

This is the first half of task 3.1, the first commit on `feat/messages-send`. Private
messages will get their own file, `messages.json`, and a `MessageStore` that saves it the
same way `UserStore` saves `users.json`. So before writing the second store, we moved the
save recipe out of the first one. **Nothing changes in behaviour.** The tests were green
before the move and are green after it.

- **`storage.py` (new).** `write_json_atomic(path, data, mode)` (`storage.py:23`) is the
  old body of `UserStore._save`, now with the path, the data and the file mode as
  parameters. It writes `path + ".tmp"`, created with `os.open(..., mode)` so the file is
  owner-only from its first byte. Then `os.replace` swaps it in. On any failure, Ctrl+C
  included, it deletes the `.tmp`, and an `OSError` becomes `StorageError` with the path in
  its message. `StorageError` moved here too (`storage.py:14`), because both stores raise it.
- **`users.py`.** `_save` is now one line (`users.py:111`):
  `write_json_atomic(self.path, self.users, USERS_FILE_MODE)`. It stays a method because
  tests patch `UserStore._save` to make saves fail. `users.py` imports `StorageError` from
  `storage`, so `from users import StorageError` in `server.py`, `run.py` and the tests
  still works. `contextlib` and `os` are no longer imported there.
- **Tests.** Five failed-save tests patched `users.os.open`, `users.os.remove` and
  `users.json.dump`. After the move, `users` no longer has an `os`, so they had to move. They
  now live in `tests/test_storage.py` and call `write_json_atomic` directly, patching
  `storage.os...`. Two new tests cover the happy path (UTF-8 text survives, no `.tmp` is
  left) and that the mode argument reaches `os.open`. One end-to-end case stays in
  `tests/test_users.py`: a real failed save through `create_user` leaves no `.tmp` and no
  account in memory. That proves the store still goes through the helper. The suite went
  from 248 to 251 tests.

## How it fits

- **Plan:** Step 19, batch 3, task 3.1 (`docs/plans/002-users-roles-messages.md`), which
  says: "Move the atomic write into one shared helper rather than copying it." The next
  commit adds `MessageStore`, which calls the same helper with `messages.json`.
- **Practice:**
  - **DRY and the Rule of Three.** The usual heuristic is to tolerate a second copy and
    extract on the third, because two examples rarely show what really varies. We
    extracted at two. The reason is what the code does: this recipe is a security
    guarantee (no world-readable moment, no leftover file with hashes or messages). Two
    copies of such code drift apart, and the copy that misses a later fix becomes the leak.
    The parameters were also obvious from the start: a path, the data and a mode.
  - **A refactor is its own commit.** "Behaviour unchanged, tests green before and after"
    is easy to review. Mixed into the `MessageStore` commit, the move would hide among
    new code.
  - **Mock where the name is looked up.** `mock.patch("users.os.remove")` replaced the
    `os` that `users.py` used. Once the code calls `os.remove` from `storage.py`, the patch
    has to target `storage.os.remove`, or it patches nothing (here it failed loudly,
    because `users.os` no longer exists). Tests that patch internals are coupled to where
    the code lives, so a move like this one breaks them even when behaviour is unchanged.
  - **When not to extract:** when the callers need different guarantees. An append-only
    log would want `O_APPEND` and no temporary file, and forcing it through this helper
    would mean flags that switch the recipe off, which defeats the point.

## Commands used

- `git status --short`, `git branch -a`, `git log --oneline -8`: check the branch state before branching.
- `git log --oneline master..feat/user-management`: list the commits this branch adds over `master`.
- `gh pr list --head feat/user-management --state all`: check whether batch 2 already had a PR (it hadn't).
- `git switch -c feat/messages-send`: create the batch 3 branch from the current one (stacked on batch 2 on purpose).
- `Get-ChildItem -Name`: list the project's top-level files, names only.
- `Get-Content PLAN.md`: read the plan.
- `Select-String -Path <files> -Pattern '<regex>' | ForEach-Object { ... }`: find where `UserStore`, `StorageError` and the save internals are used, and which tests patch them.
- `python -m unittest discover tests 2>&1 | Select-Object -Last 4`: run the suite before the change (248 OK) and after it (251 OK), showing only the summary.

## Read more

- [When to refactor](https://refactoring.guru/refactoring/when) — Refactoring Guru · the Rule of Three, and why we broke it here for security code.
- [Opportunistic Refactoring](https://martinfowler.com/bliki/OpportunisticRefactoring.html) — Martin Fowler · refactoring as small steps inside everyday work, not a separate project.
- [Why You Should Refactor Your Code](https://www.freecodecamp.org/news/why-you-should-refactor-your-code/) — freeCodeCamp · the definition: change the structure, keep the external behaviour.
- [The junior developer's guide to writing super clean and readable code](https://www.freecodecamp.org/news/the-junior-developers-guide-to-writing-super-clean-and-readable-code-cd2568e08aae) — freeCodeCamp · the DRY section: reduce duplication, extracting repeated logic into one function.
- [unittest.mock: where to patch](https://docs.python.org/3/library/unittest.mock.html#where-to-patch) — Python docs · patch the name where the code under test looks it up; why `users.os.remove` became `storage.os.remove`.
- [os.replace](https://docs.python.org/3/library/os.html#os.replace) — Python docs · replaces an existing destination; atomic on POSIX when it succeeds.

## Quiz

### Revise

1. What does "refactoring" promise about the program's behaviour, and how did this commit check that promise?
   <details><summary>Answer</summary>

   That the external behaviour doesn't change, only the structure. The full test suite ran
   green before the move (248) and after it (251). The failed-save tests now call the helper
   directly, and one test still goes through the store.
   </details>

2. State the Rule of Three.
   <details><summary>Answer</summary>

   Write something once; when you write it a second time, notice the duplication but accept
   it; on the third time, extract it. Two cases rarely show which parts really vary, so
   extracting earlier risks the wrong abstraction.
   </details>

3. After the move, a test still does `mock.patch("users.os.remove", side_effect=PermissionError)`. What happens? Choose one:
   a) the patch works as before; b) `AttributeError`, because the `users` module has no `os` any more; c) the patch applies but the code ignores it; d) `ImportError`
   <details><summary>Answer</summary>

   b) `mock.patch` looks up `users.os` to patch its `remove`, and `users.py` no longer
   imports `os`. The fix is to patch where the code now looks the name up:
   `storage.os.remove`.
   </details>

4. Why does `write_json_atomic` create the temporary file with `os.open(..., mode)` instead of `open()` followed by `os.chmod`?
   <details><summary>Answer</summary>

   `open()` creates the file with the default mode (often `0o644`), so between creation and
   `chmod` other local users could read it. Passing the mode to `os.open` makes the file
   owner-only from the start. The umask can only remove bits from it.
   </details>

5. Spot the problem: a helper catches `except Exception:` around the write to delete the `.tmp`, then re-raises.
   <details><summary>Answer</summary>

   Ctrl+C raises `KeyboardInterrupt`, which is a `BaseException` but not an `Exception`, so
   the `.tmp` (full of private data) would stay on disk. The helper uses `except
   BaseException:` and re-raises, so cleanup happens for every way out.
   </details>

### Defend the decision

1. "You extracted after only two copies. Isn't that premature abstraction?"
   <details><summary>Model answer</summary>

   The Rule of Three guards against guessing what varies. Here nothing had to be guessed:
   the two stores differ only in path, data and mode, and the recipe itself must not differ
   at all. It is a security guarantee (owner-only from the first byte, no leftover temp
   file). Two copies of that drift apart, and the copy that misses a fix leaks hashes or
   messages. If the second caller had needed different behaviour, such as appending, I
   would have kept two functions.
   </details>

2. "Why keep `UserStore._save` as a one-line method instead of calling the helper directly everywhere?"
   <details><summary>Model answer</summary>

   It is the store's single save point: `create_user`, `_replace_record` (behind
   `mark_superadmin`, `promote` and `demote`) and `remove` call it and undo their change when
   it raises. Tests patch `UserStore._save` to simulate a failed disk without touching the
   file system. Inlining it would repeat the same three arguments at every call site, and
   mean rewriting those tests, for no gain.
   </details>

3. "Why is `StorageError` in `storage.py` but still importable from `users`?"
   <details><summary>Model answer</summary>

   It belongs to the helper that raises it, and `MessageStore` will raise it too, so neither
   store should own it. `server.py`, `run.py` and the tests import it from `users`, and that
   is still true for a `UserStore` method. Keeping the import working keeps this commit a
   pure move. Callers can switch to `from storage import StorageError` when they touch
   that code anyway.
   </details>

4. "Why a separate refactor commit rather than one 'add message store' commit?"
   <details><summary>Model answer</summary>

   A reviewer can check a pure move by one question: do the same tests still pass? Mixed
   with a new class, the moved lines look like new code and get reviewed twice, or not at
   all. It also bisects cleanly: if something breaks later, `git bisect` tells you whether
   the move or the feature did it.
   </details>
