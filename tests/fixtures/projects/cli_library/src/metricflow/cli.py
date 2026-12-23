"""Command-line entry point using standard library argparse only."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import sys

from .engine import MetricEngine, load_config


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="metricflow")
    parser.add_argument("--config", type=Path, default=None)
    sub = parser.add_subparsers(dest="command", required=True)
    summarize = sub.add_parser("summarize")
    summarize.add_argument("values", nargs="+", type=float)
    validate = sub.add_parser("validate")
    validate.add_argument("path", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    env_cfg = os.environ.get("METRICFLOW_CONFIG")
    config_path = args.config or (Path(env_cfg) if env_cfg else None)
    if config_path is not None and config_path.is_file():
        load_config(config_path)
    if args.command == "summarize":
        report = MetricEngine().summarize(args.values)
        sys.stdout.write(f"count={report.count} total={report.total:.2f}\n")
        return 0
    if args.command == "validate":
        return 0 if args.path.is_file() else 2
    return 1


if __name__ == "__main__":
    sys.exit(main())
