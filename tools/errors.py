"""Base class for every recoverable Agent-next error.

The CLI catches these at its boundary and prints the message; unexpected
exceptions stay tracebacks so bugs are not mistaken for operator mistakes.
"""

from __future__ import annotations


class AgentNextError(ValueError):
    """An expected failure whose message is meant for the operator."""
