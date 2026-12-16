"""Thin file I/O for the data layers. Everything is JSON Lines, one file per run."""

from __future__ import annotations

import json
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel

LAYERS = ("raw", "clean", "scored", "rejected")


def layer_path(data_dir: Path, layer: str, run_date: date) -> Path:
    if layer not in LAYERS:
        raise ValueError(f"unknown layer {layer!r}; expected one of {LAYERS}")
    return data_dir / layer / f"{layer}_{run_date:%Y%m%d}.jsonl"


def write_jsonl(path: Path, rows: Iterable[Any]) -> int:
    """Write rows (dicts or pydantic models) atomically. Returns the row count."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    count = 0
    with tmp.open("w", encoding="utf-8") as f:
        for row in rows:
            if isinstance(row, BaseModel):
                line = row.model_dump_json()
            else:
                line = json.dumps(row, ensure_ascii=False, default=str)
            f.write(line + "\n")
            count += 1
    tmp.replace(path)
    return count


def read_jsonl(path: Path) -> list[Any]:
    with path.open(encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]
