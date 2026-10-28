"""
conftest.py  (project root)

Ensures `journal_engine`, `journal_api`, and `api_app` are importable in every test module.
Sets up CONFIGS_DIR and environment variables.
"""
import sys
import os

root_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.join(root_dir, "backend")
core_dir = os.path.join(backend_dir, "core")
api_dir = os.path.join(backend_dir, "api")
configs_dir = os.path.join(backend_dir, "configs")

# Make backend/core and backend/api importable
for p in [core_dir, api_dir, backend_dir, os.path.join(root_dir, "src")]:
    if os.path.exists(p) and p not in sys.path:
        sys.path.insert(0, p)

os.environ.setdefault("CONFIGS_DIR", configs_dir)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
# Ensure tests run against an isolated test database, preserving the development MySQL database and primary db.sqlite3
test_sqlite_path = os.path.join(backend_dir, "test_db.sqlite3").replace("\\", "/")
os.environ["SQLITE_DB_PATH"] = test_sqlite_path
os.environ["DATABASE_URL"] = f"sqlite:///{test_sqlite_path}"

import pytest

@pytest.fixture(scope="session", autouse=True)
def setup_isolated_test_database():
    import django
    django.setup()
    from django.core.management import call_command
    call_command("migrate", verbosity=0)
    yield

