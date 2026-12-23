"""Architect Agent Framework v1.0.0 — Clean Hexagonal Architecture."""

__version__ = "1.0.0"

import logging
from pathlib import Path

__all__ = ["__version__"]

# Set when the port bootstrap failed; None when every port was bound.
BOOTSTRAP_ERROR: str | None = None


def _bootstrap_ports() -> None:
    """Package bootstrap: bind concrete infrastructure adapters to the application ports.

    The top-level package is the composition bootstrap (see domain/ports/contract_port.py);
    it is the only place allowed to wire concrete infrastructure into port slots.
    """
    global BOOTSTRAP_ERROR
    BOOTSTRAP_ERROR = None
    from architect_framework.infrastructure.security.redaction import install_log_redaction, redact_text

    install_log_redaction()
    try:
        from architect_framework.application import ports as app_ports
        from architect_framework.domain.ports import classifier_port, contract_port
        from architect_framework.infrastructure.code_index.codegraph_adapter import CodeGraphAdapter
        from architect_framework.infrastructure.contracts.repository import ContractRepository
        from architect_framework.infrastructure.contracts.yaml_parser import YamlParserAdapter
        from architect_framework.infrastructure.harnesses.registry import HarnessRegistry
        from architect_framework.infrastructure.llm.unified_jev_gateway import JevGatewayClassifierAdapter
        from architect_framework.interfaces.bootstrap import build_decision_gateway
        from architect_framework.infrastructure.security.secret_scanner import SecretScanner
        from architect_framework.infrastructure.skills.asset_resolver import AssetResolver
        from architect_framework.infrastructure.skills.frame_catalog import FrameCatalog

        plugin_root = Path(__file__).resolve().parent.parent
        repo = ContractRepository(plugin_root)

        class _ContractSourceAdapter:
            def load(self, contract_id: str):
                return repo.load(contract_id)

            def parse_yaml_string(self, text: str):
                return repo.parse_yaml_string(text)

            def load_yaml_file(self, path):
                return repo.load_yaml_file(path)

        gateway = build_decision_gateway(None).gateway
        contract_port.bind_contract_source(_ContractSourceAdapter())
        classifier_port.bind_classifier_factory(JevGatewayClassifierAdapter)
        classifier_port.bind_classifier(JevGatewayClassifierAdapter(gateway))
        app_ports.bind_ports(
            contract_repo=repo,
            jev_gateway=gateway,
            scanner=SecretScanner(),
            frame_catalog=FrameCatalog(plugin_root, plugin_root=plugin_root),
            asset_resolver=AssetResolver(plugin_root, plugin_root=plugin_root),
            harness_registry=HarnessRegistry(plugin_root),
            code_index=CodeGraphAdapter(),
            yaml_parser=YamlParserAdapter(),
        )
    except Exception as exc:  # process boundary: a failed import must not crash the host
        # justified: package import boundary - ANY import-time failure (missing extra, broken install, import cycle) must leave the ports unbound and record BOOTSTRAP_ERROR instead of making `import architect_framework` fatal
        # Ports stay unbound; get_* raises a descriptive RuntimeError at use site.
        BOOTSTRAP_ERROR = redact_text(f"{type(exc).__name__}: {exc}", include_env=True)
        logging.getLogger(__name__).warning("port bootstrap failed: %s", BOOTSTRAP_ERROR)


_bootstrap_ports()
