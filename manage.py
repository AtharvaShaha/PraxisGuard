#!/usr/bin/env python
"""Project-root launcher for Django management commands."""

import os
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "hackathon_core"))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")

from django.core.management import execute_from_command_line


if __name__ == "__main__":
    execute_from_command_line(sys.argv)
