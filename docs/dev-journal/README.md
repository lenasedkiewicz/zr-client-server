# Dev journal

One entry per commit, written with the `learn-by-commit` skill
(`.claude/skills/learn-by-commit/SKILL.md`). Each entry explains the change, how it fits
`PLAN.md`, the commands used, verified reading, and a quiz.

Steps 1–7 of `PLAN.md` were built before the journal started and have no entries.

## Entries

<!-- - NNN · YYYY-MM-DD · [Title](NNN-slug.md): one-line hook -->
- 001 · 2026-10-05 · [Register user accounts with salted PBKDF2 hashes](001-register-user-accounts.md): store hashes, never passwords (salt, slow hash, constant-time check)
- 002 · 2026-10-05 · [Login, logout and access control](002-login-and-access-control.md): authentication vs authorisation, one login check in the dispatcher, per-connection sessions
- 003 · 2026-10-08 · [Encrypt client/server traffic with TLS](003-tls-encrypted-transport.md): TLS under NDJSON, pinned self-signed cert, fail closed, per-connection handshake with timeout
- 004 · 2026-10-14 · [Create the users file with owner-only permissions](004-owner-only-users-file.md): least privilege, mode set at creation (no chmod race), skip on Windows
- 005 · 2026-10-15 · [Lock out logins after repeated failures](005-login-lockout.md): online vs offline attacks, count per account, temporary lock, monotonic clock injected for tests
- 006 · 2026-10-16 · [Create an admin account on first start](006-admin-on-first-start.md): bootstrap trust out of band, safe default role, injected prompts
- 007 · 2026-10-19 · [Report an alpha SemVer version in info](007-alpha-version-in-info.md): 1.0.0 → 0.1.0-alpha, guarded by the official SemVer regex
- 008 · 2026-10-21 · [Merge master into feature/admin (merge vs rebase)](008-merge-master-into-feature.md): merge keeps pushed history, rebase rewrites it; IDs numbered on two branches collide in meaning, not in git
- 009 · 2026-10-25 · [A failed send ends only that connection](009-failed-send-ends-only-that-connection.md): narrow try blocks, a sibling except can't help, and a deterministic RST test with threading.Event
- 010 · 2026-10-26 · [Malformed input gets an error reply, never a crash](010-malformed-input-gets-an-error-reply.md): read bytes, decode per line, catch ValueError + RecursionError; a text stream loses the line after a decode error
- 011 · 2026-10-29 · [Wait for the server to listen before connecting](011-wait-for-the-server-to-listen.md): a threading.Event set after listen() replaces guessing; sync on a signal, not on time
- 012 · 2026-10-30 · [Register test cleanups with addCleanup](012-register-test-cleanups.md): register the undo right after the do; LIFO cleanups that run after a failed setUp and survive each other's errors
- 013 · 2026-11-02 · [Unit-test request handling and the protocol without sockets](013-unit-tests-without-sockets.md): fix the upside-down test pyramid; BytesIO as a fake, Mock as a spy, end-to-end kept for wiring
- 014 · 2026-11-03 · [Make the SemVer check strict](014-strict-semver-check.md): `\d` is Unicode and `$` forgives a trailing newline in Python; re.ASCII + fullmatch, and watch the negative test fail first
- 015 · 2026-11-04 · [Run the tests on GitHub Actions](015-ci-on-github-actions.md): antivirus TLS interception caught by pinning; CI on clean Linux + Windows, matrix ends, SHA-pinned actions
- 016 · 2026-11-05 · [Log server events with logging instead of print](016-logging-instead-of-print.md): the entry point owns the configuration; NullHandler keeps imports quiet; a TLS 1.3 race that print had hidden
- 017 · 2026-11-06 · [Drop redundant exception classes and an unused constant](017-drop-redundant-exception-classes.md): a parent already matches its subclasses; keep the narrowest class that is still correct, and a subclass only in its own clause
- 018 · 2026-11-09 · [Tell a closed connection apart from a null message](018-closed-connection-vs-null-message.md): the semipredicate problem; end of stream raised out of band, so `null` is just data the server rejects
- 019 · 2026-11-11 · [Reject an unterminated final frame](019-reject-unterminated-final-frame.md): no `\n`, no message; log the size, never the bytes; a best-effort reply that fails quietly
- 020 · 2026-11-13 · [Limit the size of one message](020-limit-message-size.md): read one byte past the limit; on an over-long line reply and close, because the unread tail would be the next request
- 021 · 2026-11-16 · [Drop clients that stay idle too long](021-idle-timeout.md): a timeout on every read frees the single slot; TimeoutError before OSError; slowloris recorded as a known gap; Windows drops the last reply on reset
- 022 · 2026-11-17 · [Measure uptime with a monotonic clock](022-uptime-monotonic-clock.md): wall clock for "what time is it", monotonic for "how long"; an injected fake clock replaces a sleep in the test
- 023 · 2026-11-18 · [Give the server an explicit close and guard start-up](023-server-close-and-guarded-startup.md): a `finally` only covers its own `try`, so protection starts right after the acquire; the owner closes; test "closed", not "rebindable", on Windows
- 024 · 2026-11-19 · [Stop a second server binding the same port on Windows](024-exclusive-port-on-windows.md): `SO_REUSEADDR` means "restart past TIME_WAIT" on POSIX but "share a taken port" on Windows; reproduce first, then feature-detect `SO_EXCLUSIVEADDRUSE`
- 025 · 2026-11-19 · [Show clear client messages for network and reply errors](025-client-error-messages.md): list every failure, give each a message; validate replies at the trust boundary with `check_response`; catch specific exceptions, and Ctrl+C in one outer handler
- 026 · 2026-11-20 · [Time out and explain when the server does not answer](026-client-timeouts.md): the OS accepts into the backlog, the program may not; one timeout per phase, set before `wrap_socket`; TimeoutError before OSError
- 027 · 2026-11-21 · [Explain a taken port instead of a traceback](027-explain-a-taken-port.md): a fix can move the failure, not remove it; narrow `except` before broad; compare `errno`, not localised text; keep `__main__` thin so tests can call `main()`
- 028 · 2026-11-21 · [Always stop the background server the launcher started](028-always-stop-the-background-server.md): the `try` starts before the acquire; terminate, wait with a limit, then kill and wait; `sys.exit` is an exception a `finally` sees; own only what you started
- 029 · 2026-11-23 · [Exit non-zero when the client fails](029-client-exit-codes.md): a message is for people, the exit code for programs; 0 / 1 / 130 (128 + SIGINT); return the code from `main()`, exit in `__main__`; read the code before trusting the plan
- 030 · 2026-11-23 · [Exit with the client's exit code](030-launcher-exit-codes.md): a wrapper passes the child's code on and keeps its own (2) for its own failures; on Ctrl+C wait, don't kill; -N becomes 128 + N
- 031 · 2026-11-24 · [Confirm the protocol before reusing a server on the port](031-confirm-the-protocol-before-reuse.md): a TCP connect is not "our server answered"; probe with a pinned TLS handshake and `help`; FREE / READY / BUSY / NOT_OURS; say only what you know
- 032 · 2026-11-24 · [Cover off-protocol replies in the launcher's probe](032-probe-reply-tests.md): every `except` branch is a behaviour; a fake TLS peer with the test key; prove the tests with hand mutations, and check each mutation changed the file
- 033 · 2026-11-24 · [Explain an unusable TLS certificate instead of a traceback](033-unusable-certificate.md): load it, don't check it (EAFP, TOCTOU); `ssl.SSLError` is an `OSError`, so a broad bind clause called it "Could not listen"; narrow clauses first
- 034 · 2026-11-25 · [Explain a certificate that can't be read](034-unreadable-certificate.md): `PermissionError` is a third `OSError` from loading; one `try` per step whose errors mean different things, so the bind clause can't catch it; mock what differs between systems
- 035 · 2026-11-25 · [Handle Ctrl+C anywhere in the launcher](035-ctrl-c-anywhere-in-the-launcher.md): specific handlers inside, one catch-all at the entry point; catch `KeyboardInterrupt`, never `BaseException`; on Ctrl+C while stopping, kill, then re-raise
- 036 · 2026-11-27 · [Document the server's trust assumptions](036-trust-assumptions.md): the trust boundary is who can act, not who has an account; a lockout can be a DoS; link each protection to its code; write down the gaps
- 037 · 2026-12-01 · [Give the same register reply whether or not the name is taken](037-register-hides-taken-names.md): hide account existence everywhere or it's hidden nowhere; equal work, not only equal words; a `ValueError` subclass for the one caller that cares; chosen unique names always leak a little
- 038 · 2026-12-02 · [Check an access level for every command; stop is admin-only](038-access-levels.md): deny by default in one place; read the role on every request; login required vs admin only is 401 vs 403; help is built from the same check
- 039 · 2026-12-02 · [Mark the first admin as protected](039-protected-first-admin.md): a flag instead of a third role; an idempotent upgrade of old files at start-up; only JSON true counts; base test classes hold no tests
- 040 · 2026-12-02 · [Let admins list accounts and roles](040-list-accounts.md): allowlist the output fields; least privilege for information; cap a reply so it fits the protocol, and test the worst case
- 041 · 2026-12-02 · [Keep serving when the users file can't be saved](041-failed-save-keeps-serving.md): an exception in else escapes its try; wrap OSError at the store boundary; change, save, undo on failure; log the details, reply generically
- 042 · 2026-12-02 · [Explain a users file that can't be saved at start-up](042-start-up-save-failure.md): fail fast with an actionable message; the same failure handled alike at every entry point; exit codes are interface; the operator may see paths, clients may not
- 043 · 2026-12-02 · [Refuse to start with a broken users file](043-broken-users-file.md): a file you wrote is still input; check it once at the boundary; bool is an int; one try per cause; name the data in the message
- 044 · 2026-12-08 · [Refuse huge iterations and deep nesting in the users file](044-users-file-limits.md): the right type isn't the right value; a range has two ends; data that loads may not save; RecursionError is a RuntimeError
- 045 · 2026-12-08 · [Don't leave password hashes behind after a failed save](045-failed-save-clean-up.md): whoever creates it cleans it up, on every path; BaseException for clean-up, then re-raise; suppress a second error; .gitignore as a second layer
- 046 · 2026-12-08 · [Reject a password that can't be encoded with a clear message](046-unencodable-password.md): UnicodeEncodeError is a ValueError; an error message has an audience; every failed login takes the same path; open("w") empties the file first
- 047 · 2026-12-08 · [Drop record checks that loading already guarantees](047-drop-dead-record-checks.md): check once at the boundary, then trust it; a check that can't fail misleads; when a test may be deleted
- 048 · 2026-12-08 · [Let admins promote a user to admin](048-promote-a-user.md): validate on the side that enforces; granting power wakes up old data; build a new value, then swap it in
- 049 · 2026-12-09 · [Let the superadmin demote an admin](049-demote-an-admin.md): least privilege applies to admins too; a finer rule is a new access level, not an if in the handler; refusals follow the level
- 050 · 2026-12-09 · [Let admins remove user accounts](050-remove-a-user.md): deleting an identity means deleting everything keyed by it; a freed name inherits leftovers; undo by swapping the old dict back, since a re-added key moves to the end
- 051 · 2026-12-10 · [Share the atomic JSON write between stores](051-shared-atomic-write.md): extract at two when the copies are a security guarantee; a refactor is its own commit; mock where the name is looked up
- 052 · 2026-12-10 · [Store private messages in their own file](052-message-store.md): separate stores keep failures contained; validate a file you wrote when you read it back; report a start-up error where the user is looking
- 053 · 2026-12-11 · [Remove a user's messages with their account](053-remove-a-users-messages.md): two files, no transaction: order the writes so a crash leaves a harmless leftover, and clean it up at start; when undoing would be worse, go forward
- 054 · 2026-12-11 · [Send private messages](054-send-private-messages.md): check text on the server before it reaches another user's terminal; one reply for two refusals, and what an accepted message still gives away
- 055 · 2026-12-11 · [Show the inbox](055-show-the-inbox.md): the safest ID check is an ID you never accept; build replies from chosen fields, not by copying the record
- 056 · 2026-12-12 · [Tests own their messages file](056-tests-own-their-messages-file.md): a parameter with a default that reads from disk isolates nothing if a test forgets to pass it
- 057 · 2026-12-12 · [The control question after a refused send](057-control-question-after-a-refused-send.md): a mutant the suite caught by accident, in a cleanup guarded by a race; assert what you mean to test
- 058 · 2026-12-14 · [Split test_server.py into files by subject](058-split-test-server.md): a refactoring is proved by the test list, not a green run; share fixtures through base classes, and split by subject rather than by length
- 059 · 2026-12-15 · [Move command handling out of server.py](059-move-command-handling.md): composition over a mixin; pass the one action a class needs, and name a child logger so the log tests keep seeing it
- 060 · 2026-12-17 · [Run the server and client in Docker](060-run-in-docker.md): the image is disposable, the data and the key are not; what 127.0.0.1, process 1 and a mounted file mean inside a container
