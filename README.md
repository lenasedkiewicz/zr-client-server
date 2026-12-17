# zr-client-server

[![tests](https://github.com/lenasedkiewicz/zr-client-server/actions/workflows/tests.yml/badge.svg)](https://github.com/lenasedkiewicz/zr-client-server/actions/workflows/tests.yml)

A simple client/server application communicating over raw TCP sockets encrypted with TLS,
written in pure Python (standard library only — no frameworks). The server answers every
command with JSON.

## Requirements

- Python 3.10+
- No external dependencies (only the standard library: `socket`, `ssl`, `json`, `time`,
  `datetime`, `hashlib`, `hmac`, `secrets`, `getpass`, ...)
- The OpenSSL command-line tool, used once to create the TLS certificate (bundled with Git
  for Windows; preinstalled on most macOS and Linux systems)
- Optional: Docker with Compose, to run everything in a container instead of with a local
  Python (see [Run in Docker](#run-in-docker))

## Setup

Create a self-signed certificate and private key once, in the project folder. In Git Bash
(on Windows `openssl` is not on the PowerShell PATH):

```bash
MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout server.key -out server.crt -days 365 -subj "/CN=localhost" -addext "subjectAltName=IP:127.0.0.1,DNS:localhost"
```

`server.key` is secret and git-ignored. The server refuses to start without the pair, and
the client refuses to connect without `server.crt`. It trusts only that certificate. Run
the command again when it expires after 365 days, or when a program says the certificate
or key "can't be used" (a corrupt file, a key that doesn't match the certificate, or a
file that can't be read: check its permissions and that it isn't a folder).

## Quick start

After the one-time [Setup](#setup), start the server and the client with a single command:

```bash
python run.py
```

The launcher:

- opens the server in a new terminal window (Windows console, macOS Terminal, or the first
  available Linux terminal: `x-terminal-emulator`, `gnome-terminal`, `konsole`, `xterm`),
- waits until the server accepts connections, then runs the client in the current terminal,
- reuses a server that is already running instead of starting a second one, after checking
  it really is this server: a TLS handshake with our certificate and a `help` request. If
  another program has the port, or the server is busy with another client, it says so and
  exits instead of starting a client that would hang,
- falls back to running the server in the background (log in `server.log`) when no terminal
  window can be opened, e.g. over SSH. The launcher stops such a server whenever it ends:
  when the client exits, after a start-up timeout, or on Ctrl+C while it waits for start-up.

Typing `stop` as an admin ends both the server and the client. Leaving the client with Ctrl+C / Ctrl+D
keeps a windowed server running.

## Manual start

Start the server (terminal 1):

```bash
python server.py
```

If the port is taken (another server or program is listening on it), the server says so and
exits with code 1. Stop the other one, or change `PORT` in `config.py`.

Start the client (terminal 2):

```bash
python client.py
```

If something goes wrong (no server, a network error, an unexpected reply), the client prints
one line saying why and exits, without a traceback.

Then type commands at the `>` prompt.

### Exit codes

The client's exit code tells a script (or `run.py`) how the session ended:

| Code | Meaning |
|------|---------|
| 0 | the session ended normally: end of input (Ctrl+D, or Ctrl+Z then Enter on Windows), Ctrl+C at the prompt, or `stop` |
| 1 | the client failed: no certificate, couldn't connect, lost the connection, or got a bad reply or none in time |
| 130 | interrupted with Ctrl+C while connecting or waiting for a reply (the shell convention 128 + SIGINT) |

Check it with `echo $?` (Bash) or `$LASTEXITCODE` (PowerShell) right after the client exits.

`python run.py` exits with the client's code, so the table above holds for it too. Two
codes are the launcher's own, from before the client starts:

| Code | Meaning |
|------|---------|
| 2 | the launcher couldn't start or reach a server: a missing or unusable `server.crt`, no terminal for the admin prompt, end of input at it, a `users.json` it can't read, use or save, a `messages.json` it can't read or use, the server didn't start within 5 s, another program has the port, or the server is busy with another client |
| 130 | Ctrl+C anywhere outside the client: at the admin prompt, while checking or starting the server, or while stopping it. A background server is stopped first |

Ctrl+C while the client runs reaches the client, which handles it. The launcher waits and
exits with the client's code.

## Run in Docker

The server and the client can also run in one container. Do the [Setup](#setup) first: the
container uses the same `server.crt` and `server.key`, mounted read-only. Then, in the
project folder (in Git Bash, write `//app/client.py` with two slashes, or it becomes a
Windows path):

```bash
docker compose build
docker compose run --rm server
```

The second command is needed only once. It asks for the first admin (see
[First use](#first-use)) and starts the server. When it says `Server listening`, press Ctrl+C.
From then on:

```bash
docker compose up -d                              # start the server in the background
docker compose exec server python /app/client.py  # open the client
docker compose logs server                        # read the server log
docker compose down                               # stop the server, keep the data
```

After changing the code, rebuild with `docker compose up -d --build`.

- **The client runs inside the container.** The server listens on the container's own
  `127.0.0.1`, so a `python client.py` or `run.py` outside can't reach it. They don't clash
  either: a server started with `run.py` is a separate one, with its own accounts.
- **The data is in a Docker volume**, not in the project folder: `users.json` and
  `messages.json` survive `docker compose down` and a rebuild. ⚠️ `docker compose down -v`
  deletes the volume, with every account and message.
- **Use `docker compose run` only while the server is stopped.** It starts a second server on
  the same data, and each would overwrite what the other saved. Outside Docker the taken port
  prevents this, but each container has its own ports.
- **"No admin account yet"** from `docker compose up`: create the admin with
  `docker compose run --rm server`, as above.
- **"TLS certificate or key can't be used … Is a directory"**: the certificate files were
  missing, and Docker Desktop created empty folders named `server.crt` and `server.key`.
  Run `docker compose down`, delete both folders, then do the [Setup](#setup).

## First use

On the first start, when `users.json` has no admin yet, the server (or `python run.py`,
before it opens the server window) asks you to create one in the terminal:

```
No admin account yet - create one now.
Admin username: root
Password:
Repeat password:
Admin created: root
```

This first admin is the **superadmin**: its record has `"protected": true`. It is the only
account that can `demote` other admins, and nothing in the app can demote or remove it. A
`users.json` from before this flag existed is upgraded on the next start: the server marks
its admin and says so (`Marked admin 'root' as protected (superadmin)`). If a hand-edited
file has several admins and none is protected, the first one in the file is marked, with a
warning.

Later starts skip this. Create the admin with the server stopped: the server reads
`users.json` only when it starts, and its next save would overwrite changes made meanwhile.
A server started without a terminal (e.g. in the background) refuses to start until an
admin exists. If creating or marking the admin can't save `users.json` (a read-only file or
folder, a full disk), the server prints the file and the error, says to check that it may
write there, and exits with code 1 before it listens. A `users.json` it can't use (not
readable, not JSON, or with an account record that isn't valid) is refused the same way,
naming the file and the first bad account. A valid record has no nested lists or objects, a
hex salt and hash, and 1 to 6,000,000 iterations (`MAX_PBKDF2_ITERATIONS` in `config.py`).
Fix or restore the file, or move it away to start again with no accounts.

A new connection is logged out. Create an account once, then log in:

```
> register alice
Password:
Repeat password:
> login alice
Password:
alice> uptime
```

Passwords are typed without being shown. Until you log in, only `help`, `register` and
`login` work, and `help` lists just those. Closing the client logs you out.

## Commands

| Command  | Access | Description |
|----------|--------|-------------|
| `register <username>` | public | Creates a user account; the client asks for the password (hidden) |
| `login <username>` | public | Logs in; the client asks for the password (hidden) |
| `help`   | public | Lists the commands you can use now (only the three above when logged out) |
| `logout` | user | Logs out of the current account |
| `uptime` | user | Returns how long the server has been running |
| `info`   | user | Returns the server version and its creation date |
| `send <username> <text>` | user | Sends a private message of 1–255 printable characters to a user |
| `inbox`  | user | Shows how many unread messages you have, and the start of each read one |
| `stop`   | admin | Stops both the server and the client |
| `promote <username>` | admin | Makes a user an admin |
| `demote <username>` | superadmin | Makes an admin a regular user; never the superadmin |
| `remove <username>` | admin | Deletes a regular user's account and inbox; never an admin |
| `users`  | admin | Lists every account with its role and whether it is protected (the first 200, with the total) |

Access levels: **public** works without logging in, **user** needs any account,
**admin** needs an account whose role in `users.json` is `admin`, and **superadmin** needs
the admin marked `"protected": true`. Only the superadmin can demote, so one admin account
can't take the role away from all the others. The server checks the level before every
command and reads the role on every request, so a role change counts at once. Hiding a
command from `help` is only for convenience: the check is what protects it.

## Protocol

- TLS (1.2 or newer) over TCP on `127.0.0.1:65432` (configurable in `config.py`), UTF-8
  encoding. A client that does not finish the TLS handshake within 5 seconds is dropped.
- The server serves one client at a time, so a client that sends nothing for 120 seconds
  (`CLIENT_IDLE_TIMEOUT` in `config.py`) is disconnected, with a best-effort "Idle too long"
  error reply. Each new message resets the timer. When you type your next command, the
  client shows that reply on Linux. On Windows the reply is usually lost to the connection
  reset, and the client says only "Connection closed by the server". Known gap: a client
  that sends one byte at a time, just under every 120 seconds, is not stopped
  ("slowloris"); only a deadline per message would stop it.
- The client doesn't wait for ever either. While the server is busy with another client, a
  second client gives up after 10 seconds with "it may be busy with another client". It also
  disconnects if a reply takes longer than 10 seconds. The connect, handshake and reply limits
  are in `config.py`. Waiting at the prompt is never timed out.
- Inside TLS, each message is a single JSON object terminated with a newline (`\n`).
  The newline is required: if the connection closes before it arrives, the bytes are
  discarded unread, even if they are valid JSON. The server logs the drop and sends a
  best-effort error reply, which only a client still reading can receive.
- A message can be at most 64 KiB (65,536 bytes, `MAX_MESSAGE_SIZE` in `config.py`), not
  counting its newline. A longer line gets an error reply, and then the server closes the
  connection.

Request:

```json
{"command": "uptime"}
```

Commands that need input send it in an optional `args` object:

```json
{"command": "register", "args": {"username": "alice", "password": "secret123"}}
```

Response (success):

```json
{"status": "ok", "command": "uptime", "data": {"uptime_seconds": 12.34, "uptime": "0:00:12"}}
```

Response (error):

```json
{"status": "error", "message": "Unknown command: foo"}
```

Response (protected command while logged out):

```json
{"status": "error", "command": "uptime", "message": "Login required: use 'login <username>' or 'register <username>'"}
```

Response (admin command from a user account):

```json
{"status": "error", "command": "stop", "message": "Admin only"}
```

Response (`users`, as an admin; hashes and salts are never included):

```json
{"status": "ok", "command": "users", "data": {"total": 2, "users": [{"username": "root", "role": "admin", "protected": true}, {"username": "alice", "role": "user", "protected": false}]}}
```

Request and refusal (`send`; an unknown user and a full inbox get this same reply):

```json
{"command": "send", "args": {"username": "bob", "text": "Hi!"}}
{"status": "error", "command": "send", "message": "Inbox is full or user does not exist"}
```

Response (`inbox`; a longer text is cut and ends with `…`):

```json
{"status": "ok", "command": "inbox", "data": {"unread": 2, "read": [{"number": 1, "from": "bob", "sent": "2026-12-11T10:15:00", "preview": "Hi there!"}]}}
```

`users` lists at most `MAX_LISTED_USERS` (200) accounts in file order, so the reply stays
well under the 64 KiB message limit; `total` counts them all.

## User accounts

Accounts are stored in `users.json` (git-ignored) next to the server. Passwords are never
saved: each user gets a random salt and the file keeps a PBKDF2-HMAC-SHA256 hash
(600,000 iterations). On Linux and macOS the file is created readable only by its owner
(mode `0o600`). Usernames are 3–32 letters, digits or `_`; passwords need at least
8 characters, of any kind that UTF-8 can encode. (An emoji works in the client, but not at
the admin prompt on Windows, which splits it in two and refuses it.) Each account has a
role, `user` (everyone who registers) or `admin` (created on first start, or made from a user
with `promote`), and the first admin is also `"protected": true` (see "First use"). Only an
admin may run admin commands such as `stop` or `remove` (a regular user's account only), and
only that first admin, the superadmin, may `demote` an admin back to `user` (see "Commands").

The login belongs to the connection: the server keeps `{"user": ...}` for each connected
client and forgets it when the client disconnects. A wrong password and an unknown username
get the same error, so the server does not reveal which accounts exist. `register` keeps
the same promise: a taken name gets the same reply as a free one
(`If 'alice' was free, the account is ready. Log in to continue.`), costs the same hashing
work, and leaves the existing account untouched.

After 5 failed logins for the same username, logging in as that user is blocked for
60 seconds (`MAX_FAILED_LOGINS`, `LOGIN_LOCKOUT_SECONDS` in `config.py`), even from a new
connection. Unknown usernames are counted the same way. The counters live in memory and
are cleared when the server restarts.

Passwords travel inside the TLS connection, so a packet capture sees only ciphertext.

## Private messages

Messages are kept in `messages.json` (git-ignored) next to the server, apart from
`users.json`: saving a message never rewrites the file with the password hashes. Like
`users.json`, it is created readable only by its owner on Linux and macOS, written
atomically, and read only when the server starts. Each user who has received something has
an inbox there: the unread messages, the read ones with their numbers, and the next number
to hand out. The commands that read and delete messages are still being built (Step 19 in
`PLAN.md`).

`send bob Hi there!` sends the rest of the line as one text, with the spaces inside it kept.
The text must have 1–255 characters (`MAX_PRIVATE_MESSAGE_CHARS`), counted as characters, so
`ą` is one. Every character must be printable: control characters, tabs, line breaks and
invisible ones are refused. That also rules out non-breaking spaces and emoji joined from
several, such as family emoji; simple emoji work. An inbox holds at most 5 unread messages
(`MAX_UNREAD_MESSAGES`). When it is full, the sender gets "Inbox is full or user does not
exist" and the message isn't stored. You may write to yourself. The time saved with a message
is the server's local clock.

`inbox` shows your own messages only, and takes no name, so nobody can ask for another user's
inbox, admins included. Unread messages are only counted. Each read one is listed with its
number, sender, time and first 40 characters (`MESSAGE_PREVIEW_CHARS`), and with
`"sender_removed": true` if the sender's account was removed.

A `messages.json` the server can't use (not readable, not JSON, or with an inbox that isn't
valid) stops the start-up with a message naming the file and the first bad inbox, and
`python run.py` checks it before the admin prompt. Fix or restore the file, or move it away
to start with no messages.

`remove` deletes the user's inbox with the account. Messages that user sent stay with the
people who received them, marked `"sender_removed": true`, so they can't be mistaken for
messages from someone who registers the name later. `users.json` is saved first. If the
server stops before it saves `messages.json`, the next start finishes the job: it drops
whatever is kept for names without an account and prints those names. If that clean-up can't be
saved, the server prints the error and exits with code 1.

## Security assumptions

This is the server's threat model: who it trusts, what it protects, and the gaps it knowingly
leaves. It's a learning project for one machine. Read this before running it anywhere else.

### Who can reach it

- The server listens on `127.0.0.1` only (`HOST` in `config.py`), so only programs on the
  same machine can connect. Every local user and process is a possible client. Exposing it
  to a network (`HOST = "0.0.0.0"`) isn't supported: the gaps below would then be open to
  anyone on that network.
- **Registration is open.** `register` needs no login, so anyone who can connect can create
  an account and log in. "Has an account" is not a barrier: the real trust boundary is
  "can run a program on this machine".
- The only step that needs more than a connection is creating the first admin, which happens
  in a terminal on the server machine (see "First use").
- In Docker, `127.0.0.1` is the container's own and no port is published, so only programs in
  the container can connect. Whoever may run `docker` on the machine can enter the container
  and read the data volume, so that access is the trust boundary there.

### What is protected

Most values live in `config.py`, under the names given here.

| What | How | Where |
|------|-----|-------|
| Passwords and replies in transit | TLS 1.2 or newer: the server sets `minimum_version` in `server.py`, and the client gets the same minimum from `ssl.create_default_context` (the default since Python 3.10). The client trusts only `server.crt`, so another program on the port can't pose as the server | `client.py`, `server.py` |
| Passwords at rest | Never stored: a random salt and a PBKDF2-HMAC-SHA256 hash (`PBKDF2_ITERATIONS`) | `users.py` |
| The hashes file | Created owner-only (`USERS_FILE_MODE`) on Linux and macOS | `users.py`, `storage.py` |
| The messages file | Apart from the hashes, created owner-only (`MESSAGES_FILE_MODE`) on Linux and macOS, and git-ignored (`messages.json*`) | `messages.py`, `storage.py`, `.gitignore` |
| Which accounts exist | `login` gives one error for an unknown user and a wrong password, and `register` one reply for a taken and a free name. Both hash the password either way, so the time taken doesn't tell either. Only admins can list accounts (`users`) or learn from `promote`, `demote` or `remove` whether a name exists, and the list never includes hashes or salts | `commands.py`, `users.py` |
| Online password guessing | `MAX_FAILED_LOGINS` per username lock it for `LOGIN_LOCKOUT_SECONDS`. Unknown usernames get the same error and the same count. `remove` clears the count, so whoever registers the name next doesn't start locked out | `throttle.py` |
| Who may run what | An access level per command (public, user, admin, superadmin), checked in one place before the command runs. A level the check doesn't know, and a role other than `admin`, grant nothing; only an admin whose `protected` is the JSON value `true` is the superadmin. Only an admin can `stop` the server or `remove` a user, and only the superadmin can `demote` an admin | `commands.py`, `users.py` |
| What one user can print in another's terminal | Only printable characters are stored, checked by the server when a message is sent and again when `messages.json` is loaded. So a message can't carry escape codes that clear the screen or fake a prompt. The sender's name comes from the login, never from the request | `messages.py`, `commands.py` |
| Logs | Requests are never logged, because `login` and `register` carry passwords and `send` carries a private text | `server.py`, `commands.py` |
| A failed save of `users.json` | An error reply, and the session and the server go on. The change is undone in memory too, so an account that wasn't saved can't log in. The log names the file and the error, the reply doesn't. The temporary file, which holds the hashes, is deleted; if that fails too, git still ignores it (`users.json*`) | `users.py`, `storage.py`, `commands.py`, `.gitignore` |
| Memory and stuck clients | A size limit per message (`MAX_MESSAGE_SIZE`), a handshake deadline (`TLS_HANDSHAKE_TIMEOUT`) and an idle timeout (`CLIENT_IDLE_TIMEOUT`) | `protocol.py`, `server.py` |

### What isn't (known gaps)

- **One client at a time is a denial-of-service surface.** Whoever is connected holds the
  server, and everyone else waits. The idle timeout frees the slot after 120 s of silence,
  but a client that sends one byte just under every 120 s keeps it ("slowloris", see
  "Protocol"). Only a deadline per message, or serving clients concurrently, would fix it.
- **The lockout can be used as a weapon.** Failures count per username, not per client (every
  client is `127.0.0.1` anyway). So anyone who knows a username, the admin's for example,
  can keep it locked by failing 5 logins a minute. The counters are kept in memory, so a
  restart clears them.
- **Register, then log in, still tells whether a name was taken.** Usernames are chosen and
  must be unique, so uniqueness can be tested: register `admin` with a random password,
  then log in with it. A failed login means the name already existed. Each name tried costs
  one login failure, which the lockout counts. Only a sign-up confirmed out of band (an
  emailed link, say) closes this fully. A new account also writes `users.json`, which a
  taken name skips: milliseconds, against the much longer hashing time.
- **`send` can confirm that a name exists.** An unknown name and a full inbox get the same
  reply, but a message that is accepted proves that the account exists, to any logged-in user.
  It can't be avoided while a sender must be told that the inbox is full. The time taken (only
  an accepted message writes the file) tells nothing the reply doesn't.
- **Anyone can fill an inbox.** Five messages from one user block everyone else until the
  owner reads some. There is no limit per sender and no way to block one.
- **`register` has no rate limit.** One client can create accounts, or test names as above,
  as fast as the password hashing allows.
- **On Windows the file modes don't apply.** `users.json` and `server.key` get their folder's
  permissions (ACLs). Inside your user profile that is usually owner-only. In a folder like
  `D:\Programming` it's often readable, and even writable, by every local account. Check
  with `icacls users.json`.
- **`server.key` is an unencrypted file.** Anyone who can read it can pose as the server.
  Keep it as private as `users.json`: it's git-ignored, but its permissions are up to you.
- **A failing disk tells taken names from free ones.** While `users.json` can't be saved,
  `register` with a taken name still gets the usual reply (nothing needs saving), and a free
  one gets "could not save". Saying "the account is ready" when it wasn't saved would be
  wrong, so the leak lasts as long as the fault, which the server log shows.
- **Any admin can make more admins**, and only the superadmin can take the role away
  (`demote`). Nothing in the app can demote the superadmin: if that account is lost or
  stolen, stop the server and edit `users.json` (the `role` and `"protected"` fields).
- **A removed name is free again.** Anyone may `register` it, and the data is keyed by
  name, so whatever was left under it would go to the new owner. `remove` deletes the
  account, its login count and its inbox, and marks the messages it sent. One gap is left,
  because the two files can't be saved in one step: if `messages.json` isn't saved, the name
  is registered again, and the server stops before any later save of that file works, then
  after the restart the new owner has the old inbox. `remove` warns the admin when that save
  fails, and the log names the error.
- **Nothing stops two servers from sharing one data folder** if they don't also share the
  port, as with two containers on the same volume. Each keeps the accounts in memory and
  overwrites the other's saves. A lock file would close this.
- **No audit trail.** The log records connects and disconnects, but not which user logged
  in, or ran `stop`, `promote`, `demote` or `remove`.

## Project structure

```
zr-client-server/
├── server.py      # TLS server: connections, start-up and shutdown
├── commands.py    # what each command does, and who may run it
├── client.py      # interactive TLS client
├── run.py         # launcher: starts server + client together
├── config.py      # shared configuration (host, port, version, ...)
├── protocol.py    # send/receive JSON message helpers
├── users.py       # user accounts with salted password hashes
├── throttle.py    # temporary lockout after failed logins
├── messages.py    # private messages: each user's unread and read messages
├── storage.py     # the atomic, owner-only JSON write the stores share
├── admin_setup.py # creates the first admin (the protected superadmin) on first start
├── Dockerfile     # the image: Python, the programs, a non-root user
├── compose.yaml   # how to run it: the data volume, the mounted certificate
├── .dockerignore  # lets only the *.py files into the image
├── .github/workflows/tests.yml  # CI: runs the tests on Linux and Windows
├── tests/
│   ├── certs/         # test-only certificates (never use them elsewhere)
│   ├── test_admin_setup.py
│   ├── test_client.py
│   ├── test_messages.py  # the messages.json store: broken files, a restart, removed users
│   ├── test_protocol.py
│   ├── test_run.py    # the launcher, with mocks (no real windows)
│   ├── support.py     # what the server tests share: certificates, base classes
│   ├── test_admin_commands.py  # users, promote, demote, remove
│   ├── test_bad_clients.py     # bad lines, silent or vanished clients
│   ├── test_message_commands.py  # send and inbox
│   ├── test_requests.py        # request shape, access levels, register and login
│   ├── test_server.py  # end to end: commands over TLS, stop, logging
│   ├── test_server_accounts.py   # accounts and the lockout over a real connection
│   ├── test_server_lifecycle.py  # the listening socket
│   ├── test_server_main.py       # start-up errors
│   ├── test_storage.py  # the atomic write: a failed save leaves no temporary file
│   └── test_users.py  # the users.json store: broken files, promote, demote, remove
├── docs/
│   ├── dev-journal/   # one learning entry per commit
│   ├── concepts/      # concept notes from questions asked while building
│   └── commands.md    # every shell command used, explained once
├── PLAN.md
└── README.md
```

## Tests

```bash
python -m unittest discover tests
```

GitHub Actions runs the same command on every push and pull request, on Ubuntu and Windows
with Python 3.10 and 3.14 (`.github/workflows/tests.yml`).

Antivirus software that scans HTTPS (for example Avast Web Shield) intercepts TLS even on
`127.0.0.1` and replaces the server's certificate with its own. The client trusts only our
certificate, so it refuses the connection and the TLS tests fail with
`CERTIFICATE_VERIFY_FAILED`. Exclude `python.exe` from HTTPS scanning, run the tests in WSL,
or rely on the CI run.
