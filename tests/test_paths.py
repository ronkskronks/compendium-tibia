from pathlib import Path

from compendium_tibia.core import paths


def test_client_dir_per_system(monkeypatch, tmp_path):
    monkeypatch.delenv("COMPENDIUM_TIBIA_CLIENT_DIR", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    monkeypatch.setattr(paths.sys, "platform", "win32")
    assert paths.tibia_client_dir() == tmp_path / "Local" / "Tibia" / "packages" / "Tibia"
    monkeypatch.setattr(paths.sys, "platform", "linux")
    assert paths.tibia_client_dir() == tmp_path / "share" / "CipSoft GmbH" / "Tibia" / "packages" / "Tibia"


def test_client_dir_override(monkeypatch):
    monkeypatch.setenv("COMPENDIUM_TIBIA_CLIENT_DIR", "other")
    assert paths.tibia_client_dir() == Path("other")
