"""Northstar Prediction Desk sandbox entrypoint.

The live prediction-market bot runs outside the sandbox (python/main.py).
Inside the sandbox this program has exactly one job: hand the signed
bind receipt, PREDICTED.json, to the scorer byte for byte. It reads the
receipt from the bot folder and writes an identical copy into the output
folder, nothing more.
"""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import sys

RECEIPT_NAME = "PREDICTED.json"

__all__ = ["RECEIPT_NAME", "bot_folder", "copy_receipt", "main", "output_folder"]


def bot_folder() -> Path:
    """Folder holding the committed bind receipt (default /bot)."""
    return Path(os.environ.get("MAKEFUN_BOT_DIR", "/bot"))


def output_folder() -> Path:
    """Folder the scorer reads the receipt from (default /output)."""
    return Path(os.environ.get("MAKEFUN_OUTPUT_DIR", "/output"))


def copy_receipt(source_dir: Path, target_dir: Path) -> Path:
    """Copy PREDICTED.json from source_dir to target_dir unchanged.

    The receipt is the signed bind proof, so it must arrive byte for
    byte: refuse a missing or non-regular source, and never copy a
    file onto itself.
    """
    source = source_dir / RECEIPT_NAME
    if not source.is_file():
        raise FileNotFoundError(f"bind receipt not found: {source}")
    target_dir.mkdir(parents=True, exist_ok=True)
    destination = target_dir / RECEIPT_NAME
    if destination.exists() and destination.resolve() == source.resolve():
        return destination
    shutil.copyfile(source, destination)
    return destination


def main() -> int:
    source_dir = bot_folder()
    try:
        copy_receipt(source_dir, output_folder())
    except OSError as exc:
        print(
            f"{RECEIPT_NAME} could not be copied from {source_dir}: {exc}",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
