import json

from compendium_tibia.modules.m1_knowledge_base.client_assets import outfit_color, proto_fields
from compendium_tibia.modules.m2_geospatial_engine import respawns as rs
from compendium_tibia.modules.m2_geospatial_engine.tibiopedia_pages import parse_spawns, read_saved


def test_levels_follow_the_task_board_rule():
    assert rs.levels_for("Easy", "Common") == ["Beginner", "Adept"]
    assert rs.levels_for("Easy", "Rare") == ["Adept"]
    assert rs.levels_for("Hard", "Common") == ["Expert", "Master"]
    assert rs.levels_for("Challenging", "Very Rare") == []
    assert rs.levels_for("Trivial", "Common") == []


def test_saved_tibiopedia_pages(tmp_path):
    (tmp_path / "tiers.html").write_text(
        '<div class="tier_list_row"><div class="tier_list_label tasks_tier tier_0">S</div>'
        '<a class="tier_list_monster" data-name="burster spectre" data-difficulty="4"></a></div>'
        '<div class="tier_list_row"><div class="tier_list_label tasks_tier tier_1">A</div>'
        '<a class="tier_list_monster" data-name="knight&#039;s apparition" data-difficulty="4"></a></div>',
        encoding="utf-8",
    )
    (tmp_path / "creature.html").write_text(
        '<link rel="canonical" href="https://tibiopedia.pl/monsters/Burster_Spectre">'
        """<span onclick="showMonsterRespOnMap('3792,3601,5,1')">Buried Cathedral</span> (4)"""
        "new MapMarker(3770, 3577, 1, 'a.gif', 'monster', 'Burster Spectre', ''),"
        "new MapMarker(3774, 3590, 7, 'a.gif', 'monster', 'Burster Spectre', '3'),"
        r"new MapMarker(1, 1, 7, 'a.gif', 'npc', 'Someone\'s', '')",
        encoding="utf-8",
    )
    saved = read_saved(tmp_path)
    assert saved.tiers == {"burster spectre": "S", "knight's apparition": "A"}
    assert saved.spawns == {"burster spectre": [(33594, 32505, 14)] + [(33598, 32518, 8)] * 3}
    assert saved.places == {"burster spectre": [("Buried Cathedral", 33616, 32529, 14, 4)]}


def test_parse_spawns_uses_center_plus_offset(tmp_path):
    xml = tmp_path / "m.xml"
    xml.write_text(
        '<monsters><monster centerx="32153" centery="31124" centerz="7" radius="2">'
        '<monster name="Crab" x="-1" y="2" z="7" spawntime="90" /></monster></monsters>',
        encoding="utf-8",
    )
    assert rs.parse_spawns(xml) == {"crab": [(32152, 31126, 7)]}


def test_match_does_not_share_ambiguous_names():
    def creature(title, actual):
        return {"title": title, "actualname": actual}

    spawns = {"nomad": [(1, 1, 7)], "nomad female": [(2, 2, 7)], "crab": [(3, 3, 7)]}
    got = rs.match_spawns(
        [creature("Nomad (Blue)", "nomad"), creature("Nomad (Female)", "nomad"), creature("Crab", "crab")],
        spawns,
    )
    assert got == {"Nomad (Blue)": [], "Nomad (Female)": [(2, 2, 7)], "Crab": [(3, 3, 7)]}


def test_places_group_by_region_and_floor(tmp_path):
    areas = tmp_path / "areas.json"
    square = [[0, 0], [10, 0], [10, 10], [0, 10]]
    areas.write_text(json.dumps([{"subarea": "Isle", "bbox": [0, 0, 10, 10], "rings": [square]}]), encoding="utf-8")
    got = rs.places([(1, 1, 7), (2, 2, 7), (3, 3, 8), (900, 900, 7)], rs.Regions(areas))
    assert [(p.region, p.z, p.count) for p in got] == [("Isle", 7, 2), ("Isle", 8, 1), ("Unnamed area", 7, 1)]


def test_client_helpers():
    assert list(proto_fields(b"\x08\x96\x01\x12\x02ab")) == [(1, 150), (2, b"ab")]
    assert outfit_color(0) == (255, 255, 255)


def test_saved_marker_with_escaped_apostrophe():
    text = r"new MapMarker(1, 2, 8, 'x.gif', 'monster', 'Knight\'s Apparition', '2')"
    assert parse_spawns(text) == {"knight's apparition": [(29825, 28930, 7)] * 2}


def test_saved_full_respawn_map_response(tmp_path):
    chunks = [
        """mapMarkersCollections.push(new MapMarkerCollection([["1","2","8","2"],["5","6","7",null]],"""
        """ 'a.gif', 'monster', 'Giant Rat'));""",
        r"""mapMarkersCollections.push(new MapMarkerCollection([["3","4","7",null]], 'b.gif', 'monster',"""
        r""" 'Knight\'s Apparition'));""",
    ]
    body = json.dumps({"monstersCount": 2, "markersCollection": chunks})
    (tmp_path / "resposta.txt").write_text(f"pushMonsterRespawnData({body});", encoding="utf-8")
    assert read_saved(tmp_path).spawns == {
        "giant rat": [(29825, 28930, 7)] * 2 + [(29829, 28934, 8)],
        "knight's apparition": [(29827, 28932, 8)],
    }
