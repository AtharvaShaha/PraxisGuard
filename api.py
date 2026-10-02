"""Compatibility entry point. The FastAPI app lives in hackathon_core.run_api."""
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent / "hackathon_core"
if str(PROJECT_DIR) not in sys.path:
	sys.path.insert(0, str(PROJECT_DIR))

from run_api import app

__all__ = ["app"]