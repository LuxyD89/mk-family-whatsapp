"""Keep all automated tests isolated from the configured production database."""
import os
import tempfile

_test_dir = tempfile.TemporaryDirectory()
os.environ["DATABASE_URL"] = ""
os.environ["DATABASE_PATH"] = os.path.join(_test_dir.name, "tests.sqlite3")
os.environ["AI_DAILY_LIMIT"] = "0"

# Never use real external providers during pytest. Fixtures explicitly set fake keys.
for key in ("OPENAI_API_KEY","GROQ_API_KEY","GROQ_MODEL","AI_PROVIDER","WA_NOTIFICATIONS","VONAGE_API_SECRET","VONAGE_API_KEY"):
    os.environ[key] = ""
