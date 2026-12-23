"""The named tables the fact inventory needs: which parts of a contract each narrowed consumer refuses to restate.

Task M16-13. Split out of `tests/cross_surface_sweep_facts.py` for the 500-line ceiling, and it earns the split: this
file is the ONE place a person writes down a judgement, while that file is the inventory that USES the judgement.

WHY THESE LISTS EXIST AT ALL. A consumer that states only part of a fact is allowed, but not silently: `omits` names
what it leaves out and `tolerates` names what it may carry that the source does not have. `tests/test_cross_surface_sweep.py`
checks each list EXACTLY - an entry that is no longer true fails - so a tolerance cannot become the way to smuggle a
defect past the sweep.

THE LARGEST ENTRY HERE USED TO BE A FINDING. `UNDECLARED_PACKAGE_CODES` held 61 codes the shipped package spelled and
`contracts/error-catalog.yml` did not declare. It is now EMPTY: the scope decision that blocked it is recorded at the head
of the catalogue, every one of the 61 is declared with a real recovery instruction, and the four codes the catalogue
declared but nothing spelled were removed. The empty tuple is kept because the sweep asserts it is empty, which is what
stops a future undeclared code from being appended here instead of fixed. See `tests/CROSS_SURFACE_SWEEP.md`.
"""

from __future__ import annotations

# THE TOLERANCE LIST IS EMPTY, AND THE EMPTINESS IS THE ASSERTION (task M17-05).
#
# It used to hold 61 codes: the codes the shipped package spelled and `contracts/error-catalog.yml` did not declare.
# They were tolerated rather than fixed because closing the gap needed a CONTRACTS DECISION about the catalogue's
# SCOPE - every code the product may emit, or only the ones an operator acts on. That decision is now recorded at
# the head of `contracts/error-catalog.yml` (complete), all 61 are declared, and the mirror gap is closed too: the
# 4 codes the catalogue declared and nothing spelled (ERR-JEV-ABSTAIN, ERR-JEV-UNAVAILABLE, ERR-SOURCE-DRIFT,
# ERR-STOPPED-BY-USER) were removed, each with its reason written beside where it stood.
#
# The name is kept, and kept empty, because `test_the_error_catalogue_gap_is_closed_in_both_directions` asserts it
# IS empty. A future undeclared code then fails that gate instead of being appended to a tolerance list - which is
# the exact failure mode that let this gap survive two releases.
UNDECLARED_PACKAGE_CODES: tuple[str, ...] = ()
