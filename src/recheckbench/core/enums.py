"""Policy-safe enums.

Everything here may be seen by a policy. Enums that describe the scenario's hidden
metadata (``Category``, ``FactKind``, ``VerificationType``, ``ProvenanceKind``,
``ReviewStatus``) are deliberately defined next to the hidden records that use
them, in ``recheckbench.core.scenario`` and ``recheckbench.core.truth``, so a
policy that is allowed to import this module cannot name them.
"""

from __future__ import annotations

from enum import StrEnum


class ProbeType(StrEnum):
    """Kinds of metered cheap probe. Probes return signals, never truth.

    The normalised-AST hash is deferred from the MVP (Q-13). It is a future extension:
    it would add a ``HASH_AST`` member (and an ``n_probe_hash_ast`` column) without
    changing any existing member or column. ``HASH_RAW`` keeps its qualified name so
    that addition is purely additive.
    """

    AGE = "age"
    HASH_RAW = "hash_raw"
    VERSION = "version"


class ProbeStatus(StrEnum):
    """Signal returned by a hash or version probe. All four values are distinct (final).

    ``NOT_APPLICABLE`` means the scenario has no such signal (no anchor / no version).
    ``MISSING`` means the signal existed when the fact was stored but is gone now.
    How a policy reacts to either is policy logic and is *not* fixed by this contract.
    """

    UNCHANGED = "unchanged"
    CHANGED = "changed"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"
