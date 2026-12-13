from __future__ import annotations

import argparse
import functools
import json
import sys
import threading
import urllib.parse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from . import markers as mk
from . import minimap_markers as mm
from .wiki_locations import extract_coords, load_page, search_titles

WIKI_NAME = {"en": "tibiawiki_en", "br": "tibiawiki_br"}


class MapServer(ThreadingHTTPServer):
    allow_reuse_address = sys.platform != "win32"


def _locate(wiki: str, title: str) -> tuple[dict | None, list]:
    page = load_page(wiki, title)
    return page, (extract_coords(page.get("content") or "") if page else [])


def cmd_locate(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="compendium-tibia map-locate")
    p.add_argument("title")
    args = p.parse_args(argv)
    found = False
    for wiki in ("en", "br"):
        page, coords = _locate(wiki, args.title)
        if not page:
            sugg = search_titles(wiki, args.title, limit=8)
            print(f"[{wiki}] página não encontrada" + (f"; parecidas: {sugg}" if sugg else ""))
            continue
        print(f"[{wiki}] {page['title']} (pageid {page['pageid']}, rev {page.get('rev_timestamp')})")
        for i, c in enumerate(coords):
            found = True
            label = f"  ({c.label})" if c.label else ""
            print(f"  [{i}] {c.x},{c.y},{c.z}  zoom={c.zoom}  {c.kind}: {c.raw}{label}")
        if not coords:
            print("  sem coordenadas no wikitext")
    if mk.OFFICIAL_CACHE.exists() and found:
        official = mk.official_markers()
        for wiki in ("en", "br"):
            for c in _locate(wiki, args.title)[1]:
                for m in mk.nearby(official, c.x, c.y, c.z):
                    print(f"  oficial perto de [{wiki}] {c.x},{c.y},{c.z}: {json.dumps(m, ensure_ascii=False)}")
    return 0 if found else 1


def cmd_marker(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="compendium-tibia map-marker")
    p.add_argument("title", nargs="?", help="título da página na wiki (ou use --at)")
    p.add_argument(
        "--at",
        help="posição manual: x,y,z ou a URL/hash copiada do mapa (ex.: ...#33233,32704,7:2)",
    )
    p.add_argument("--wiki", choices=["en", "br"], default="br")
    p.add_argument("--pick", type=int, default=0, help="índice da coordenada (ver map-locate)")
    p.add_argument("--icon", default="!", help=f"um de: {', '.join(sorted(mk.ICONS))}")
    p.add_argument("--desc", help="descrição/tooltip (padrão: título da página)")
    p.add_argument("--add", action="store_true", help=f"grava no pacote {mk.PACK_PATH}")
    p.add_argument("--base", default="http://localhost:8765/", help="URL base do app")
    args = p.parse_args(argv)
    if not args.title and not args.at:
        p.error("informe o título de uma página ou --at x,y,z")

    official = mk.official_markers() if mk.OFFICIAL_CACHE.exists() else []
    if args.at:
        try:
            c = mk.parse_position(args.at)
        except ValueError as exc:
            p.error(str(exc))
        if not args.desc:
            p.error("com --at, informe --desc")
        agree = mk.nearby(official, c.x, c.y, c.z, radius=1)
        marker = mk.make_marker(c.x, c.y, c.z, args.icon, args.desc, source="manual", status="observed")
    else:
        page, coords = _locate(args.wiki, args.title)
        if not page or not coords:
            print(f"sem coordenadas para {args.title!r} na wiki {args.wiki}; rode map-locate")
            return 1
        c = coords[args.pick]
        agree = mk.nearby(official, c.x, c.y, c.z, radius=1)
        marker = mk.make_marker(
            c.x, c.y, c.z, args.icon, args.desc or page["title"],
            source=f"{WIKI_NAME[args.wiki]}:{page['title']}@{page.get('revid')} ({c.kind}: {' '.join(c.raw.split())})",
            status="confirmed" if agree else "observed",
        )
    print(json.dumps(marker, indent=2, ensure_ascii=False))
    for m in agree:
        print(f"confere com marcação oficial: {json.dumps(m, ensure_ascii=False)}")
    print("\nposição no app:      ", args.base + mk.map_hash(c.x, c.y, c.z, c.zoom))
    print("só esta marcação:    ", mk.inline_url([marker], args.base, c.x, c.y, c.z, c.zoom))
    print("pacote (map-serve):  ", f"{args.base}?markersUrl=/compendium/markers.json{mk.map_hash(c.x, c.y, c.z, c.zoom)}")
    if args.add:
        pack, replaced = mk.upsert(mk.load_pack(), marker)
        mk.save_pack(pack)
        print(f"\n{'atualizada' if replaced else 'adicionada'} em {mk.PACK_PATH} ({len(pack)} marcações)")
    return 0


