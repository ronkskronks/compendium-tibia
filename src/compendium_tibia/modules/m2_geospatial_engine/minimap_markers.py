# Marker encoding ported from tibia-maps-script (MIT), see LICENSE-tibia-maps-script.txt.
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from compendium_tibia.core.paths import tibia_client_dir

ICONS_BY_ID = {
    0x00: "checkmark", 0x01: "?", 0x02: "!", 0x03: "star", 0x04: "crossmark",
    0x05: "cross", 0x06: "mouth", 0x07: "spear", 0x08: "sword", 0x09: "flag",
    0x0A: "lock", 0x0B: "bag", 0x0C: "skull", 0x0D: "$", 0x0E: "red up",
    0x0F: "red down", 0x10: "red right", 0x11: "red left", 0x12: "up", 0x13: "down",
    0x14: "0", 0x15: "1", 0x16: "2", 0x17: "3", 0x18: "4", 0x19: "5", 0x1A: "6",
    0x1B: "7", 0x1C: "8", 0x1D: "9", 0x1E: "eye", 0x1F: "chest", 0x20: "key",
    0x21: "potion", 0x22: "scroll", 0x23: "book", 0x24: "bone", 0x25: "mushroom",
    0x26: "leaf", 0x27: "campfire",
}
ICONS_BY_NAME = {v: k for k, v in ICONS_BY_ID.items()}
MAX_DESCRIPTION_BYTES = 100

CLIENT_DIR = tibia_client_dir()
CLIENT_MARKERS = CLIENT_DIR / "minimap" / "minimapmarkers.bin"
BACKUP_DIR = Path(__file__).resolve().parents[4] / "data" / "raw" / "minimap-backups"


def _varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_varint(buf: bytes, i: int) -> tuple[int, int]:
    shift = result = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, i
        shift += 7


def _fields(buf: bytes):
    i = 0
    while i < len(buf):
        key, i = _read_varint(buf, i)
        field, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _read_varint(buf, i)
        elif wire == 2:
            size, i = _read_varint(buf, i)
            value = buf[i : i + size]
            if len(value) != size:
                raise ValueError("truncated block")
            i += size
        else:
            raise ValueError(f"unsupported protobuf type: {wire}")
        yield field, wire, value


def parse(buf: bytes) -> list[dict]:
    markers = []
    for field, wire, block in _fields(buf):
        if field != 1 or wire != 2:
            raise ValueError(f"expected a marker (field 1), found field {field}")
        m = {"x": None, "y": None, "z": None, "icon": None, "description": "", "created": 0}
        for f, w, v in _fields(block):
            if f == 1 and w == 2:
                coords = {cf: cv for cf, _, cv in _fields(v)}
                m["x"], m["y"], m["z"] = coords.get(1), coords.get(2), coords.get(3, 0)
            elif f == 2 and w == 0:
                if v not in ICONS_BY_ID:
                    raise ValueError(f"unknown icon: 0x{v:02x}")
                m["icon"] = ICONS_BY_ID[v]
            elif f == 3 and w == 2:
                m["description"] = v.decode("utf-8")
            elif f == 4 and w == 0:
                m["created"] = v
        if None in (m["x"], m["y"], m["icon"]):
            raise ValueError(f"incomplete marker: {m}")
        markers.append(m)
    return markers


def _encode_one(m: dict) -> bytes:
    desc = (m.get("description") or "").encode("utf-8")
    if len(desc) > MAX_DESCRIPTION_BYTES:
        raise ValueError(f"description longer than {MAX_DESCRIPTION_BYTES} bytes: {m['description']!r}")
    if m["icon"] not in ICONS_BY_NAME:
        raise ValueError(f"icon not available in the client: {m['icon']!r}")
    coords = b"\x08" + _varint(m["x"]) + b"\x10" + _varint(m["y"]) + b"\x18" + _varint(m["z"])
    body = (
        b"\x0a" + _varint(len(coords)) + coords
        + b"\x10" + _varint(ICONS_BY_NAME[m["icon"]])
        + b"\x1a" + _varint(len(desc)) + desc
        + b"\x20" + _varint(int(m.get("created") or 0))
    )
    return b"\x0a" + _varint(len(body)) + body


def sort_key(m: dict) -> tuple[int, int, int]:
    return (m["z"], m["x"], m["y"])


def encode(markers: list[dict]) -> bytes:
    return b"".join(_encode_one(m) for m in markers)


def merge(existing: list[dict], new: list[dict]) -> list[dict]:
    taken = {(m["x"], m["y"], m["z"]) for m in new}
    slim = [
        {k: m[k] for k in ("x", "y", "z", "icon", "description")} | {"created": 0}
        for m in sorted(new, key=sort_key)
    ]
    return [m for m in existing if (m["x"], m["y"], m["z"]) not in taken] + slim


