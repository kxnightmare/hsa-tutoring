# db.py is the ONE place the website opens the database.
# Every page that needs data calls get_db() or query() from here instead of connecting on its own.
# Keeping it in one place guarantees every connection gets the same safety settings.

# sqlite3 is Python's built-in library for talking to SQLite databases.
import sqlite3

# contextmanager turns a function into something usable with "with", like "with db.transaction() as con:".
from contextlib import contextmanager

# Path finds schema.sql next to this file, no matter which folder the app is started from.
from pathlib import Path

# click adds custom terminal commands to "flask" (it comes with Flask, nothing extra to install).
import click

# current_app: the Flask app handling the current request (used to read its settings).
# g: a per-request "scratch pad" that Flask provides. Anything stored on g is thrown away when the request ends.
from flask import current_app, g

# with_appcontext sets up the app's context for a terminal command, which get_db() needs to find the settings.
from flask.cli import with_appcontext

# schema.sql sits in the same folder as this file.
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def get_db():
    """Return this request's database connection, opening it the first time it is needed."""
    # If this request has not opened the database yet, open it now and remember it on g.
    # Later calls in the same request reuse the same connection instead of opening a new one.
    if "db" not in g:
        # Connect to the database file named in the app's settings (DATABASE, set in app.py).
        g.db = sqlite3.connect(current_app.config["DATABASE"])

        # Row allows reading columns by name, like row["email"], instead of by position, like row[3].
        g.db.row_factory = sqlite3.Row

        # SQLite does NOT enforce foreign keys unless asked, on every single connection.
        # Doing it here means no page can ever forget.
        g.db.execute("PRAGMA foreign_keys = ON")

    return g.db


def close_db(error=None):
    """Close the database connection at the end of a request, if one was opened."""
    # g.pop removes "db" from g and gives it back, or gives None if this request never opened the database.
    db = g.pop("db", None)
    if db is not None:
        db.close()


def query(sql, params=(), one=False):
    """Run a SELECT and return the rows (or just the first row if one=True).

    ALWAYS put user input in params, never inside the sql text:
        query("SELECT * FROM users WHERE email = ?", (email,))
    The ? placeholders make sqlite3 treat user input as plain data, which blocks SQL injection.
    """
    # Safety net: params must be a tuple or list. A plain string here usually means someone
    # wrote query(sql, email) instead of query(sql, (email,)), which would silently do the wrong thing.
    if not isinstance(params, (tuple, list)):
        raise TypeError("params must be a tuple or list, like (email,) with a trailing comma")

    rows = get_db().execute(sql, params).fetchall()

    # one=True is handy for lookups that should match a single row, like finding a user by email.
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, params=()):
    """Run an INSERT or UPDATE, save it, and return the id of the new row (for INSERTs)."""
    # Same safety net as query().
    if not isinstance(params, (tuple, list)):
        raise TypeError("params must be a tuple or list, like (email,) with a trailing comma")

    db = get_db()
    cursor = db.execute(sql, params)

    # commit() saves the change permanently. Without it, the change disappears when the connection closes.
    db.commit()

    # lastrowid is the id SQLite gave the row that was just inserted.
    return cursor.lastrowid


@contextmanager
def transaction():
    """Run several writes as ONE all-or-nothing change.

    Usage:
        with db.transaction() as con:
            user_id = con.execute("INSERT INTO users ...", (...)).lastrowid
            con.execute("INSERT INTO student_profiles ...", (user_id, ...))

    If every statement inside works, they are all saved together at the end.
    If ANY of them fails (a CHECK rule, a duplicate email, a Python error), none of them are saved,
    so the database never ends up with half an account.

    Inside the block, use con.execute(...), not db.execute(...): db.execute saves after every single
    statement, which would break the all-or-nothing promise.
    """
    con = get_db()

    # A transaction already open here would mean an earlier write was never saved or undone.
    # Refusing is safer than silently folding that unknown change into this one.
    if con.in_transaction:
        raise RuntimeError("A transaction is already open on this connection.")

    # BEGIN starts the transaction: from here on, nothing is permanent until COMMIT.
    con.execute("BEGIN")
    try:
        # Hand the connection to the code inside the "with" block, and wait for it to finish.
        yield con
    except BaseException:
        # Something inside failed: undo every write since BEGIN, then let the error carry on
        # so the caller still finds out what went wrong.
        con.rollback()
        raise
    else:
        # Everything worked: save all the writes at once.
        con.commit()


def init_db():
    """Build (or rebuild) every table from schema.sql. This erases existing data."""
    get_db().executescript(SCHEMA_PATH.read_text())


# @click.command makes this function a terminal command named "init-db".
# After db.init_app(app) runs, type this in Terminal:  flask init-db
@click.command("init-db")
@with_appcontext
def init_db_command():
    """Terminal command: rebuild the database from schema.sql."""
    init_db()
    click.echo("Database rebuilt from schema.sql.")


def init_app(app):
    """Connect db.py to the Flask app. app.py calls this once at startup."""
    # Tell Flask to call close_db automatically at the end of every request.
    app.teardown_appcontext(close_db)

    # Register "flask init-db" as a terminal command.
    app.cli.add_command(init_db_command)
