import os
import sys

COMMANDS = {
    "wiki-collect": "coleta bruta das wikis BR/EN (resumível)",
    "wiki-verify": "confere completude da coleta bruta das wikis",
    "wiki-import-xml": "importa um dump XML (.xml ou .xml.zst) para a camada raw",
    "map-locate": "acha coordenadas de uma página nas wikis locais (EN e BR)",
    "map-marker": "gera marcação TibiaMaps a partir de uma página da wiki (--add grava)",
    "map-serve": "serve o tibia-map local com as nossas marcações mescladas",
    "map-export": "grava um conjunto no minimapa do cliente Tibia (Tibia fechado; faz backup)",
    "map-respawns": "gera os respawns e ícones das criaturas (painel de tiers do mapa)",
    "hunt-report": "gera o dossiê de uma sessão do Hunt Analyzer (área de transferência ou arquivo)",
}


def _setup_output() -> None:
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is None:
            setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        elif sys.platform == "win32" and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    _setup_output()
    argv = sys.argv[1:]
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in COMMANDS:
        print("uso: compendium-tibia <comando> [opções]\n")
        for name, desc in COMMANDS.items():
            print(f"  {name:<14} {desc}")
        raise SystemExit(0 if not argv or argv[0] in ("-h", "--help") else 2)

    cmd, rest = argv[0], argv[1:]
    if cmd.startswith("map-"):
        from compendium_tibia.modules.m2_geospatial_engine.cli import COMMANDS as MAP_COMMANDS

        raise SystemExit(MAP_COMMANDS[cmd](rest))

    if cmd == "hunt-report":
        from compendium_tibia.modules.m3_personal_telemetry.cli import cmd_hunt_report

        raise SystemExit(cmd_hunt_report(rest))

    from compendium_tibia.modules.m1_knowledge_base import wiki_collector

    if cmd == "wiki-import-xml":
        from compendium_tibia.modules.m1_knowledge_base import xml_import

        raise SystemExit(xml_import.run(rest))
    raise SystemExit(wiki_collector.run(rest, verify_only=(cmd == "wiki-verify")))
