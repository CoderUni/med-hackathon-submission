#!/usr/bin/env python3
"""Offline drug catalog builder from hospital_dataset.xls (sheet '明细').

Exports a lightweight JSON catalog (backend/models/drug_catalog.json) so the
production Flask backend can serve drug & specification autosuggestions without
shipping pandas, xlrd, or raw .xls files inside the container.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = SCRIPT_DIR.parent
REPO_ROOT = BACKEND_DIR.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from ml.features import SHANGHAI_TZ  # noqa: E402

CATALOG_VERSION = "1.0.0"
DEFAULT_DATASET_PATH = Path("backend") / "data" / "hospital_dataset.xls"
DEFAULT_OUTPUT_PATH = Path("backend") / "models" / "drug_catalog.json"
FALLBACK_DATASET_FILENAMES = (
    "hospital_dataset.xls",
    "日间化疗操作时间节点(2).xls",
    "日间化疗操作时间节点.xls",
)


def resolve_input_path(raw_input: str) -> Path:
    """Resolve dataset path consistently across working directories."""
    candidate = Path(raw_input)
    if candidate.is_file():
        return candidate

    fallbacks: List[Path] = [REPO_ROOT / raw_input]
    for name in FALLBACK_DATASET_FILENAMES:
        fallbacks.append(BACKEND_DIR / "data" / name)
        fallbacks.append(REPO_ROOT / name)

    for path in fallbacks:
        if path.is_file():
            return path

    searched = ", ".join(str(p) for p in [candidate, *fallbacks])
    raise FileNotFoundError(
        f"Dataset file not found. Searched: {searched}. "
        f"Place 'hospital_dataset.xls' in backend/data/ or pass --data <path>."
    )


def resolve_output_path(raw_output: str) -> Path:
    """Resolve output JSON path consistently whether run from repo root or backend/."""
    path = Path(raw_output)
    if path.is_absolute():
        return path
    if (REPO_ROOT / "backend").is_dir() and str(path).startswith("backend"):
        return REPO_ROOT / path
    return Path.cwd() / path


def _clean_text(value: Any) -> str:
    if pd.isna(value):
        return ""
    return str(value).strip()


def build_drug_catalog(input_path: Path, output_path: Path) -> Dict[str, Any]:
    """Read sheet '明细', aggregate (drug_name, specification), and write JSON catalog."""
    df = pd.read_excel(input_path, sheet_name="明细")
    df.columns = [str(col).strip() for col in df.columns]

    required_cols = {"药品", "规格"}
    missing = required_cols - set(df.columns)
    if missing:
        raise ValueError(
            f"Missing required columns in sheet '明细': {sorted(missing)}. "
            f"Found columns: {list(df.columns)}"
        )

    pair_counts: Counter[tuple[str, str]] = Counter()
    spec_counts: Counter[str] = Counter()

    for raw_drug, raw_spec in zip(df["药品"], df["规格"]):
        drug_name = _clean_text(raw_drug)
        if not drug_name:
            continue
        specification = _clean_text(raw_spec)
        pair_counts[(drug_name, specification)] += 1
        if specification:
            spec_counts[specification] += 1

    sorted_pairs = sorted(
        pair_counts.items(),
        key=lambda item: (-item[1], item[0][0], item[0][1]),
    )
    entries = [
        {
            "drug_name": drug_name,
            "specification": specification,
            "is_external": "自备" in drug_name,
            "count": int(count),
        }
        for (drug_name, specification), count in sorted_pairs
    ]

    specifications = [
        spec
        for spec, _ in sorted(
            spec_counts.items(),
            key=lambda item: (-item[1], item[0]),
        )
    ]

    catalog: Dict[str, Any] = {
        "version": CATALOG_VERSION,
        "generated_at": datetime.now(SHANGHAI_TZ).isoformat(),
        "total_entries": len(entries),
        "entries": entries,
        "specifications": specifications,
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(catalog, fh, ensure_ascii=False, indent=2)

    return catalog


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build offline drug_catalog.json from hospital_dataset.xls (sheet '明细')."
    )
    parser.add_argument(
        "--data",
        "--input",
        dest="data",
        default=str(DEFAULT_DATASET_PATH),
        help=f"Path to raw Excel dataset (default: {DEFAULT_DATASET_PATH})",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help=f"Path to output JSON catalog (default: {DEFAULT_OUTPUT_PATH})",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    input_path = resolve_input_path(args.data)
    output_path = resolve_output_path(args.output)
    catalog = build_drug_catalog(input_path, output_path)
    size_kb = output_path.stat().st_size / 1024.0
    print(
        f"[drug_catalog] Exported {catalog['total_entries']} entries "
        f"and {len(catalog['specifications'])} specifications to {output_path} "
        f"({size_kb:.2f} KB)."
    )


if __name__ == "__main__":
    main()
