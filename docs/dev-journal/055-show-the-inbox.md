---
id: 055
title: Show the inbox
commit: "feat: show the unread count and read messages"
step: 19 — user management, roles and private messages
date: 2026-12-11
tags: [authorization, idor, data-exposure, allowlist, privacy, unittest]
---

# Show the inbox

## What we did

`inbox` tells the caller how many unread messages they have and lists their read ones.

- **`cmd_inbox`** (`server.py:279`) is one line: it asks the store for the summary of
  `session["user"]`. It reads nothing from `args`, so a request can't name another user.
- **`MessageStore.summary`** (`messages.py:155`) returns the unread *count* only, with no
  senders or texts. Opening a message is the job of `read` (task 4.1). A user without an
  inbox gets `{"unread": 0, "read": []}`, and nothing is created or saved.
- **`_preview`** (`messages.py:170`) builds each entry from chosen fields: number, sender, time
  and the first 40 characters (`MESSAGE_PREVIEW_CHARS`), with `…` if the text was longer. A
  message from a removed account also says `"sender_removed": true`.
- **Tests.** The suite went from 286 to 292. No command moves messages to the read list yet,
  so the tests put them there directly. One test asks for bob's inbox as another user and as
  the superadmin, with and without his name in `args`: both get their own empty inbox.

## How it fits

- **Plan:** Step 19, batch 3, task 3.3, the last task on `feat/messages-send`. The branch now
  gets its `pre-review`. Batch 4 adds `read` and `delete`.
- **Practice:**
  - **Don't accept an ID you don't need.** When a request names the object it wants, the server
    must check every time that the caller may have it. Forgetting that check is called IDOR
    (insecure direct object reference). Here the login already says whose inbox it is, so there
    is no ID to check. When one user may open several people's data, you need the ID, and the
    check with it.
  - **Choose the fields you return.** Copying the stored message into the reply would also send
    any field added later. `list_accounts` does the same for `users`, where it keeps hashes out.
  - **A read command should change nothing.** Looking at an empty inbox doesn't create one.

## Commands used

- `git commit -q -F - <<'EOF' … EOF`: commit the previous chunk
- `sed -n '/^### Task 3.3/,/^## Batch 4/p' docs/plans/002-users-roles-messages.md`: print one
  task of the plan ([sed -n](../commands.md#sed--n-print-selected-lines))
- `python - <<'EOF' … EOF`: exact replacements in code, tests and docs
  ([heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `python -m unittest tests.test_messages tests.test_server > inbox-red.txt 2>&1`: the new tests
  fail first (10 failures, 6 errors)
- `git diff -U0 | grep "^+" | awk 'length > 101'`: find added lines over 100 characters
- `python -m unittest discover tests > inbox-green.txt 2>&1`: 292 tests, OK (1 skipped)

## Read more

- [Insecure Direct Object Reference (IDOR)](https://developer.mozilla.org/en-US/docs/Web/Security/Attacks/IDOR)
  — MDN · beginner level: how a signed-in user can reach "resources belonging to a different user"
- [IDOR Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Insecure_Direct_Object_Reference_Prevention_Cheat_Sheet.html)
  — OWASP · our approach in one line: "determine the currently authenticated user from session
  information"
- [CWE-639: Authorization Bypass Through User-Controlled Key](https://cwe.mitre.org/data/definitions/639.html)
  — MITRE · the formal name of the same weakness
- [API3:2023 Broken Object Property Level Authorization](https://api-security.owasp.org/editions/2023/en/0xa3-broken-object-property-level-authorization)
  — OWASP · why to "cherry-pick specific object properties" and not return the whole object
- See also: [journal 054](054-send-private-messages.md) (the sender comes from the session too)

## Quiz

### Revise
1. Alice sends `{"command": "inbox", "args": {"username": "bob"}}`. What does she get?
   a) bob's inbox b) an error c) her own inbox d) the connection is closed
   <details><summary>Answer</summary>

   c. `cmd_inbox` never looks at `args`. The name comes from the session.
   </details>
2. What does `inbox` tell you about an unread message?
   <details><summary>Answer</summary>

   Only that it exists: it's part of the count. The sender, time and text appear after `read`.
   </details>
3. Spot the risk: `return [dict(message) for message in inbox["read"]]`.
   <details><summary>Answer</summary>

   It copies every stored field. It returns full texts today, and any internal field someone
   adds tomorrow. Building the entry from named fields keeps new ones out by default.
   </details>
4. Why does the test check `store.inboxes == {}` after calling `summary("alice")`?
   <details><summary>Answer</summary>

   To prove that looking doesn't create an inbox. A `setdefault` in `summary` would return the
   same reply but change the data.
   </details>

### Defend the decision
1. How do you make sure a user can't read someone else's messages?
   <details><summary>Model answer</summary>

   The command doesn't take a username. The server knows who is logged in on this connection
   and uses that name, so there's no check to forget. A test tries it as another user and as the
   superadmin. If we later needed shared inboxes, I'd accept a name and check permission in one
   place, as we do for access levels.
   </details>
2. Why doesn't `inbox` show who sent the unread messages? It would be useful.
   <details><summary>Model answer</summary>

   The plan gives each step one job: `inbox` counts, and `read` opens the oldest message and
   moves it to the read list, which frees a place. Showing senders would be a fair feature and no
   privacy problem, since it's the caller's own inbox. I kept to the plan, and adding a field
   later doesn't break any client.
   </details>
