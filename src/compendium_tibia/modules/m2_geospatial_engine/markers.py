from __future__ import annotations

import base64
import json
import re
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

ICONS = {
    "!", "?", "$", "bag", "checkmark", "cross", "crossmark", "down", "flag", "lock",
    "mouth", "red down", "red left", "red right", "red up", "skull", "spear", "star",
    "sword", "up",
}
OFFICIAL_MARKERS_URL = "https://tibiamaps.github.io/tibia-map-data/markers.json"
MARKERS_DIR = Path("data/geospatial/markers")
PACK_PATH = MARKERS_DIR / "compendium.json"
OFFICIAL_CACHE = Path("data/raw/tibiamaps/markers.json")
TIBIA_MAP_DIST = Path("apps/tibia-map/dist")


def make_marker(x: int, y: int, z: int, icon: str, description: str, source: str, status: str) -> dict:
    if icon not in ICONS:
        raise ValueError(f"invalid icon {icon!r}; use one of: {', '.join(sorted(ICONS))}")
    return {
        "x": x, "y": y, "z": z, "icon": icon, "description": description,
        "source": source,
        "collected_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "status": status,
    }


@dataclass(frozen=True)
class Position:
    x: int
    y: int
    z: int
    zoom: int | None = None


def parse_position(text: str) -> Position:
    m = re.search(r"(\d{5}),\s*(\d{5}),\s*(\d{1,2})(?::(\d))?\s*$", text.strip())
    if not m:
        raise ValueError(f"invalid position {text!r}; use x,y,z (e.g. 33233,32704,7)")
    x, y, z = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if not 0 <= z <= 15:
        raise ValueError(f"invalid floor {z}; must be 0 to 15")
    return Position(x, y, z, int(m.group(4)) if m.group(4) else None)


def map_hash(x: int, y: int, z: int, zoom: int | None = 2) -> str:
    zoom = 2 if zoom is None or not 0 <= zoom <= 4 else zoom
    return f"#{x},{y},{z}:{zoom}"


def inline_url(markers: list[dict], base: str, x: int, y: int, z: int, zoom: int | None = 2) -> str:
    slim = [{k: m[k] for k in ("x", "y", "z", "icon", "description")} for m in markers]
    raw = json.dumps(slim, ensure_ascii=True, separators=(",", ":")).encode()
    return f"{base}?markers={base64.b64encode(raw).decode()}{map_hash(x, y, z, zoom)}"


def load_pack(path: Path = PACK_PATH) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def save_pack(markers: list[dict], path: Path = PACK_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    markers = sorted(markers, key=lambda m: (m["z"], m["x"], m["y"], m["description"]))
    path.write_text(json.dumps(markers, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def upsert(markers: list[dict], new: dict) -> tuple[list[dict], bool]:
    key = (new["x"], new["y"], new["z"], new["description"])
    kept = [m for m in markers if (m["x"], m["y"], m["z"], m["description"]) != key]
    return kept + [new], len(kept) != len(markers)


def official_markers(
    refresh: bool = False, cache: Path = OFFICIAL_CACHE, url: str = OFFICIAL_MARKERS_URL
) -> list[dict]:
    if refresh or not cache.exists():
        cache.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=30) as resp:
            cache.write_bytes(resp.read())
    return json.loads(cache.read_text(encoding="utf-8"))


BASE_LAYERS = {
    "markers": (OFFICIAL_MARKERS_URL, OFFICIAL_CACHE),
    "poi": (
        "https://tibiamaps.github.io/tibia-map-data/poi-markers.json",
        Path("data/raw/tibiamaps/poi-markers.json"),
    ),
}

DEV_SETS_DIR = Path("data/geospatial/markers-dev")
_SET_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


def set_path(sets_dir: Path, name: str) -> Path:
    if not _SET_NAME_RE.match(name or ""):
        raise ValueError("invalid name: use letters, numbers, - and _ (up to 64)")
    return sets_dir / f"{name}.json"


TRASH_DIR_NAME = ".lixeira"


def rename_set(sets_dir: Path, old: str, new: str) -> Path:
    src, dest = set_path(sets_dir, old), set_path(sets_dir, new)
    if not src.exists():
        raise FileNotFoundError(f"map {old!r} does not exist")
    if dest.exists():
        raise FileExistsError(f"a map named {new!r} already exists")
    src.rename(dest)
    return dest


def delete_set(sets_dir: Path, name: str) -> Path:
    src = set_path(sets_dir, name)
    if not src.exists():
        raise FileNotFoundError(f"map {name!r} does not exist")
    trash = sets_dir / TRASH_DIR_NAME
    trash.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = trash / f"{name}-{stamp}.json"
    src.rename(dest)
    return dest


def list_sets(sets_dir: Path) -> list[str]:
    if not sets_dir.exists():
        return []
    return sorted(p.stem for p in sets_dir.glob("*.json") if not p.name.startswith("."))


def merge(official: list[dict], ours: list[dict]) -> list[dict]:
    taken = {(m["x"], m["y"], m["z"]) for m in ours}
    return [m for m in official if (m["x"], m["y"], m["z"]) not in taken] + ours


def nearby(markers: list[dict], x: int, y: int, z: int, radius: int = 3) -> list[dict]:
    return [m for m in markers if m["z"] == z and abs(m["x"] - x) <= radius and abs(m["y"] - y) <= radius]
