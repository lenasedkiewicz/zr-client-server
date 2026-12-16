---
id: 006
title: Why register can't answer like login ("wrong password or no such user")
date: 2026-12-01
asked-during: "fix: give the same register reply whether or not the name is taken" (037)
tags: [security, user-enumeration, authentication, timing-attack, api-design]
---

# Why register can't answer like login ("wrong password or no such user")

## What it is

Hiding whether an account exists takes two things: **one answer** that is true in every
case, and **equal work**, so the response time doesn't give away what the message hides.

`login` gets one answer easily. Its two cases, unknown user and wrong password, are both
*failures*, so "Invalid username or password" is true for both. `register` is different.
Its two cases have different *outcomes*: a free name creates an account (success), and a
taken name doesn't (failure). An error-style message such as "wrong password or the user
already exists" would be false whenever the registration worked. It would also need
`status: "error"` for a success, which the client reads as a failure. Sending `ok` for one
case and `error` for the other leaks as clearly as the old "User already exists" did.

So the only single answer that is true in both cases is a **neutral success** that doesn't
say which case happened: `If 'alice' was free, the account is ready. Log in to continue.`

## Where it shows up in zr-client-server

- `commands.py`, `cmd_register`: catches `UserExistsError` and returns the same reply as a
  new account. `cmd_login` gives one error for both of its cases.
- `users.py`, `create_user`: hashes the password *before* checking the name, so both cases
  do the same PBKDF2 work. `verify_password` hashes a dummy password for an unknown user,
  for the same reason.
- Measured on 2026-12-01 with the real 600,000 iterations, 5 runs each: median **431 ms**
  for a new name and **440 ms** for a taken one. That gap is noise. The hash is nearly all
  of the time, and the file write that only a new name does takes a few milliseconds.

## What no message can fix

The person finds out at their first login anyway, whether they're legitimate or an
attacker: register `admin` with a random password, try to log in, and a failure means the
name was taken. With usernames that people choose and that must be unique, that oracle is
built in. The full fixes change the sign-up design, not the wording:
- **Email as the username:** both cases answer "check your inbox", and only the owner of
  the address learns the outcome.
- **Usernames the app assigns:** nobody can ask for a name, so nobody can test one.

What we do control is the cost: each name tested costs one login failure, which the lockout
counts. README "Security assumptions" records the gap.

## Alternatives and trade-offs

| Reply | Leaks by message? | Leaks by time? | User experience |
|---|---|---|---|
| "User already exists" (before step 18) | yes | yes (no hash) | best: try another name at once |
| An error-style message for both cases | no | no, if both hash | broken: a success reported as an error |
| A neutral `ok` for both (now) | no | no | fair: a taken name shows up at login |
| Email sign-up with a link | no | no | good, but needs email |

A public forum, where usernames are visible anyway, would keep the friendly "name taken"
message, because there's nothing left to hide.

## Interview answer

"Login can say 'invalid username or password' because both of its cases are failures.
Register can't copy it, because one case succeeds and the other fails, so an error message
would be false half the time. Our register returns one neutral success either way and
hashes the password in both cases, so neither the words nor the timing tell them apart. I
measured both at about 435 ms. The leak that's left is 'register, then try to log in',
which no message can close while users choose unique usernames. The real fixes are email
sign-up or assigned usernames. We accepted that gap, made it cost a counted login failure,
and wrote it down."

## Read more
- [Authentication Cheat Sheet: Authentication and Error Messages](https://cheatsheetseries.owasp.org/cheatsheets/Authentication_Cheat_Sheet.html#authentication-and-error-messages):
  OWASP · the generic-message rule, and that registration "should also be taken into
  consideration"
- [Preventing username enumeration](https://portswigger.net/blog/preventing-username-enumeration):
  PortSwigger · the two registration designs that avoid enumeration: assigned usernames, or
  email addresses with a one-time link
- [Username Enumeration](https://guides.codepath.org/websecurity/Username-Enumeration):
  CodePath Guides · beginner level, on why response timing leaks and the dummy-hash fix
- Journal [037](../dev-journal/037-register-hides-taken-names.md): the commit that made
  register answer this way
