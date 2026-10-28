"""
backend/tests/conftest.py

Ensures `journal_engine`, `journal_api`, and `api_app` are importable when running
pytest from within backend/ or targeting backend/tests/.
"""
import sys
import os

tests_dir = os.path.dirname(os.path.abspath(__file__))
backend_dir = os.path.dirname(tests_dir)
core_dir = os.path.join(backend_dir, "core")
api_dir = os.path.join(backend_dir, "api")
configs_dir = os.path.join(backend_dir, "configs")
fixtures_dir = os.path.join(tests_dir, "fixtures")

for p in [backend_dir, api_dir, core_dir]:
    if os.path.exists(p):
        while p in sys.path:
            sys.path.remove(p)
        sys.path.insert(0, p)

os.environ.setdefault("CONFIGS_DIR", configs_dir)
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "journal_api.settings")
os.environ.setdefault("FIXTURES_DIR", fixtures_dir)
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

