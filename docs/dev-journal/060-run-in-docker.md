---
id: 060
title: Run the server and client in Docker
commit: "feat: run the server and client in Docker"
step: 24 — run in Docker (local use)
date: 2026-12-17
tags: [docker, docker-compose, containers, volumes, signals, networking, secrets, least-privilege]
---

# Run the server and client in Docker

## What we did

The app can now run in a container, and no Python file changed. The `Dockerfile` puts the
programs in `/app` and creates a non-root user (`Dockerfile:10`). `compose.yaml` says how to
run the image: a named volume for the data (`compose.yaml:14`) and your certificate pair,
mounted read-only (`compose.yaml:18`). `.dockerignore` blocks everything except `*.py`, so
`server.key` can't end up in an image.

Four facts about containers shaped the design:

- **`127.0.0.1` is the container's own.** The server listens there (`config.py:3`), so a
  published port wouldn't reach it. The client runs inside the same container instead, with
  `docker compose exec`.
- **The programs open their files in the current folder.** Running from `/data`
  (`Dockerfile:21`) moves the data to a volume without a single setting.
- **A mounted file can't be replaced.** Each save ends with `os.replace` (`storage.py`). With
  `users.json` mounted alone, that failed with `Device or resource busy`. So the volume holds
  the folder.
- **Process 1 is special.** Linux ignores a signal sent to process 1 unless the program
  handles it. Python handles SIGINT (Ctrl+C) but not SIGTERM, which `docker stop` sends by
  default. `STOPSIGNAL SIGINT` (`Dockerfile:26`) reuses the existing Ctrl+C shutdown.

**How it was checked,** in a separate Compose project with its own volume:
- Creating the admin, logging in, `register`, `send`, `inbox` and `stop`, with the real client
  on a pseudo-terminal. The account and message were still there after `down` and `up`.
- `docker compose stop` took 0.5 s with exit code 0, also with a client connected. With
  SIGTERM, stopping a Python process took 10.4 s.
- `up` without an admin exits with code 1 and says why. A second client gets "it may be busy".
- The 292 unit tests pass. They don't cover Docker.

**Two surprises:**
- `create_host_path: false` should make a missing certificate an error. Docker Desktop on
  Windows created empty folders anyway, so the README explains how to recover.
- `docker compose run` next to a running server starts a second server on the same data.
  Outside Docker the taken port prevents that. It is now a known gap in the README.

## How it fits

- **Plan:** Step 24, new. Tasks 23.3 and 23.4 are still open and not affected.
- **Practice:** *separate code, configuration and data*. The image can be deleted and rebuilt
  at any time, so nothing you would miss may live in it, and nothing secret either: anyone who
  gets the image can read every file in it.
  - **An allow-list in `.dockerignore`** is safer than a list of secrets to leave out. A new
    secret file is blocked even if nobody thinks of it.
  - **When to choose differently:** for clients on other machines, make the listening address
    a setting, use `0.0.0.0` in the container and publish the port. This server has known gaps
    that make that a bad idea today.

## Commands used
- `git checkout -b feat/docker`: the new branch, from `refactor/split-long-files`.
- `docker --version`, `docker compose version`, `docker info --format '…'`: is Docker installed, and is it running?
- `docker compose config -q`: check `compose.yaml` for errors.
- `docker compose -p zrtest build`, `up`, `up -d`, `run --rm -T server python - < setup.py`,
  `exec -T server …`, `logs --no-log-prefix`, `ps -a`, `stop`, `restart`, `down`: the test
  runs, in a project of their own.
- `docker compose -p zrtest down -v`: ⚠️ delete the test project with its volume.
- `docker run --rm zr-client-server sh -c 'id; ls -la /app /data'`: which user, and which files are in the image?
- `docker run --rm --mount type=bind,source=…,target=/x …`, `docker inspect … --format '{{json .HostConfig.Mounts}}'`:
  find out why a missing certificate became a folder.
- `docker run --rm -v "$(cygpath -w …/users.json):/data/users.json" …`: does `os.replace` work on a mounted file?
- `docker cp session.py zrtest-server-1:/tmp/`: the script that drives the client.
- `docker kill -s TERM …`, `time docker stop -s TERM zrsig`: what does SIGTERM do to process 1?
- `docker ps --filter name=…`, `docker volume ls -q`: what is running, and is anything left over?
- `rmdir server.crt server.key`: remove the empty folders.
- `python -m unittest discover tests`: the suite.

