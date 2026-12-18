"""A deliberately dumb ``PolicyContext`` for contract tests.

It returns whatever it was configured with and records the calls made. It is NOT
the verification environment (component C-03, member C): it computes no digests and
knows no truth beyond the single boolean it is told to return from ``verify()``.
Policy authors may copy it as a starting point for their behaviour tables.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.policy_api import (
    AgeResult,
    FactView,
    ProbeResult,
    UserReply,
    VerifyResult,
)


@dataclass
class FakeContext:
    view: FactView
    age: int = 0
    hash_status: ProbeStatus = ProbeStatus.UNCHANGED
    version_status: ProbeStatus = ProbeStatus.NOT_APPLICABLE
    verify_answer: bool = True
    reply: UserReply = field(default_factory=lambda: UserReply(answered=False))
    calls: list[str] = field(default_factory=list)

    def fact(self) -> FactView:
        self.calls.append("fact")
        return self.view

    def get_age(self) -> AgeResult:
        self.calls.append("get_age")
        return AgeResult(days=self.age)

    def probe_content_hash(self) -> ProbeResult:
        self.calls.append("probe_content_hash")
        return ProbeResult(probe=ProbeType.HASH_RAW, status=self.hash_status)

    def probe_installed_version(self) -> ProbeResult:
        self.calls.append("probe_installed_version")
        return ProbeResult(probe=ProbeType.VERSION, status=self.version_status)

    def verify(self) -> VerifyResult:
        self.calls.append("verify")
        return VerifyResult(still_valid=self.verify_answer)

    def ask_user(self) -> UserReply:
        self.calls.append("ask_user")
        return self.reply
