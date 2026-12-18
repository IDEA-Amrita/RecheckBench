"""Exception type shared by every core contract."""

from __future__ import annotations


class ContractError(ValueError):
    """A value violates a shared contract (wrong type, missing field, bad range)."""
