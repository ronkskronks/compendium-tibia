from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from pathlib import Path

from compendium_tibia.core.paths import tibia_client_dir
from compendium_tibia.schemas.hunt import CharacterClue, HuntSession, MinimapVisit

CLIENT_DIR = tibia_client_dir()

_STAMP = re.compile(r"^\[ (\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ \] (.*)")
_LOGIN = re.compile(r'Request connection to gameserver.*\(Charakter "(.+?)" \)')
_WORLD = re.compile(r'^Connected to gameserver\s+"[^"]*"\s+"([^"]+)"')
_TILE = re.compile(r"Minimap_Color_(\d+)_(\d+)_(\d+)\.png$")
_WHEEL = {"K": "knight", "P": "paladin", "S": "sorcerer", "D": "druid", "M": "monk"}
_SKILLS = {
    "showAxeFighting": "axe",
    "showClubFighting": "club",
    "showSwordFighting": "sword",
    "showDistanceFighting": "distance",
    "showShielding": "shielding",
    "showFistFighting": "fist",
    "showMagicLevel": "magic level",
}


def logins(client: Path) -> list[CharacterClue]:
    out: list[CharacterClue] = []
    log = client / "log/client.log"
    if not log.exists():
        return out
    with open(log, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            m = _STAMP.match(line)
            if not m:
                continue
            at, msg = datetime.fromisoformat(m[1]), m[2]
            if who := _LOGIN.search(msg):
                if out and out[-1].logout is None:
                    out[-1].logout = at
                out.append(CharacterClue(name=who[1], login=at))
            elif out and out[-1].logout is None:
                if world := _WORLD.match(msg):
                    out[-1].world = world[1]
                elif msg.startswith("Disconnected from gameserver"):
                    out[-1].logout = at
    return out


def _settings(folder: Path, name: str) -> dict:
    try:
        return json.loads((folder / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def find_character(client: Path, session: HuntSession) -> CharacterClue | None:
    everyone = logins(client)
    slack = timedelta(seconds=5)
    hit = next(
        (
            c
            for c in reversed(everyone)
            if c.login <= session.start + slack and (c.logout is None or c.logout >= session.end - slack)
        ),
        None,
    )
    if not hit:
        return None
    mine = [c.logout for c in everyone if c.name == hit.name and c.logout]
    others = [c.logout for c in everyone if c.name != hit.name and c.logout]
    near = timedelta(seconds=2)
    folders = []
    for f in (client / "characterdata").glob("*/statusBarData.json"):
        at = datetime.fromtimestamp(f.stat().st_mtime)
        if any(abs(at - t) <= near for t in mine) and not any(abs(at - t) <= near for t in others):
            folders.append(f.parent)
    if len(folders) == 1:
        folder = folders[0]
        hit.character_id = folder.name
        presets = _settings(folder, "wheelOfDestiny.json").get("presets") or []
        code = presets[0].get("exportString", "") if presets else ""
        hit.vocation = _WHEEL.get(code[:1])
        bar = _settings(folder, "statusBarData.json")
        hit.skills = [label for key, label in _SKILLS.items() if bar.get(key)]
    return hit


def minimap_visits(client: Path, session: HuntSession) -> list[MinimapVisit]:
    out = []
    for f in (client / "minimap").glob("Minimap_Color_*.png"):
        at = datetime.fromtimestamp(int(f.stat().st_mtime))
        m = _TILE.search(f.name)
        if m and session.start <= at <= session.end:
            out.append(MinimapVisit(x=int(m[1]), y=int(m[2]), z=int(m[3]), at=at))
    return sorted(out, key=lambda v: (v.at, v.x, v.y, v.z))
