# tests/test_startup.py checks what happens when the website and the seed script START, before any page loads.
# Each test runs Python in a separate process (subprocess), because these checks happen once, at import time,
# and the test process has already imported the app.
#
# Run every test from the project folder with:
#   python3 -m unittest discover tests

# os copies the environment for each child process. sys finds the same Python that runs the tests.
import os
import sys

# subprocess starts a separate Python process and captures what it prints.
import subprocess

# tempfile gives the seed test its own throwaway database file.
import tempfile

# unittest is Python's built-in testing tool.
import unittest

# pathlib finds the project folder (one up from tests/).
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def run_python(code, **env_changes):
    """Run a few lines of Python in the project folder with some settings changed. Returns the finished process.

    Settings given here win over the .env file, because python-dotenv never replaces a setting that already exists.
    """
    env = dict(os.environ)
    env.update(env_changes)
    return subprocess.run(
        [sys.executable, "-c", code], cwd=PROJECT, env=env, capture_output=True, text=True, timeout=120,
    )


class TestSecretKey(unittest.TestCase):

    def test_the_app_refuses_to_start_without_a_secret_key(self):
        # An empty SECRET_KEY counts as missing. Without it, login cookies could not be signed safely.
        result = run_python("import app", SECRET_KEY="")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY is not set", result.stderr)

    def test_the_app_starts_with_one(self):
        result = run_python("import app; print('started')", SECRET_KEY="startup-test-only-at-least-32-characters")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("started", result.stdout)


class TestProxySettingAtStartup(unittest.TestCase):
    """TRUSTED_PROXY_COUNT is read once, when the app starts (milestone 4 follow-up)."""

    CHECK = (
        "import app\n"
        "from werkzeug.middleware.proxy_fix import ProxyFix\n"
        "wrapped = app.app.wsgi_app\n"
        "print(type(wrapped).__name__, getattr(wrapped, 'x_for', None))\n"
    )

    def test_unset_or_zero_means_no_proxy(self):
        for value in ["", "0"]:
            with self.subTest(value=value):
                result = run_python(self.CHECK, SECRET_KEY="startup-test-only-at-least-32-characters", TRUSTED_PROXY_COUNT=value)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("ProxyFix", result.stdout)

    def test_a_proxy_count_turns_on_proxyfix_with_that_number(self):
        for value in ["1", "2"]:
            with self.subTest(value=value):
                result = run_python(self.CHECK, SECRET_KEY="startup-test-only-at-least-32-characters", TRUSTED_PROXY_COUNT=value)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.split(), ["ProxyFix", value])

    def test_a_real_request_uses_the_forwarded_address(self):
        # With one trusted proxy, the address the proxy reports is the one the limits count.
        # A tiny extra page, added only inside this separate process, reports the address the limits would use.
        code = (
            "import app\n"
            "client = app.app.test_client()\n"
            "@app.app.route('/__ip_probe')\n"
            "def probe():\n"
            "    return app.client_ip()\n"
            "print(client.get('/__ip_probe', environ_base={'REMOTE_ADDR': '10.0.0.5'},"
            " headers={'X-Forwarded-For': '198.51.100.23'}).get_data(as_text=True))\n"
        )
        result = run_python(code, SECRET_KEY="startup-test-only-at-least-32-characters", TRUSTED_PROXY_COUNT="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "198.51.100.23")

    def test_a_bad_setting_stops_the_app_with_a_clear_message(self):
        for value in ["abc", "-1", "6", "1.5"]:
            with self.subTest(value=value):
                result = run_python("import app", SECRET_KEY="startup-test-only-at-least-32-characters", TRUSTED_PROXY_COUNT=value)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("TRUSTED_PROXY_COUNT must be a whole number", result.stderr)


class TestSeedCommand(unittest.TestCase):

    def test_python_seed_py_builds_a_database(self):
        # The way everyone actually runs it: `python seed.py`, pointed at a throwaway database.
        with tempfile.TemporaryDirectory() as folder:
            database = os.path.join(folder, "seed-test.db")
            env = dict(os.environ, SECRET_KEY="startup-test-only-at-least-32-characters", DATABASE=database)
            result = subprocess.run(
                [sys.executable, "seed.py"], cwd=PROJECT, env=env, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertRegex(result.stdout, r"users\s+\d+")
            self.assertTrue(os.path.exists(database))


if __name__ == "__main__":
    unittest.main()
