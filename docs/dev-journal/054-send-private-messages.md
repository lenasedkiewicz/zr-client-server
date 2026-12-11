---
id: 054
title: Send private messages
commit: "feat: send private messages with a 5-message unread inbox"
step: 19 — user management, roles and private messages
date: 2026-12-11
tags: [input-validation, trust-boundary, terminal-injection, unicode, user-enumeration, rollback, mutation-testing]
---

# Send private messages

## What we did

`send <username> <text>` is the first command that uses the message store. Any logged-in user
can write to any account, themselves included.

- **`client.py:35`** splits the line with `split(maxsplit=2)`: command, name, and the rest as
  one text, so double spaces survive. A missing name or text prints a usage line.
- **`MessageStore.check_text`** (`messages.py:119`) wants a string of 1 to 255 *characters*
  (`len`, not bytes, so `ż` counts as one), all printable. `str.isprintable` refuses escape
  codes, line breaks, tabs, direction overrides and half emoji that UTF-8 can't save.
- **`MessageStore.deliver`** (`messages.py:131`) adds the message with its sender and time, or
  returns `False` if 5 are unread. If the save fails, it takes the message back out of memory,
  and a newly made inbox with it.
- **`cmd_send`** (`server.py:263`) checks the text before the recipient, so a text error is the
  same for any name. An unknown name and a full inbox get one reply. The sender comes from the
  session; a `"from"` in the request is ignored. `UserStore.exists` (`users.py:188`) is new:
  `role_of` gives `None` for an old record without a role, which is still an account.
- **Loading** now refuses text and names that aren't printable. It doesn't enforce the two
  limits, because lowering one in `config.py` would then stop the server from starting.
- **The plan was wrong on one point.** It said the shared reply keeps usernames hidden. It does
  for refusals, but "Message sent to bob" confirms that `bob` exists. Senders must be told about
  a full inbox, so the gap stays, and README now records it.
- **Tests.** The suite went from 269 to 286. We also weakened a copy of the code in ten ways
  (limit off by one, no printable check, sender taken from the request, …), and the tests
  caught all ten.

## How it fits

- **Plan:** Step 19, batch 3, task 3.2. Next is `inbox` (3.3).
- **Practice:**
  - **Validate on the server.** The client is only one way to reach the server. Anyone can
    connect with their own program and send any JSON, so client checks are for convenience.
  - **One user's input is another user's output.** This is stored XSS with a terminal in place
    of a browser. We refuse bad text on the way in, so every later reader is safe. A web app
    usually stores the text as it is and escapes it on output, because each output (HTML, SQL,
    a terminal) needs different escaping. We have one output and want plain text.
  - **An allowlist beats a blocklist.** "Only printable characters" covers codes nobody
    thought of. The price is refusing some harmless text: non-breaking spaces and joined emoji.
  - **Look at every reply, not only the errors.** Two equal refusals say nothing if the third
    reply, success, gives the answer.

## Commands used

- `sed -n`, `grep -n`, `awk 'length > 100 {…}'`: read code, tests and docs
- `python - <<'EOF' … EOF`: check `isprintable` on ten characters, and make exact replacements
  ([heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `python -m unittest tests.test_messages tests.test_client tests.test_server > send-red.txt 2>&1`:
  the new tests fail first (26 failures, 22 errors)
- `cp *.py <scratchpad>/mut/`, `cp -r tests <scratchpad>/mut/`, `python mutate.py <scratchpad>/mut`:
  weaken a copy, never the repo, and run the tests against each version
- `python -m unittest discover tests > send-green.txt 2>&1`: 286 tests, OK (1 skipped)

## Read more

- [Client-side form validation](https://developer.mozilla.org/en-US/docs/Learn_web_development/Extensions/Forms/Form_validation)
  — MDN · beginner level: client checks are "too easy to bypass", so the server checks as well
- [Built-in Types](https://docs.python.org/3/library/stdtypes.html#str.isprintable) — Python
  docs · exactly which characters `str.isprintable` accepts, and `maxsplit` under `str.split`
- [CWE-150](https://cwe.mitre.org/data/definitions/150.html) — MITRE · escape and control
  sequences in untrusted text, the weakness `check_text` prevents
- [Cross Site Scripting (XSS)](https://community.owasp.org/attacks/xss) — OWASP · read the part
  on stored attacks and swap the browser for a terminal
- [datetime](https://docs.python.org/3/library/datetime.html) — Python docs · naive and aware
  times. Ours is naive: it doesn't say which time zone it is in
- See also: [concept 006](../concepts/006-one-answer-for-register.md) (one answer for two
  cases) and [journal 052](052-message-store.md) (the store)

## Quiz

### Revise
1. How many characters does `"zażółć"` use of the 255, and how many bytes in UTF-8?
   <details><summary>Answer</summary>

   6 characters. `ż`, `ó`, `ł` and `ć` take two bytes each, so 10 bytes. `len()` of a Python
   string counts characters, which is what the task asks for.
   </details>
2. What does `"send bob  two  spaces".split(maxsplit=2)` return?
   a) `["send", "bob", "two", "spaces"]` b) `["send", "bob", "two  spaces"]`
   c) `["send", "bob", " two  spaces"]`
   <details><summary>Answer</summary>

   b. It splits at most twice. The whitespace between the parts is dropped, and the rest stays
   as it is, with its double space.
   </details>
3. Why does `cmd_send` check the text before it looks at the recipient?
   <details><summary>Answer</summary>

   So the text error can't depend on the recipient. With the other order, a bad text sent to an
   unknown name and to a real one would get different replies, which reveals the name.
   </details>
4. Spot the bug: `sender = args.get("from", session["user"])`.
   <details><summary>Answer</summary>

   The request is under the client's control, so anyone could send messages as the admin. The
   sender must come from the session, which the server set at login.
   </details>

### Defend the decision
1. Why refuse unprintable text instead of removing the bad characters or escaping them when
   the message is shown?
   <details><summary>Model answer</summary>

   Removing them silently changes what the user wrote. Escaping at output is the right choice
   when text goes to several kinds of output, but then every reader must remember to do it.
   We have one output, a terminal, and plain text is enough, so refusing at the entrance is the
   simplest rule that keeps every reader safe. The cost is that some harmless text is refused,
   such as family emoji.
   </details>
2. Your shared reply is meant to hide usernames, yet a successful `send` confirms one. Is it
   pointless?
   <details><summary>Model answer</summary>

   It's limited. It hides whether a refused name exists, but any logged-in user can confirm a
   name by sending to it. Closing that would mean always answering "sent if possible", and the
   task requires that the sender is told about a full inbox. I chose the requirement and wrote
   the gap down. If usernames had to be secret, I'd let people write only to contacts who had
   accepted them.
   </details>
3. The printable rule is checked again when the file is loaded, but the length limit isn't. Why?
   <details><summary>Model answer</summary>

   They protect different things. An escape code in the file would harm a reader's terminal, so
   it must never get in. A text that is too long is harmless, and the limit is a setting someone
   may lower later. If loading enforced it, messages that were valid yesterday would stop the
   server from starting today.
   </details>
