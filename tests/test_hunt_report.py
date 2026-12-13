import json
import os
from datetime import datetime

import pytest

from compendium_tibia.modules.m3_personal_telemetry import client_clues, hunt_analysis, hunt_parser, hunt_report
from compendium_tibia.modules.m3_personal_telemetry.cli import cmd_hunt_report
from compendium_tibia.modules.m3_personal_telemetry.wiki_facts import WikiFacts
from compendium_tibia.schemas.hunt import HuntRecord

EXPORT = """Session data: From 2026-12-10, 08:00:00 to 2026-12-10, 09:00:00
Session: 01:00h
Raw XP Gain: 30,000
XP Gain: 45,000
Raw XP/h: 30,000
Loot: 20,000
Supplies: 5,000
Balance: 15,000
Damage: 29,000
Damage/h: 29,000
Healing: 1,000
Killed Monsters:
  20x Mooh&#39;Tah Warrior
  10x Rat
Looted Items:
  1500x Gold Coin
  20x Mooh&#39;tah Shell
  1x Trap Amulet
"""

PAGES = {
    "Mooh'Tah Warrior": "{{Infobox Creature\n| hp = 1200\n| exp = 1490\n| location = [[Minotaur Hills]]\n}}",
    "Rat": "{{Infobox Creature\n| hp = 20\n| exp = 20\n| location = [[Sewers]]\n}}",
    "Loot Statistics:Mooh'Tah Warrior": (
        "{{Loot2|version=15|kills=10|name=x|Gold Coin, times:10, total:9}}\n"
        "{{Loot2\n|version=8.6\n|kills=2000\n|Empty, times:5\n|Gold Coin, times:2000, amount:1-99, total:100000\n"
        "|Mooh'tah Shell, times:1000, amount:1, total:13\n|Heavy Axe, times:1000, total:1000\n}}"
    ),
    "Mooh'tah Shell": "{{Infobox Object\n| primarytype = Creature Products\n| npcvalue = 110\n| npcprice = 0\n| task_item = yes\n| sellto = Alaistar;rath-common, Tom:15\n}}",
    "Trap Amulet": "{{Infobox Object\n| npcvalue = 500\n| npcprice = 25,000\n| sellto = Haroun\n}}",
    "Heavy Axe": "{{Infobox Object\n| npcvalue = 100\n| sellto = Flint\n}}",
    "Alaistar": "{{Infobox NPC\n| city = [[Rathleton]]\n}}",
    "Minotaur Hills": (
        "{{Infobox Hunt\n| city = Rathleton\n| location = {{Mapper Coords|131.165|124.185|7|2}}\n}}\n"
        "{{CreatureList|type=List/Sorted\n |Mooh'Tah Warrior\n}}\n"
        "{{CreatureList|caption=Raid Creatures\n |Demon\n}}"
    ),
}


@pytest.fixture
def wiki_dir(tmp_path):
    root = tmp_path / "wikis"
    (root / "en/state").mkdir(parents=True)
    (root / "en/pages/ns0/0000").mkdir(parents=True)
    with open(root / "en/state/manifest.jsonl", "w", encoding="utf-8") as fh:
        for i, (title, content) in enumerate(PAGES.items(), 1):
            fh.write(json.dumps({"pageid": i, "ns": 0, "title": title}) + "\n")
            page = {"pageid": i, "title": title, "content": content}
            (root / f"en/pages/ns0/0000/{i}.json").write_text(json.dumps(page, ensure_ascii=False), encoding="utf-8")
    return root


@pytest.fixture
def client_dir(tmp_path):
    client = tmp_path / "client"
    for d in ("log", "minimap", "characterdata/42"):
        (client / d).mkdir(parents=True)
    (client / "log/client.log").write_text(
        '[ 2026-12-10 07:59:58,100 ] Request connection to gameserver  "x"  (unprotected:  "y" )  requested '
        '(Charakter "Joao Teste" )\n'
        '[ 2026-12-10 07:59:59,100 ] Connected to gameserver  "x" "Venebra"\n'
        "[ 2026-12-10 10:00:00,000 ] Disconnected from gameserver\n",
        encoding="utf-8",
    )
    (client / "characterdata/42/statusBarData.json").write_text('{"showAxeFighting": true}', encoding="utf-8")
    (client / "characterdata/42/wheelOfDestiny.json").write_text('{"presets": [{"exportString": "K1abc"}]}', encoding="utf-8")
    _touch(client / "characterdata/42/statusBarData.json", "2026-12-10T10:00:00")
    for name, at in (("33536_31744_7", "2026-12-10T08:30:00"), ("32000_32000_7", "2026-12-10T12:00:00")):
        f = client / f"minimap/Minimap_Color_{name}.png"
        f.write_bytes(b"")
        _touch(f, at)
    return client


