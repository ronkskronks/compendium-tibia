from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[1]
MAPS = {
    False: (8765, "tibia-map", "maps"),
    True: (8766, "tibia-map-dev", "markers-dev"),
}


def is_up(base: str) -> bool:
    try:
        with urllib.request.urlopen(f"{base}/compendium/sets", timeout=2) as resp:
            return resp.status == 200
    except (urllib.error.URLError, OSError):
        return False


def start(port: int, app: str, sets: str, log: Path) -> None:
    cmd = [
        sys.executable, "-m", "compendium_tibia", "map-serve",
        "--port", str(port),
        "--dist", str(PROJECT / "apps" / app / "dist"),
        "--sets-dir", str(PROJECT / "data" / "geospatial" / sets),
        "--editable",
    ]
    if sys.platform == "win32":
        detach = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
    else:
        detach = {"start_new_session": True}
    with open(log, "w", encoding="utf-8") as fh:
        subprocess.Popen(
            cmd, cwd=PROJECT, stdin=subprocess.DEVNULL, stdout=fh, stderr=subprocess.STDOUT,
            env={**os.environ, "PYTHONUNBUFFERED": "1"}, **detach,
        )


def main() -> int:
    p = argparse.ArgumentParser(prog="mymap")
    p.add_argument("position", nargs="?", help="x,y,z[:zoom]")
    p.add_argument("--dev", action="store_true", help="versão de testes (porta 8766)")
    p.add_argument("--no-browser", action="store_true")
    args = p.parse_args()

    port, app, sets = MAPS[args.dev]
    base = f"http://localhost:{port}"
    if not is_up(base):
        if not (PROJECT / "apps" / app / "dist" / "index.html").exists():
            print(f"falta compilar o app: cd apps/{app}, npm ci, npm run build", file=sys.stderr)
            return 1
        log = Path(tempfile.gettempdir()) / f"compendium-{app}.log"
        start(port, app, sets, log)
        deadline = time.monotonic() + 30
        while not is_up(base):
            if time.monotonic() > deadline:
                print(f"o servidor não subiu; veja {log}", file=sys.stderr)
                return 1
            time.sleep(0.2)
    url = f"{base}/" + (f"#{args.position}" if args.position else "")
    print(url)
    if not args.no_browser:
        webbrowser.open(url)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
