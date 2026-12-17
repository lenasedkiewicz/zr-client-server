# Plan: Python socket client/server (no frameworks)

## Context
`D:\Programming\zr-client-server` is empty (not a git repo; Python 3.13.1 available).
The task (Polish requirements): build a client/server app over raw sockets, **no frameworks**
(standard library only: `socket`, `json`, `time`, `datetime`). The server handles commands and
answers in JSON:

| Command  | Response |
|----------|----------|
| `uptime` | server lifetime (time since start) |
| `info`   | server version + server creation date |
| `help`   | list of available commands with short descriptions |
| `stop`   | stops **both** server and client |

The user asked for this plan to be saved in the project folder, plus an initial `README.md`
and `.gitignore`.

## Step 1 — files to create right after approval
- `PLAN.md` — copy of this plan in the project folder.
- `README.md` — project description, requirements (Python 3.10+, stdlib only), how to run
  server and client, command table, protocol description, project structure.
- `.gitignore` — standard Python: `__pycache__/`, `*.py[cod]`, `.venv/`, `venv/`, `env/`,
  `.pytest_cache/`, `.coverage`, `htmlcov/`, `*.log`, `.idea/`, `.vscode/`, `.DS_Store`, `Thumbs.db`.

## Step 2 — project structure
```
zr-client-server/
├── server.py      # TLS server (TCP + TLS since step 10): connections, start-up, shutdown
├── commands.py    # CommandHandler: access levels, command table, handlers (step 23)
├── client.py      # interactive TLS client
├── run.py         # launcher: starts server + client together (step 7)
├── config.py      # shared settings and limits; read the file for the current list
├── protocol.py    # send_message / receive_message helpers (shared by both sides)
├── users.py       # UserStore: accounts with salted PBKDF2 hashes in users.json (steps 8–9, 11)
├── throttle.py    # LoginThrottle: temporary lockout after failed logins (step 12)
├── messages.py    # MessageStore: unread and read messages in messages.json (step 19, task 3.1)
├── storage.py     # write_json_atomic + StorageError, shared by the stores (step 19, task 3.1)
├── admin_setup.py # ensure_admin: first admin on first start (step 13), protected (step 19)
├── Dockerfile     # image for the server and the client (step 24)
├── compose.yaml   # data volume, mounted certificate (step 24)
├── .dockerignore  # only *.py enters the image (step 24)
├── .github/workflows/tests.yml  # CI: tests on Linux + Windows (step 17)
├── tests/
│   ├── certs/           # test-only TLS certificates (step 10)
│   ├── test_admin_setup.py
│   ├── test_client.py   # client errors and timeouts, with mocks (step 16, batch 7)
│   ├── test_messages.py # the messages.json store: broken files, a restart, removed users (step 19, task 3.1)
│   ├── test_protocol.py # framing, without sockets (step 16, task 2.2)
│   ├── test_run.py      # launcher clean-up, with mocks (step 16, batch 8)
│   ├── support.py       # shared by the server tests: test certificates, base classes (step 23)
│   ├── test_admin_commands.py   # users, promote, demote, remove, without sockets (step 23)
│   ├── test_bad_clients.py      # bad lines, silent, vanished or non-TLS clients (step 23)
│   ├── test_message_commands.py # send and inbox, without sockets (step 23)
│   ├── test_requests.py         # request shape, access levels, register/login handlers (step 23)
│   ├── test_server.py   # end to end: version, commands over TLS, stop, logging
│   ├── test_server_accounts.py  # register, login, lockout over a real connection (step 23)
│   ├── test_server_lifecycle.py # the listening socket: closed, never shared (step 23)
│   ├── test_server_main.py      # server.main(): failed start-ups give one message (step 23)
│   ├── test_storage.py  # the atomic write: failed saves leave no temporary file (step 19, task 3.1)
│   └── test_users.py    # the users.json store: broken files, promote, demote, remove (steps 19-20)
├── PLAN.md
├── README.md
└── .gitignore
```

## Step 3 — protocol (`protocol.py`)
- TCP, `127.0.0.1:65432` (in `config.py`), UTF-8.
- Every message is one JSON object terminated with `\n` (newline-delimited JSON) — solves
  TCP message framing without any library.
- Request: `{"command": "uptime"}`
- Response: `{"status": "ok", "command": "uptime", "data": {...}}` or
  `{"status": "error", "message": "Unknown command: foo"}`.
- Helpers: `send_message(sock, dict)` and `receive_message(sock_file) -> Any`
  (reads one line of bytes via `sock.makefile("rb")` and decodes it on its own, so a
  malformed line is rejected without corrupting the next). It returns any JSON value,
  `null` included, and raises `ConnectionClosed` when the connection is closed, so the end
  of the stream can't be mistaken for a message (step 16, task 4.1). The server, not
  `protocol.py`, checks that a request is an object.
- **No `\n`, no message** (task 4.2): a final line cut off by the close also raises
  `ConnectionClosed`, with `discarded` set to its size, even if it would parse. The server
  logs the size (never the bytes, which may hold a password) and tries one error reply,
  ignoring a failed send. See concept 004 for why we reject instead of tolerating it.
- **Size limit** (task 5.1): a message has at most `MAX_MESSAGE_SIZE` bytes (64 KiB, in
  `config.py`) before its `\n`, counted on the decrypted line. `receive_message` reads with
  `readline(max_size + 1)`, so memory stays bounded, and raises `MessageTooLong` for a longer
  line. The server logs the limit (never the bytes), tries one error reply and closes the
  connection: the rest of the line is still unread, and reading on would run its tail as
  the next request.

## Step 4 — server (`server.py`)
*(step 23)* The dispatch dict, the handlers and `handle_request` described here and in later
steps now live in `commands.py`.

- Class `Server` storing `start_time = clock()` at startup, where `clock` defaults to
  `time.monotonic` (step 16, task 6.1): uptime is a duration, so a system clock moved back
  must not make it negative. The clock is a `Server` argument, so tests use a fake one
  instead of sleeping. A start *date* for display would come from the wall clock.
- `socket.socket(AF_INET, SOCK_STREAM)`, `bind`, `listen`, accept loop
  (one client at a time — simple and sufficient for the spec).
