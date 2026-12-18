"""Reusable trust-boundary checks (TC-01 / doc 05 layer L3).

``find_forbidden_imports`` is the static import rule: a policy module may import the
standard library, ``recheckbench.core.policy_api`` / ``.enums`` / ``.params`` and other
``recheckbench.policies`` modules, and nothing else from this project. Member B's
hidden-label tests and member C's policy tests should call it on ``policies/``.
"""

from __future__ import annotations

import ast
import sys

#: Project modules a policy may import (besides ``recheckbench.policies.*``).
ALLOWED_POLICY_IMPORTS: frozenset[str] = frozenset(
    {
        "recheckbench.core.policy_api",
        "recheckbench.core.enums",
        "recheckbench.core.params",
    }
)

#: Modules that hold hidden data or the truth. Importing one is always a violation.
HIDDEN_CORE_MODULES: frozenset[str] = frozenset(
    {
        "recheckbench.core.scenario",
        "recheckbench.core.truth",
        "recheckbench.core.loaded",
        "recheckbench.core.records",
        "recheckbench.core.config",
        "recheckbench.core.constants",
    }
)


def _imported_modules(tree: ast.AST) -> list[str]:
    """Every module a source file imports.

    ``from recheckbench.core import truth`` counts as importing ``recheckbench.core.truth``.
    """
    modules: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = "." * node.level + (node.module or "")
            modules.append(base)
            if base in ("recheckbench", "recheckbench.core") or node.level:
                # These packages' members are modules: "from recheckbench.core import truth".
                modules.extend(f"{base}.{alias.name}".lstrip(".") for alias in node.names)
    return modules


def find_forbidden_imports(source: str) -> list[str]:
    """Return the project imports in ``source`` that a policy module must not make."""
    forbidden: list[str] = []
    stdlib = sys.stdlib_module_names | {"__future__"}
    for module in _imported_modules(ast.parse(source)):
        if module.startswith("."):
            forbidden.append(f"{module} (relative import)")
            continue
        root = module.split(".")[0]
        if root in stdlib:
            continue
        if root != "recheckbench":
            forbidden.append(f"{module} (third-party)")
            continue
        if module in ("recheckbench", "recheckbench.core", "recheckbench.policies"):
            continue  # a bare package name is checked through its "package.member" entries
        if module.startswith("recheckbench.policies."):
            continue
        if module in ALLOWED_POLICY_IMPORTS:
            continue
        forbidden.append(module)
    return forbidden
