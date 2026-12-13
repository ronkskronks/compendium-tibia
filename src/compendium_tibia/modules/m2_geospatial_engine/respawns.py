from __future__ import annotations

import hashlib
import json
import re
import urllib.request
import xml.etree.ElementTree as ET
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path

from compendium_tibia.schemas.respawn import CreatureRespawn, RespawnDataset, RespawnPlace, Source

from . import tibiopedia_pages
from .wiki_locations import WIKIS_DIR, load_page

CANARY_COMMIT = "5b28e24dabe93d654ac8aaa357a00234a2891b73"
CANARY_FILE = "data-otservbr-global/world/otservbr-monster.xml"
CANARY_URL = f"https://raw.githubusercontent.com/opentibiabr/canary/{CANARY_COMMIT}/{CANARY_FILE}"
SPAWNS_XML = Path("data/raw/canary/otservbr-monster.xml")
AREAS_JSON = Path("apps/tibia-map-dev/src/_json/areas.json")
DATASET_PATH = Path("data/geospatial/respawns/creatures.json")

TIERS = ["S", "A", "B", "C", "D", "E"]
_COMMON = {"Common", "Uncommon"}
_UP_TO_RARE = _COMMON | {"Rare"}
LEVELS = {
    "Beginner": ({"Easy"}, _COMMON),
    "Adept": ({"Easy", "Medium"}, _UP_TO_RARE),
    "Expert": ({"Medium", "Hard"}, _UP_TO_RARE),
    "Master": ({"Hard", "Challenging"}, _UP_TO_RARE),
}
ALIASES = {
    "butterfly (blue)": "blue butterfly",
    "butterfly (purple)": "purple butterfly",
    "butterfly (red)": "red butterfly",
    "horse (brown)": "brown horse",
    "nomad (female)": "nomad female",
}

TIBIOPEDIA_NAMES = {
    "monk (creature)": "monk",
    "nomad (basic)": "nomad",
    "sabretooth (creature)": "sabretooth",
}

Spawn = tuple[int, int, int]


def saved_source(path: Path, url: str, note: str) -> Source:
    return Source(
        source=f"tibiopedia.pl:{path.name}", url=url,
        revision="sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()[:16],
        collected_at=datetime.fromtimestamp(path.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        status="observed", note=note,
    )


def levels_for(difficulty: str, occurrence: str) -> list[str]:
    return [n for n, (ds, os) in LEVELS.items() if difficulty in ds and occurrence in os]


def parse_spawns(path: Path = SPAWNS_XML) -> dict[str, list[Spawn]]:
    spawns: dict[str, list[Spawn]] = defaultdict(list)
    for center in ET.parse(path).getroot():
        cx, cy, cz = (int(center.get(k)) for k in ("centerx", "centery", "centerz"))
        for m in center:
            spawns[m.get("name").lower()].append((cx + int(m.get("x")), cy + int(m.get("y")), cz))
    return dict(spawns)


def infobox_field(text: str, key: str) -> str:
    m = re.search(rf"^\|[ \t]*{key}[ \t]*=[ \t]*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def wiki_creatures(root: Path = WIKIS_DIR) -> list[dict]:
    out = []
    for path in sorted((root / "en" / "pages" / "ns0").glob("*/*.json")):
        raw = path.read_text(encoding="utf-8")
        if "Infobox Creature" not in raw and "Infobox_Creature" not in raw:
            continue
        page = json.loads(raw)
        text = page.get("content") or ""
        if page.get("redirect") or not re.search(r"\{\{Infobox[ _]Creature", text):
            continue
        difficulty = infobox_field(text, "bestiarylevel")
        if difficulty in ("", "--"):
            continue
        race = infobox_field(text, "race_id")
        out.append(
            {
                "title": page["title"],
                "actualname": infobox_field(text, "actualname").lower(),
                "difficulty": difficulty,
                "occurrence": infobox_field(text, "occurrence"),
                "race_id": int(race) if race.isdigit() else None,
                "pageid": page["pageid"],
                "revid": page["revid"],
            }
        )
    return out


def match_spawns(creatures: list[dict], spawns: dict[str, list[Spawn]]) -> dict[str, list[Spawn]]:
    shared: dict[str, int] = defaultdict(int)
    for c in creatures:
        shared[c["actualname"]] += 1
    out = {}
    for c in creatures:
        title = c["title"].lower()
        names = [title, ALIASES.get(title)]
        if shared[c["actualname"]] == 1:
            names.append(c["actualname"])
        out[c["title"]] = next((spawns[n] for n in names if n in spawns), [])
    return out


class Regions:
    MAX_DISTANCE = 120

    def __init__(self, path: Path = AREAS_JSON):
        self.areas = json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _inside(area: dict, x: int, y: int) -> bool:
        inside = False
        for ring in area["rings"]:
            for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1], strict=True):
                if (y1 > y + 0.5) != (y2 > y + 0.5):
                    if x + 0.5 < (x2 - x1) * (y + 0.5 - y1) / (y2 - y1) + x1:
                        inside = not inside
        return inside

    def name(self, x: int, y: int) -> str:
        best, best_distance = "Unnamed area", self.MAX_DISTANCE**2
        for a in self.areas:
            x1, y1, x2, y2 = a["bbox"]
            dx, dy = max(x1 - x, 0, x - x2), max(y1 - y, 0, y - y2)
            if dx * dx + dy * dy > best_distance:
                continue
            if not dx and not dy and self._inside(a, x, y):
                return a["subarea"]
            distance = min((px - x) ** 2 + (py - y) ** 2 for ring in a["rings"] for px, py in ring)
            if distance < best_distance:
                best, best_distance = a["subarea"], distance
        return best