- Before `bind` (step 16, task 6.3): `SO_EXCLUSIVEADDRUSE` where it exists (Windows), else
  `SO_REUSEADDR`. On POSIX, `SO_REUSEADDR` only allows a quick restart past `TIME_WAIT`. On
  Windows it would let a second server bind the port while ours listens, and take some of its
  connections. This is the same split as `socket.create_server`.
- **Start-up errors** (step 16, follow-up to task 6.3, found by `pre-review`): `main()` turns a
  failed `bind()` into one message and exit code 1, never a traceback. A taken port
  (`errno.EADDRINUSE`, which is 10048 on Windows) says to stop the other program or change
  `PORT`. Any other `OSError` prints the address and the error. `FileNotFoundError` (missing
  certificate) is an `OSError` too, so its clause comes first. `logging.basicConfig` stays
  under `__main__`, so tests can call `main()`.
- Command dispatch via a dict `{name: (handler, description)}` — `help` is generated from
  this same dict, so it always lists exactly the implemented commands.
- Handlers:
  - `uptime` → `{"uptime_seconds": 12.34, "uptime": "0:00:12"}`
  - `info` → `{"version": "0.1.1-alpha", "created": "2026-10-01"}`
  - `help` → `{"uptime": "...", "info": "...", "help": "...", "stop": "..."}`
  - `stop` → sends `{"status":"ok","command":"stop","data":{"message":"Server stopping"}}`,
    then closes the connection and the listening socket and exits the loop.
- Invalid JSON / unknown command → error response, connection stays open.
- Client disconnect → server goes back to `accept()`.
- **Idle timeout** (step 16, task 5.2): a client that sends nothing for
  `CLIENT_IDLE_TIMEOUT` seconds (120, in `config.py`) after the handshake gets one
  best-effort error reply and is disconnected, so the next client can be served. The
  timeout is set on the socket, so it ends a read with `TimeoutError`; `handle_client`
  catches that before `OSError` and never reads again (after a timeout the `makefile()`
  stream may be inconsistent).
  - **Known gap (slowloris):** the timeout limits each read, not a whole message or
    session, so a client sending one byte just under every 120 s keeps its slot. Fixing that
    needs a deadline per message, i.e. our own `recv` loop instead of `readline()`. Recorded,
    not fixed: one client at a time on localhost, and the plan keeps the concurrency model.
- `Ctrl+C` handled gracefully (close socket).
- **Owns its socket** (step 16, task 6.2): `Server.close()` (safe to call twice) and
  `with Server() as server:`, like `socketserver`'s `server_close()`. A failed `bind()` in
  `__init__` closes the half-built socket before re-raising; in `serve_forever` everything
  from `listen()` on is inside the `try` whose `finally` calls `close()`. Callers (`__main__`,
  the tests) never touch `server.sock` to clean up.

## Step 5 — client (`client.py`)
- Connects to the server, input loop: `> ` prompt, sends the typed command, pretty-prints the
  JSON reply (`json.dumps(..., indent=2)`).
- On `stop` response (or when server closes the connection) the client prints a message and
  exits → satisfies "stops server and client simultaneously".
- Handles `ConnectionRefusedError` (server not running) and `Ctrl+C` / EOF.
- *(step 16, task 7.1)* Every failure ends with a one-line message, never a traceback: any
  connect error (timeout, unreachable, unknown host), Ctrl+C away from the prompt, and a reply
  that is too long, malformed or the wrong shape. `check_response` checks the reply's shape
  first: the client trusts the server no more than the server trusts the client. After an
  unexpected reply the client disconnects, because the session state can no longer be
  trusted.
- *(step 16, task 7.2)* Every wait has a limit, each with its own message (`config.py`):
  `CONNECT_TIMEOUT` (5 s), `HANDSHAKE_WAIT_TIMEOUT` (10 s) and `REPLY_TIMEOUT` (10 s, for each
  send and reply). While the server serves another client, a new client's TCP connect still
  succeeds from the `listen()` backlog, but its TLS handshake waits for `accept()`: on timeout
  the client says the server may be busy. After a reply timeout it disconnects without
  reading again (same `makefile()` caveat as task 5.2). The prompt itself never times out.
- *(step 16, task 8.2, part 1)* The exit code says how the session ended (`config.py`, README
  "Exit codes"). `EXIT_OK` (0) when the user ends it or after `stop`, `EXIT_FAILURE` (1) for
  every failure above, and `EXIT_INTERRUPTED` (130) for Ctrl+C while connecting or waiting.
  `main()` returns the code and `__main__` calls `sys.exit(main())`, so tests check the code
  without catching `SystemExit`. This is what lets `run.py` pass on a real code (part 2).
- *(step 19, task 2.1)* `build_request` turns `<command> <username>` into a command and its
  `args` for the commands in `USERNAME_COMMANDS`. A wrong number of words prints a usage line
  and sends nothing. Any other line is still sent as it is.

## Step 6 — tests (`tests/test_server.py`, stdlib `unittest`)
- Start server in a background thread on a free port; connect a raw socket;
  assert JSON for `uptime`, `info`, `help` (keys == set of commands), unknown command → error,
  `stop` → server thread terminates.

## Step 7 — launcher (`run.py`)
Starts the server and then the client with a single command: `python run.py`.
Written in Python (stdlib `subprocess`, `socket`, `sys`, `time`, `shutil`) so it works the
same on every OS, unlike separate `.bat` / `.sh` scripts.

- **Server already running?** Try to connect to `HOST:PORT` first. If it succeeds, skip
  starting a new server (avoids "address already in use") and go straight to the client.
  - *(step 16, task 8.3)* "Something accepted a TCP connection" is not "our server
    answered". `probe_server()` does the real exchange, each step limited by
    `PROBE_TIMEOUT` (1 s): a TLS handshake with the pinned `BASE_DIR/server.crt`, then
    `help` (no login needed), checked with the client's `check_response`. It returns a
    `ServerState`:
    - `FREE`: the connect was refused, so start a server.
    - `READY`: reuse it.
    - `BUSY`: TCP connected, but the handshake timed out. Our server accepts the next
      client only when it's free, but a program that listens and never accepts looks the
      same, and the message says so.
    - `NOT_OURS`: no TLS, another certificate, or a bad reply.

    `BUSY` and `NOT_OURS` exit with `EXIT_LAUNCHER_FAILED` before anything starts. A missing
    certificate is reported up front. Each probe now shows in the server log as INFO
    connect/disconnect, not as a "TLS handshake failed" warning.
