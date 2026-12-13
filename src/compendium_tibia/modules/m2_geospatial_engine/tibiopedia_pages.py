from __future__ import annotations

import html
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

SAVED_DIR = Path("data/raw/tibiopedia")
OFFSET_X, OFFSET_Y, DEEPEST_FLOOR = 29824, 28928, 15

_STR = r"'((?:[^'\\]|\\.)*)'"
_MARKER_RE = re.compile(
    rf"new MapMarker\(\s*(\d+),\s*(\d+),\s*(\d+),\s*{_STR},\s*'monster',\s*{_STR},\s*'(\d*)'\s*\)"
)
_COLLECTION_RE = re.compile(
    rf"new MapMarkerCollection\(\s*(\[\[.*?\]\]),\s*{_STR},\s*'monster',\s*{_STR}\s*\)", re.DOTALL
)
_CREATURE_PAGE_RE = re.compile(r'rel="canonical" href="https://tibiopedia\.pl/monsters/([^"/]+)"')
_PLACE_RE = re.compile(r"showMonsterRespOnMap\('(\d+),(\d+),\d+,(\d+)'\)\"[^>]*>([^<]+)</span>\s*\((\d+)\)")
_TIER_RE = re.compile(r'class="tier_list_label[^"]*">\s*([SABCDE])\s*<')
_RANKED_RE = re.compile(r'class="tier_list_monster[^"]*"\s+data-name="([^"]+)"')


def to_tibia(x: int, y: int, floor: int) -> tuple[int, int, int]:
    return x + OFFSET_X, y + OFFSET_Y, DEEPEST_FLOOR - floor


@dataclass
class SavedPages:
    tiers: dict[str, str] = field(default_factory=dict)
    spawns: dict[str, list[tuple[int, int, int]]] = field(default_factory=dict)
    places: dict[str, list[tuple[str, int, int, int, int]]] = field(default_factory=dict)
    tier_file: Path | None = None
    files: list[Path] = field(default_factory=list)


def parse_tiers(text: str) -> dict[str, str]:
    tiers = {}
    for row in text.split('class="tier_list_row"')[1:]:
        if label := _TIER_RE.search(row):
            for name in _RANKED_RE.findall(row):
                tiers[html.unescape(name).lower()] = label.group(1)
    return tiers


def parse_spawns(text: str) -> dict[str, list[tuple[int, int, int]]]:
    spawns: dict[str, list[tuple[int, int, int]]] = {}

    def add(name: str, x: str, y: str, floor: str, count: str | None) -> None:
        key = html.unescape(re.sub(r"\\(.)", r"\1", name)).lower()
        position = to_tibia(int(x), int(y), int(floor))
        spawns.setdefault(key, []).extend([position] * int(count or 1))

    for x, y, floor, _, name, count in _MARKER_RE.findall(text):
        add(name, x, y, floor, count)
    for points, _, name in _COLLECTION_RE.findall(text):
        for x, y, floor, count in json.loads(points):
            add(name, x, y, floor, count)
    return spawns


def _strings(value) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict | list):
        for item in value.values() if isinstance(value, dict) else value:
            yield from _strings(item)


def decode(text: str) -> str:
    key = text.find('"markersCollection"')
    start = text.rfind("{", 0, key) if key >= 0 else -1
    if start < 0:
        return text
    try:
        data, _ = json.JSONDecoder().raw_decode(text, start)
    except ValueError:
        return text
    return "\n".join(_strings(data))


def read_saved(folder: Path = SAVED_DIR) -> SavedPages:
    saved = SavedPages()
    texts = []
    for path in sorted(p for p in folder.glob("*") if p.is_file()):
        text = decode(path.read_text(encoding="utf-8", errors="replace"))
        texts.append((path, text, parse_spawns(text)))
    for path, text, spawns in sorted(texts, key=lambda t: -len(t[2])):
        if tiers := parse_tiers(text):
            saved.tiers, saved.tier_file = tiers, path
        saved.spawns.update(spawns)
        if spawns:
            saved.files.append(path)
        if len(spawns) == 1 and _CREATURE_PAGE_RE.search(text):
            saved.places[next(iter(spawns))] = [
                (html.unescape(name).strip(), *to_tibia(int(x), int(y), int(floor)), int(count))
                for x, y, floor, name, count in _PLACE_RE.findall(text)
            ]
    return saved
