# auth.py holds the account rules for milestone 4 (emails, safe redirects, and later password rules).
# These are plain Python functions with no Flask inside, so they can be tested on their own
# and reused by every route that creates or looks up an account.

# hashlib scrambles link codes (SHA-256) so the database never holds a usable code.
import hashlib

# ipaddress is Python's built-in library for reading and comparing internet (IP) addresses.
import ipaddress

# secrets picks truly random characters for link codes (random would be guessable).
import secrets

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


# ------------------------------------------------------------
# Sign-up rules (milestone 4, step 6). Each check returns a friendly message, or None when the value is fine.
# The database has matching CHECK rules as a safety net; these exist to give people clear messages.
# ------------------------------------------------------------

# Password rules, decided by Budom: at least 10 characters, at least one number, at least one symbol.
MIN_PASSWORD_LENGTH = 10

# The upper limit. Hashing is slow on purpose, so a megabyte-long "password" could tie up the server.
MAX_PASSWORD_LENGTH = 1000

# Same limits as the users table in schema.sql.
MAX_NAME_LENGTH = 100
MAX_EMAIL_LENGTH = 254

# The sign-up form offers graduation years from this year up to 13 years ahead (decided by Budom).
# A kindergartner starting in the fall graduates 13 years later, so every K-12 grade fits.
GRADUATION_YEARS_AHEAD = 13


def has_hidden_characters(text):
    """True if text contains control characters: tabs, line breaks, null bytes, and the like."""
    # Characters numbered below 32, plus 127 (delete), are invisible "control" characters, not letters.
    return any(ord(character) < 32 or ord(character) == 127 for character in text)


def name_problem(name, label="Name"):
    """Check a first or last name (already trimmed of spaces at the ends)."""
    if not name:
        return f"Enter a {label.lower()}."
    if len(name) > MAX_NAME_LENGTH:
        return f"{label} can be at most {MAX_NAME_LENGTH} characters."
    if has_hidden_characters(name):
        return f"{label} can't contain tabs or line breaks."
    # A spreadsheet may run text starting with = + @ as a formula when an admin opens a CSV export.
    if name[0] in "=+@":
        return f"{label} can't start with =, +, or @."
    return None


def email_problem(email):
    """Check an email address (already run through normalize_email)."""
    if not email:
        return "Enter an email address."
    if len(email) > MAX_EMAIL_LENGTH:
        return f"Email can be at most {MAX_EMAIL_LENGTH} characters."
    # The basic shape: exactly one @, something before it, and a dot with something on both sides after it.
    # No spaces or hidden characters anywhere. (Proving an address really exists needs an email to be sent.)
    local, at, domain = email.partition("@")
    looks_right = (
        at == "@"
        and local
        and "@" not in domain
        and "." in domain
        and not domain.startswith(".")
        and not domain.endswith(".")
        and " " not in email
        and not has_hidden_characters(email)
    )
    if not looks_right:
        return "Enter a valid email address, like name@example.com."
    return None