def places(points: list[Spawn], regions: Regions) -> list[RespawnPlace]:
    groups: dict[tuple[str, int], list[Spawn]] = defaultdict(list)
    for p in points:
        groups[regions.name(p[0], p[1]), p[2]].append(p)
    out = []
    for (region, z), pts in groups.items():
        x, y, _ = max(pts, key=lambda p: sum(abs(q[0] - p[0]) <= 20 and abs(q[1] - p[1]) <= 20 for q in pts))
        out.append(RespawnPlace(region=region, x=x, y=y, z=z, count=len(pts)))
    return sorted(out, key=lambda p: (-p.count, p.region, p.z))


def download_spawns(path: Path = SPAWNS_XML) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(CANARY_URL, timeout=60) as resp:
        path.write_bytes(resp.read())


def build(client_creatures: list[dict] | None = None) -> RespawnDataset:
    if not SPAWNS_XML.exists():
        download_spawns()
    board = load_page("en", "Task Board")
    if not board:
        raise FileNotFoundError("TibiaWiki EN 'Task Board' page missing; run wiki-collect en")
    difficulties = ["Harmless", "Trivial", "Easy", "Medium", "Hard", "Challenging"]
    occurrences = ["Common", "Uncommon", "Rare", "Very Rare"]
    client = {c["race_id"]: c for c in client_creatures or []}
    client_by_name = {c["name"].lower(): c for c in client_creatures or []}

    saved = tibiopedia_pages.read_saved()
    if not saved.tiers:
        raise FileNotFoundError(f"no saved Tibiopedia tier list in {tibiopedia_pages.SAVED_DIR}")

    everyone = wiki_creatures()
    matched = match_spawns(everyone, parse_spawns())
    regions = Regions()
    creatures = []
    for c in everyone:
        levels = levels_for(c["difficulty"], c["occurrence"])
        if not levels:
            continue
        official = client.get(c["race_id"]) or client_by_name.get(c["title"].lower())
        agrees = official is not None and (
            official["raw"].get(4, 0) == difficulties.index(c["difficulty"])
            and official["raw"].get(5, 0) == occurrences.index(c["occurrence"])
        )
        key = TIBIOPEDIA_NAMES.get(c["title"].lower(), c["title"].lower())
        by_source = {"canary": matched[c["title"]]}
        if key in saved.spawns:
            by_source["tibiopedia"] = saved.spawns[key]
        spawn_source = "tibiopedia" if key in saved.spawns else "canary" if matched[c["title"]] else None
        points = sorted(by_source.get(spawn_source, []), key=lambda p: (p[2], p[0], p[1]))
        named = [
            RespawnPlace(region=name, x=x, y=y, z=z, count=count)
            for name, x, y, z, count in saved.places.get(key, [])
        ]
        creatures.append(
            CreatureRespawn(
                name=c["title"],
                race_id=official["race_id"] if official else c["race_id"],
                difficulty=c["difficulty"],
                occurrence=c["occurrence"],
                levels=levels,
                tier=saved.tiers.get(key),
                spawn_count=len(points),
                spawn_source=spawn_source,
                spawn_counts={source: len(p) for source, p in by_source.items()},
                wiki_pageid=c["pageid"],
                wiki_revid=c["revid"],
                status="confirmed" if agrees else "observed",
                places=named or places(points, regions),
                spawns=[f"{x},{y},{z}" for x, y, z in points],
            )
        )
    fetched = datetime.fromtimestamp(SPAWNS_XML.stat().st_mtime, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return RespawnDataset(
        sources={
            "tiers": saved_source(
                saved.tier_file, "https://tibiopedia.pl/monsters/kill_tasks_tier_list",
                "Saved page.",
            ),
            **{
                f"tibiopedia:{path.stem}": saved_source(
                    path, "https://tibiopedia.pl/", "Respawns; saved page."
                )
                for path in saved.files
            },
            "canary": Source(
                source="opentibiabr/canary", url=CANARY_URL, revision=CANARY_COMMIT,
                license="GPL-2.0", collected_at=fetched, status="estimated",
                note="Community reconstruction of the game world, not official CipSoft data.",
            ),
            "levels": Source(
                source="tibiawiki_en:Task Board", url="https://tibia.fandom.com/wiki/Task_Board",
                revision=str(board["revid"]), license="CC BY-SA 3.0",
                collected_at=board["collected_at"], status="observed",
            ),
            "regions": Source(
                source="tibiamaps/tibia-map areas.json", url="https://github.com/tibiamaps/tibia-map",
                revision="913c270", license="MIT", collected_at=fetched, status="observed",
                note="Surface outlines; underground places take the name of the closest one.",
            ),
        },
        tiers=TIERS,
        creatures=sorted(creatures, key=lambda c: c.name),
    )


def save(dataset: RespawnDataset, path: Path = DATASET_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(dataset.model_dump(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
