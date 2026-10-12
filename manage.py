#!/usr/bin/env python
"""Django's command-line utility for administrative tasks (root wrapper)."""
import os
import sys

def main():
    """Run administrative tasks delegating to backend/api."""
    root_dir = os.path.dirname(os.path.abspath(__file__))
    api_dir = os.path.join(root_dir, "backend", "api")
    core_dir = os.path.join(root_dir, "backend", "core")
    
    for path in [api_dir, core_dir]:
        if os.path.exists(path) and path not in sys.path:
            sys.path.insert(0, path)

    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'journal_api.settings')
    try:
        from django.core.management import execute_from_command_line
    except ImportError as exc:
        raise ImportError(
            "Couldn't import Django. Are you sure it's installed?"
        ) from exc
    execute_from_command_line(sys.argv)

if __name__ == '__main__':
    main()
