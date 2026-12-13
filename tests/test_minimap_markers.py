import pytest

from compendium_tibia.modules.m2_geospatial_engine import minimap_markers as mm

GAME = [
    {"x": 33233, "y": 32704, "z": 7, "icon": "!", "description": "Tarpit", "created": 0},
    {"x": 32368, "y": 32198, "z": 7, "icon": "cross", "description": "Templo", "created": 1796629981368},
]


def test_roundtrip_keeps_bytes_and_order():
    buf = mm.encode(GAME)
    assert mm.parse(buf) == GAME
    assert mm.encode(mm.parse(buf)) == buf


def test_matches_tibia_maps_script_bytes():
    m = {"x": 32368, "y": 32198, "z": 7, "icon": "flag", "description": "ab", "created": 0}
    expected = bytes.fromhex("0a140a0a08f0fc0110c6fb01180710091a0261622000")
    assert mm.encode([m]) == expected


def test_merge_keeps_game_markers_and_replaces_same_sqm():
    new = [{"x": 33233, "y": 32704, "z": 7, "icon": "skull", "description": "nova", "source": "x"}]
    merged = mm.merge(GAME, new)
    assert [m["description"] for m in merged] == ["Templo", "nova"]
    assert "source" not in merged[-1]


def test_rejects_long_description_and_unknown_icon():
    with pytest.raises(ValueError):
        mm.encode([GAME[0] | {"description": "x" * 101}])
    with pytest.raises(ValueError):
        mm.encode([GAME[0] | {"icon": "banana"}])


def test_export_backs_up_and_writes(tmp_path):
    target = tmp_path / "minimap" / "minimapmarkers.bin"
    target.parent.mkdir()
    target.write_bytes(mm.encode(GAME))
    new = [{"x": 1, "y": 2, "z": 7, "icon": "flag", "description": "spot"}]
    r = mm.export_to_client(new, target=target, backup_dir=tmp_path / "bk", check_client=False)
    assert (r["before"], r["after"]) == (2, 3)
    assert (tmp_path / "bk").exists() and mm.parse(open(r["backup"], "rb").read()) == GAME
    assert mm.parse(target.read_bytes())[-1]["description"] == "spot"
    assert not list(target.parent.glob("*.compendium-tmp"))
    r = mm.export_to_client(new, target=target, mode="replace", backup_dir=tmp_path / "bk", check_client=False)
    assert r["after"] == 1


def test_export_refuses_with_client_open(tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "client_processes", lambda: [(123, "client")])
    target = tmp_path / "minimapmarkers.bin"
    with pytest.raises(RuntimeError):
        mm.export_to_client([], target=target)
    assert not target.exists()


def test_invalid_marker_aborts_before_touching_file(tmp_path):
    target = tmp_path / "minimapmarkers.bin"
    target.write_bytes(mm.encode(GAME))
    before = target.read_bytes()
    with pytest.raises(ValueError):
        mm.export_to_client(
            [{"x": 1, "y": 2, "z": 7, "icon": "banana", "description": "x"}],
            target=target, backup_dir=tmp_path / "bk", check_client=False,
        )
    assert target.read_bytes() == before and not (tmp_path / "bk").exists()


def test_client_status_tracks_last_export(tmp_path):
    import json

    sets = tmp_path / "sets"
    sets.mkdir()
    target = tmp_path / "minimapmarkers.bin"
    target.write_bytes(mm.encode(GAME))
    spot = [{"x": 1, "y": 2, "z": 7, "icon": "flag", "description": "spot"}]
    (sets / "rr.json").write_text(json.dumps(spot), encoding="utf-8")
    assert mm.client_status(sets, target) is None

    r = mm.export_to_client(spot, target=target, backup_dir=tmp_path / "bk", check_client=False)
    mm.record_export(sets, "rr", spot, r)
    st = mm.client_status(sets, target)
    assert st["set"] == "rr" and st["mode"] == "merge" and not st["changed"]

    (sets / "rr.json").write_text(json.dumps(spot + [spot[0] | {"x": 5}]), encoding="utf-8")
    assert mm.client_status(sets, target)["changed"]

    target.write_bytes(mm.encode(GAME))
    assert mm.client_status(sets, target) is None


def _powershell(monkeypatch, stdout="", returncode=0):
    monkeypatch.setattr(mm.sys, "platform", "win32")
    monkeypatch.setattr(
        mm.subprocess, "run", lambda cmd, **kw: mm.subprocess.CompletedProcess(cmd, returncode, stdout, "")
    )


def test_windows_client_processes(monkeypatch):
    _powershell(
        monkeypatch,
        "12|C:\\Users\\x\\AppData\\Local\\Tibia\\packages\\Tibia\\bin\\client.exe\n34|C:\\Other\\client.exe\n56|\n",
    )
    assert [pid for pid, _ in mm.client_processes()] == [12, 56]


def test_windows_export_refuses_when_check_fails(tmp_path, monkeypatch):
    _powershell(monkeypatch, returncode=1)
    target = tmp_path / "minimapmarkers.bin"
    with pytest.raises(RuntimeError):
        mm.export_to_client([], target=target)
    assert not target.exists()


def test_windows_export_skips_folder_fsync(tmp_path, monkeypatch):
    _powershell(monkeypatch)
    monkeypatch.setattr(mm.os, "open", None)
    target = tmp_path / "minimapmarkers.bin"
    spot = [{"x": 1, "y": 2, "z": 7, "icon": "flag", "description": "spot"}]
    assert mm.export_to_client(spot, target=target, backup_dir=tmp_path / "bk")["after"] == 1
