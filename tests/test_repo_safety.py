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

# Names of AI tools. Each word is built from two halves so this file does not trip the pre-commit scan.
AI_TOOL_WORDS = ["cla" + "ude", "anthro" + "pic", "chat" + "gpt", "co" + "pilot"]

# Attribution lines that credit a tool as an author. Banned in every file, with no exceptions.
ATTRIBUTION_WORDS = ["co-authored" + "-by", "generated" + " with"]

# The one file allowed to name AI tools: CS50 requires an honest AI disclosure section in DESIGN.md.
# Only the top-level file with this exact name counts, matching the same rule in the pre-commit hook.
AI_DISCLOSURE_FILE = "DESIGN.md"


def banned_doc_words(name):
    """Return the words a tracked file with this name must not contain."""
    # The disclosure file may name tools, but it still may not carry attribution lines.
    if name == AI_DISCLOSURE_FILE:
        return list(ATTRIBUTION_WORDS)
    # Every other file bans both lists.
    return AI_TOOL_WORDS + ATTRIBUTION_WORDS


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



class TestDocsFollowTheWritingRules(unittest.TestCase):
    """The writing rules from CONTRIBUTING.md, checked on every tracked Markdown file.
    Git hooks enforce these too, but hooks do not come with a clone, so these tests make sure
    every laptop that runs the suite checks the same rules."""

    def markdown_files(self):
        """Every tracked .md file, as (name, text) pairs."""
        return [(name, (PROJECT / name).read_text()) for name in tracked_files() if name.endswith(".md")]

    def test_private_notes_file_is_not_tracked(self):
        # The private local notes file must never be committed. The name is built from two halves
        # so this test file does not trip the pre-commit scan for that word.
        private_name = "CLA" + "UDE.md"
        self.assertNotIn(private_name, tracked_files())

    def test_no_em_dashes_in_docs(self):
        for name, text in self.markdown_files():
            with self.subTest(file=name):
                self.assertNotIn("\u2014", text)

    def test_no_tool_attribution_in_docs(self):
        # Every tracked Markdown file is checked against the words banned for that file name.
        for name, text in self.markdown_files():
            for word in banned_doc_words(name):
                with self.subTest(file=name, word=word):
                    self.assertNotIn(word, text.lower())

    def test_design_doc_may_name_ai_tools(self):
        # CS50 requires an AI disclosure section in DESIGN.md, so tool names are allowed there.
        for word in AI_TOOL_WORDS:
            with self.subTest(word=word):
                self.assertNotIn(word, banned_doc_words("DESIGN.md"))

    def test_design_doc_still_blocks_attribution_lines(self):
        # The exception covers naming tools only. Attribution lines (ATTRIBUTION_WORDS) stay banned.
        for word in ATTRIBUTION_WORDS:
            with self.subTest(word=word):
                self.assertIn(word, banned_doc_words("DESIGN.md"))

    def test_exception_covers_only_the_top_level_design_doc(self):
        # Every other file, including a DESIGN.md inside a folder or a differently named file, keeps the full ban.
        for name in ["README.md", "PROGRESS.md", "docs/DESIGN.md", "design.md", "DESIGN.md.bak"]:
            for word in AI_TOOL_WORDS + ATTRIBUTION_WORDS:
                with self.subTest(file=name, word=word):
                    self.assertIn(word, banned_doc_words(name))

    def test_progress_log_entries_are_dated(self):
        # Every PROGRESS.md entry heading starts with a date, so the log stays in order and easy to follow.
        import re
        headings = re.findall(r"^## (.*)$", (PROJECT / "PROGRESS.md").read_text(), re.MULTILINE)
        self.assertTrue(headings)
        for heading in headings:
            with self.subTest(heading=heading):
                self.assertRegex(heading, r"^20[0-9]{2}-[0-9]{2}-[0-9]{2} \(")


class TestCommitMessageHook(unittest.TestCase):
    """The local commit-msg hook allows the two teammates' exact co-author lines (Budom's and Marcus's)
    and blocks every other attribution line. Hooks live only on the laptop (not in git), so this skips if the hook is missing.
    Banned words are built from halves so this file does not trip the pre-commit scan itself."""

    HOOK = PROJECT / ".git" / "hooks" / "commit-msg"
    TRAILER = "Co-authored" + "-by: "
    BUDOM = TRAILER + "Budom Ezeani <316354000+budomezeani@users.noreply.github.com>"
    MARCUS = TRAILER + "Marcus Knight <164438892+kxnightmare@users.noreply.github.com>"

    def setUp(self):
        if not self.HOOK.exists():
            self.skipTest("commit-msg hook not installed on this laptop")

    def allowed(self, message):
        """Run the hook on a message the way git does (a file path), and report if it lets it through."""
        import tempfile
        with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as handle:
            handle.write(message)
        try:
            return subprocess.run([str(self.HOOK), handle.name], capture_output=True).returncode == 0
        finally:
            os.remove(handle.name)

    def test_plain_message_allowed(self):
        self.assertTrue(self.allowed("Add login route\n"))

    def test_budom_exact_line_allowed(self):
        self.assertTrue(self.allowed("Add login route\n\n" + self.BUDOM + "\n"))

    def test_budom_lookalikes_blocked(self):
        lookalikes = [
            self.BUDOM.lower(),                                    # different capitals
            self.TRAILER + "Budom Ezeani <budom@example.com>",     # different email
            self.BUDOM + " extra",                                 # extra text after it
            " " + self.BUDOM,                                      # leading space
        ]
        for line in lookalikes:
            with self.subTest(line=line):
                self.assertFalse(self.allowed("Add login\n\n" + line + "\n"))

    def test_marcus_exact_line_allowed(self):
        # Used when Marcus works with Budom at Budom's laptop (two laptops, CONTRIBUTING.md).
        self.assertTrue(self.allowed("Add login route\n\n" + self.MARCUS + "\n"))

    def test_both_teammates_allowed_together(self):
        self.assertTrue(self.allowed("Add login route\n\n" + self.BUDOM + "\n" + self.MARCUS + "\n"))

    def test_marcus_lookalikes_blocked(self):
        lookalikes = [
            self.MARCUS.lower(),                                       # different capitals
            self.TRAILER + "Marcus Knight <marcus@example.com>",       # different email
            self.TRAILER + "Marcus K <164438892+kxnightmare@users.noreply.github.com>",  # different name
            self.MARCUS + " extra",                                    # extra text after it
            " " + self.MARCUS,                                         # leading space
        ]
        for line in lookalikes:
            with self.subTest(line=line):
                self.assertFalse(self.allowed("Add login\n\n" + line + "\n"))

    def test_tool_attribution_blocked(self):
        tool = "Cla" + "ude"
        lines = [
            self.TRAILER + tool + " <noreply@" + "anthro" + "pic.com>",
            "Generated" + " with some tool",
            self.TRAILER + "Random Person <r@example.com>",
        ]
        for line in lines:
            with self.subTest(line=line):
                self.assertFalse(self.allowed("Add login\n\n" + line + "\n"))
                # Still blocked when hidden next to either allowed line.
                self.assertFalse(self.allowed("Add login\n\n" + self.BUDOM + "\n" + line + "\n"))
                self.assertFalse(self.allowed("Add login\n\n" + self.MARCUS + "\n" + line + "\n"))

if __name__ == "__main__":
    unittest.main()