def password_problems(password):
    """Return every rule this password breaks, as a list of messages (an empty list means it is fine).

    All the problems are listed at once, so nobody has to fix them one at a time.
    """
    problems = []
    if len(password) < MIN_PASSWORD_LENGTH:
        problems.append(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
    if len(password) > MAX_PASSWORD_LENGTH:
        problems.append(f"Password can be at most {MAX_PASSWORD_LENGTH} characters.")
    # isdigit() is True for number characters (0 to 9, and digits from other alphabets).
    if not any(character.isdigit() for character in password):
        problems.append("Password needs at least one number.")
    # A symbol is anything that is not a letter, not a number, and not a space (Budom's rule).
    # isalnum() means "letter or number", in any alphabet; isspace() means a space.
    if not any(not character.isalnum() and not character.isspace() for character in password):
        problems.append("Password needs at least one symbol, like ! or #.")
    if has_hidden_characters(password):
        problems.append("Password can't contain tabs, line breaks, or other hidden characters.")
    return problems


def graduation_years(current_year):
    """The graduation years the sign-up form offers: this year up to GRADUATION_YEARS_AHEAD years ahead.

    The range moves forward on its own every year, because it is built from the current year.
    """
    return list(range(current_year, current_year + GRADUATION_YEARS_AHEAD + 1))


# What rate limits record when the address is missing or cannot be read.
UNKNOWN_IP = "unknown"

# How many bits of an IPv6 address name one connection. A home or phone connection on IPv6 is usually handed a
# whole "/64" block (about 18 quintillion addresses), so counting single IPv6 addresses would let one
# computer switch addresses forever and never hit a limit. The whole block counts as one computer instead.
IPV6_BLOCK_BITS = 64


def ip_key(address):
    """Turn a visitor's address into the key the rate limits count by, so one computer always gets one key.

    Examples: "203.0.113.7" stays "203.0.113.7".
              "2001:db8:1:2:aaaa:bbbb:cccc:dddd" becomes "2001:db8:1:2::/64" (its whole block).
              "::ffff:203.0.113.7" (an IPv4 address written the IPv6 way) becomes "203.0.113.7".
              None, "", or junk becomes "unknown".
    """
    # Only text can be an address. None happens when the web server does not say where a request came from.
    if not isinstance(address, str):
        return UNKNOWN_IP
    try:
        parsed = ipaddress.ip_address(address.strip())
    except ValueError:
        # Not a real address. Real web servers never send this, but it must not crash login.
        return UNKNOWN_IP

    if parsed.version == 6:
        # An IPv4 address written in IPv6 form is the same computer as the plain IPv4 address.
        if parsed.ipv4_mapped is not None:
            return str(parsed.ipv4_mapped)
        # strict=False lets ip_network accept a full address and keep only its first 64 bits.
        return str(ipaddress.ip_network(f"{parsed}/{IPV6_BLOCK_BITS}", strict=False))

    # str() writes the address one standard way, so the same computer always gets the same key.
    return str(parsed)


# ============================================================
# Link codes (milestone 4 follow-up): a student, or the parent of a child with no login,
# makes a one-time code that lets a parent link to that student.
# ============================================================

# The characters a code can use: capital letters and digits, minus the ones that are easy to mix up
# when read aloud or copied by hand (0 and O, 1 and I and L). That leaves 31 characters.
LINK_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"

# 8 characters from 31 gives 31**8, about 850 billion possible codes (Budom's decision).
LINK_CODE_LENGTH = 8


def new_link_code():
    """A fresh random code, written in two halves for easy reading, like K7QM-4XRP."""
    # secrets.choice uses the operating system's secure randomness, so codes cannot be predicted.
    characters = "".join(secrets.choice(LINK_CODE_ALPHABET) for _ in range(LINK_CODE_LENGTH))
    half = LINK_CODE_LENGTH // 2
    return characters[:half] + "-" + characters[half:]


def normalize_link_code(text):
    """Clean up a typed code: capitals or not, spaces and dashes anywhere, all count the same.

    Returns the 8 characters (like "K7QM4XRP"), or "" if what was typed cannot be a code at all.
    """
    if not isinstance(text, str):
        return ""
    # Remove spaces and dashes, then make everything capital: " k7qm 4xrp " becomes "K7QM4XRP".
    cleaned = "".join(text.split()).replace("-", "").upper()
    if len(cleaned) != LINK_CODE_LENGTH or any(character not in LINK_CODE_ALPHABET for character in cleaned):
        return ""
    return cleaned


def hash_link_code(normalized_code):
    """The scrambled form of a cleaned-up code, which is all the database stores.

    SHA-256 is fast, unlike password hashing. That is fine here: a password is chosen by a person and is often
    guessable, so it needs a slow hash, but a code is 8 random characters (850 billion choices) that only live
    24 hours, so copying the database still gives nobody a usable code.
    """
    # hexdigest() writes the result as 64 characters from 0-9 and a-f.
    return hashlib.sha256(normalized_code.encode("utf-8")).hexdigest()

