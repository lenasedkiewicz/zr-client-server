---
id: 046
title: Reject a password that can't be encoded with a clear message
commit: "fix: reject a password that can't be encoded with a clear message"
step: 20 — fixes from the batch 1 pre-review
date: 2026-12-08
tags: [unicode, encoding, exceptions, error-messages, authentication, unittest, test-first]
---

# Reject a password that can't be encoded with a clear message

## What we did

Passwords are encoded as UTF-8 before hashing. A Python string can hold half of a UTF-16 pair
(a *lone surrogate*, code points U+D800 to U+DFFF), which UTF-8 can't encode, so `encode`
raised `UnicodeEncodeError`. That is a subclass of `ValueError`, and both the server and the
admin prompt show a `ValueError`'s message as it is. People saw
`'utf-8' codec can't encode character…: surrogates not allowed`.

Such a string has two ways in:
- **Over the network:** JSON may contain the escape of a lone surrogate, and Python's `json`
  module accepts it.
- **At the admin prompt on Windows:** `getpass` reads UTF-16 units one by one, so an emoji
  becomes two surrogates (checked by simulating the key presses). The ordinary client isn't
  affected, because `json` joins a pair into one character on the way to the server.

`UserStore._is_encodable` (`users.py:149`) now checks before hashing:
- **`create_user`** (`users.py:178`) raises "Password contains a character that can't be
  used", for a taken name and a free one alike.
- **`verify_password`** (`users.py:266`) treats it as a wrong password. It still hashes
  something, so the time taken doesn't reveal which usernames exist. Before, the exception
  also skipped the lockout counter. Now the failed login counts.

Three of the four new tests failed first. The fourth checks that Polish letters and emoji
still work as passwords, so the check can't become too strict.

**A mistake worth remembering:** a script that edited `tests/test_server.py` hit this very
error. It opened the file with `"w"`, which empties it at once, and then failed to encode the
text. `git restore` brought the file back. It is the reason `_save` writes to a temporary
file first (entry 045).

## How it fits
- **Plan:** Step 20, finding 4 of the second pre-review. Only the clean-ups (5–7) are left
  before the batch 1 PR.
- **Practice:**
  - **An `except` catches subclasses you weren't thinking of.** `except ValueError` was meant
    for messages we wrote. Python's own errors share the class.
  - **An error message has an audience.** CWE-209: messages should hold only details "useful
    to the intended audience". "surrogates not allowed" helps a developer, not a person
    choosing a password.
  - **Every failed login takes the same path.** An early exception skipped two things at
    once: the generic reply and the counter.
  - **When you'd choose differently:** with more commands, our own exception class for "safe
    to show", so nothing else can leak. Any other `ValueError` would then stop the server, so
    that needs a catch-all around each request first.

## Commands used
- `python - <<'EOF'`: simulate `getpass` reading an emoji on Windows, with `msvcrt.getwch`
  mocked ([python -](../commands.md#python---run-a-script-from-stdin))
- `python <scratchpad>/edit_tests46.py`: the edit script that emptied `tests/test_server.py`
- `wc -c tests/test_server.py`: confirm the damage, 0 bytes
  ([wc](../commands.md#wc--l-count-lines))
- `git restore tests/test_server.py`: ⚠️ bring back the committed version
  ([git restore](../commands.md#git-restore-discard-changes-to-a-file))
- `python -m unittest tests.test_server.HandleRequestTest tests.test_admin_setup 2>&1 | grep -E "^(FAIL|ERROR|OK|Ran|FAILED)|Error:"`:
  watch the new tests fail. The first run showed that an editing tool had turned the emoji's
  two halves into a real emoji, so the admin test failed for the wrong reason
- `python -m unittest discover tests 2>&1 | tail -4`: the whole suite, 210 tests OK (1 skipped)
- `python <scratchpad>/probe/probe.py`: the pre-review's trigger again. Clear replies, and
  both logins counted

## Read more
- [A Beginner-Friendly Guide to Unicode in Python](https://www.freecodecamp.org/news/a-beginner-friendly-guide-to-unicode-d6d45a903515/):
  freeCodeCamp · beginner level: code points "require a character encoding to convert them
  into … bytes"
- [Unicode HOWTO](https://docs.python.org/3/howto/unicode.html): Python docs · what an encoding
  is, and what `encode` does with a character it can't handle
- [String: UTF-16 characters](https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/String):
  MDN · JavaScript, but the clearest short account of surrogate pairs: "Lone surrogates do
  not represent any Unicode character"
- [UnicodeError](https://docs.python.org/3/library/exceptions.html#UnicodeError): Python docs ·
  "It is a subclass of ValueError", the whole cause of this bug
- [CWE-209: Generation of Error Message Containing Sensitive Information](https://cwe.mitre.org/data/definitions/209.html):
  MITRE · who an error message is for, and what happens when that is forgotten

## Quiz

### Revise
1. Why did `except ValueError` in `handle_request` catch a `UnicodeEncodeError`?
   <details><summary>Answer</summary>

   `UnicodeEncodeError` is a subclass of `UnicodeError`, which is a subclass of `ValueError`.
   An `except` clause catches the named class and all its subclasses.
   </details>

2. Which of these can be a password after this commit?
   - a) eight Polish letters
   - b) eight emoji sent by the ordinary client
   - c) eight letters and one lone surrogate
   - d) seven ASCII letters
   <details><summary>Answer</summary>

   a and b. UTF-8 can encode every real character. c has a code point that isn't a character,
   and d is too short.
   </details>

3. What is a lone surrogate?
   <details><summary>Answer</summary>

   UTF-16 stores characters above U+FFFF, such as emoji, as two units called a surrogate
   pair. A lone surrogate is one half without the other. It represents no character, so
   UTF-8 refuses to encode it, although a Python string can hold it.
   </details>

4. `verify_password` already knows that an unencodable password is wrong. Why does it hash an
   empty string anyway?
   <details><summary>Answer</summary>

   So that every failed login does the same slow work. A quick "no" for some requests would
   make response times differ, and timing differences are how usernames leak.
   </details>

5. Spot the danger: `open(path, "w", encoding="utf-8").write(text)`
   <details><summary>Answer</summary>

   `"w"` empties the file before anything is written. If `write` then fails (an encoding
   error, a full disk), the old content is gone. Write to a temporary file and swap it in
   with `os.replace`.
   </details>

### Defend the decision
1. Why check the password up front instead of catching `UnicodeEncodeError` in
   `handle_request`?
   <details><summary>Model answer</summary>

   `handle_request` knows only that something failed to encode, not what or why. The store
   knows it's a password, can word the message, and can make a login fail in the normal way:
   the generic reply, the hashing work and the lockout counter. It also fixes the admin
   prompt, which never goes through `handle_request`.
   </details>

2. Why not encode with `errors="replace"`, so that every string works?
   <details><summary>Model answer</summary>

   It would turn every lone surrogate into `?`, so different passwords would get the same
   hash and several would open one account. For passwords, refusing is safer than silently
   changing the input.
   </details>

3. Why refuse an emoji at the Windows admin prompt instead of joining its two halves?
   <details><summary>Model answer</summary>

   Joining is possible (a round trip through UTF-16), and it would make the prompt agree with
   the client. But it is extra code for a rare case, at a prompt used once per installation,
   and a clear message lets the operator choose another password. If users asked for it, the
   join would belong at the prompt, where the problem starts, not in the store.
   </details>
