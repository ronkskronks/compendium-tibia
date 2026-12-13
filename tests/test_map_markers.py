import base64
import json

from compendium_tibia.modules.m2_geospatial_engine import markers as mk
from compendium_tibia.modules.m2_geospatial_engine.wiki_locations import (
    extract_coords,
    load_page,
    mapper_axis,
)


def test_mapper_axis():
    assert mapper_axis("129.209") == 33233
    assert mapper_axis("127.193") == 32705
    assert mapper_axis("33233") == 33233


def test_extract_en_mapper_coords():
    text = "| location = Below, {{Mapper Coords|129.209|127.193|7|3|text=here}}."
    (c,) = extract_coords(text)
    assert (c.x, c.y, c.z, c.zoom, c.kind, c.label) == (33233, 32705, 7, 3, "mapper_coords", "here")


def test_extract_en_posxyz():
    text = "|  posx = 130.8\n|  posy = 124.213\n|  posz = 6\n"
    (c,) = extract_coords(text)
    assert (c.x, c.y, c.z, c.kind) == (33288, 31957, 6, "posxyz")


def test_extract_br_mapa():
    (c,) = extract_coords("| mapa               = 33233,32704,7:2\n| premium = sim")
    assert (c.x, c.y, c.z, c.zoom, c.kind) == (33233, 32704, 7, 2, "mapa")


def test_load_page_follows_redirect(tmp_path):
    root = tmp_path / "wikis"
    (root / "en" / "state").mkdir(parents=True)
    manifest = [
        {"pageid": 39628, "ns": 0, "title": "Tarpit Tomb/map"},
        {"pageid": 6315, "ns": 0, "title": "Tarpit Tomb/Map"},
    ]
    (root / "en" / "state" / "manifest.jsonl").write_text(
        "\n".join(json.dumps(r) for r in manifest) + "\n", encoding="utf-8"
    )
    for pid, content in ((39628, "#REDIRECT [[Tarpit Tomb/Map]]"), (6315, "mapas")):
        p = root / "en" / "pages" / "ns0" / f"{pid // 1000:04d}" / f"{pid}.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps({"pageid": pid, "title": "x", "content": content}), encoding="utf-8")
    assert load_page("en", "tarpit tomb/map", root)["pageid"] in (6315, 39628)
    assert load_page("en", "Tarpit_Tomb/Map", root)["content"] == "mapas"


def test_merge_and_upsert():
    official = [
        {"x": 1, "y": 2, "z": 7, "icon": "!", "description": "oficial"},
        {"x": 9, "y": 9, "z": 7, "icon": "!", "description": "outra"},
    ]
    ours = [mk.make_marker(1, 2, 7, "skull", "nossa", "t", "observed")]
    merged = mk.merge(official, ours)
    assert [m["description"] for m in merged] == ["outra", "nossa"]
    pack, replaced = mk.upsert(ours, mk.make_marker(1, 2, 7, "star", "nossa", "t", "confirmed"))
    assert replaced and len(pack) == 1 and pack[0]["icon"] == "star"


def test_inline_url_roundtrip():
    m = mk.make_marker(33233, 32704, 7, "skull", "Tarpit", "t", "observed")
    url = mk.inline_url([m], "http://localhost:8765/", 33233, 32704, 7, 2)
    payload = url.split("?markers=")[1].split("#")[0]
    assert json.loads(base64.b64decode(payload)) == [
        {"x": 33233, "y": 32704, "z": 7, "icon": "skull", "description": "Tarpit"}
    ]
    assert url.endswith("#33233,32704,7:2")


def test_parse_position():
    assert mk.parse_position("33233,32704,7") == mk.Position(33233, 32704, 7, None)
    url = "http://localhost:8765/?markersUrl=/compendium/markers.json#33233,32704,7:2"
    assert mk.parse_position(url) == mk.Position(33233, 32704, 7, 2)
    import pytest

    with pytest.raises(ValueError):
        mk.parse_position("33233,32704")


def test_set_path_validates_name(tmp_path):
    import pytest

    assert mk.set_path(tmp_path, "rapid-respawn_1") == tmp_path / "rapid-respawn_1.json"
    for bad in ("", "../x", "a/b", "-x", "x" * 65):
        with pytest.raises(ValueError):
            mk.set_path(tmp_path, bad)
    (tmp_path / "b.json").write_text("[]", encoding="utf-8")
    (tmp_path / "a.json").write_text("[]", encoding="utf-8")
    assert mk.list_sets(tmp_path) == ["a", "b"]


def test_rename_and_delete_set(tmp_path):
    import pytest

    (tmp_path / "a.json").write_text("[]", encoding="utf-8")
    (tmp_path / "b.json").write_text("[]", encoding="utf-8")
    mk.rename_set(tmp_path, "a", "c")
    assert mk.list_sets(tmp_path) == ["b", "c"]
    with pytest.raises(FileExistsError):
        mk.rename_set(tmp_path, "b", "c")
    trashed = mk.delete_set(tmp_path, "b")
    assert trashed.exists() and trashed.parent.name == ".lixeira"
    assert mk.list_sets(tmp_path) == ["c"]
