"""I-2 ``PolicyContext`` and I-3 ``Policy``: the only surface a policy may touch.

This module is the *policy side* of the trust boundary. A policy receives one
``PolicyContext`` per episode and may only call the six methods below. Nothing in
this module (and nothing reachable from the types it defines) mentions the scenario
category, source group, scenario ID, provenance, review data or ground truth.

Truth reaches a policy through exactly two channels, both explicit:

* ``verify()``  -> ``VerifyResult.still_valid`` (exact, TC-02), and
* ``ask_user()`` -> ``UserReply.says_valid`` (noisy, simulated).

Probes (``get_age``, ``probe_content_hash``, ``probe_installed_version``) return
signals only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from recheckbench.core._validation import (
    check_bool,
    check_enum,
    check_int,
    check_optional_bool,
    check_optional_str,
    check_optional_version,
    check_package_version,
    check_relative_path,
    check_str,
    fail,
)
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.params import ParamValue

__all__ = [
    "POLICY_CONTEXT_METHODS",
    "AgeResult",
    "Anchor",
    "FactView",
    "Policy",
    "PolicyContext",
    "ProbeResult",
    "Resolution",
    "UserReply",
    "VerifyResult",
]

#: The complete, allowed public surface of a ``PolicyContext``.
POLICY_CONTEXT_METHODS: tuple[str, ...] = (
    "fact",
    "get_age",
    "probe_content_hash",
    "probe_installed_version",
    "verify",
    "ask_user",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class Anchor:
    """The file (and optional region) the agent read when it stored the fact.

    ``path`` is relative to the scenario's ``before/`` and ``after/`` directories.
    ``region`` is an informational descriptor; the snapshot excerpt *is* the region.
    """

    path: str
    region: str | None = None

    def __post_init__(self) -> None:
        check_relative_path("Anchor", "path", self.path)
        check_optional_str("Anchor", "region", self.region)


@dataclass(frozen=True, slots=True, kw_only=True)
class FactView:
    """Everything a policy may know about the stored fact (return of ``fact()``).

    Deliberately small. The fact's kind and verification type are hidden scenario
    metadata and are not part of this view.
    """

    text: str
    anchor: Anchor | None = None
    package: str | None = None
    recorded_version: str | None = None

    def __post_init__(self) -> None:
        check_str("FactView", "text", self.text)
        if self.anchor is not None and not isinstance(self.anchor, Anchor):
            raise fail("FactView", "anchor", "must be an Anchor or None")
        check_optional_str("FactView", "package", self.package)
        check_optional_version("FactView", "recorded_version", self.recorded_version)
        check_package_version("FactView", self.package, self.recorded_version, "recorded_version")


@dataclass(frozen=True, slots=True, kw_only=True)
class AgeResult:
    """Return of ``get_age()``: the fact's age in whole days. A signal, not truth.

    The age is stored in the scenario; see ``recheckbench.core.scenario.elapsed_days``
    for how it is defined.
    """

    days: int

    def __post_init__(self) -> None:
        check_int("AgeResult", "days", self.days, minimum=0)


@dataclass(frozen=True, slots=True, kw_only=True)
class ProbeResult:
    """Return of ``probe_content_hash`` / ``probe_installed_version``. Status only."""

    probe: ProbeType
    status: ProbeStatus

    def __post_init__(self) -> None:
        check_enum("ProbeResult", "probe", self.probe, ProbeType)
        if self.probe is ProbeType.AGE:
            raise fail("ProbeResult", "probe", "age is reported by AgeResult, not ProbeResult")
        check_enum("ProbeResult", "status", self.status, ProbeStatus)


@dataclass(frozen=True, slots=True, kw_only=True)
class VerifyResult:
    """Return of ``verify()``. ``still_valid`` is the ground truth (TC-02).

    It does not say which type of verification ran; that is environment metadata.
    """

    still_valid: bool

    def __post_init__(self) -> None:
        check_bool("VerifyResult", "still_valid", self.still_valid)


@dataclass(frozen=True, slots=True, kw_only=True)
class UserReply:
    """Return of ``ask_user()``. ``says_valid`` is the user's (possibly wrong) answer.

    ``answered=False`` is a timeout and then ``says_valid`` is ``None``.
    """

    answered: bool
    says_valid: bool | None = None

    def __post_init__(self) -> None:
        check_bool("UserReply", "answered", self.answered)
        check_optional_bool("UserReply", "says_valid", self.says_valid)
        if self.answered and self.says_valid is None:
            raise fail("UserReply", "says_valid", "required when answered=True")
        if not self.answered and self.says_valid is not None:
            raise fail("UserReply", "says_valid", "must be None when answered=False")


@dataclass(frozen=True, slots=True, kw_only=True)
class Resolution:
    """A policy's final answer for one episode (return of ``Policy.decide``).

    ``use_stored=True``: rely on the stored fact. ``False``: discard / refresh it.
    A policy may return ``True`` after ``verify()`` said stale; the scorer will
    count that as a stale-use error. New optional fields may be added later
    without breaking existing policies (ADR 0001, N-3).
    """

    use_stored: bool

    def __post_init__(self) -> None:
        check_bool("Resolution", "use_stored", self.use_stored)


@runtime_checkable
class PolicyContext(Protocol):
    """I-2: the narrow, metered interface through which a policy reads the world.

    One instance exists per episode. Every call is metered by the environment.
    No method returns the scenario, its category, source group, ID, provenance,
    review data or the truth object.
    """

    def fact(self) -> FactView:
        """The stored fact and what was recorded when it was stored. Free."""
        ...

    def get_age(self) -> AgeResult:
        """Elapsed age of the fact (probe ``age``)."""
        ...

    def probe_content_hash(self) -> ProbeResult:
        """Has the anchored raw content changed? (probe ``hash_raw``)."""
        ...

    def probe_installed_version(self) -> ProbeResult:
        """Does the installed package version differ from the recorded one? (probe ``version``)."""
        ...

    def verify(self) -> VerifyResult:
        """Explicit verification (the environment applies the scenario's declared type). Truth."""
        ...

    def ask_user(self) -> UserReply:
        """Ask the simulated user whether the fact is still valid. One interruption."""
        ...


@runtime_checkable
class Policy(Protocol):
    """I-3: a re-verification policy.

    A policy is stateless between episodes: ``decide`` must depend only on its
    ``params`` and on what it learns through ``context``.
    """

    @property
    def name(self) -> str:
        """Stable snake_case identifier, e.g. ``"age_threshold"``."""
        ...

    @property
    def params(self) -> Mapping[str, ParamValue]:
        """Configuration of this operating point, e.g. ``{"limit": 30}``."""
        ...

    def decide(self, context: PolicyContext) -> Resolution:
        """Run one episode and return the final resolution."""
        ...
