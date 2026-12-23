"""Check curated contracts/index.yml against the contract tree and declared schemas."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from architect_framework.infrastructure.contracts.repository import ContractRepository


def check_ledger(root: Path) -> None:
    repo = ContractRepository(root)
    repo.preflight_check()
    index = repo.load("index")
    paths: set[str] = set()
    for entry in index["contracts"].values():
        if entry["path"] in paths:
            raise ValueError(f"Duplicate contract path: {entry['path']}")
        paths.add(entry["path"])
    for row in [*index["contracts"].values(), *index["families"]]:
        if not row.get("who_edits") or not isinstance(row.get("consumers"), list):
            raise ValueError(f"Missing ledger metadata: {row}")
        if "schema" in row:
            schema, _, fragment = row["schema"].partition("#")
            target = repo.load_file(schema)
            for key in fragment.split("/")[1:]:
                target = target[key]


if __name__ == "__main__":
    check_ledger(ROOT)
    print("CONTRACTS_PREFLIGHT=PASS")
