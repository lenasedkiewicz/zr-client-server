# Concept notes

Answers to concept questions asked while building this project, saved as standalone notes
(numbered separately from the dev journal). Each note covers what the concept is, where it
appears in zr-client-server, alternatives and trade-offs, and a short interview answer.

## Notes

<!-- - NNN · YYYY-MM-DD · [Title](NNN-slug.md): one-line hook -->
- 001 · 2026-11-26 · [Semantic Versioning and pre-releases](001-semantic-versioning.md): what MAJOR.MINOR.PATCH and `-alpha` promise, and why we report an alpha version
- 002 · 2026-10-20 · [Newline-delimited JSON vs alternatives](002-ndjson-vs-alternatives.md): why stdlib JSON over pickle/msgpack/protobuf, and a `\n` delimiter over a length prefix
- 003 · 2026-10-25 · [What an except clause catches](003-except-clause-scope.md): clauses guard only the try body; an error raised in a handler skips its siblings
- 004 · 2026-11-11 · [Rejecting vs tolerating an unterminated final frame](004-unterminated-final-frame.md): why "no `\n`, no message" beats Postel's law for a live command protocol
- 005 · 2026-11-14 · [What to check when reviewing a Python server](005-reviewing-a-python-server.md): long-running, talks to strangers, keeps state: the review areas beyond the bugs already found
- 006 · 2026-12-01 · [Why register can't answer like login](006-one-answer-for-register.md): login's two cases both fail, register's don't, so the only honest single answer is a neutral success; equal work hides the timing; register-then-login still leaks