- **Start the server in its own terminal window**, so its log stays separate from the
  client prompt:
  - Windows: `subprocess.Popen([sys.executable, "server.py"], creationflags=CREATE_NEW_CONSOLE)`.
  - macOS: `osascript` telling Terminal to run `python server.py` in the project folder.
  - Linux: the first available of `x-terminal-emulator`, `gnome-terminal`, `konsole`,
    `xterm` (found with `shutil.which`).
  - No terminal available (e.g. SSH session): start the server as a background process in
    the same terminal, with its output going to `server.log`.
- **Wait until the server is ready**: try to connect every 0.1 s, give up after ~5 s with a
  clear error. This is better than a fixed `sleep`.
  - *(step 16, task 8.3)* The wait probes with `probe_server()` until `READY`. `NOT_OURS`
    ends it at once, because another program took the port. After a timeout with a window,
    it prints how to see the window's error (`python server.py` in a terminal: a console
    window closes when its program exits). It never starts a second server, because the
    first may just be slow.
- **Run the client in the current terminal** (`subprocess.run([sys.executable, "client.py"])`),
  so the user types commands where they ran `run.py`.
- **Shutdown**: `stop` already ends both processes, and the server window closes with them.
  If the user leaves the client in another way (Ctrl+C / EOF), the launcher leaves the
  server running and prints how to stop it. Only a server started in the background is
  stopped by the launcher, because it has no window of its own.
  - *(step 16, task 8.1)* That background server is stopped on **every** way out of
    `main()`: a `try` that starts before the server does, with `stop_background_server` in
    its `finally`. This covers a normal end, the start-up timeout's `sys.exit(1)`, and Ctrl+C
    while waiting for start-up, which prints "Start-up cancelled" instead of a traceback.
    Stopping escalates: `terminate()`, then `wait(timeout=STOP_TIMEOUT)` (5 s), then
    `kill()` + `wait()`. A server in a window or one already running is never touched. It is
    only probed after the client ends, to tell the user whether it is still running.
  - *(step 16, task 8.2, part 2)* **Exit code:** `main()` returns the client's exit code, and
    `__main__` calls `sys.exit(main())`. The client runs under `Popen` + `wait()`, retried on
    `KeyboardInterrupt`. Ctrl+C reaches the client in the same terminal, and the launcher
    waits for its code instead of killing it, as `subprocess.run` would. A POSIX
    `returncode` of -N (killed by signal N) becomes 128 + N. The launcher's own failures
    exit with `EXIT_LAUNCHER_FAILED` (2): no admin possible, or the start-up timeout. Ctrl+C
    before the client starts exits with `EXIT_INTERRUPTED` (130). README "Exit codes" has
    the table.
  - *(step 16, pre-review fix on batch 8)* **Ctrl+C anywhere outside the client** gives
    "Interrupted" and 130, not a traceback. `main()` wraps the launcher's body
    (`launch()`) as the last line of defence. The specific handlers inside it keep their
    messages. It covers the first probe (about 3 s against a silent peer), the stop wait
    and the exit check. A Ctrl+C during the 5 s stop wait kills the background server at
    once and is then re-raised, so the run still reports 130.
- Use `sys.executable` and paths relative to `run.py`, so it works from any working
  directory and inside a virtualenv.
- README: add a "Quick start" section with `python run.py`; keep the two-terminal
  instructions as the manual alternative.
- Tests: opening windows can't be tested reliably, so check that by hand on Windows (see
  Verification). The rest is tested in `tests/test_run.py` with `unittest.mock` (step 16,
  batch 8): no real processes, and every step `main()` takes is a mock.

## Step 8 — user accounts: register
Lets a user create an account with a password, as groundwork for login (step 9).

- **Protocol:** requests may carry an optional `"args"` object, e.g.
  `{"command": "register", "args": {"username": "alice", "password": "..."}}`.
  Every handler receives `args`; a handler raising `ValueError` becomes an error response.
- **`users.py` — `UserStore`:** keeps accounts in `users.json` (path in `config.py`,
  git-ignored). Passwords are never stored: each user gets a random 16-byte salt
  (`secrets`) and the file keeps `hashlib.pbkdf2_hmac("sha256", ...)` with 600,000
  iterations (OWASP), stored per user so the default can be raised later. Checks use
  `hmac.compare_digest`. Writes go to a temp file swapped in with `os.replace`.
- **Validation:** username 3–32 characters `[A-Za-z0-9_]`, password at least 8 characters,
  usernames must be unique.
- **Client:** `register <username>` asks for the password twice with `getpass` (not echoed).
- **Server:** `Server(users=...)` accepts a `UserStore`, so tests use a temp file and fewer
  iterations.
- **Known limitation:** passwords cross the socket in plain text (no TLS) — acceptable for
  localhost; production would wrap the socket with `ssl`.

## Step 9 — login and access control
Every command except `help`, `register` and `login` requires a logged-in user.

- **Commands:** `login <username>` (client asks for the password with `getpass`) and
  `logout`. `login` while logged in → error "Already logged in as …, logout first".
- **Dispatch dict:** entries become `(handler, description, requires_login)`. The check
  lives in one place, `handle_request`, so a new command cannot forget it; a protected
  command without a login → `{"status": "error", "message": "Login required: ..."}`.
- **`help`** is generated from the same dict, filtered: logged out → only `help`,
  `register`, `login`; logged in → every command.
- **Session per connection:** `handle_client` creates `session = {"user": None}` and passes
  it to every handler, so closing the connection logs the user out. No tokens are needed
  because TCP keeps the connection open (unlike stateless HTTP).
- **No username enumeration:** unknown user and wrong password give the same message, and
  `verify_password` runs a dummy hash for unknown users so response times match. Step 18
  extends this to `register`.
- **Client:** the prompt shows the logged-in user (`alice> `).
- **Next hardening:** TLS (done in step 10), lockout after failed logins (done in step 12).

## Step 10 — encrypted transport (TLS)
Usernames and passwords currently cross the socket in plain text (`{"command": "login",
"args": {"password": "..."}}`), the known limitation from step 8. Wrap every connection in
TLS (stdlib `ssl`) so a packet capture only sees ciphertext. Passwords at rest are already
salted PBKDF2 hashes; this adds the in-transit layer (defence in depth).

