from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from functools import cached_property, lru_cache
from pathlib import Path

from compendium_tibia.modules.m2_geospatial_engine.wiki_locations import (
    WIKIS_DIR,
    extract_coords,
    load_page,
    search_titles,
)

COINS = {"Gold Coin": 1, "Platinum Coin": 100, "Crystal Coin": 10_000}
MIN_KILLS = 1000

_LINK = re.compile(r"\[\[(?:[^\]|]*\|)?([^\]|]*)\]\]")
_NOT_A_PLACE = re.compile(
    r"^(Loot/|List of|Updates/|Boosted|Lifesteal)|Raids?\b|/Spoiler|Transcripts?$|Rookgaard|Dawnport|Tutorial",
)


def infobox(text: str, name: str) -> str:
    m = re.search(rf"^\|[ \t]*{name}[ \t]*=[ \t]*(.*?)(?=\n\s*\||\n\s*\}}\}}|\Z)", text, re.S | re.M)
    return m[1].strip() if m else ""


def _num(text: str) -> int:
    m = re.search(r"\d[\d,.]*", text or "")
    return int(re.sub(r"[,.]", "", m[0])) if m else 0


@dataclass(frozen=True)
class Creature:
    name: str
    exp: int
    hp: int
    source: str


@dataclass(frozen=True)
class Item:
    name: str
    npc_value: int = 0
    npc_price: int = 0
    value_max: int = 0
    kind: str = ""
    group: str = ""
    marketable: bool = False
    delivery: bool = False
    buyers: tuple[str, ...] = ()
    conditional: tuple[str, ...] = ()


@dataclass
class Place:
    title: str
    city: str
    creatures: set[str]
    coords: list[tuple[int, int, int]] = field(default_factory=list)


class WikiFacts:
    def __init__(self, root: Path = WIKIS_DIR):
        self.root = root
        if not (root / "en/state/manifest.jsonl").exists():
            raise FileNotFoundError(f"wiki EN não encontrada em {root}; rode wiki-collect en")

    @lru_cache(maxsize=None)
    def text(self, title: str, wiki: str = "en") -> str:
        if not (self.root / wiki / "state/manifest.jsonl").exists():
            return ""
        page = load_page(wiki, title, self.root)
        return (page or {}).get("content") or ""

    def _title(self, name: str, marker: str, wiki: str = "en") -> str | None:
        if not (self.root / wiki / "state/manifest.jsonl").exists():
            return None
        page = load_page(wiki, name, self.root)
        return page["title"] if page and re.search(marker, page.get("content") or "") else None

    @lru_cache(maxsize=None)
    def creature_title(self, name: str) -> str:
        marker = r"\{\{Infobox[ _]Creature"
        if title := self._title(name, marker):
            return title
        for title in search_titles("en", f"{name} (", self.root):
            if title.lower().startswith(f"{name.lower()} (") and self._title(title, marker):
                return title
        return self._title(name, r"\{\{Infobox[ _]Criatura", "br") or name

    @lru_cache(maxsize=None)
    def item_title(self, name: str) -> str:
        bare = re.sub(r"^(an?|the|some) ", "", name, flags=re.I)
        if bare.title() in COINS:
            return bare.title()
        for candidate in (name, bare):
            if title := self._title(candidate, r"\{\{Infobox[ _]Object"):
                return title
        return bare

    @lru_cache(maxsize=None)
    def creature(self, title: str) -> Creature:
        page = self.text(title)
        if "Infobox Creature" in page:
            return Creature(title, _num(infobox(page, "exp")), _num(infobox(page, "hp")), "en")
        page = self.text(title, "br")
        if re.search(r"Infobox[ _]Criatura", page):
            return Creature(title, _num(infobox(page, "exp")), _num(infobox(page, "hp")), "br")
        return Creature(title, 0, 0, "")

    @lru_cache(maxsize=None)
    def drops(self, name: str) -> dict[str, float]:
        samples = []
        for block in re.findall(r"\{\{Loot2\s*(.*?)\}\}", self.text(f"Loot Statistics:{name}"), re.S):
            kills = re.search(r"\|\s*kills\s*=\s*(\d+)", "|" + block)
            rows = {}
            for part in block.split("|"):
                m = re.match(r"\s*([^,=\[\]]+?), times:\s*(\d+)(?:.*?total:\s*(\d+))?", part, re.S)
                if m and m[1] != "Empty":
                    rows[m[1]] = max(int(m[2]), int(m[3] or 0))
            if kills and int(kills[1]) and rows:
                samples.append((int(kills[1]), rows))
        if not samples:
            return {}
        kills, rows = next((s for s in samples if s[0] >= MIN_KILLS), max(samples, key=lambda s: s[0]))
        return {item: total / kills for item, total in rows.items()}

    @lru_cache(maxsize=None)
    def item(self, name: str) -> Item:
        if name in COINS:
            return Item(name, npc_value=COINS[name], kind="Moeda")
        page = self.text(name)
        if not page:
            return Item(name)
        npc_value = _num(infobox(page, "npcvalue"))
        buyers, conditional = [], []
        for entry in infobox(page, "sellto").split(","):
            who, _, extra = entry.strip().partition(";")
            who, _, price = who.partition(":")
            who = who.strip()
            if not who or who == "--" or (price and _num(price) < npc_value):
                continue
            buyers.append(who)
            if extra:
                conditional.append(who)
        return Item(
            name,
            npc_value=npc_value,
            npc_price=_num(infobox(page, "npcprice")),
            value_max=max([_num(v) for v in re.findall(r"\d[\d,.]*", infobox(page, "value"))] or [0]),
            kind=infobox(page, "primarytype"),
            group=infobox(page, "objectclass"),
            marketable=infobox(page, "marketable").lower() == "yes",
            delivery=infobox(page, "task_item").lower() == "yes",
            buyers=tuple(buyers),
            conditional=tuple(conditional),
        )

    @lru_cache(maxsize=None)
    def npc_city(self, name: str) -> str:
        return _LINK.sub(r"\1", infobox(self.text(name), "city"))

    def habitats(self, name: str, limit: int = 4) -> list[str]:
        links = re.findall(r"\[\[(?:[^\]|]*\|)?([^\]|]+)\]\]", infobox(self.text(name), "location"))
        return list(dict.fromkeys(links))[:limit]

    @cached_property
    def places(self) -> list[Place]:
        out = []
        for path in sorted((self.root / "en/pages/ns0").glob("*/*.json")):
            raw = path.read_text(encoding="utf-8")
            if "{{CreatureList" not in raw:
                continue
            page = json.loads(raw)
            title, text = page["title"], page["content"]
            if _NOT_A_PLACE.search(title) or "Infobox Creature" in text:
                continue
            names: set[str] = set()
            for block in re.findall(r"\{\{CreatureList\s*\|(.*?)\}\}", text, re.S):
                if re.search(r"caption\s*=[^|\n]*\b(raid|boss)", block, re.I):
                    continue
                names |= {n.strip().lower() for n in re.split(r"[|\n]", block) if n.strip() and "=" not in n}
            if names:
                coords = [(c.x, c.y, c.z) for c in extract_coords(text)]
                city = _LINK.sub(r"\1", infobox(text, "city")).split("\n")[0]
                out.append(Place(title, city, names, coords))
        return out
