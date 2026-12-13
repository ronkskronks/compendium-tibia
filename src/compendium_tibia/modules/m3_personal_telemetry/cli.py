from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

from compendium_tibia.schemas.hunt import HuntRecord

from . import client_clues, hunt_analysis, hunt_parser, hunt_report
from .wiki_facts import WIKIS_DIR, WikiFacts

RECORDS_DIR = Path("data/telemetry/hunts")
DOSSIERS_DIR = Path("dossies")


def read_clipboard() -> str:
    if sys.platform == "win32":
        script = "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Get-Clipboard -Raw"
        done = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True, encoding="utf-8", errors="replace", timeout=30,
        )
        if done.returncode == 0 and done.stdout.strip():
            return done.stdout
        raise ValueError("área de transferência vazia; passe um arquivo ou use '-' para stdin")
    for cmd in (["xclip", "-o", "-selection", "clipboard"], ["wl-paste", "--no-newline"]):
        if shutil.which(cmd[0]):
            done = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
            if done.returncode == 0 and done.stdout.strip():
                return done.stdout
    raise ValueError("área de transferência vazia ou sem xclip/wl-paste; passe um arquivo ou use '-' para stdin")


def record_stem(record: HuntRecord) -> str:
    name = record.character.name if record.character else "desconhecido"
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return f"hunt-{record.session.start:%Y-%m-%d-%H%M}-{re.sub(r'[^a-z0-9]+', '-', plain).strip('-')}"


def build_record(text: str, client: Path, records: Path) -> HuntRecord:
    session = hunt_parser.parse(text)
    record = HuntRecord(
        collected_at=datetime.now().replace(microsecond=0),
        session=session,
        character=client_clues.find_character(client, session),
        minimap=client_clues.minimap_visits(client, session),
    )
    for path in records.glob(f"hunt-{session.start:%Y-%m-%d-%H%M}-*.json"):
        old = HuntRecord.model_validate_json(path.read_text(encoding="utf-8"))
        if old.session.start != session.start:
            continue
        known = {(v.x, v.y, v.z) for v in old.minimap}
        fresh = [v for v in record.minimap if (v.x, v.y, v.z) not in known]
        record.minimap = sorted([*old.minimap, *fresh], key=lambda v: (v.at, v.x, v.y, v.z))
        record.character = old.character or record.character
    return record


def cmd_hunt_report(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="compendium-tibia hunt-report")
    p.add_argument(
        "source",
        nargs="?",
        help="arquivo com o texto do Hunt Analyzer, '-' para stdin, ou um .json já guardado; "
        "sem nada, lê a área de transferência",
    )
    p.add_argument("--out", type=Path, help=f"arquivo de saída (padrão: {DOSSIERS_DIR}/<sessão>.md)")
    p.add_argument("--stdout", action="store_true", help="só mostra o dossiê, não grava nada")
    p.add_argument("--client-dir", type=Path, default=client_clues.CLIENT_DIR)
    p.add_argument("--wiki-dir", type=Path, default=WIKIS_DIR)
    p.add_argument("--records-dir", type=Path, default=RECORDS_DIR)
    args = p.parse_args(argv)
    try:
        if args.source and args.source.endswith(".json"):
            record = HuntRecord.model_validate_json(Path(args.source).read_text(encoding="utf-8"))
        else:
            if args.source == "-":
                text = sys.stdin.read()
            else:
                text = Path(args.source).read_text(encoding="utf-8") if args.source else read_clipboard()
            record = build_record(text, args.client_dir, args.records_dir)
        report = hunt_report.render(hunt_analysis.analyze(record, WikiFacts(args.wiki_dir)))
    except (OSError, ValueError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    if args.stdout:
        print(report, end="")
        return 0
    stem = record_stem(record)
    saved = args.records_dir / f"{stem}.json"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_text(record.model_dump_json(indent=2) + "\n", encoding="utf-8")
    out = args.out or DOSSIERS_DIR / f"{stem}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(f"dossiê: {out}\ndados:  {saved}")
    return 0
