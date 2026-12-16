---
id: 002
title: Plan for user management, roles and private messages
date: 2026-12-01
source: "Task requirements (Polish original quoted below)"
plan-step: 19
---

# Plan for user management, roles and private messages

The server already has accounts, login and a stored role, but it never checks the role and
it has no per-user data. This plan adds the three requirements of the task in four
batches: roles that are enforced, account management for admins, and private messages with
a small inbox. Each task is one commit made with the `learn-by-commit` skill, like
[plan 001](001-code-review-2026-10-21.md).

## Contents

- [Requirements](#requirements)
- [Decisions](#decisions)
- [Commands](#commands)
- [Data and limits](#data-and-limits)
- [How to work through this plan](#how-to-work-through-this-plan)
- [Batches overview](#batches-overview)
- [Batch 1: roles that are enforced](#batch-1-roles-that-are-enforced)
- [Batch 2: account management for admins](#batch-2-account-management-for-admins)
- [Batch 3: sending private messages](#batch-3-sending-private-messages)
- [Batch 4: reading and deleting messages](#batch-4-reading-and-deleting-messages)
- [Security checklist for every batch](#security-checklist-for-every-batch)
- [Out of scope](#out-of-scope)
- [Read first (verified links)](#read-first-verified-links)

## Requirements

> Do istniejącej aplikacji C/S dodaj zarządzanie użytkownikami. Do istniejącej aplikacji
> C/S dodaj obsługę uprawnień - wystarczą dwa: admin -> może wszystko; user -> ma dostęp
> wyłącznie do swoich danych. Aplikacja ma umożliwiać wysyłanie (i odczytywanie) wiadomości
> prywatnych (do 255 znaków) między użytkownikami, skrzynka nieodczytanych wiadomości może
> przechowywać max 5 wiadomości. Po przepełnieniu wysyłający ma uzyskać informację o jej
> przepełnieniu.

In English:
1. **User management** in the existing client/server app.
2. **Permissions, two roles are enough:** `admin` may do everything; `user` has access only
   to their own data.
3. **Private messages** between users, up to 255 characters, sent and read. The unread
   inbox holds at most 5 messages. When it is full, the sender is told so.

What exists today: `register`, `login`, `logout`, the first admin created at the server's
terminal (Step 13), and a `role` in every `users.json` record that nothing reads yet.

## Decisions

Made by the owner on 2026-12-01, before any code.

| Question | Decision | Why |
|---|---|---|
| What does a sender to a full inbox see? | One reply for a full inbox **and** an unknown user: "Inbox is full or user does not exist" | The requirement says the sender must be told the inbox is full. Saying so only for real users would reveal which usernames exist, which `login` and `register` hide (Step 18). *Corrected in task 3.2:* this covers refusals only; an accepted message still confirms the name |
| What may an admin do? | List users, promote a user to admin, delete users. Only the **superadmin** may demote an admin. Nobody may delete an admin or the superadmin, or demote the superadmin | "Admin may do everything" covers accounts and roles. Protecting admins from each other means one compromised admin account can't remove the others |
| How is the superadmin marked? | The first admin gets `"protected": true`. Roles stay `user` and `admin` | The task asks for two roles. A flag adds the protection without a third role that every check would have to know about |
| May an admin read other users' messages? | **No.** Deleting a user also deletes their inbox | "Private" stays true towards admins. Admin power is over accounts, not content |
| Where are messages kept? | A separate `messages.json`, git-ignored, owner-only, written atomically | Sending a message never rewrites the file with the password hashes, so a messaging bug can't corrupt accounts |
| 255 of what? | **Characters** (`len()` of the text) | The task says *znaków*. Polish letters are 2 bytes in UTF-8, so a byte limit would be unfair to Polish text |
| What does reading do? | Reading moves a message from *unread* to *read* and gives it a number. Unread: max 5. Read: max 10. So at most 15 per user | Reading frees inbox room, so a reader controls when senders are blocked again |
| What if a user has 10 read messages and reads a new one? | **Refuse:** "Read messages are full: delete one first" | Nothing is ever deleted without the user asking |
| How are read messages addressed? | By a number that is fixed per user and **never reused**. `delete <n>` deletes one, `delete all` deletes every read message | A number that shifted after a delete could make the user delete the wrong message |
| Password change (`passwd`)? | Out of scope for now | Not asked for by the task |

**Defaults this plan chooses** (change them before the batch starts if you disagree):
- A user may send a message to themselves.
- Unread messages can't be deleted without reading them first.
- An admin can't remove their own account (it's an admin, so they can't anyway).
- Messages from a removed user stay in other users' inboxes, marked `"sender_removed": true`
  (decided in task 3.1), so a later owner of the name doesn't seem to have written them.
- The server shows the time a message was sent, from the wall clock, for display only.

## Commands

Access levels replace today's `requires_login` flag: **public** (no login), **user** (any
logged-in account), **admin**, and **superadmin** (the protected first admin, added for
`demote` in task 2.2).

| Command | Access | What it does |
|---|---|---|
| `register`, `login`, `help` | public | As today. `help` lists only the commands you may use now |
| `logout`, `uptime`, `info` | user | As today |
| `stop` | **admin** | As today, but admin only (it was any logged-in user) |
| `users` | admin | Lists every account with its role, and marks the superadmin |
| `promote <name>` | admin | `user` → `admin` |
| `demote <name>` | superadmin | `admin` → `user`. Never the superadmin |
| `remove <name>` | admin | Deletes an account with the `user` role, and its inbox |
| `send <name> <text>` | user | Sends a private message of 1–255 printable characters |
| `inbox` | user | Shows the unread count and the list of read messages with their numbers |
| `read` | user | Opens the oldest unread message and gives it the next number |
| `read <n>` | user | Shows read message `n` again |
| `delete <n>` | user | Deletes read message `n` |
| `delete all` | user | Deletes every read message |

Admins are users too: they can send, read and delete their **own** messages.

## Data and limits

New constants in `config.py`, each with its unit and reason:
`MAX_PRIVATE_MESSAGE_CHARS = 255`, `MAX_UNREAD_MESSAGES = 5`, `MAX_READ_MESSAGES = 10`,
`MESSAGES_FILE = "messages.json"`. The file mode can be shared with `users.json`.

`users.json` gains one optional field: `"protected": true` on the superadmin.

`messages.json`, one entry per user who has received something:

```json
{
  "alice": {
    "next_number": 4,
    "unread": [{"from": "bob", "sent": "2026-12-01T10:15:00", "text": "Hi!"}],
    "read":   [{"number": 3, "from": "carol", "sent": "2026-11-30T18:02:11", "text": "..."}]
  }
}
```

## How to work through this plan

- **One batch = one branch = one PR; one task = one commit** through `learn-by-commit`:
  briefing → approval → test first, watch it fail → code → journal → commit.
- **Run `pre-review` before each PR.** Sections B (trust boundary), I (state and cost), J
  (authentication and authorization) and K (files) matter most here.
- **Every task updates the docs it changes** in the same commit: README "Commands",
  "Protocol" and "Security assumptions", and `PLAN.md` "Verification".
- **Every server test of a refusal ends with the control question:** the session goes on
  and the server still answers.
- **Versioning:** these are new features, so the last batch bumps `MINOR`:
  `0.1.x-alpha` → `0.2.0-alpha` (concept 001).
- Start each batch from an up-to-date `master`.

## Batches overview

| # | Branch | Tasks | Main files |
|---|--------|-------|------------|
| 1 | `feat/roles` | 1.1, 1.2, 1.3 | `server.py`, `admin_setup.py`, `users.py` |
| 2 | `feat/user-management` | 2.1, 2.2, 2.3 | `client.py`, `server.py`, `users.py` |
| 3 | `feat/messages-send` | 3.1, 3.2, 3.3 | new `messages.py`, `server.py`, `config.py`, `.gitignore` |
| 4 | `feat/messages-read` | 4.1, 4.2, 4.3 | `messages.py`, `commands.py`, `client.py`, `README.md` |

---

## Batch 1: roles that are enforced

Branch `feat/roles`. After this batch, the role in `users.json` means something.

### Task 1.1: access levels, and `stop` for admins only

- **Today:** each command has `requires_login` (`True`/`False`) in `self.commands`
  (`server.py`). `stop` only needs a login, so any user can stop the server (README
  "Security assumptions").
- **Do:** replace the flag with an access level: `public`, `user` or `admin`. Check it in
  one place, `handle_request`, before the handler runs. An unknown level must deny, not
  allow. Read the role from the user store on **every** request, not from the session, so
  a later demote takes effect at once. `help` lists only what the caller may use.
- **Error paths:** a user who runs `stop` gets an error reply ("Admin only"), and the
  session goes on. A logged-out client gets today's "Login required".
- **Test (fails first):** a user's `stop` is refused and the server still answers; an
  admin's `stop` works; `help` for a user doesn't list `stop`; a role changed in the store
  takes effect on the next request.
- **Answer before coding:**
  1. Why check permissions in the dispatcher and not inside each handler? When would you
     check inside the handler too?
  2. Why must an unknown access level deny? ("deny by default")
  3. Why look the role up on every request instead of storing it in the session at login?
- **Commit:** `feat: check an access level for every command; stop is admin-only`

### Task 1.2: the protected first admin (superadmin)

- **Do:** `ensure_admin` (`admin_setup.py`) creates the first admin with
  `"protected": true`. Existing files have an admin without the flag: at start-up, if no
  account is protected, mark the existing admin. If there is more than one, mark the first
  in the file and log a warning, since that can't happen before batch 2. Add
  `is_protected(name)` to `UserStore`.
- **Error paths:** a `users.json` with a `protected` value that isn't `true`/`false` is
  treated as not protected, never as protected.
- **Test:** a new first admin is protected; an old file gets its admin marked on load; a
  regular user is never marked.
- **Answer before coding:** why a flag instead of a third role? What would every role
  check have to know if `superadmin` were a role?
- **Commit:** `feat: mark the first admin as protected`

### Task 1.3: `users` lists accounts (admin)

- **Do:** an admin command that returns every account's name, role and whether it is
  protected. Never include hashes, salts or iteration counts.
- **Error paths:** a user gets "Admin only". This is the only command that reveals which
  usernames exist, and only to admins. README "Security assumptions" says so.
- **Test:** the admin sees all accounts; the reply has no `hash` or `salt`; a user is
  refused.
- **Commit:** `feat: let admins list accounts and roles`

## Batch 2: account management for admins

Branch `feat/user-management`.

### Task 2.1: the client sends arguments; `promote <name>`

- **Today:** apart from `register` and `login`, the client sends the whole typed line as
  the command name (`client.py`, `build_request`). The server only reads a command name,
  so `promote bob` would be an unknown command.
- **Do:** the client splits a line into the command name and its arguments for each
  command that takes any, and sends them in `args`, as `register` does. A wrong number of
  arguments gets a usage line locally, as `register` does today. Then add `promote <name>`:
  admin only, target must exist and have the `user` role.
- **Error paths:** an unknown name or a target that is already an admin gets an error. The
  caller is an admin, so a clear message is fine. `args.get("username")` may be a list or
  `None`: check the type first.
- **Test:** a promoted user can run admin commands on their next request; promoting an
  admin or an unknown name fails with an error and changes nothing in `users.json`.
- **Commit:** `feat: let admins promote a user to admin`

### Task 2.2: `demote <name>` (superadmin only)

- **Do:** only the protected admin may demote, and the target must be an admin that isn't
  protected.
- **Error paths:** a non-superadmin admin gets "Superadmin only" (decided when the task
  was briefed: refusals follow the access level, like "Admin only", not the command);
  demoting the superadmin or a user fails with an error.
- **Test:** the superadmin demotes an admin, who can no longer run `stop`; another admin
  can't demote; nobody can demote the superadmin.
- **Answer before coding:** why can't regular admins demote each other? Which attack does
  that stop?
- **Commit:** `feat: let the superadmin demote an admin`

### Task 2.3: `remove <name>` (users only)

- **Do:** an admin deletes an account with the `user` role. Admins and the superadmin can't
  be removed, so an admin can't remove themselves either. The account's lockout counter is
  cleared too (`throttle.py`), so it doesn't outlive the account.
- **Error paths:** removing an admin, the superadmin or an unknown name gives an error and
  changes nothing. A failed write of `users.json` gives an error and leaves the account in
  place (`_save` is atomic).
- **Test:** a removed user can't log in; removing an admin is refused; the file no longer
  has the record.
- **Answer before coding:** the removed name can be registered again. What could go wrong
  once that user has messages (batch 3)? *Answered when briefed:* the data is keyed by the
  name, so anything left under it goes to whoever registers it next. Removing an account
  must remove all of its data: task 3.1 now says so.
- **Done as:** `UserStore.remove` swaps in a new dict without the account and swaps the old
  one back if the save fails, so the file order (which `mark_superadmin` relies on) is
  kept. `LoginThrottle.forget` clears the count only after the account is gone.
- **Commit:** `feat: let admins remove user accounts`

## Batch 3: sending private messages

Branch `feat/messages-send`.

### Task 3.1: the message store (`messages.py`, `messages.json`)

- **Do:** a `MessageStore` class in a new `messages.py`, built like `UserStore`: load at
  start, save atomically (temporary file, then `os.replace`) with the owner-only mode.
  Move the atomic write into one shared helper rather than copying it. Add
  `messages.json` to `.gitignore`. At start, drop inboxes whose user no longer exists (left
  by a crash between the two writes of `remove`). `remove <name>` now deletes **all** data
  kept under the name: the unread inbox and the read list (decided in task 2.3: a removed
  name can be registered again, so anything left under it would go to the new owner).
  Decide too what happens to messages the removed user *sent*: they name the sender, so
  once someone registers the name again they look as if the new owner wrote them. Options:
  delete them, or keep them and mark the sender as removed. Any new per-user data later
  must be added to `remove` as well.
- **Error paths:** a missing `messages.json` means no messages yet. A file that isn't valid
  JSON, or has the wrong shape, stops the start-up with a message that names the file, not
  a traceback in the middle of a request.
- **Test:** messages survive a restart; a broken file gives a clear start-up error; an
  orphan inbox is removed at start; removing a user removes their inbox.
- **Answer before coding:** `remove` writes two files. Which order is safer, and what does
  a crash between the writes leave behind? *Answered when briefed:* `users.json` first. A
  crash then leaves an inbox nobody can open, which the next start drops. The other order
  would lose the messages of an account that still exists.
- **Done as:** three commits: the shared write, the store, then removal. Sent messages are
  kept and marked `"sender_removed": true`. If `messages.json` can't be saved, memory is
  *not* put back, since the account is already gone: `remove` replies `ok` with a warning.
  **For 3.3 and 4.1:** replies must pass the mark on (`inbox` does), and the client shows
  `bob (removed)` (4.1).
- **Commits:** `refactor: share the atomic JSON write between stores`,
  `feat: store private messages in their own file`,
  `feat: remove a user's messages with their account`

### Task 3.2: `send <name> <text>`

- **Do:** a logged-in user sends a message. The client sends the text as one argument
  (`line.split(maxsplit=2)` keeps the spaces inside it). The server checks, in this order:
  the text is a string, 1–255 characters, and every character is printable
  (`str.isprintable()`). That rejects control characters, newlines, tabs, ANSI escape codes
  and invisible direction overrides, while letters such as `ą` or `ł` pass. Then: if the
  recipient doesn't exist **or** has 5 unread messages, reply "Inbox is full or user does
  not exist"; otherwise store the message with the sender and the time.
- **Error paths:** an invalid text gets a specific error (it doesn't depend on the
  recipient). An unknown recipient and a full inbox get exactly the same reply. A failed
  write gives an error, and the message is not stored.
- **Test (table):** 255 characters accepted, 256 refused; `"zażółć"` counts as 6; `"\x1b[2J"`
  and `"a\nb"` refused; the 6th message to one inbox gets the generic reply; an unknown
  name gets a reply **equal** to that one (`assertEqual` on the whole reply).
- **Answer before coding:**
  1. Why must the text be checked on the server, when the client could check it too?
  2. What can an ANSI escape sequence do in the reader's terminal? (CWE-150)
  3. A successful send writes a file and a refused one doesn't. Does that timing difference
     matter here? Write the answer in README.
- **Done as:** `MessageStore.check_text` and `deliver`, and `cmd_send`, which takes the sender
  from the session. The printable check also runs on loading; the two limits don't, so
  lowering one can't stop the start. Question 3: the timing tells nothing the reply doesn't,
  because "Message sent" already confirms the name.
- **Commit:** `feat: send private messages with a 5-message unread inbox`

### Task 3.3: `inbox`

- **Do:** returns the number of unread messages and the list of read ones: number,
  sender, time and the start of the text. It shows only the caller's own inbox.
- **Error paths:** an empty inbox is a normal reply, not an error.
- **Test:** the reply contains only the caller's messages; unread texts are not shown
  before `read`.
- **Done as:** `MessageStore.summary`, which picks the fields it returns. `inbox` takes the
  name from the session and reads nothing from `args`. Texts are cut at 40 characters.
  **For 4.1:** the client prints `ś` as `\u015b` (`json.dumps` escapes it); fix that when a
  message's text is first shown.
- **Commit:** `feat: show the unread count and read messages`

## Batch 4: reading and deleting messages

Branch `feat/messages-read`.

### Task 4.1: `read` and `read <n>`

- **Do:** `read` moves the oldest unread message to the read list with the next number and
  returns it. If the user already has 10 read messages, it refuses: "Read messages are full
  (10): delete one first". `read <n>` shows read message `n` again.
- **Error paths:** no unread messages → "No unread messages"; `n` that isn't a number, or
  isn't one of the caller's read messages → "No read message #n". The client prints the
  text as it came, which is safe only because the server rejected non-printable characters
  in 3.2.
- **Test:** reading frees a place in the unread inbox (a blocked sender can send again);
  the 11th read is refused and nothing moves; numbers keep counting after a delete.
- **Commit:** `feat: read private messages by number`

### Task 4.2: `delete <n>` and `delete all`

- **Do:** delete one read message, or all of them. Numbers are never reused.
- **Error paths:** an unknown number gets an error and nothing changes; `delete all` with
  nothing to delete is a normal reply ("0 messages deleted").
- **Test:** after `delete 2`, `read 2` fails and `read 3` still works; `delete all` empties
  the read list and the next `read` gets the next number, not 1.
- **Commit:** `feat: delete read messages one at a time or all at once`

### Task 4.3: docs, security assumptions and version

- **Do:** README "Commands" (every command with its access level), "Protocol" examples,
  "Security assumptions": admins can't read messages through the app, but anyone who can
  read `messages.json` on disk can, since messages aren't encrypted at rest; the generic
  send reply; the known gaps. Update `PLAN.md` "Verification" with a walk-through: two
  users, a full inbox, read, delete. Bump `SERVER_VERSION` to `0.2.0-alpha`.
- **Commit:** `docs: document roles and private messages; bump to 0.2.0-alpha`

## Security checklist for every batch

From the `pre-review` skill, with what each item means here:
- **J5:** every command checks its access level on the server. Hiding a command from
  `help` is not access control.
- **B9:** `args` values may be any JSON type. Check that a name or text is a string before
  using it.
- **B10, CWE-150:** a message is one user's text printed in another user's terminal. Only
  printable characters get stored.
- **J1:** `send` gives one reply for an unknown user and a full inbox. An accepted message
  still confirms that the name exists: a known gap, recorded in README.
- **I1:** each inbox is bounded (5 + 10), but the number of accounts is not, since
  `register` is open and has no rate limit. README already records that.
- **K1, K2, K4:** `messages.json` is input when read back, written atomically, and written
  only by the server.
- **Deny by default:** a missing or unknown access level, role or `protected` value never
  grants anything.

## Out of scope

- Changing your own password (`passwd`), and an admin resetting a password.
- Notifying a user when a message arrives. There's one client at a time, so messages are
  stored until the recipient connects and reads them.
- Encrypting messages at rest.
- Admins reading other users' messages (decided: no).
- Serving several clients at once.

## Read first (verified links)

Each link was opened on 2026-12-01.
- [Authorization Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Authorization_Cheat_Sheet.html):
  OWASP · "deny access by default", least privilege, and "Permission should be validated
  correctly on every request" (batch 1)
- [A01 Broken Access Control](https://top10.owasp.org/2021/A01_2021-Broken_Access_Control/index.html):
  OWASP Top 10 · the top web risk, including "acting as an admin when logged in as a user"
  (batches 1–2)
- [How to Create Role-Based Access Control (RBAC) with Custom Claims Using Firebase Rules](https://www.freecodecamp.org/news/firebase-rbac-custom-claims-rules/):
  freeCodeCamp · beginner-level introduction to roles; the Firebase details don't apply
  here (batch 1)
- [CWE-150: Improper Neutralization of Escape, Meta, or Control Sequences](https://cwe.mitre.org/data/definitions/150.html):
  MITRE · how escape codes in untrusted text can "make fake prompts inside the interactive
  CLI" (task 3.2)
- [str.isprintable](https://docs.python.org/3/library/stdtypes.html#str.isprintable) and
  [unicodedata.category](https://docs.python.org/3/library/unicodedata.html#unicodedata.category):
  Python docs · the check for task 3.2. ESC is category `Cc`, a direction override `Cf`, and
  both are not printable (checked locally)
- [str.split](https://docs.python.org/3/library/stdtypes.html#str.split): Python docs ·
  `maxsplit` keeps the message text in one piece (task 3.2)
- [os.replace](https://docs.python.org/3/library/os.html#os.replace): Python docs · the
  atomic swap behind both JSON files (task 3.1)
- [Authentication Cheat Sheet: Authentication and Error Messages](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-and-error-messages):
  OWASP · the generic-reply rule that task 3.2 extends to `send`
