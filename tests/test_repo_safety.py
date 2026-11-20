# tests/test_repo_safety.py checks that secrets and private data never get committed,
# and that the app refuses to run in an unsafe setup.
# These run before every commit (through the pre-commit hook), so a mistake is caught before it reaches GitHub.

# os and subprocess let a test start Python separately, with a controlled set of environment variables.
import os
import subprocess
import sys

# unittest is Python's built-in testing tool.
import unittest

# Path finds the project folder (one level up from tests/).
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent


def tracked_files():
    """Return the list of files git is tracking, plus anything staged for the next commit."""
    # "git ls-files" lists every file git tracks, including newly added (staged) ones.
    output = subprocess.run(["git", "ls-files"], cwd=PROJECT, capture_output=True, text=True, check=True).stdout
    return output.splitlines()


class TestNothingPrivateIsCommitted(unittest.TestCase):
    def test_real_env_file_is_not_tracked(self):
        # .env holds the real SECRET_KEY. Only the .env.example template may be in git.
        self.assertNotIn(".env", tracked_files())

    def test_database_files_are_not_tracked(self):
        # The database could hold personal data later, so no .db or .sqlite3 file may be committed.
        for name in tracked_files():
            with self.subTest(file=name):
                self.assertFalse(name.endswith((".db", ".sqlite3")))

    def test_virtual_environment_is_not_tracked(self):
        for name in tracked_files():
            with self.subTest(file=name):
                self.assertFalse(name.startswith(("venv/", ".venv/")))

    def test_env_example_has_no_real_secret(self):
        # The template must only ever hold the placeholder value, never a real key.
        text = (PROJECT / ".env.example").read_text()
        self.assertIn("SECRET_KEY=replace-me-with-a-long-random-string", text)


class TestAppRefusesUnsafeSetup(unittest.TestCase):
    def test_app_will_not_start_without_secret_key(self):
        # Start a separate Python with NO SECRET_KEY and no .env file to read, then try to load the app.
        env = {key: value for key, value in os.environ.items() if key != "SECRET_KEY"}
        code = "import dotenv; dotenv.load_dotenv = lambda *a, **k: None; import app"
        result = subprocess.run([sys.executable, "-c", code], cwd=PROJECT, env=env, capture_output=True, text=True)
        # A non-zero return code means it crashed on purpose, and the message explains why.
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY is not set", result.stderr)


if __name__ == "__main__":
    unittest.main()