def cmd_serve(argv: list[str]) -> int:
    p = argparse.ArgumentParser(prog="compendium-tibia map-serve")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--dist", type=Path, default=mk.TIBIA_MAP_DIST, help="build do tibia-map (só leitura)")
    p.add_argument("--pack", type=Path, default=mk.PACK_PATH, help="pacote de marcações nosso")
    p.add_argument(
        "--sets-dir", type=Path,
        help="modo -dev: conjuntos de marcações por contexto nesta pasta (um .json cada)",
    )
    p.add_argument(
        "--editable", action="store_true",
        help="aceita criar/apagar marcações pelo app (POST /compendium/markers[/delete])",
    )
    p.add_argument("--no-official", action="store_true", help="servir só as nossas marcações")
    p.add_argument("--refresh-official", action="store_true", help="baixar de novo o markers.json oficial")
    args = p.parse_args(argv)

    lock = threading.Lock()
    pack_path = args.pack.resolve()
    sets_dir = args.sets_dir.resolve() if args.sets_dir else None
    bases: dict[str, list[dict]] = {"none": []}
    if not args.no_official:
        for name, (url, cache) in mk.BASE_LAYERS.items():
            if name == "markers" or sets_dir:
                bases[name] = mk.official_markers(args.refresh_official, cache, url)
    if sets_dir and not mk.list_sets(sets_dir):
        mk.save_pack(mk.load_pack(pack_path), mk.set_path(sets_dir, "padrao"))

    class Handler(SimpleHTTPRequestHandler):
        _static = False
        extensions_map = {
            **SimpleHTTPRequestHandler.extensions_map,
            ".js": "text/javascript",
            ".css": "text/css",
            ".json": "application/json",
            ".png": "image/png",
            ".html": "text/html",
        }

        def send_head(self):
            self._static = True
            return super().send_head()

        def end_headers(self) -> None:
            if self._static:
                self.send_header("Cache-Control", "no-cache")
                self._static = False
            super().end_headers()

        def log_request(self, code="-", size="-") -> None:
            if not str(getattr(code, "value", code)).startswith(("2", "3")):
                super().log_request(code, size)

        def _json(self, status: int, payload) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _query(self) -> dict[str, str]:
            q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            return {k: v[0] for k, v in q.items()}

        def _pack_for(self, q: dict[str, str]) -> Path:
            if sets_dir:
                return mk.set_path(sets_dir, q.get("set", ""))
            return pack_path

        def do_GET(self):
            route = self.path.split("?")[0]
            q = self._query()
            try:
                if route == "/compendium/markers.json":
                    base = bases.get(q.get("base", "markers"))
                    if base is None:
                        return self._json(400, {"error": "invalid base map"})
                    if sets_dir and not q.get("set"):
                        return self._json(200, base)
                    return self._json(200, mk.merge(base, mk.load_pack(self._pack_for(q))))
                if route == "/compendium/sets" and sets_dir:
                    return self._json(200, {
                        "sets": mk.list_sets(sets_dir),
                        "bases": sorted(bases),
                        "client": mm.client_status(sets_dir),
                    })
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})
            super().do_GET()

        def do_POST(self):
            route = self.path.split("?")[0]
            routes = {"/compendium/markers", "/compendium/markers/delete"}
            if sets_dir:
                routes |= {
                    "/compendium/sets/save", "/compendium/sets/new", "/compendium/sets/export",
                    "/compendium/sets/rename", "/compendium/sets/delete",
                }
            if not args.editable or route not in routes:
                return self.send_error(405)
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            if origin and origin != f"http://{host}":
                return self._json(403, {"error": "origin not allowed"})
            if not (self.headers.get("Content-Type") or "").startswith("application/json"):
                return self._json(415, {"error": "use application/json"})
            try:
                length = int(self.headers.get("Content-Length") or 0)
                data = json.loads(self.rfile.read(min(length, 65536)) or b"{}")
                target = self._pack_for(self._query())
            except ValueError as exc:
                return self._json(400, {"error": str(exc)})

            if route == "/compendium/sets/export":
                mode = "replace" if data.get("mode") == "replace" else "merge"
                try:
                    with lock:
                        markers = mk.load_pack(target)
                        r = mm.export_to_client(markers, mode=mode)
                        mm.record_export(sets_dir, target.stem, markers, r)
                except RuntimeError as exc:
                    return self._json(409, {"error": str(exc)})
                except (ValueError, FileNotFoundError) as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, r)

            if route == "/compendium/sets/rename":
                try:
                    with lock:
                        dest = mk.rename_set(sets_dir, target.stem, str(data.get("name", "")).strip())
                        mm.rename_in_state(sets_dir, target.stem, dest.stem)
                except FileExistsError as exc:
                    return self._json(409, {"error": str(exc)})
                except (ValueError, FileNotFoundError) as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"name": dest.stem, "sets": mk.list_sets(sets_dir)})

            if route == "/compendium/sets/delete":
                try:
                    with lock:
                        trashed = mk.delete_set(sets_dir, target.stem)
                except (ValueError, FileNotFoundError) as exc:
                    return self._json(400, {"error": str(exc)})
                return self._json(200, {"trash": str(trashed), "sets": mk.list_sets(sets_dir)})

            if route == "/compendium/sets/new":
                try:
                    dest = mk.set_path(sets_dir, str(data.get("name", "")).strip())
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                with lock:
                    if dest.exists():
                        return self._json(409, {"error": "a map with that name already exists"})
                    mk.save_pack([], dest)
                return self._json(201, {"name": dest.stem, "sets": mk.list_sets(sets_dir)})

            if route == "/compendium/sets/save":
                try:
                    dest = mk.set_path(sets_dir, str(data.get("name", "")).strip())
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                if dest.exists() and not data.get("overwrite"):
                    return self._json(409, {"error": "a map with that name already exists"})
                with lock:
                    mk.save_pack(mk.load_pack(target), dest)
                return self._json(201, {"name": dest.stem, "sets": mk.list_sets(sets_dir)})

            try:
                x, y, z = int(data["x"]), int(data["y"]), int(data["z"])
                description = str(data.get("description", "")).strip()[:500]
            except (ValueError, KeyError, TypeError):
                return self._json(400, {"error": "invalid JSON: x, y and z are required"})
            with lock:
                pack = mk.load_pack(target)
                if route.endswith("/delete"):
                    key = (x, y, z, description)
                    kept = [m for m in pack if (m["x"], m["y"], m["z"], m["description"]) != key]
                    if len(kept) == len(pack):
                        return self._json(404, {"error": "marker not found"})
                    mk.save_pack(kept, target)
                    return self._json(200, {"deleted": len(pack) - len(kept)})
                if not description:
                    return self._json(400, {"error": "empty description"})
                try:
                    marker = mk.make_marker(
                        x, y, z, str(data.get("icon", "")), description,
                        source="tibia-map-ui", status="observed",
                    )
                except ValueError as exc:
                    return self._json(400, {"error": str(exc)})
                pack, _ = mk.upsert(pack, marker)
                mk.save_pack(pack, target)
            return self._json(201, marker)

        def do_PUT(self):
            self.send_error(405)

        do_DELETE = do_PUT

    handler = functools.partial(Handler, directory=str(args.dist))
    server = MapServer(("127.0.0.1", args.port), handler)
    print(f"tibia-map em http://localhost:{args.port}/ (arquivos de {args.dist}, só leitura)")
    where = f"conjuntos em {sets_dir}" if sets_dir else f"marcações: {pack_path}"
    print(where + (" (editável pelo app)" if args.editable else ""))
    if not sets_dir:
        print(f"com nossas marcações: http://localhost:{args.port}/?markersUrl=/compendium/markers.json")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_export(argv: list[str]) -> int:
    p = argparse.ArgumentParser(
        prog="compendium-tibia map-export",
        description="Grava um conjunto de marcações no minimapa do cliente Tibia (com o Tibia FECHADO).",
    )
    p.add_argument("set", nargs="?", help="nome do conjunto em data/geospatial/markers-dev")
    p.add_argument("--sets-dir", type=Path, default=mk.DEV_SETS_DIR)
    p.add_argument("--replace", action="store_true", help="apaga as marcações do jogo e deixa só as do conjunto")
    p.add_argument("--dry-run", action="store_true", help="só mostra o que faria")
    p.add_argument("--restore", type=Path, help="restaura um backup .bin")
    p.add_argument("--list-backups", action="store_true")
    args = p.parse_args(argv)

    if args.list_backups:
        for b in sorted(mm.BACKUP_DIR.glob("*.bin")):
            print(b)
        return 0
    try:
        if args.restore:
            mm.restore(args.restore)
            print(f"restaurado {args.restore} -> {mm.CLIENT_MARKERS}")
            return 0
        if not args.set:
            p.error("informe o conjunto (ou --restore / --list-backups)")
        markers = mk.load_pack(mk.set_path(args.sets_dir, args.set))
        if args.dry_run:
            existing = mm.parse(mm.CLIENT_MARKERS.read_bytes()) if mm.CLIENT_MARKERS.exists() else []
            final = mm.merge([] if args.replace else existing, markers)
            print(f"no jogo hoje: {len(existing)}; do conjunto: {len(markers)}; ficaria: {len(final)}")
            if procs := mm.client_processes():
                print(f"ATENÇÃO: Tibia aberto (pid {procs[0][0]}); a exportação real seria recusada")
            return 0
        r = mm.export_to_client(markers, mode="replace" if args.replace else "merge")
        mm.record_export(args.sets_dir, args.set, markers, r)
    except (RuntimeError, ValueError, FileNotFoundError) as exc:
        print(f"erro: {exc}")
        return 1
    print(f"ok: {r['sent']} marcações do conjunto; no jogo agora {r['after']} (antes {r['before']})")
    print(f"backup: {r['backup']}")
    return 0


