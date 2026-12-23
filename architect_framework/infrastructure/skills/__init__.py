"""Skills infrastructure package: FrameCatalog, AssetResolver, SkillBridge."""

from .asset_resolver import AssetResolver, ResolvedAsset
from .frame_catalog import FrameCatalog
from .skill_bridge import (
    CapabilityDescriptor,
    CapabilitySnapshot,
    ContractOriginLedger,
    ParameterizedContractResolver,
    ResolvedNodeContractEnvelope,
    SharedTemplateAndAssetResolver,
    SkillBridge,
)

__all__ = [
    "AssetResolver",
    "CapabilityDescriptor",
    "CapabilitySnapshot",
    "ContractOriginLedger",
    "FrameCatalog",
    "ParameterizedContractResolver",
    "ResolvedAsset",
    "ResolvedNodeContractEnvelope",
    "SharedTemplateAndAssetResolver",
    "SkillBridge",
]
