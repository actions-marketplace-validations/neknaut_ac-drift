"""ac-drift: find tests that still assert acceptance criteria that have changed."""

__version__ = "0.2.1"

from .analyze import Result, analyze  # noqa: E402

__all__ = ["analyze", "Result", "__version__"]
