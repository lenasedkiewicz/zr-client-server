---
id: 047
title: Drop record checks that loading already guarantees
commit: "refactor: drop record checks that loading already guarantees"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-08
tags: [refactoring, dead-code, validation, trust-boundary, unittest]
---

# Drop record checks that loading already guarantees

## What we did

Since entry 043, `UserStore._load` refuses a `users.json` in which any account record isn't an
object (`users.py:99`). The only other code that adds a record, `create_user`, always adds a
dict. But older code still checked `isinstance(record, dict)` in five places, against
something that can no longer happen:

- `mark_superadmin`, `list_accounts` and `report_marked_superadmin` (`admin_setup.py:68`): the
  check could never be false, so it's gone.
- `role_of` (`users.py:209`) and `is_protected` (`users.py:219`): the check did one real job,
  catching the `None` of an unknown username. It now says so: `is None`, `is not None`.

The test for a record that isn't an object in `users` went too. It could only reach that case
by putting bad data into the store by hand. The real case, such a record in the file, is still
tested in `tests/test_users.py`. Two docstrings that described impossible values were fixed,
and two overlong lines from entry 045 were wrapped.

## How it fits
- **Plan:** Step 20, finding 7, the last of the second pre-review. Next is the batch 1 PR.
- **Practice:**
  - **Check once at the boundary, then trust it.** "Parse, don't validate" calls the opposite
    *shotgun parsing*: checks spread through the code that processes the data.
  - **A check that can't fail misleads.** The next reader assumes it's there for a reason and
    copies it into the next function.
  - **A precise check documents itself.** `is not None` says "the account may not exist".
    `isinstance(record, dict)` said "the data may be broken", which wasn't true.
  - **Refactoring keeps the observable behaviour.** A test may go only if what it tests can no
    longer happen. A test that is merely in the way is a warning sign.
  - **When you'd choose differently:** if other code could put unchecked records into the
    store (a plugin, a second loader), the checks would be real defence.

## Commands used
- `grep -n "isinstance(record, dict)" *.py`: find every check, before and after
  ([grep](../commands.md#grep-search-text))
- `awk 'length>101 {print FILENAME":"FNR}' tests/test_users.py`: find overlong lines. The limit
  is 101 because a CRLF file's lines end in an extra `\r`
  ([awk](../commands.md#awk-print-lines-between-two-patterns))
- `python <scratchpad>/edit_dead.py`: the edits as exact replacements
- `python -m unittest discover tests 2>&1 | tail -3`: the whole suite, 209 tests OK (1 skipped),
  one fewer than before

## Read more
- [How Toyota changed the way we approach code](https://www.freecodecamp.org/news/how-toyota-changed-the-way-we-approach-code-f5ea78df025c/):
  freeCodeCamp · beginner level: "If you come across dead code, remove it. Now."
- [Dead Code](https://refactoring.guru/smells/dead-code): Refactoring Guru · what it is, and
  the payoff of deleting it: "Reduced code size", "Simpler support"
- [Parse, don't validate](https://lexi-lambda.github.io/blog/2019/11/05/parse-don-t-validate/):
  Alexis King · checking belongs "at the boundary of your system, before any of the data is
  acted upon"
- [Definition Of Refactoring](https://martinfowler.com/bliki/DefinitionOfRefactoring.html):
  Martin Fowler · a change "to make it easier to understand and cheaper to modify without
  changing its observable behavior"

## Quiz

### Revise
1. Why could `isinstance(record, dict)` never be false in `list_accounts`?
   <details><summary>Answer</summary>

   Records enter the store in two ways. `_load` refuses the whole file if one isn't an object,
   and `create_user` always adds a dict. So every record in `self.users` is a dict.
   </details>

2. Why does `is_protected` still need a check on `record`?
   <details><summary>Answer</summary>

   `self.users.get(username)` returns `None` for an unknown username, and `None.get("role")`
   would raise `AttributeError`.
   </details>

3. Which of these is a refactoring?
   - a) making `users` sort accounts by name
   - b) replacing a check that is always true with nothing
   - c) fixing a crash at login
   - d) adding a `promote` command
   <details><summary>Answer</summary>

   b. Nobody using the program can see a difference. The others change what it does.
   </details>

4. What is shotgun parsing?
   <details><summary>Answer</summary>

   Input checks scattered through the code that uses the data, instead of done once where the
   data comes in. One forgotten check is a bug, and nobody can say which data is already safe.
   </details>

### Defend the decision
1. You deleted a passing test. How do you justify that in a review?
   <details><summary>Model answer</summary>

   It tested a state the program can't reach: it had to put a string into the store by hand.
   The case it stood for, a bad record in `users.json`, is still tested where it is now
   handled, at load time. Keeping it would force us to keep dead code just to make it pass.
   </details>

2. Isn't more checking always safer ("defence in depth")?
   <details><summary>Model answer</summary>

   Defence in depth means layers that cover different failures, as in entry 045: code that
   deletes a file, and an ignore rule for when the code can't run. These checks repeated the
   same test on the same data. They were worse than nothing in one way: `list_accounts` would
   have silently hidden a broken account, where loading reports it by name.
   </details>
