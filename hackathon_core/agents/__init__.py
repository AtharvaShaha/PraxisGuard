"""Canonical PraxisGuard agent package."""

import os
import sys
from pathlib import Path

CORE_DIR = Path(__file__).resolve().parent.parent
if str(CORE_DIR) not in sys.path:
    sys.path.insert(0, str(CORE_DIR))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.hackathon_core.settings")

import django

django.setup()

from .crew import crewai_facade, run_crew_sync

__all__ = ["crewai_facade", "run_crew_sync"]