- **Layering:** TLS sits beneath the protocol, so NDJSON framing and `protocol.py` stay
  unchanged — `makefile`/`sendall` work the same on an `SSLSocket`.
- **Certificate:** self-signed, created once with OpenSSL (Python cannot generate
  certificates). In Git Bash (`openssl` is not on the PowerShell PATH):
  `MSYS_NO_PATHCONV=1 openssl req -x509 -newkey rsa:2048 -nodes -keyout server.key
  -out server.crt -days 365 -subj "/CN=localhost" -addext "subjectAltName=IP:127.0.0.1,DNS:localhost"`.
  `MSYS_NO_PATHCONV=1` stops Git Bash rewriting `/CN=...` into a Windows path; the
  `subjectAltName` must contain `127.0.0.1` or hostname verification fails.
- **`config.py`:** `TLS_CERT_FILE = "server.crt"`, `TLS_KEY_FILE = "server.key"`,
  `TLS_HANDSHAKE_TIMEOUT = 5.0`.
- **Server:** `Server(..., tls_context=None)` — default builds
  `ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)`, `minimum_version = TLSv1_2`,
  `load_cert_chain(cert, key)`; tests inject their own context (like `users=`).
  - Wrap each *accepted* connection (`wrap_socket(conn, server_side=True)`), not the
    listening socket, so one failed handshake affects only that client.
  - Handshake under `TLS_HANDSHAKE_TIMEOUT`: a client that connects and sends nothing must
    not freeze the single-client accept loop. After it, reads and sends wait at most
    `CLIENT_IDLE_TIMEOUT` (step 16, task 5.2; the socket used to go back to blocking).
  - Handshake failure (`ssl.SSLError`, `OSError`) → print one line, return to `accept()`.
    This also covers `run.py`'s readiness probe, which connects with plain TCP and closes.
  - Log "Client connected" only after a successful handshake.
  - **Fail closed:** cert or key missing → exit with a message showing the `openssl`
    command. Never fall back to plain text.
  - *(step 16, pre-review fix on batch 8)* **Unusable**, not only missing: a corrupt file,
    a non-PEM file or a key that doesn't match raises `ssl.SSLError`; a file without read
    permission, or a folder, raises `PermissionError`. Both are `OSError`s, like a failed
    bind, so the server loads the TLS context in its own `try` before `Server()` binds,
    and `Server()`'s `except OSError` means only "could not listen". The client and the
    launcher load the certificate instead of checking that it exists, and catch any
    `OSError` after `FileNotFoundError`. Each names the file and how to fix it.
- **Client:** `ssl.create_default_context(cafile=TLS_CERT_FILE)` — certificate and hostname
  verification stay on, and only our certificate is trusted (pinning); then
  `wrap_socket(sock, server_hostname=HOST)`. Missing `server.crt` or a failed verification
  → clear message, exit.
- **`run.py`:** no change expected (its probe is plain TCP, handled above); confirm by hand.
- **`.gitignore`:** `/server.crt`, `/server.key` (anchored to the root, so `tests/certs/`
  is not hidden), `*.pem` — the real key is never committed.
- **Tests:** every existing test runs over TLS. New: a plain-TCP client gets no reply and
  the server keeps serving the next (TLS) client; a client trusting a different
  certificate fails verification; a silent client is dropped after the handshake timeout.
  - **Test certificates — decided (a):** a clearly labelled test-only pair in
    `tests/certs/` (`test-server.crt`/`.key`, plus `other.crt` without its key), valid for
    100 years, as CPython's test suite does — deterministic, works without `openssl` on
    PATH; secret scanners will flag the private key, which is expected and harmless.
    Rejected (b): generate in `setUpClass` with `openssl` and skip when it is not found —
    the suite would silently skip in a PowerShell without `openssl`.
- **Docs:** README — one-time certificate step in setup, protocol section says "NDJSON over
  TLS"; `docs/commands.md` — `openssl req` and `MSYS_NO_PATHCONV`.
