import importlib
import sys
import unittest
import warnings
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class LayoutTest(unittest.TestCase):
    def test_canonical_modules_and_compatibility_shims_share_objects(self):
        canonical_agents = importlib.import_module("hackathon_core.agents")
        canonical_api = importlib.import_module("hackathon_core.run_api")
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))

        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always")
            legacy_agents = importlib.import_module("agents")
            legacy_api = importlib.import_module("api")

        self.assertIs(legacy_agents.run_crew_sync, canonical_agents.run_crew_sync)
        self.assertIs(legacy_agents.praxis_crew, canonical_agents.crewai_facade)
        self.assertIs(legacy_api.app, canonical_api.app)
        self.assertTrue(any(item.category is DeprecationWarning for item in captured))
