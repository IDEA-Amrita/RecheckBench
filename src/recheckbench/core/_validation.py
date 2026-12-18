"""Private constructor-time validation helpers for the core records.

Core types validate *shape only*: types, ranges, formats and invariants between
fields of one record. Cross-file rules (checksums, manifest, reviewer independence)
belong to the validator; suite composition rules are in ``suite_rules``.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any, TypeVar

from recheckbench.core.errors import ContractError

E = TypeVar("E", bound=Enum)


def fail(owner: str, field: str, message: str) -> ContractError:
    return ContractError(f"{owner}.{field}: {message}")


def set_field(obj: object, name: str, value: Any) -> None:
    """Assign on a frozen dataclass during ``__post_init__`` (normalisation only)."""
    object.__setattr__(obj, name, value)


def check_str(owner: str, field: str, value: object) -> str:
    if not isinstance(value, str):
        raise fail(owner, field, f"must be str, got {type(value).__name__}")
    if not value.strip():
        raise fail(owner, field, "must not be blank")
    return value


def check_optional_str(owner: str, field: str, value: object) -> str | None:
    return None if value is None else check_str(owner, field, value)


def check_bool(owner: str, field: str, value: object) -> bool:
    if not isinstance(value, bool):
        raise fail(owner, field, f"must be bool, got {type(value).__name__}")
    return value


def check_optional_bool(owner: str, field: str, value: object) -> bool | None:
    return None if value is None else check_bool(owner, field, value)


def check_int(owner: str, field: str, value: object, *, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise fail(owner, field, f"must be int, got {type(value).__name__}")
    if minimum is not None and value < minimum:
        raise fail(owner, field, f"must be >= {minimum}, got {value}")
    return value


def check_number(
    owner: str,
    field: str,
    value: object,
    *,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    """Accept int or float (not bool), reject NaN/inf, return a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise fail(owner, field, f"must be a number, got {type(value).__name__}")
    number = float(value)
    if not math.isfinite(number):
        raise fail(owner, field, "must be finite")
    if minimum is not None and number < minimum:
        raise fail(owner, field, f"must be >= {minimum}, got {number}")
    if maximum is not None and number > maximum:
        raise fail(owner, field, f"must be <= {maximum}, got {number}")
    return number


def check_enum(owner: str, field: str, value: object, enum_type: type[E]) -> E:
    if not isinstance(value, enum_type):
        raise fail(
            owner,
            field,
            f"must be a {enum_type.__name__} member, got {type(value).__name__} "
            f"(convert with {enum_type.__name__}(value))",
        )
    return value


def check_optional_enum(owner: str, field: str, value: object, enum_type: type[E]) -> E | None:
    return None if value is None else check_enum(owner, field, value, enum_type)


def check_date(owner: str, field: str, value: object) -> date:
    if not isinstance(value, date) or isinstance(value, datetime):
        raise fail(owner, field, f"must be a calendar date, got {type(value).__name__}")
    return value


def check_aware_datetime(owner: str, field: str, value: object) -> datetime:
    """A timestamp with an explicit UTC offset (naive times are ambiguous)."""
    if not isinstance(value, datetime):
        raise fail(owner, field, f"must be a datetime, got {type(value).__name__}")
    if value.tzinfo is None or value.utcoffset() is None:
        raise fail(owner, field, "must include a UTC offset (for example 2026-01-05T10:00:00Z)")
    return value


def check_utc_datetime(owner: str, field: str, value: object) -> datetime:
    """A timezone-aware timestamp, normalised to UTC (the stored form of every timestamp)."""
    return check_aware_datetime(owner, field, value).astimezone(UTC)


#: A version is an opaque token: 1-64 printable ASCII characters, no whitespace.
VERSION_PATTERN = re.compile(r"[\x21-\x7e]{1,64}")


def check_optional_version(owner: str, field: str, value: object) -> str | None:
    """A version string that can be compared exactly (D-07).

    Surrounding or inner whitespace, control characters, non-ASCII text and empty
    strings are rejected at load time instead of being trimmed at comparison time, so
    "equal" always means the identical string.
    """
    if value is None:
        return None
    text = check_str(owner, field, value)
    if not VERSION_PATTERN.fullmatch(text):
        raise fail(owner, field, "must be 1-64 printable ASCII characters without whitespace")
    return text


def check_toml_keys(
    table: str, data: Mapping[str, object], *, required: Iterable[str], optional: Iterable[str]
) -> None:
    """Reject a TOML table that has a missing required key or any undocumented key."""
    required_keys, optional_keys = tuple(required), tuple(optional)
    unknown = sorted(set(data) - set(required_keys) - set(optional_keys))
    if unknown:
        raise ContractError(f"{table}: unknown key(s) {', '.join(unknown)}")
    missing = [key for key in required_keys if key not in data]
    if missing:
        raise ContractError(f"{table}: missing required key(s) {', '.join(missing)}")


def check_str_tuple(owner: str, field: str, value: object) -> tuple[str, ...]:
    """Accept any non-string iterable of non-blank strings; return a tuple."""
    if isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise fail(owner, field, "must be a sequence of str")
    items = tuple(value)
    for item in items:
        check_str(owner, field, item)
    return items


def check_relative_path(owner: str, field: str, value: object) -> str:
    """A forward-slash relative path that cannot escape its base directory."""
    path = check_str(owner, field, value)
    if "\\" in path or "\x00" in path:
        raise fail(owner, field, "must use '/' separators and contain no NUL")
    if path.startswith("/") or (len(path) > 1 and path[1] == ":"):
        raise fail(owner, field, "must be relative")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise fail(owner, field, "must not contain empty, '.' or '..' segments")
    return path


def check_package_version(
    owner: str, package: str | None, version: str | None, version_field: str = "version"
) -> None:
    """A version only makes sense for a named package."""
    if version is not None and package is None:
        raise fail(owner, version_field, "requires 'package' to be set")
