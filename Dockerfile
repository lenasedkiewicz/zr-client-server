# The server and the client in one image. How to run it: README "Run in Docker".
# 3.14 is the newest Python the CI tests; slim leaves out compilers, which nothing here needs.
FROM python:3.14-slim

# Print at once: without a terminal Python buffers stdout, and start-up errors would lag.
ENV PYTHONUNBUFFERED=1

# An ordinary user, so a bug in the server doesn't run as root. It owns only /data. A new
# named volume copies the owner from this folder; without the chown it would belong to root.
RUN useradd --uid 1000 --create-home app \
    && mkdir /data \
    && chown app:app /data

# .dockerignore lets only the top-level *.py files in: no key, no accounts, no tests.
COPY *.py /app/

USER app

# The programs look for users.json, messages.json, server.crt and server.key in the current
# folder, so running from /data keeps the data apart from the code without changing either.
WORKDIR /data

# docker stop sends SIGTERM by default. The server has no handler for it, and Linux ignores
# an unhandled signal sent to process 1, so every stop would wait 10 s and end in SIGKILL.
# SIGINT is Ctrl+C, which the server already turns into a clean shutdown.
STOPSIGNAL SIGINT

# The list form runs Python directly as process 1; through a shell it might miss the signal.
CMD ["python", "/app/server.py"]
