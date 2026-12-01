# auth.py holds the account rules for milestone 4 (emails, safe redirects, and later password rules).
# These are plain Python functions with no Flask inside, so they can be tested on their own
# and reused by every route that creates or looks up an account.

# unicodedata is Python's built-in library for the Unicode standard (how letters like é are stored).
import unicodedata

# urlsplit breaks a web address into its parts (scheme like https, host like evil.com, path like /tutors).
from urllib.parse import urlsplit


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


def is_safe_next(url):
    """Return True only if url is a page on THIS site, so it is safe to send someone there after login.

    The login page accepts a "next" address, so someone sent to log in can land back where they were.
    Without this check, an attacker could email a link like /login?next=https://evil.example
    and the real login page would hand freshly logged-in people over to a fake site ("open redirect").
    """
    # Nothing given, or not text at all: not safe (the caller falls back to the normal landing page).
    if not isinstance(url, str) or not url:
        return False

    # Hidden control characters (tabs, line breaks, null bytes, and the like) have no place in a real
    # address on this site. Some browsers silently strip them, which can turn "/\t/evil.example" into "//evil.example".
    if any(ord(character) < 32 or ord(character) == 127 for character in url):
        return False

    # Backslashes are refused outright: browsers treat "\" like "/", so "/\evil.example" would act like "//evil.example".
    if "\\" in url:
        return False

    # It must be a path on this site: start with exactly one "/".
    # "//evil.example" means "same scheme, different site" to a browser, so a double slash is refused.
    if not url.startswith("/") or url.startswith("//"):
        return False

    # Last check: no scheme (like https: or javascript:) and no host (like evil.example) anywhere.
    parts = urlsplit(url)
    return not parts.scheme and not parts.netloc
