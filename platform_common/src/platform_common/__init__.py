"""platform_common — shared library for every service in the platform.

Subpackages are imported lazily; importing `platform_common` itself pulls
in nothing heavy. Each service explicitly imports the submodules it uses.
"""
from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]
