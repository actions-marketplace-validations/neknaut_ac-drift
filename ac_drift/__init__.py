"""ac-drift: find tests that still assert acceptance criteria that have changed."""

__version__ = "0.4.2"

from .analyze import Result, analyze, analyze_history  # noqa: E402

__all__ = ["analyze", "analyze_history", "Result", "__version__"]