def cmd_respawns(argv: list[str]) -> int:
    from collections import Counter

    from compendium_tibia.modules.m1_knowledge_base import client_assets

    from . import respawns

    p = argparse.ArgumentParser(
        prog="compendium-tibia map-respawns",
        description="Rebuilds the creature respawn dataset and icons used by the tier panel.",
    )
    p.add_argument("--no-client", action="store_true", help="skip the Tibia client (no icons, no cross-check)")
    args = p.parse_args(argv)
    client = None
    if not args.no_client:
        written, missing = client_assets.export_icons()
        client = client_assets.ClientAssets().creatures()
        print(f"icons: {written} in {client_assets.ICONS_DIR}" + (f"; no artwork: {missing}" if missing else ""))
    dataset = respawns.build(client)
    respawns.save(dataset)
    print(f"{len(dataset.creatures)} creatures, {sum(c.spawn_count for c in dataset.creatures)} spawns -> {respawns.DATASET_PATH}")
    from_pages = [c.name for c in dataset.creatures if c.spawn_source == "tibiopedia"]
    print(f"respawns from saved Tibiopedia pages: {', '.join(from_pages) or 'none'}")
    for level in respawns.LEVELS:
        tiers = Counter(c.tier or "not ranked" for c in dataset.creatures if level in c.levels)
        print(f"  {level:<9}", "  ".join(f"{t}:{tiers[t]}" for t in [*respawns.TIERS, "not ranked"]))
    print("rebuild apps/tibia-map-dev to publish it to the map")
    return 0


COMMANDS = {
    "map-respawns": cmd_respawns,
    "map-locate": cmd_locate, "map-marker": cmd_marker, "map-serve": cmd_serve,
    "map-export": cmd_export,
}
