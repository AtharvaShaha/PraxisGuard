"""Deprecated compatibility entry point for the package-owned PraxisGuard crew."""
import os
import sys
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORE = ROOT / "hackathon_core"
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))

warnings.warn(
    "agents is deprecated; import from hackathon_core.agents instead.",
    DeprecationWarning,
    stacklevel=2,
)

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.hackathon_core.settings")
import django

django.setup()

from hackathon_core.agents.crew import crewai_facade, run_crew_sync

praxis_crew = crewai_facade

__all__ = ["praxis_crew", "run_crew_sync"]