"""Operational defaults from the bound framework contracts, read after bootstrap."""

from __future__ import annotations

from typing import Any

from architect_framework.application import ports

# Upper bounds are controls. Editing the defaults cannot relax them.
CONTEXT_TOKEN_BUDGET = 8000
MAX_SECTIONS_PER_PACK = 24
MAX_PAGES_PER_BATCH = 4
LEASE_TTL_S = 600
LEASE_MAX_TOTAL_S = 3600

_LIMITS = {
    "context_token_budget": CONTEXT_TOKEN_BUDGET,
    "max_sections_per_pack": MAX_SECTIONS_PER_PACK,
    "max_pages_per_batch": MAX_PAGES_PER_BATCH,
    "lease_ttl_s": LEASE_TTL_S,
    "codegraph_init_timeout_s": 900,
    "codegraph_version_timeout_s": 60,
    "acl_timeout_s": 20,
}
_RATIOS = {"coverage_pass_threshold", "replication_cap_ratio", "binary_pass_threshold"}


def setting(name: str, override: Any = None) -> Any:
    value = ports.get_contract_repo().load("runtime-defaults")[name] if override is None else override
    if name in _RATIOS:
        if type(value) not in (int, float) or not 0 < value <= 1:
            raise ValueError(f"{name} must be in (0, 1]")
        return float(value)
    if (name.endswith("_timeout_s") or name == "lease_ttl_s") and override is not None:
        if type(value) not in (int, float) or not 0 < value <= _LIMITS[name]:
            raise ValueError(f"{name} must be in (0, {_LIMITS[name]}]")
        return float(value)
    if type(value) is not int or value <= 0 or (name in _LIMITS and value > _LIMITS[name]):
        raise ValueError(f"invalid positive integer or exceeded safety limit for {name}")
    return value
