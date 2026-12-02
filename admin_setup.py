"""First-start setup: create the first admin account if there is none yet.

The first admin cannot be created over the network, because nobody has admin rights yet.
Access to a terminal on the server machine is the proof of authority instead.
"""

import getpass
import sys

from config import ROLE_ADMIN, USERS_FILE

# Printed under a StorageError by both entry points (server.py, run.py), which then exit.
SAVE_FAILED_HINT = (
    f"Check that the server may write {USERS_FILE} and the folder it is in, then start again."
)
# Printed under a UsersFileError (a broken users file) by both entry points, which then exit.
BROKEN_FILE_HINT = (
    f"Fix or restore {USERS_FILE}, or move it away to start with no accounts "
    "(the server will then ask for a new admin)."
)


def ensure_admin(store, ask_username=input, ask_password=getpass.getpass, interactive=None):
    """Make sure ``store`` has an admin, and that one admin is protected (the superadmin).

    With no admin, asks for one at the terminal and creates it protected; returns its
    username. With an admin already, marks the first one as protected if none is (a file
    from before the flag) and returns ``None``. Either way the file may be written.

    Asks again after invalid input. Raises ``RuntimeError`` when an admin is needed but
    there is no terminal to ask in, and ``StorageError`` when the file can't be written (no
    second attempt: the cause is outside the prompt). ``KeyboardInterrupt``/``EOFError``
    from the prompts propagate, so the caller can abort the start.
    """
    if store.has_admin():
        report_marked_superadmin(store, store.mark_superadmin())
        return None
    if interactive is None:
        interactive = sys.stdin is not None and sys.stdin.isatty()
    if not interactive:
        raise RuntimeError(
            "No admin account yet: run 'python server.py' in a terminal once to create it"
        )
    print("No admin account yet - create one now.")
    while True:
        username = ask_username("Admin username: ").strip()
        password = ask_password("Password: ")
        if ask_password("Repeat password: ") != password:
            print("Passwords do not match")
            continue
        try:
            store.create_user(username, password, role=ROLE_ADMIN, protected=True)
        except ValueError as error:
            print(error)
            continue
        print(f"Admin created: {username}")
        return username


def report_marked_superadmin(store, marked):
    """Tell the operator which admin ``mark_superadmin`` protected; say nothing if none.

    Several admins with none protected can only come from editing ``users.json`` by hand,
    so the message says the first one was chosen, for the operator to check.
    """
    if marked is None:
        return
    admins = [
        name for name, record in store.users.items()
        if isinstance(record, dict) and record.get("role") == ROLE_ADMIN
    ]
    if len(admins) > 1:
        print(f"Warning: {len(admins)} admins and none protected. Marked '{marked}', the first "
              "in users.json, as the protected admin (superadmin).")
    else:
        print(f"Marked admin '{marked}' as protected (superadmin)")
