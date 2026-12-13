from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

WIKIS_DIR = Path("data/raw/wikis")

_MAPPER_RE = re.compile(r"\{\{\s*Mapper[ _]Coords\s*\|([^{}]*)\}\}", re.IGNORECASE)
_POS_RE = re.compile(r"\|\s*pos([xyz])\s*=\s*([0-9.]+)", re.IGNORECASE)
_MAPA_RE = re.compile(r"\|\s*mapa\s*=\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*:\s*(\d+))?")
_REDIRECT_RE = re.compile(r"#(?:REDIRECT|REDIRECIONAMENTO)\s*\[\[([^\]|#]+)", re.IGNORECASE)


@dataclass(frozen=True)
class WikiCoord:
    x: int
    y: int
    z: int
    zoom: int | None
    kind: str
    raw: str
    label: str | None = None


def mapper_axis(value: str) -> int:
    value = value.strip()
    if "." in value:
        sector, offset = value.split(".", 1)
        return int(sector) * 256 + int(offset or 0)
    return int(value)


def extract_coords(wikitext: str) -> list[WikiCoord]:
    coords: list[WikiCoord] = []
    for m in _MAPPER_RE.finditer(wikitext):
        positional, named = [], {}
        for part in m.group(1).split("|"):
            if "=" in part:
                k, v = part.split("=", 1)
                named[k.strip().lower()] = v.strip()
            else:
                positional.append(part.strip())
        try:
            x, y, z = mapper_axis(positional[0]), mapper_axis(positional[1]), int(positional[2])
        except (IndexError, ValueError):
            continue
        zoom = int(positional[3]) if len(positional) > 3 and positional[3].isdigit() else None
        coords.append(WikiCoord(x, y, z, zoom, "mapper_coords", m.group(0), named.get("text")))

    pos = {k.lower(): v for k, v in _POS_RE.findall(wikitext)}
    if {"x", "y", "z"} <= pos.keys():
        try:
            coords.append(
                WikiCoord(
                    mapper_axis(pos["x"]), mapper_axis(pos["y"]), int(float(pos["z"])),
                    None, "posxyz", f"posx={pos['x']} posy={pos['y']} posz={pos['z']}",
                )
            )
        except ValueError:
            pass

    for m in _MAPA_RE.finditer(wikitext):
        zoom = int(m.group(4)) if m.group(4) else None
        coords.append(
            WikiCoord(int(m.group(1)), int(m.group(2)), int(m.group(3)), zoom, "mapa", m.group(0).strip())
        )
    return coords


def page_path(wiki: str, ns: int, pageid: int, root: Path = WIKIS_DIR) -> Path:
    return root / wiki / "pages" / f"ns{ns}" / f"{pageid // 1000:04d}" / f"{pageid}.json"


@lru_cache(maxsize=4)
def _title_index(wiki: str, root: Path = WIKIS_DIR) -> dict[str, tuple[int, int, str]]:
    index: dict[str, tuple[int, int, str]] = {}
    with open(root / wiki / "state" / "manifest.jsonl", encoding="utf-8") as fh:
        for line in fh:
            rec = json.loads(line)
            hit = (rec["ns"], rec["pageid"], rec["title"])
            index[rec["title"]] = hit
            index.setdefault(rec["title"].casefold(), hit)
    return index


def load_page(wiki: str, title: str, root: Path = WIKIS_DIR, follow_redirects: int = 3) -> dict | None:
    index = _title_index(wiki, root)
    title = title.strip().replace("_", " ")
    hit = index.get(title) or index.get(title.casefold())
    if not hit:
        return None
    path = page_path(wiki, hit[0], hit[1], root)
    if not path.exists():
        return None
    page = json.loads(path.read_text(encoding="utf-8"))
    m = _REDIRECT_RE.match((page.get("content") or "").lstrip())
    if m and follow_redirects > 0:
        target = load_page(wiki, m.group(1), root, follow_redirects - 1)
        if target:
            return target
    return page


def search_titles(wiki: str, needle: str, root: Path = WIKIS_DIR, limit: int = 20) -> list[str]:
    needle = needle.casefold()
    hits = {v[2] for k, v in _title_index(wiki, root).items() if needle in k.casefold()}
    return sorted(hits)[:limit]
