"""Stage 0 and Stage 1 Dockerfile parser backed by ``dockerfile-parse`` (P06-87, S25.73).

This is the sole module in ``architect_framework`` that imports ``dockerfile_parse``.
It always parses in memory through ``io.BytesIO`` so ``DockerfileParser`` never writes to
or probes ``./Dockerfile`` on disk.

Stage 1 emits ``build_stage`` and ``exposed_port`` items with explicit ``undecided_reason``
and zero evidence tokens: a Dockerfile is an image build recipe, never a deployment
declaration (no ``deployable_unit`` token, CF-53 section 4).
"""

from __future__ import annotations

import io
from collections.abc import Iterable, Mapping
from typing import Any

from dockerfile_parse import DockerfileParser as _LibDockerfileParser

from .stage1_parsers_base import ParsedItem, error_item, make_item

_BUILD_STAGE_REASON = "Dockerfile build stage is an image build recipe, not a deployment declaration"
_EXPOSED_PORT_REASON = "Dockerfile EXPOSE documents a container port, not a bound inbound API endpoint"
_NO_STAGE_REASON = "Dockerfile declares no FROM stage or EXPOSE port"


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _normalize_image(image_ref: str) -> str:
    """Strip digest (``@sha256:...``) and tag (``:tag`` after the last ``/``) and lowercase."""
    ref = image_ref.split("@", 1)[0]
    slash = ref.rfind("/")
    colon = ref.find(":", slash + 1)
    if colon != -1:
        ref = ref[:colon]
    return ref.strip().lower()


def _parse_from_value(value: str) -> tuple[str, str]:
    """Parse ``[--platform=...] <image> [AS <alias>]`` -> ``(image_ref, alias)``."""
    tokens = [tok for tok in value.split() if tok]
    idx = 0
    while idx < len(tokens) and tokens[idx].startswith("--"):
        idx += 1
    rest = tokens[idx:]
    if not rest:
        return "", ""
    image_ref = rest[0]
    alias = rest[2] if len(rest) >= 3 and rest[1].lower() == "as" else ""
    return image_ref, alias


def _structure_of(text: str) -> list[Mapping[str, Any]]:
    normalized = _normalize_newlines(text)
    parser = _LibDockerfileParser(fileobj=io.BytesIO(normalized.encode("utf-8")), cache_content=True)
    return list(parser.structure)


def dockerfile_facts(text: str) -> Iterable[tuple[str, str]]:
    """Stage 0 facts for a Dockerfile: ``docker:base:<image>``, ``docker:stage:<alias>``, ``docker:port:<port>``."""
    if not text.strip():
        return
    for entry in _structure_of(text):
        instruction = str(entry.get("instruction", "")).upper()
        value = str(entry.get("value", "")).strip()
        if instruction == "FROM":
            image_ref, alias = _parse_from_value(value)
            base = _normalize_image(image_ref) if image_ref else ""
            if base:
                yield "infra_resource", f"docker:base:{base}"
            if alias.strip():
                yield "infra_resource", f"docker:stage:{alias.strip().lower()}"
        elif instruction == "EXPOSE":
            for port in value.split():
                cleaned = port.strip().lower()
                if cleaned:
                    yield "infra_resource", f"docker:port:{cleaned}"


class DockerfileParser:
    """Stage 1 parser for ``Dockerfile``, ``Containerfile``, ``*.dockerfile`` and ``dockerfile`` fences."""

    def parse(self, file: str, text: str, line_offset: int = 0) -> list[ParsedItem]:
        normalized = _normalize_newlines(text)
        if not normalized.strip():
            return []
        lines = normalized.split("\n")
        try:
            structure = _structure_of(normalized)
        except (ValueError, KeyError, IndexError, OSError, TypeError) as exc:
            return [error_item(file, lines, f"Dockerfile parse error: {exc}", line_offset)]

        items: list[ParsedItem] = []
        for entry in structure:
            instruction = str(entry.get("instruction", "")).upper()
            if instruction not in ("FROM", "EXPOSE"):
                continue
            start = int(entry.get("startline", 0)) + 1
            end = int(entry.get("endline", start - 1)) + 1
            value = str(entry.get("value", "")).strip()
            if instruction == "FROM":
                image_ref, alias = _parse_from_value(value)
                if not image_ref:
                    items.append(
                        make_item(
                            file,
                            lines,
                            start,
                            end,
                            "parse_error",
                            file,
                            undecided="Dockerfile FROM instruction is missing a base image",
                            offset=line_offset,
                        )
                    )
                    continue
                stage_name = alias.strip() if alias.strip() else f"base:{_normalize_image(image_ref)}"
                items.append(
                    make_item(
                        file,
                        lines,
                        start,
                        end,
                        "build_stage",
                        stage_name,
                        undecided=_BUILD_STAGE_REASON,
                        offset=line_offset,
                    )
                )
            elif instruction == "EXPOSE":
                ports = [tok.strip() for tok in value.split() if tok.strip()]
                if not ports:
                    items.append(
                        make_item(
                            file,
                            lines,
                            start,
                            end,
                            "parse_error",
                            file,
                            undecided="Dockerfile EXPOSE instruction is missing a port",
                            offset=line_offset,
                        )
                    )
                    continue
                for port in ports:
                    items.append(
                        make_item(
                            file,
                            lines,
                            start,
                            end,
                            "exposed_port",
                            port,
                            undecided=_EXPOSED_PORT_REASON,
                            offset=line_offset,
                        )
                    )

        if not items:
            items.append(
                make_item(
                    file,
                    lines,
                    1,
                    len(lines),
                    "container_build",
                    file,
                    undecided=_NO_STAGE_REASON,
                    offset=line_offset,
                )
            )
        return items


__all__ = ["DockerfileParser", "dockerfile_facts"]
