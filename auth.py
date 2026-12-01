# auth.py holds the account rules (emails now; passwords and permissions later in milestone 4).
# These are plain Python functions with no Flask inside, so they can be tested on their own
# and reused by every route that creates or looks up an account.

# unicodedata is Python's built-in library for the Unicode standard (how letters like é are stored).
import unicodedata


def normalize_email(email):
    """Return the one standard way to write an email, so the same address always matches itself.

    Example: "  JOSÉ@College.Harvard.edu " becomes "josé@college.harvard.edu".
    """
    # strip() removes spaces, tabs, and line breaks at the start and end.
    # People often paste an email with a trailing space, which would otherwise count as a different address.
    email = email.strip()

    # lower() turns every capital into a small letter, including accented ones (É -> é).
    # SQLite's COLLATE NOCASE only does this for A to Z, which is why this step lives in Python.
    # lower() is used instead of casefold(), because casefold() also rewrites some letters
    # (German ß becomes ss), which would change the address itself.
    email = email.lower()

    # NFC is the Unicode "composed" form. The letter é can be stored two ways:
    #   one character (é), or a plain e followed by a separate accent mark.
    # They look identical on screen but are different text. NFC turns both into the single-character version,
    # so a copy-pasted email cannot create a second account that looks the same.
    # This runs AFTER lower(), because lowering a few letters (like Turkish İ) produces a separate accent mark,
    # and NFC is what tidies that up.
    return unicodedata.normalize("NFC", email)