Explained in [Docker](../commands.md#docker) and the rest of `docs/commands.md`.

## Read more
- [The Docker Handbook](https://www.freecodecamp.org/news/the-docker-handbook/), freeCodeCamp · images, containers, volumes and Compose from the start. From 2021: it writes `docker-compose`, now `docker compose`.
- [Connection refused? Docker networking and how it impacts your image](https://pythonspeed.com/articles/docker-connection-refused), pythonspeed.com · why a server on `127.0.0.1` can't be reached through a published port.
- [Volumes](https://docs.docker.com/engine/storage/volumes/), Docker docs · data that outlives its container, and how a new volume is filled from the image.
- [Bind mounts](https://docs.docker.com/engine/storage/bind-mounts/), Docker docs · how the certificate gets in, and what happens when the source is missing.
- [Build context](https://docs.docker.com/build/concepts/context/), Docker docs · what `COPY` can see, and `!` exceptions in `.dockerignore`.
- [Dockerfile reference](https://docs.docker.com/reference/dockerfile/), Docker docs · `STOPSIGNAL`, and the shell and exec forms of `CMD`.

## Quiz

### Revise
1. You add `ports: ["65432:65432"]` to `compose.yaml` and run `python client.py` on Windows. Why doesn't it connect to the server?
   <details><summary>Answer</summary>

   The server listens on the container's own `127.0.0.1`. Docker forwards a published port to
   the container's network address, where nothing listens.
   </details>
2. Which command deletes all accounts?
   a) `docker compose stop`  b) `docker compose down`  c) `docker compose down -v`  d) `docker compose build`
   <details><summary>Answer</summary>

   c. `-v` deletes the named volume. The others leave it alone: containers and images can be
   replaced, the volume can't.
   </details>
3. Spot the bug: `volumes: ["./users.json:/data/users.json"]`.
   <details><summary>Answer</summary>

   Every save replaces the file with `os.replace`, and a file that is a mount can't be
   replaced: `Device or resource busy`. So every save fails. Mount the folder.
   </details>
4. What is the difference between `docker compose run server` and `docker compose exec server`?
   <details><summary>Answer</summary>

   `run` starts a new container, `exec` runs a command in the one already running. The client
   needs `exec`: in a new container there is no server on `127.0.0.1`.
   </details>
5. Without `STOPSIGNAL SIGINT`, what happens on `docker compose stop`?
   <details><summary>Answer</summary>

   Docker sends SIGTERM. Python has no handler for it, and Linux ignores an unhandled signal
   for process 1. After 10 seconds Docker sends SIGKILL, so the server never shuts down cleanly.
   </details>

### Defend the decision
1. "Why does the client run inside the container instead of publishing the port?"
   <details><summary>Model answer</summary>

   The server trusts everyone who can connect, and registration is open, so it listens on
   `127.0.0.1` only. Running the client with `exec` keeps that and needs no code change.
   Publishing would need a configurable address. The cost is that `python client.py` on the
   host can't reach the container.
   </details>
2. "Why mount the key instead of copying it into the image?"
   <details><summary>Model answer</summary>

   Whoever gets the image can read every file in it, even one deleted in a later layer. A
   mounted key stays in one place, can be renewed without a rebuild, and is read-only for the
   server. In production I'd use a secrets manager or the platform's secrets.
   </details>
3. "Containers usually have a health check and a restart policy. Why not here?"
   <details><summary>Model answer</summary>

   The server serves one client at a time, so each check would take the only slot, or fail
   while someone is connected. `unless-stopped` would restart the server after an admin's
   `stop`, and `on-failure` would loop while there is no admin. With concurrent clients and an
   unattended server, I'd add both.
   </details>
4. "What did moving to containers make worse?"
   <details><summary>Model answer</summary>

   The port used to act as a lock: a second server couldn't start. Each container has its own
   ports, so two can now share one volume and overwrite each other's saves. It is documented,
   and a lock file in the data folder would fix it.
   </details>
