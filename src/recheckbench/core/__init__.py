"""Shared core types and interface definitions (component C-01).

This package is *definitions only*: enums, immutable records and ``Protocol``
interfaces. It imports nothing from the rest of the project and performs no I/O.

Nothing is re-exported here on purpose. Import from the submodule that owns the
definition, so every import line shows which side of the trust boundary it is on:

=====================  =====================================================  ==============
Module                 Contents                                               Visible to
=====================  =====================================================  ==============
``enums``              Policy-safe enums (age unit, fact kind, probe types)   everyone
``params``             Policy parameter values and canonical form             everyone
``policy_api``         I-2 ``PolicyContext``, I-3 ``Policy``, result types    **policies**
``scenario``           I-1 scenario schema (hidden metadata, provenance)      trusted side
``truth``              I-1 ground truth (separate from the scenario)          trusted side
``loaded``             A scenario + snapshots + truth, bundled                trusted side
``records``            I-4 event / episode records                            trusted side
``config``             I-5 ``RunConfig``                                      trusted side
=====================  =====================================================  ==============

Policies may import ``recheckbench.core.policy_api``, ``recheckbench.core.enums``
and ``recheckbench.core.params`` and nothing else from this package.
"""
