# tests/test_security_headers.py checks the security pass (Budom's decisions):
#   - every response carries the four security headers (SECURITY_HEADERS in app.py)
#   - the app refuses to start with the example SECRET_KEY or a key shorter than 32 characters
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# glob finds every template, so the "no inline code" check covers new pages automatically.
import glob

# os copies the environment for the startup checks; re reads templates; sys finds the running Python.
import os
import re
import subprocess
import sys

# unittest is Python's built-in testing tool.
import unittest

# The logged-in world from the dashboard tests: Sam (student), Paula (parent), Ada (tutor), Dana (admin).
from test_dashboard import DashboardTestCase

from app import MIN_SECRET_KEY_LENGTH, SECRET_KEY_PLACEHOLDER, app, secret_key_problem

# The project folder (one level above tests/), where app.py lives.
PROJECT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# The exact values Budom chose, written out here (not read from app.py), so changing a header in app.py
# without changing this test on purpose makes the test fail.
EXPECTED = {
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}
EXPECTED_POLICY = {
    "default-src": "'self'",
    "script-src": "'none'",
    "img-src": "'self' https:",
    "object-src": "'none'",
    "base-uri": "'none'",
    "form-action": "'self'",
    "frame-ancestors": "'none'",
}


def policy_parts(response):
    """The Content-Security-Policy header as {directive: value}, like {"default-src": "'self'"}."""
    policy = response.headers.get("Content-Security-Policy", "")
    parts = {}
    for piece in policy.split(";"):
        words = piece.split()
        if words:
            parts[words[0]] = " ".join(words[1:])
    return parts


class TestHeadersOnEveryResponse(DashboardTestCase):

    def assert_headers(self, response):
        for name, value in EXPECTED.items():
            with self.subTest(header=name):
                self.assertEqual(response.headers.get(name), value)
        with self.subTest(header="Content-Security-Policy"):
            self.assertEqual(policy_parts(response), EXPECTED_POLICY)

    def test_public_pages(self):
        client = app.test_client()
        for path in ["/", "/tutors", "/tutors/8", "/login", "/signup"]:
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assert_headers(response)

    def test_logged_in_pages_for_every_role(self):
        for email, path in [
            ("sam@example.edu", "/students/1/dashboard"),
            ("paula@example.edu", "/account"),
            ("ada@example.edu", "/tutor"),
            ("admin@example.edu", "/admin"),
        ]:
            with self.subTest(email=email):
                response = self.browser(email).get(path)
                self.assertEqual(response.status_code, 200)
                self.assert_headers(response)

    def test_error_pages(self):
        # 404 (no such page), 403 (wrong role), and 400 (a form sent without its CSRF token).
        self.assert_headers(app.test_client().get("/no-such-page"))
        self.assertEqual(self.browser("sam@example.edu").get("/admin").status_code, 403)
        self.assert_headers(self.browser("sam@example.edu").get("/admin"))
        response = app.test_client().post("/login", data={"email": "x", "password": "y"})
        self.assertEqual(response.status_code, 400)
        self.assert_headers(response)

    def test_redirects(self):
        response = app.test_client().get("/dashboard")
        self.assertEqual(response.status_code, 302)
        self.assert_headers(response)

    def test_static_files(self):
        response = app.test_client().get("/static/styles.css")
        self.assertEqual(response.status_code, 200)
        self.assert_headers(response)
        response.close()

    def test_no_caching_rule_still_works_alongside(self):
        # The older Cache-Control rule for logged-in pages must survive next to the new headers.
        self.assertEqual(self.browser("sam@example.edu").get("/students/1/dashboard").headers.get("Cache-Control"), "no-store")


class TestTemplatesFitThePolicy(unittest.TestCase):
    """The policy allows no scripts and no inline styles, so a page that used them would quietly break.
    This fails as soon as a template adds one, so the policy and the pages can never drift apart."""

    def test_no_inline_scripts_styles_or_event_handlers(self):
        for path in sorted(glob.glob(os.path.join(PROJECT, "templates", "*.html"))):
            # Jinja comments ({# ... #}) are never sent to the browser, so they are ignored here.
            text = re.sub(r"\{#.*?#\}", "", open(path).read(), flags=re.S)
            with self.subTest(template=os.path.basename(path)):
                self.assertIsNone(re.search(r"<script", text, re.I))
                self.assertIsNone(re.search(r"<style", text, re.I))
                self.assertIsNone(re.search(r"\sstyle\s*=", text, re.I))
                self.assertIsNone(re.search(r"\son[a-z]+\s*=", text, re.I))

    def test_stylesheets_come_from_this_site(self):
        for path in sorted(glob.glob(os.path.join(PROJECT, "templates", "*.html"))):
            text = open(path).read()
            with self.subTest(template=os.path.basename(path)):
                self.assertIsNone(re.search(r'<link[^>]+href="https?://', text, re.I))


class TestSecretKeyRule(unittest.TestCase):

    def test_the_rule(self):
        self.assertEqual(MIN_SECRET_KEY_LENGTH, 32)
        # The placeholder is long enough, so it needs its own rule.
        self.assertGreaterEqual(len(SECRET_KEY_PLACEHOLDER), 32)
        for key in [SECRET_KEY_PLACEHOLDER, f"  {SECRET_KEY_PLACEHOLDER}  ", "x" * 31, "short", ""]:
            with self.subTest(key=key):
                self.assertIsNotNone(secret_key_problem(key))
        for key in ["x" * 32, "a" * 64]:
            with self.subTest(key=key):
                self.assertIsNone(secret_key_problem(key))

    def test_the_placeholder_matches_env_example(self):
        # If .env.example ever gets a new example value, this rule must follow it.
        text = open(os.path.join(PROJECT, ".env.example")).read()
        self.assertIn(f"SECRET_KEY={SECRET_KEY_PLACEHOLDER}\n", text)

    def start(self, key):
        """Start a fresh Python that imports app.py with this SECRET_KEY, like the real app starting."""
        env = dict(os.environ, SECRET_KEY=key)
        return subprocess.run(
            [sys.executable, "-c", "import app"], cwd=PROJECT, env=env, capture_output=True, text=True,
        )

    def test_the_app_refuses_to_start(self):
        for key, words in [
            (SECRET_KEY_PLACEHOLDER, "still the example value"),
            ("x" * 31, "at least 32 characters"),
        ]:
            with self.subTest(key=key):
                result = self.start(key)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("RuntimeError", result.stderr)
                self.assertIn(words, result.stderr)
                # The message says how to make a good key.
                self.assertIn("secrets.token_hex(32)", result.stderr)

    def test_the_app_starts_with_a_good_key(self):
        result = self.start("k" * 32)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
