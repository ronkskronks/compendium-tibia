from __future__ import annotations

import os
import sys
from pathlib import Path


def tibia_client_dir() -> Path:
    custom = os.environ.get("COMPENDIUM_TIBIA_CLIENT_DIR")
    if custom:
        return Path(custom)
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / "Tibia" / "packages" / "Tibia"
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "CipSoft GmbH" / "Tibia" / "packages" / "Tibia"
