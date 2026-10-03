"""Deprecated compatibility entry point for the canonical FastAPI app."""
import warnings

warnings.warn(
    "api is deprecated; import app from hackathon_core.run_api instead.",
    DeprecationWarning,
    stacklevel=2,
)

from hackathon_core.run_api import app

__all__ = ["app"]