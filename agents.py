"""Backward-compatible access to the package-owned PraxisGuard crew."""
import os
import sys
from importlib import import_module
from types import ModuleType
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORE = ROOT / "hackathon_core"
if str(CORE) not in sys.path:
    sys.path.insert(0, str(CORE))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "hackathon_core.settings")
import django

django.setup()

package_name = "_praxisguard_agents"
package = ModuleType(package_name)
package.__path__ = [str(CORE / "agents")]
package.__package__ = package_name
sys.modules[package_name] = package
crew_module = import_module(f"{package_name}.crew")
crewai_facade = crew_module.crewai_facade
run_crew_sync = crew_module.run_crew_sync

praxis_crew = crewai_facade

__all__ = ["praxis_crew", "run_crew_sync"]