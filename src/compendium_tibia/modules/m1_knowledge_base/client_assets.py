from __future__ import annotations

import json
import lzma
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

from PIL import Image

from compendium_tibia.core.paths import tibia_client_dir

CLIENT_DIR = tibia_client_dir()
ICONS_DIR = Path("data/raw/creature-icons")
SHEET = 384
SPRITE_SIZES = {0: (32, 32), 1: (32, 64), 2: (64, 32), 3: (64, 64)}
SOUTH = 2


def proto_fields(buf: bytes) -> Iterator[tuple[int, int | bytes]]:
    i = 0

    def varint() -> int:
        nonlocal i
        result = shift = 0
        while True:
            byte = buf[i]
            i += 1
            result |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return result

    while i < len(buf):
        key = varint()
        field, wire = key >> 3, key & 7
        if wire == 0:
            yield field, varint()
            continue
        size = {1: 8, 5: 4}.get(wire)
        if size is None:
            if wire != 2:
                raise ValueError(f"unsupported protobuf wire type {wire}")
            size = varint()
        yield field, buf[i : i + size]
        i += size


def _all(buf: bytes, field: int) -> list:
    return [v for f, v in proto_fields(buf) if f == field]


def _one(buf: bytes, field: int, default=0):
    return next((v for f, v in proto_fields(buf) if f == field), default)


def _varints(values: list[int | bytes]) -> list[int]:
    out: list[int] = []
    for v in values:
        if isinstance(v, int):
            out.append(v)
            continue
        acc = shift = 0
        for byte in v:
            acc |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                out.append(acc)
                acc = shift = 0
    return out


def outfit_color(index: int) -> tuple[int, int, int]:
    if not 0 <= index < 133:
        index = 0
    if index % 19 == 0:
        grey = round(255 * (1 - index / 19 / 7))
        return grey, grey, grey
    hue = (index % 19 - 1) / 18
    sat, val = [(0.25, 1.0), (0.25, 0.75), (0.5, 0.75), (2 / 3, 0.75), (1.0, 1.0), (1.0, 0.75), (1.0, 0.5)][
        index // 19
    ]
    import colorsys

    r, g, b = colorsys.hsv_to_rgb(hue, sat, val)
    return round(r * 255), round(g * 255), round(b * 255)


class ClientAssets:
    def __init__(self, client_dir: Path = CLIENT_DIR):
        self.dir = client_dir / "assets"
        self.catalog = json.loads((self.dir / "catalog-content.json").read_text(encoding="utf-8"))
        self.sheets = sorted(
            (e for e in self.catalog if e["type"] == "sprite"), key=lambda e: e["firstspriteid"]
        )
        appearances = (self.dir / self._file("appearances")).read_bytes()
        self.outfits = {_one(m, 1): m for m in _all(appearances, 2)}

    def _file(self, kind: str) -> str:
        return next(e["file"] for e in self.catalog if e["type"] == kind)

    def creatures(self) -> list[dict]:
        out = []
        for m in _all((self.dir / self._file("staticdata")).read_bytes(), 1):
            look = _one(m, 3, b"")
            out.append(
                {
                    "race_id": _one(m, 1),
                    "name": _one(m, 2, b"").decode(),
                    "outfit_id": _one(look, 1),
                    "colors": [_one(_one(look, 2, b""), i) for i in range(1, 5)],
                    "addons": _one(look, 3),
                    "raw": {f: v for f, v in proto_fields(m) if f > 3 and isinstance(v, int)},
                }
            )
        return out

    @lru_cache(maxsize=32)
    def _sheet(self, file: str) -> Image.Image:
        raw = (self.dir / file).read_bytes()
        i = 0
        while raw[i] == 0:
            i += 1
        i += 5
        while raw[i] & 0x80:
            i += 1
        i += 1
        props = raw[i]
        dict_size = int.from_bytes(raw[i + 1 : i + 5], "little")
        filters = [
            {
                "id": lzma.FILTER_LZMA1,
                "dict_size": dict_size,
                "lc": props % 9,
                "lp": props // 9 % 5,
                "pb": props // 45,
            }
        ]
        bmp = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=filters).decompress(raw[i + 13 :])
        offset = int.from_bytes(bmp[10:14], "little")
        pixels = bmp[offset : offset + SHEET * SHEET * 4]
        return Image.frombytes("RGBA", (SHEET, SHEET), pixels, "raw", "BGRA", 0, -1)

    def sprite(self, sprite_id: int) -> Image.Image:
        entry = next(e for e in self.sheets if e["firstspriteid"] <= sprite_id <= e["lastspriteid"])
        w, h = SPRITE_SIZES[entry["spritetype"]]
        index = sprite_id - entry["firstspriteid"]
        col, row = index % (SHEET // w), index // (SHEET // w)
        return self._sheet(entry["file"]).crop((col * w, row * h, (col + 1) * w, (row + 1) * h))

    def outfit_image(self, outfit_id: int, colors: list[int]) -> Image.Image | None:
        outfit = self.outfits.get(outfit_id)
        if outfit is None:
            return None
        info = _one(_one(outfit, 2, b""), 3, b"")
        width, layers = max(1, _one(info, 1, 1)), max(1, _one(info, 4, 1))
        ids = _varints(_all(info, 5))
        base = (SOUTH if width > SOUTH else 0) * layers
        if base >= len(ids):
            return None
        image = self.sprite(ids[base]).copy()
        if layers > 1:
            self._colorize(image, self.sprite(ids[base + 1]), colors)
        box = image.getbbox()
        return image.crop(box) if box else None

    @staticmethod
    def _colorize(image: Image.Image, template: Image.Image, colors: list[int]) -> None:
        head, body, legs, feet = (outfit_color(c) for c in colors)
        parts = {(255, 255, 0): head, (255, 0, 0): body, (0, 255, 0): legs, (0, 0, 255): feet}
        src, mask = image.load(), template.load()
        for y in range(image.height):
            for x in range(image.width):
                color = parts.get(mask[x, y][:3]) if mask[x, y][3] else None
                if color:
                    r, g, b, a = src[x, y]
                    src[x, y] = (r * color[0] // 255, g * color[1] // 255, b * color[2] // 255, a)


def export_icons(out_dir: Path = ICONS_DIR, client_dir: Path = CLIENT_DIR) -> tuple[int, list[str]]:
    assets = ClientAssets(client_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written, missing = 0, []
    for c in assets.creatures():
        image = assets.outfit_image(c["outfit_id"], c["colors"])
        if image is None:
            missing.append(c["name"])
            continue
        image.save(out_dir / f"{c['race_id']}.png")
        written += 1
    return written, missing