def _touch(path, iso):
    at = datetime.fromisoformat(iso).timestamp()
    os.utime(path, (at, at))


def test_parse_export():
    s = hunt_parser.parse(EXPORT)
    assert (s.raw_xp, s.xp, s.loot, s.supplies, s.damage, s.healing) == (30000, 45000, 20000, 5000, 29000, 1000)
    assert s.kills == {"Mooh'Tah Warrior": 20, "Rat": 10}
    assert s.items["Mooh'tah Shell"] == 20
    assert s.hours == 1


@pytest.mark.parametrize("text", ["oi", EXPORT.split("Killed")[0]])
def test_parse_rejects_other_text(text):
    with pytest.raises(ValueError):
        hunt_parser.parse(text)


def test_client_clues(client_dir):
    s = hunt_parser.parse(EXPORT)
    c = client_clues.find_character(client_dir, s)
    assert (c.name, c.world, c.character_id, c.vocation, c.skills) == ("Joao Teste", "Venebra", "42", "knight", ["axe"])
    assert [(v.x, v.y, v.z) for v in client_clues.minimap_visits(client_dir, s)] == [(33536, 31744, 7)]


def test_drops_prefer_big_sample_and_fix_bad_totals(wiki_dir):
    drops = WikiFacts(wiki_dir).drops("Mooh'Tah Warrior")
    assert drops["Gold Coin"] == 50
    assert drops["Mooh'tah Shell"] == 0.5


def test_analysis(wiki_dir, client_dir):
    s = hunt_parser.parse(EXPORT)
    rec = HuntRecord(collected_at=s.end, session=s, minimap=client_clues.minimap_visits(client_dir, s))
    a = hunt_analysis.analyze(rec, WikiFacts(wiki_dir))
    assert a.base_xp == 20 * 1490 + 10 * 20
    assert a.npc_total == 1500 + 20 * 110 + 500
    assert [(i.name) for _, i, _ in a.market] == ["Trap Amulet"]
    assert [(x.npc, x.total) for x in a.sales] == [("Alaistar", 2200)]
    assert [i.name for _, i in a.left_behind] == ["Heavy Axe"]
    assert [i.name for _, i in a.delivery] == ["Mooh'tah Shell"]
    assert a.unknown_creatures == []
    assert "Jogou solo" in hunt_report.render(a)


def test_client_lowercase_export_gives_same_numbers(wiki_dir):
    head, items = EXPORT.split("Looted Items:")
    low = head.replace("Mooh&#39;Tah Warrior", "mooh'tah warrior").replace("x Rat", "x rat")
    low += "Looted Items:\n  1500x a gold coin\n  20x a mooh'tah shell\n  1x a trap amulet\n"
    reports = []
    for text in (EXPORT, low):
        s = hunt_parser.parse(text)
        reports.append(hunt_report.render(hunt_analysis.analyze(HuntRecord(collected_at=s.end, session=s), WikiFacts(wiki_dir))))
    assert reports[0] == reports[1]


def test_command_keeps_clues_after_client_overwrites_them(tmp_path, wiki_dir, client_dir, capsys):
    src = tmp_path / "sessao.txt"
    src.write_text(EXPORT, encoding="utf-8")
    out, records = tmp_path / "d.md", tmp_path / "records"
    argv = [str(src), "--out", str(out), "--client-dir", str(client_dir), "--wiki-dir", str(wiki_dir)]
    argv += ["--records-dir", str(records)]
    assert cmd_hunt_report(argv) == 0
    first = out.read_text(encoding="utf-8")
    assert "08:30" in first and "Joao Teste" in first
    _touch(client_dir / "minimap/Minimap_Color_33536_31744_7.png", "2026-12-11T08:30:00")
    (client_dir / "log/client.log").unlink()
    assert cmd_hunt_report(argv) == 0
    assert out.read_text(encoding="utf-8") == first
    assert len(list(records.glob("*.json"))) == 1


def test_command_reports_bad_input(tmp_path, wiki_dir, capsys):
    src = tmp_path / "x.txt"
    src.write_text("nada", encoding="utf-8")
    assert cmd_hunt_report([str(src), "--wiki-dir", str(wiki_dir), "--stdout"]) == 1
    assert "Hunt Analyzer" in capsys.readouterr().err
