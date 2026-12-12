---
id: 057
title: The control question after a refused send
commit: "test: check that a new client is served after a refused send"
step: 22 — fixes from the batch 3 pre-review
date: 2026-12-12
tags: [unittest, mutation-testing, test-design, sockets, pre-review]
---

# The control question after a refused send

## What we did

`test_send_over_the_network` (`tests/test_server.py:1400`) sends a valid message and one the
server refuses (`\x1b[2J`, an escape code). It checked that the same session still answers
`info`. The plan's rule for every server test of a refusal (checklist item C3) asks one thing
more: that a *new* client can still connect and get an answer. The test now ends with
`self.disconnect()` and `self.assert_server_still_serves()` (`tests/test_server.py:1425`), as
the other refusal tests do.

To see what the new lines catch, a scratchpad script broke the server on purpose: it wrapped
`Server.cmd_send` with `mock.patch.object` so that a refused message also closed the listening
socket. The session goes on, but nobody can connect again. The result was not what the briefing
expected. The suite already noticed the break in 8 runs out of 8, but only through the cleanup
`stop_server`, which connects a new client to send `stop`. That catch is an accident:
`stop_server` returns early when the server thread has already died, so it holds only because
the thread usually dies a moment after the check. The error also pointed at the teardown, not at
`send`. With the change, the test body itself fails at the new check
(`tests/test_server.py:1426`), every time.

## How it fits

- **Plan:** Step 22, the last of the four batch 3 pre-review findings. The branch is now ready
  to push and open its PR, with `feat/user-management` as its base, since the batches are
  stacked.
- **Practice:**
  - **A test proves something only if it could fail.** For a server, the costly failure isn't
    a wrong reply but a dead listener, and only a new connection can see that. So the check
    belongs in the test, not left to whatever the cleanup happens to do.
  - **Mutation testing** checks the tests, not the code: change the code on purpose (a
    "mutant") and see whether a test fails ("kills" it). Tools such as `mutmut` do this for
    thousands of small changes. One hand-written mutant was enough here, and it showed
    something a reading of the test didn't: the cleanup's accidental check.
  - **Don't trust a check you didn't mean to write.** The suite caught the mutant, but the
    reason was a side effect of the teardown, guarded by a race. Assert the property where you
    mean to test it.
  - **When not to add it:** tests that call `handle_request` directly have no listener to
    lose, so the new-client check means nothing there.

## Commands used

- `cat > "$S/mutate_send.py" <<'EOF' … EOF`: write the mutation script to the scratchpad
  ([cat](../commands.md#cat-print-or-append-to-files),
  [heredoc](../commands.md#heredoc-multi-line-input-to-a-command))
- `python "$S/mutate_send.py" "D:/Programming/zr-client-server" 2>&1 | tail -6; echo "exit=$?"`:
  run the test against the broken server. The `exit=0` it printed was `tail`'s code, not
  Python's: the pipe gotcha in [$?](../commands.md#-file---redirect-stdin-read-the-exit-code). The output said
  `FAILED (errors=1)`.
- `… 2>&1 | grep -v "^\s*\^" | head -30`: the same run, without the `^^^` marker lines of the
  traceback, to see that the error came from `stop_server`
  ([grep](../commands.md#grep-search-text))
- `sed -n 1008,1041p tests/test_server.py`: read `setUp`'s cleanups and `stop_server`
  ([sed -n](../commands.md#sed--n-print-selected-lines))
- `for i in 1 2 3 4 5 6 7 8; do python "$S/mutate_send.py" … > /dev/null 2>&1 && echo "run $i: passed" || echo "run $i: failed"; done`:
  is the accidental catch reliable? 8 of 8 caught
  ([for loop](../commands.md#for-loop--sleep-retry-and-wait))
- `python -m unittest tests.test_server.ServerTest.test_send_over_the_network`: the changed test
  passes against the real server
- `python -m unittest discover tests`: 292 tests, OK (1 skipped)

## Read more

- [Don't Write All Your Software Tests First – Just Write One](https://www.freecodecamp.org/news/dont-write-all-your-software-tests-first-just-write-one/)
  — freeCodeCamp · beginner level: mutation testing in practice, "If the tests complain about
  the mutated code, all is good, we have killed the mutant"
- [Eradicating Non-Determinism in Tests](https://martinfowler.com/articles/nonDeterminism.html)
  — Martin Fowler · why a check that depends on a thread's timing can't be trusted, even when it
  passes every time you try
- [unittest.mock: patch.object](https://docs.python.org/3/library/unittest.mock.html#patch-object)
  — Python docs · how the script replaced `Server.cmd_send` for one run without touching
  `server.py`
- [unittest: addCleanup](https://docs.python.org/3/library/unittest.html#unittest.TestCase.addCleanup)
  — Python docs · cleanups run last-in-first-out after the test, which is why `stop_server`
  ran after the test's own socket was closed

## Quiz

### Revise
1. A refused request gets an error reply and the same session then answers `info`. What can
   still be wrong with the server?
   <details><summary>Answer</summary>

   The listening socket may be closed or the accept loop may have ended. The current session
   keeps working on its own connection, but no new client can connect. Only a new connection
   tests that.
   </details>
2. What is a "surviving mutant" in mutation testing?
   a) a test that fails at random;
   b) a deliberate change to the code that no test notices;
   c) a bug found in production;
   d) a test that was deleted.
   <details><summary>Answer</summary>

   b. Every test still passes with the change, so nothing checks the behaviour it broke.
   </details>
3. Why did the mutation script use `mock.patch.object(server.Server, "cmd_send", …)` instead of
   editing `server.py`?
   <details><summary>Answer</summary>

   The patch exists only inside the `with` block of one scratch run, so the project file never
   changes. There's nothing to forget to undo, and no risk of committing the broken version.
   </details>
4. In `python script.py 2>&1 | tail -6; echo "exit=$?"`, whose exit code is printed?
   <details><summary>Answer</summary>

   `tail`'s: after a pipe, `$?` is the last command's code. Python's is in
   `${PIPESTATUS[0]}`, read straight after the pipeline.
   </details>
5. `stop_server` starts with `if not self.thread.is_alive(): return`. Why does that make it an
   unreliable control question?
   <details><summary>Answer</summary>

   If the broken server's thread has already died when the cleanup runs, `stop_server` skips
   the new connection and the test passes. Whether it dies before or after the check is a
   matter of timing, not of the code under test.
   </details>

### Defend the decision
1. "The suite already caught your mutant 8 times out of 8. Why add the check?"
   <details><summary>Model answer</summary>

   Because it was caught by accident. The cleanup's connection exists to stop the server, and
   it is skipped when the thread is dead, so the catch depends on timing. The error also
   pointed at the teardown, which would send whoever debugs it to the wrong place. Two lines in
   the test make the property explicit, deterministic, and reported at the line that checks
   it. Eight passes don't prove there's no race.
   </details>
2. "Why a hand-written mutation and not a tool like mutmut?"
   <details><summary>Model answer</summary>

   The project is stdlib-only, and the question was narrow: does any test notice a dead
   listener after a refused `send`? One targeted mutant answers it in a minute. A mutation tool
   is the right choice for measuring a whole suite, and it would be its own chunk with its own
   decision about the dependency.
   </details>
3. "Why put the new-client check at the end of the test, rather than right after the refused
   message?"
   <details><summary>Model answer</summary>

   The test goes on to check bob's inbox in the same session, and the single-client server
   serves one connection at a time. Checking a new client in the middle would mean dropping
   the session and logging in again. At the end, one `disconnect()` and the shared helper
   cover everything the refusal could have broken.
   </details>