- **Trade-offs / when you'd differ:** a self-signed pinned cert suits one known server;
  public services use a CA-issued certificate (e.g. Let's Encrypt), and production apps
  often terminate TLS at a reverse proxy instead of in the app. A challenge-response login
  (SCRAM, RFC 5802) would keep the password off the wire without certificates, but leaves
  usernames and all other traffic readable.
- **Later chunks:** `users.json` permissions (done in step 11), rate limiting / lockout
  after failed logins (done in step 12).
- **Commit:** `feat: encrypt client/server traffic with TLS`.

## Step 11 — restrict users file permissions
`users.json` holds every salt and PBKDF2 hash. Created with plain `open()`, it gets mode
`0o644` on Linux/macOS (umask `022`), so any local user could copy the hashes and guess
passwords offline.

- **`config.py`:** `USERS_FILE_MODE = 0o600` (owner read/write only).
- **`users.py`:** `_save()` creates the temp file with `os.open(tmp, O_WRONLY | O_CREAT |
  O_TRUNC, USERS_FILE_MODE)` + `os.fdopen`; `os.replace` keeps the mode. Set at creation,
  not with a later `os.chmod`, so the hashes are never briefly world-readable.
- **Windows:** the mode only sets the read-only flag; access is governed by ACLs (the user
  profile is owner-only by default). No ACL changes in this step.
- **Test:** after `register`, `stat.S_IMODE(os.stat(path).st_mode) == 0o600`; skipped on
  Windows, run under WSL/Linux.
- **Known gaps:** an existing `0o644` file is fixed on its next save; a stale
  `users.json.tmp` left by a crash keeps its old mode. *(Step 16, task 9.2)* On Windows the
  file gets its folder's ACL, which is owner-only only inside the user profile. This repo on
  `D:\` gives `Authenticated Users` modify rights to `users.json` and `server.key`
  (`icacls`). The README "Security assumptions" section records this. A fix is still to be
  decided, because the stdlib can't set ACLs.
- **Commit:** `feat: create users file with owner-only permissions`.

## Step 12 — lock out logins after repeated failures
`login` accepts unlimited guesses, so a script can try a password list against one account
(online brute force). PBKDF2 protects a stolen file (offline); this protects the protocol.

- **`config.py`:** `MAX_FAILED_LOGINS = 5`, `LOGIN_LOCKOUT_SECONDS = 60`.
- **`throttle.py` — `LoginThrottle`:** in-memory `failures` and `locked_until` dicts keyed
  by username. `check(username)` raises `ValueError("Too many failed logins, try again in
  N s")` while locked and clears an expired lockout; `record_failure` locks the name after
  the limit; `record_success` resets it. Times come from `time.monotonic()` (immune to
  system clock changes); `clock` is a parameter so tests move time without sleeping.
- **Server:** `Server(..., login_throttle=None)` (injected like `users=`). `cmd_login`
  rejects a non-string username, calls `check` **before** hashing (a locked name costs no
  PBKDF2 work), then records the result.
- **Decisions:** count per username, not per connection (reconnecting would reset it) or IP
  (meaningless on localhost, shared behind NAT); count unknown usernames too, so a lockout
  doesn't reveal which accounts exist; temporary, not permanent, so nobody can lock a user
  out for good (still possible for 60 s at a time — real systems add CAPTCHA, MFA or a
  reset-by-email path).
- **Tests:** lockout after the limit, survives reconnect, per username, expires (fake
  clock), success resets the count, unknown and existing usernames get the same message.
- **Known gaps:** state is lost on restart; the dicts grow with every guessed username
  (fine for one process, a production server would use a shared store with expiry, e.g.
  Redis with TTL, or limit at a reverse proxy).
- **Commit:** `feat: lock out logins after repeated failures`.

## Step 13 — create an admin account on first start
Groundwork for admin-only commands. The first admin can't be created over the network
(nobody has admin rights yet), so access to a terminal on the server machine is the proof
of authority, like Django's `createsuperuser` or Jenkins' first-run setup.

- **`config.py`:** `ROLE_USER = "user"`, `ROLE_ADMIN = "admin"`.
- **`users.py`:** `create_user(..., role=ROLE_USER)` stores `"role"` in the record;
  `has_admin()`. A record without `"role"` (written before this step) counts as a user, so
  an existing `users.json` needs no migration.
- **`admin_setup.py` — `ensure_admin(store, ask_username, ask_password, interactive)`:**
  does nothing if an admin exists; otherwise asks for a username and the password twice
  (`getpass`) and creates the admin, asking again after invalid input. An existing username
  is rejected, not promoted (promotion is a later command). No terminal → `RuntimeError`.
  The prompts are parameters, so tests answer them without a keyboard.
- **Trigger:** "no admin exists", not "no users file", so a `users.json` from earlier steps
  also gets an admin.
- **`server.py`:** after the certificate check, before `serve_forever`; no terminal or
  Ctrl+C → message and exit 1.
- **`run.py`:** calls `ensure_admin` in the user's terminal *before* opening the server
  window; a prompt in the new window would outlast the 5 s startup wait.
- **Rejected:** "first registered user becomes admin" (anyone could win that race).
- **Known gaps:** the server reads `users.json` only at startup, so editing it while the
  server runs is lost on the server's next save; the role is stored but not used yet.
- **Next:** `promote <username>` and admin-only commands (e.g. `stop`), planned in Step 19.
- **Commit:** `feat: create an admin account on first start`.

## Step 14 — versioning (`config.py`)
- Adopt Semantic Versioning 2.0.0 (`MAJOR.MINOR.PATCH[-pre-release]`). Start at
  `0.1.0-alpha`: `0.x` = initial development, `-alpha` = unstable pre-release.
- `SERVER_VERSION` in `config.py` stays the single source of truth; `info` reports it.
  Bump it with every release (new command → `MINOR`, bug fix → `PATCH`, breaking protocol
  change → `MAJOR`; before `1.0.0` breaking changes may bump `MINOR`).
- Test: `SERVER_VERSION` matches the official SemVer regex.

## Step 15 — triage secret-scanner findings (GitGuardian on PR #1)
GitGuardian flagged 2 "secrets" in PR #1. Triage first: a real leak, a test credential and
a false positive each need a different response.

| ID | Detector | File (commit) | Expected verdict |
|----|----------|---------------|------------------|
| 38017644 | Generic Private Key | `tests/certs/test-server.key` (`d8ae1f9`) | test credential, public on purpose (see `tests/certs/README.md`) |
| 38410419 | Generic Password | `admin_setup.py` (`6dd15b5`) | probably a false positive on `password = ask_password("Password: ")`; there is no literal |

- **Confirm:** open "View secret" for each finding in the GitGuardian dashboard. If either is
  a real value, it is a leak: remove it from the code and follow "If it were a real leak".
- **Resolve:** mark 38017644 as a test credential and 38410419 as a false positive, so the
  PR check passes.
- **Decide:** whether to add a repo config so GitGuardian skips `tests/certs/`. Look up the
  exact file name and key in GitGuardian's docs then; don't guess.
- **Keep the test key in git:** stdlib `ssl` can't create certificates. Generating one at
  test time would make the suite depend on the `openssl` binary.
- **Prevention (ask first):** a pre-commit secret scan (`ggshield`, `detect-secrets`) is
  third-party dev tooling, not an app dependency. It needs the owner's explicit OK.
- **Rejected:** rewriting history. Neither finding is a real secret, and rewriting the
  pushed PR branch would need a force-push (see dev journal 008).
- **If it were a real leak (learning material):** 1) **revoke/rotate first**: once
  pushed, the secret must be treated as compromised, since forks, clones and caches keep
  it; 2) only then rewrite history to remove it; 3) force-push and get every clone
  re-cloned; GitHub may also need a support request to purge cached views and PR refs.
  - [Removing sensitive data from a repository](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository): GitHub Docs, the full procedure with `git filter-repo --sensitive-data-removal`, its side effects (new hashes, affected PRs), and "rotate first"
  - [git-filter-repo](https://github.com/newren/git-filter-repo): the tool the git project recommends (a single Python script)
  - [git filter-branch, WARNING](https://git-scm.com/docs/git-filter-branch): why the old built-in tool is no longer recommended
  - [BFG Repo-Cleaner](https://rtyley.github.io/bfg-repo-cleaner/): a simpler, faster alternative for deleting files or replacing passwords across history
  - [Rewriting Git history cheatsheet](https://blog.gitguardian.com/rewriting-git-history-cheatsheet/): GitGuardian, from `--amend` on a local commit to `filter-repo` on a pushed one, plus team coordination
  - [OWASP Secrets Management Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html): sections 8–9, detection (pre-commit) and incident response (revoke, rotate, audit)
- **Commit:** `chore: resolve secret-scanner findings` (plus a dev-journal entry on secret
  triage and history rewriting).

## Step 16 — address the 2026-10-21 mentoring code review
The review (master @ `66cac5d`) found two critical bugs: one failed send, or one line of
bad bytes, stops the whole server. It also found several important issues (no message
size limit or idle timeout, `null` read as end of stream, wall-clock uptime,
`SO_REUSEADDR` on Windows, the launcher leaving its server running) and recommended
clean-ups. Full plan: [`docs/plans/001-code-review-2026-10-21.md`](docs/plans/001-code-review-2026-10-21.md).

- **Shape:** 9 batches of 2–3 tasks. One batch = one branch = one PR; one task = one
  commit through `learn-by-commit`. Critical fixes come first (batch 1), then test
  foundations (batch 2).
- **Every server fix** adds a test that fails first, and ends by checking that a new client
  still gets an answer.
- **Out of scope:** changing the concurrency model (one client at a time stays; limits and
  timeouts are added instead). YAGNI.
- **Logging (task 3.1):** server events go through `logging`, configured only under
  `__main__` in `server.py` (`LOG_LEVEL`, `LOG_FORMAT` in `config.py`); `INFO` for
  connect/disconnect and start/stop, `WARNING` for a failed handshake or a lost connection.
  Requests are never logged, because `login` and `register` carry passwords. Messages for the
  person at the terminal (missing certificate, admin setup) stay `print`.
- **Pre-review skill:** the seven checklist skills first planned here (`error-handling-review`,
  `negative-tests`, `trust-boundary-check`, `resource-lifecycle`, `logging-conventions`,
  `cross-platform-check`, `docs-drift-check`) became one skill with one section each:
  `.claude/skills/pre-review/SKILL.md`. Run it on a branch before opening a PR. It reports
  findings as `file:line` and fixes nothing. After each review, add what it missed.
- **Commit:** `docs: plan fixes for the 2026-10-21 code review (step 16)`.

## Step 17 — continuous integration (GitHub Actions)
The suite can't run on the owner's Windows machine: Avast's HTTPS scanning intercepts every
local TLS connection (IPv4, IPv6, even `socketpair()`) and re-signs it, and the pinned client
correctly rejects it. Test-only workarounds (trust the Avast root, turn off verification)
would break the tests they're meant to run, so the tests move to a clean machine instead.

- **`.github/workflows/tests.yml`:** on every push and pull request, run
  `python -m unittest discover tests -v`.
- **Matrix:** `ubuntu-latest` and `windows-latest` × Python `3.10` (the promised minimum;
  end of life in October 2026, so raising it is a later decision) and `3.14` (current).
  Linux runs the owner-only file mode test that Windows skips; Windows checks the
  Windows-only paths. `fail-fast: false`, so one red job doesn't hide the others.
- **Security:** `permissions: contents: read`; actions pinned to a full commit SHA with the
  version in a comment (a tag can be moved), `timeout-minutes: 10` against a hung socket test.
- **Stdlib-only rule:** unaffected. The actions are CI tooling, not app dependencies.
- **README:** status badge, CI note, and the antivirus symptom with its fixes.
- **Commit:** `ci: run the test suite on GitHub Actions (Linux and Windows)`.

## Step 18 — register doesn't reveal existing usernames
Found by the batch 9 pre-review (checklist item J1). `login` hid which usernames exist, but
`register` answered "User already exists: <name>", so the hiding was worth nothing.

- **`users.py`:** `create_user` hashes the password *before* the existence check, so a
  taken name costs the same PBKDF2 work as a free one. A taken name raises
  `UserExistsError`, a `ValueError` subclass.
- **`server.py`:** `cmd_register` catches `UserExistsError` and gives the reply of a new
  account: "If '<name>' was free, the account is ready. Log in to continue." Format and
  password-length errors stay: they don't depend on which accounts exist.
- **`admin_setup.py`:** unchanged. The operator at the server's terminal is trusted and
  still sees "User already exists".
- **Tests:** the same reply for a taken and a free name, with the old password still valid;
  the hash runs once for a taken name (counted with a mock, not timed); the store still
  raises `UserExistsError`.
- **Known gap:** register, then log in, still tells whether a name was taken. That is the
  price of chosen, unique usernames. README "Security assumptions" records it.
- **Commit:** `fix: give the same register reply whether or not the name is taken`.

## Step 19 — user management, roles and private messages
The task's next requirements: user management; two enforced roles (`admin` may do
everything, `user` only their own data); private messages of up to 255 characters, with an
unread inbox of 5 whose sender is told when it is full. Full plan:
[`docs/plans/002-users-roles-messages.md`](docs/plans/002-users-roles-messages.md).

- **Shape:** 4 batches of 3 tasks: roles that are enforced (`feat/roles`), account
  management for admins, sending messages, reading and deleting them. One batch = one
  branch = one PR; one task = one commit through `learn-by-commit`.
- **Decisions (2026-12-01):** the first admin is a protected superadmin (a flag, not a third
  role); only the superadmin demotes admins, and no admin can be removed; admins can't read
  messages; messages live in their own git-ignored `messages.json`; the limit counts
  characters; reading moves a message to a numbered read list (max 10), and `delete <n>` or
  `delete all` clears it; a full inbox and an unknown recipient get one reply, "Inbox is
  full or user does not exist". (Task 3.2: that hides names only when a message is refused;
  an accepted one confirms the name. README "Known gaps" records it.)
- **Out of scope:** `passwd`, notifications, encryption at rest, concurrent clients.
- **Version:** new features, so the last batch bumps to `0.2.0-alpha`.
- **Commit:** `docs: plan user management, roles and private messages (step 19)`.

## Step 20 — fixes from the batch 1 pre-review
`pre-review` on `feat/roles`, plus one crash it missed because it was outside the diff.
One fix per commit, test first.

- **A failed save stops the server** (critical, existed before batch 1). `_save`'s
  `OSError` escaped `handle_request`, which runs outside the `try` in `handle_client`, so
  one failed `register` closed the listening socket. Now `_save` raises `StorageError` (not
  a `ValueError`: its message has a path), `create_user` and `mark_superadmin` undo their
  change in memory, and `handle_request` logs a warning (command name only) and replies
  "The server could not save the change". The session and the server go on. Known gap:
  while saves fail, `register` answers a taken name as usual and a free one with the error.
  Commit: `fix: keep serving when the users file can't be saved`.
- **A failed save at start-up ends in a traceback** (important, made more likely by task
  1.2, which writes the file on every start with an older `users.json`). `server.main` and
  `run.start_server` catch `StorageError` from `ensure_admin`, print it with
  `SAVE_FAILED_HINT` and exit (1 and 2). The server refuses to start rather than fail at
  its first `register`. `ensure_admin`'s docstring now says what it writes and raises.
  Commit: `fix: explain a users file that can't be saved at start-up`.
- **Docs drift:** concept 005 still said any logged-in user may `stop`; the `users` help
  text promised "every" account; the project trees didn't mention the superadmin.
  Commit: `docs: fix drift found by the batch 1 pre-review`.
- **A broken `users.json` is a traceback, or a `KeyError` at login** (existed before
  batch 1). `_load` trusted the file. It now raises `UsersFileError` (chained to the
  original error) for a file that can't be read, isn't UTF-8 JSON, isn't an object, or has
  a record without a hex `salt` and `hash` and a positive whole `iterations`. `role` and
  `protected` aren't checked: odd values grant nothing. `server.main` loads the store
  before binding, so an unreadable file is no longer reported as a port problem; both entry
  points print the error and `BROKEN_FILE_HINT` and exit (1 and 2).
  Commit: `fix: refuse to start with a broken users file`.
- **The users file check had two gaps** (second pre-review, 2026-12-08). An `iterations` too
  large for PBKDF2 loaded, then stopped the server at that account's login; deeply nested
  JSON raised `RecursionError`, at load or (about 1,500 levels) only at the next save.
  `_load` now refuses all of these with `UsersFileError`: `iterations` may be at most
  `MAX_PBKDF2_ITERATIONS` (6,000,000, so a login still ends within the client's
  `REPLY_TIMEOUT`), and a record may not hold lists or objects.
  Commit: `fix: refuse a users file with huge iterations or deep nesting`.
- **A failed save left password hashes behind** (second pre-review, 2026-12-08).
  `users.json.tmp` stayed on disk and wasn't git-ignored. `_save` now deletes it on any
  failure, Ctrl+C included, and `.gitignore` covers `users.json*`: a killed process can't
  clean up, and an operator's `users.json.bak` holds the same hashes.
  Commit: `fix: don't leave password hashes behind after a failed save`.
- **An unusable password got an internal error** (second pre-review, 2026-12-08). A lone
  surrogate made `encode` raise `UnicodeEncodeError`, a `ValueError`, so its text became the
  reply, and a login skipped the lockout counter. `create_user` now refuses such a password,
  and `verify_password` treats it as wrong.
  Commit: `fix: reject a password that can't be encoded with a clear message`.
- **Docs drift** (second pre-review): the launcher told everyone to type `stop`, and checks 5
  and 7 below didn't know which commands are admin-only.
  Commit: `docs: fix drift found by the second pre-review`.
- **Dead record checks** (second pre-review): `_load` guarantees that every record is an
  object, so the later `isinstance(record, dict)` checks and the test for one are gone.
  Commit: `refactor: drop record checks that loading already guarantees`.

## Step 21 — fixes from the batch 2 pre-review
`pre-review` on `feat/user-management` (promote, demote, remove), 2026-12-09. The code was
clean; three doc passages and one test name had drifted.

- **Docs drift:** the README's security table still listed three access levels, and its
  "First use" section promised `demote` as a later step after it had shipped; the plan's
  "Commands" section listed three levels too. A test named "lists all commands" no longer
  did: a regular admin doesn't see `demote`.
  Commit: `docs: fix drift found by the batch 2 pre-review`.

## Step 22 — fixes from the batch 3 pre-review
`pre-review` on `feat/messages-send` (the message store, `send`, `inbox`), 2026-12-12. One
fix per commit.

- **Tests read the real `messages.json`** (important). Seven tests built a `Server` without
  `messages=`, so its default `MessageStore()` opened `messages.json` in the folder the suite
  ran from: the project folder, with the real private messages. A broken file there failed 21
  unrelated tests, and a test that sent a message would have written to it. Each of them now
  passes a store in its own temporary folder.
  Commit: `test: keep every test server off the real messages.json`.
- **Docs drift:** the `StorageError` docstring promised that every store undoes its change
  when a save fails, but `MessageStore.forget_user` deliberately doesn't (task 3.1). It now
  says only that the file wasn't written, and points to each method. The `pre-review` skill's
  file table had no row for `messages.py` or `storage.py`.
  Commit: `docs: fix drift found by the batch 3 pre-review`.
- **A refused `send` had no control question** (C3). The network test checked the same
  session, not a new client. A deliberately broken server (a refused message closes the
  listener) was caught only by the cleanup's `stop_server`, which skips its connection when
  the server thread has died. The test now ends with `assert_server_still_serves()`.
  Commit: `test: check that a new client is served after a refused send`.

## Step 23 — split long files for readability
Several files had grown past what fits in one read (about 150 lines is the point to look,
not a rule). Each split is a move: no behaviour and no assertion changes (tests change only
where they name something that moved), and the suite must run the same tests with the same
results before and after. A file that is long but does one
job (`users.py`, `messages.py`, `client.py`) stays whole. Branch `refactor/split-long-files`,
stacked on `feat/messages-send`. One commit per task.

- **23.1** `tests/test_server.py` (1556 lines, 7 classes) split by subject into
  `test_requests`, `test_admin_commands`, `test_message_commands` (handlers, no sockets),
  `test_server_accounts`, `test_bad_clients`, `test_server_lifecycle`, `test_server_main`
  and a shorter `test_server`. The fixtures they share move to `tests/support.py`:
  `HandlerTestCase` and `NetworkTestCase`, imported as `tests.support`.
  Commit: `refactor: split test_server.py into files by subject`.
- **23.2** `server.py` (569 lines): command handlers, access levels and `handle_request` move
  to `CommandHandler` in `commands.py`; `Server` keeps sockets, TLS, sessions and `main`. The
  handler gets a `stop` function, not the `Server`, so it knows nothing about sockets. Its
  logger is `server.commands`, a child of `server`, so the log tests still see its records.
  Commit: `refactor: move command handling out of server.py`.
- **23.3** `tests/test_run.py`: launcher tests apart from probe and wait tests.
- **23.4** `run.py`: `ServerState`, `probe_server` and `wait_for_*` move to `launcher_probe.py`.

## Step 24 — run in Docker (local use)
`Dockerfile`, `compose.yaml` and `.dockerignore` run the server and the client in one
container, with no change to the Python code. Docker is optional: `python run.py` works as
before, and the app still has no third-party packages. Branch `feat/docker`, stacked on
`refactor/split-long-files`.

- **The client runs inside the container** (`docker compose exec`). The server stays on
  `127.0.0.1`, which in a container is the container's own, so no port is published.
- **The programs run from `/data`**, a named volume, with the code in `/app`. The volume
  holds the folder, not `users.json` alone, because `os.replace` can't replace a mounted file.
- **The certificate pair is mounted read-only**, never copied into the image.
- **`STOPSIGNAL SIGINT`**: process 1 ignores an unhandled SIGTERM, and SIGINT already leads to
  a clean shutdown.
- **No restart policy and no health check**: the first could undo `stop`, the second would use
  the only client slot.
- **Known gap**: two containers on one volume overwrite each other's saves (README, "What
  isn't"). A lock file would be its own task.

Commit: `feat: run the server and client in Docker`.

## Verification
1. `python server.py` in terminal 1, `python client.py` in terminal 2.
2. Type `help`, `info`, `uptime` (twice — value grows), `foo` (error) → check JSON output.
3. Log in as the admin and type `stop` → both processes exit cleanly.
4. `python -m unittest discover tests` → all pass. *(step 17)* The GitHub Actions run for
   the branch is green on all four jobs.
5. `python run.py` → a server window opens and the client prompt appears in the current
   terminal; `stop` as the admin closes both. Run `python run.py` again while a server is already
   running → it reuses that server instead of starting a second one.
6. In the client: `register alice` → password prompts do not echo what you type; a
   mismatch is rejected locally; `register alice` again → the same reply as the first time
   *(step 18)*, and `login alice` with the second password fails;
   `users.json` contains a salt and hash, not the password.
7. Logged out: `help` lists only `help`, `register`, `login`; `uptime` → "Login required".
   `login alice` with a wrong password → "Invalid username or password"; with the right
   one → prompt becomes `alice> ` and `help` leaves out the admin commands.
   *(step 19)* `stop` as `alice` → "Admin only", and the session goes on (`info` works).
   `users` as `alice` → "Admin only"; as the admin → every account with its role, the
   admin `"protected": true`, and no `hash` or `salt`.
   `promote alice` as `alice` → "Admin only"; `promote` alone as the admin → a usage line;
   `promote nobody` → "No such user"; `promote alice` → "alice is now an admin", and `alice`
   can run `users`.
   `demote alice` as `alice` (an admin now) → "Superadmin only", and `help` doesn't list
   `demote`. As the first admin: `demote root` (your own name) → "The superadmin can't be
   demoted"; `demote alice` → "alice is now a regular user"; in `alice`'s session, still
   open, `users` → "Admin only"; `demote alice` again → "alice is not an admin".
   As the first admin: `remove root` → "Admins can't be removed"; `remove alice` → "alice
   has been removed"; `users` no longer lists her; `logout`, then `login alice` → "Invalid
   username or password"; `register alice` with a new password works, and so does logging in.
   `logout` → back to `> `.
8. *(step 10)* Without `server.crt`/`server.key` the server refuses to start and prints the
   `openssl` command. With them, client and server work as before; a capture (Wireshark on
   the loopback adapter) shows TLS records, not JSON or the password. `python run.py` still
   starts cleanly.
9. *(step 12)* `login alice` with a wrong password 5 times → the 6th attempt, even with the
   right password, says "Too many failed logins, try again in N s"; reconnecting doesn't
   help; after a minute the right password works.
10. *(step 13)* With no admin in `users.json` (e.g. move it away), `python server.py` asks
    for an admin username and password before listening; the record has `"role": "admin"`
    and *(step 19)* `"protected": true`. The next start asks nothing. Delete the
    `"protected"` line by hand and start again → "Marked admin '<name>' as protected
    (superadmin)", and the line is back. `python run.py` asks in the current terminal, then
    opens the server window. Ctrl+C at the prompt → "Admin setup cancelled", server not
    started.
11. *(step 20)* With the server running, create a folder named `users.json.tmp` next to
    `users.json` (every save now fails). `register bob` → "The server could not save the
    change…", the server log shows a warning, and `info` still works. Remove the folder:
    `register bob` works.
12. *(step 19, task 3.1)* Register `bob`, stop the server, and save this as `messages.json`:
    `{"ghost": {"next_number": 1, "unread": [], "read": []}, "bob": {"next_number": 1,
    "unread": [], "read": []}}`. `python server.py` → "messages.json: dropped what was kept
    for accounts that no longer exist: ghost". As the admin, `remove bob` → "bob has been
    removed", and `messages.json` is `{}`. Change the file to `[]` and start again → the
    server refuses, naming `messages.json`. Delete the file afterwards.
13. *(step 19, task 3.2)* Register `alice` and `bob`. As `alice`: `send bob` → a usage line;
    `send bob Cześć,  Bob!` → "Message sent to bob", and `messages.json` has the text with
    both spaces (`ś` and `ć` are stored as `\u015b` and `\u0107`). Send four more, and the
    sixth → "Inbox is full or user does not exist"; `send nobody hi` → the same reply.
    `inbox` as `bob` → `"unread": 5` and an empty `"read"` list; as `alice` → `"unread": 0`.
    Logged out → "Login required".
14. *(step 24)* With Docker running: `docker compose build`, then `docker compose run --rm
    server` → asks for an admin without echoing the password; Ctrl+C after "Server listening"
    → "Server stopped". `docker compose up -d`, then `docker compose exec server python
    /app/client.py` → the prompt; log in and `register bob`. `docker compose down` takes about
    a second, not ten. `up -d` again → `bob` can still log in. `stop` as the admin →
    `docker compose ps -a` shows `Exited (0)`.

## Assumptions (adjustable)
- Code, comments, README and messages in English.
- Single client at a time (spec does not require concurrency).
- `git init` is not run unless requested.
