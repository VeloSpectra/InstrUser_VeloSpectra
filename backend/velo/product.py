# SPDX-License-Identifier: GPL-3.0-only
"""Product identity and compatibility with existing per-user state."""
import os
from pathlib import Path

APP_NAME = "InstrUser_VeloSpectra"
VERSION = "1.4.2"
LICENSE_ID = "GPL-3.0-only"
TITLE = f"{APP_NAME} {VERSION} · 仪器自动化配置"
LEGACY_TITLE = "VeloSpectra 1.2.24 · 仪器自动化配置"


def user_data_dir() -> str:
    """Reuse legacy storage in place. Never copy DPAPI secrets or merge databases."""
    base = Path(os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"))
    current, legacy = base / APP_NAME, base / "VeloSpectra"
    for folder in (current, legacy):
        if any((folder / f).is_file() for f in ("registers.sqlite3", "smtp_pass.bin", "imap_pass.bin")):
            return str(folder)
    return str(current)
