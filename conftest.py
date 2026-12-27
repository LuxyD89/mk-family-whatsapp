"""Keep all automated tests isolated from the configured production database."""
import os
import tempfile

_test_dir = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = ""
os.environ["DATABASE_PATH"] = os.path.join(_test_dir.name, "tests.sqlite3")
os.environ["AI_DAILY_LIMIT"] = "0"
