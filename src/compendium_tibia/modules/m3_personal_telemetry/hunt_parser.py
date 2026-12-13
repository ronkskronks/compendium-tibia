from __future__ import annotations

import html
import re
from datetime import datetime

from compendium_tibia.schemas.hunt import HuntSession

_DATES = re.compile(r"From (\d{4}-\d\d-\d\d), (\d\d:\d\d:\d\d) to (\d{4}-\d\d-\d\d), (\d\d:\d\d:\d\d)")
_ENTRY = re.compile(r"^\s*([\d.,]+)x\s+(.+?)\s*$")
_STAT = re.compile(r"^\s*([A-Za-z ]+?):\s*(-?[\d.,]+)\s*$")
_FIELDS = {
    "raw xp gain": "raw_xp",
    "xp gain": "xp",
    "loot": "loot",
    "supplies": "supplies",
    "balance": "balance",
    "damage": "damage",
    "healing": "healing",
}


def _int(text: str) -> int:
    return int(re.sub(r"[.,]", "", text))


def parse(text: str) -> HuntSession:
    text = html.unescape(text)
    m = _DATES.search(text)
    if not m:
        raise ValueError("não achei a linha 'Session data: From ... to ...'; isto é uma exportação do Hunt Analyzer?")
    data: dict = {
        "start": datetime.fromisoformat(f"{m[1]}T{m[2]}"),
        "end": datetime.fromisoformat(f"{m[3]}T{m[4]}"),
    }
    lists: dict[str, dict[str, int]] = {"kills": {}, "items": {}}
    current = None
    for line in text.splitlines():
        head = line.strip().lower()
        if head.startswith("killed monsters"):
            current = "kills"
        elif head.startswith("looted items"):
            current = "items"
        elif current and (e := _ENTRY.match(line)):
            bucket = lists[current]
            bucket[e[2]] = bucket.get(e[2], 0) + _int(e[1])
        elif not current and (s := _STAT.match(line)) and s[1].lower() in _FIELDS:
            data[_FIELDS[s[1].lower()]] = _int(s[2])
    if not lists["kills"]:
        raise ValueError("a exportação não tem nenhum monstro em 'Killed Monsters'")
    return HuntSession(**data, **lists)