def _windows_client_processes() -> list[tuple[int, str]]:
    script = (
        "Get-Process -Name client,Tibia -ErrorAction SilentlyContinue | "
        "ForEach-Object { \"$($_.Id)|$($_.Path)\" }; exit 0"
    )
    try:
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, encoding="utf-8", errors="replace", timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise RuntimeError(f"could not check whether Tibia is running: {exc}") from exc
    if done.returncode != 0:
        raise RuntimeError("could not check whether Tibia is running")
    found = []
    for line in done.stdout.splitlines():
        pid, _, path = line.strip().partition("|")
        if pid.isdigit() and (not path or "tibia" in path.lower()):
            found.append((int(pid), path))
    return found


def client_processes() -> list[tuple[int, str]]:
    if sys.platform == "win32":
        return _windows_client_processes()
    found = []
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            cmd = (d / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").strip()
        except OSError:
            continue
        if not cmd:
            continue
        exe = cmd.split(" ")[0]
        if "CipSoft GmbH/Tibia" in cmd or exe.endswith("/tibia.x64/Tibia") or Path(exe).name == "Tibia":
            found.append((int(d.name), cmd))
    return found


def export_to_client(
    markers: list[dict],
    target: Path = CLIENT_MARKERS,
    mode: str = "merge",
    backup_dir: Path = BACKUP_DIR,
    check_client: bool = True,
) -> dict:
    if mode not in ("merge", "replace"):
        raise ValueError("mode must be merge or replace")
    if check_client and (procs := client_processes()):
        pids = ", ".join(str(p) for p, _ in procs)
        raise RuntimeError(f"Tibia is running (pid {pids}); close the client and try again")
    if not target.parent.is_dir():
        raise FileNotFoundError(f"minimap folder not found: {target.parent}")

    for m in markers:
        _encode_one(m)

    existing = parse(target.read_bytes()) if target.exists() else []
    final = merge(existing if mode == "merge" else [], markers)
    data = encode(final)

    backup = None
    if target.exists():
        backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = backup_dir / f"minimapmarkers-{stamp}.bin"
        shutil.copy2(target, backup)

    tmp = target.with_name(target.name + ".compendium-tmp")
    with open(tmp, "wb") as fh:
        fh.write(data)
        fh.flush()
        os.fsync(fh.fileno())
    if parse(tmp.read_bytes()) != final:
        tmp.unlink()
        raise RuntimeError("the generated file failed verification; nothing was changed")
    os.replace(tmp, target)
    if sys.platform != "win32":
        dir_fd = os.open(target.parent, os.O_RDONLY)
        try:
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)
    return {
        "target": str(target), "backup": str(backup) if backup else None, "mode": mode,
        "before": len(existing), "sent": len(markers), "after": len(final),
    }


def restore(backup: Path, target: Path = CLIENT_MARKERS, check_client: bool = True) -> None:
    if check_client and client_processes():
        raise RuntimeError("Tibia is running; close the client and try again")
    parse(backup.read_bytes())
    tmp = target.with_name(target.name + ".compendium-tmp")
    shutil.copyfile(backup, tmp)
    os.replace(tmp, target)


CLIENT_STATE_FILE = ".cliente-tibia.json"


def _keys(markers: list[dict]) -> list[list]:
    return sorted([m["x"], m["y"], m["z"], m["icon"], m.get("description") or ""] for m in markers)


def record_export(sets_dir: Path, name: str, markers: list[dict], result: dict) -> None:
    state = {
        "set": name,
        "mode": result["mode"],
        "exported_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "markers": _keys(markers),
    }
    path = sets_dir / CLIENT_STATE_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def rename_in_state(sets_dir: Path, old: str, new: str) -> None:
    path = sets_dir / CLIENT_STATE_FILE
    if not path.exists():
        return
    state = json.loads(path.read_text(encoding="utf-8"))
    if state.get("set") == old:
        state["set"] = new
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)


def client_status(sets_dir: Path, target: Path | None = None) -> dict | None:
    target = target or CLIENT_MARKERS
    path = sets_dir / CLIENT_STATE_FILE
    if not path.exists() or not target.exists():
        return None
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        in_client = {tuple(k) for k in _keys(parse(target.read_bytes()))}
    except (OSError, ValueError):
        return None
    if not all(tuple(k) in in_client for k in state["markers"]):
        return None
    current = sets_dir / f"{state['set']}.json"
    changed = (
        not current.exists()
        or _keys(json.loads(current.read_text(encoding="utf-8"))) != state["markers"]
    )
    return {"set": state["set"], "mode": state["mode"], "exported_at": state["exported_at"], "changed": changed}
