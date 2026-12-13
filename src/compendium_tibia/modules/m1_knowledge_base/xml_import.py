from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Iterator

from compendium_tibia.modules.m1_knowledge_base.wiki_collector import (
    WIKIS,
    WikiCollector,
    default_base_dir,
    read_jsonl,
    setup_logging,
    utcnow,
    write_json_atomic,
    write_jsonl_atomic,
)
from compendium_tibia.schemas.wiki_raw import WikiRawPage

log = logging.getLogger("wiki.xml")
REDIRECT_RE = re.compile(r"\s*#\s*(redirect|redirecionamento|redirecionar)\b", re.IGNORECASE)


@contextmanager
def open_dump(path: Path) -> Iterator[IO[bytes]]:
    if path.suffix == ".zst":
        import zstandard

        with path.open("rb") as raw:
            reader = zstandard.ZstdDecompressor(max_window_size=2**31).stream_reader(raw)
            try:
                yield reader
            finally:
                reader.close()
    else:
        with path.open("rb") as fh:
            yield fh


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def iter_latest_revisions(stream: IO[bytes]) -> Iterator[dict]:
    page: dict | None = None
    best: dict | None = None
    rev: dict | None = None
    in_contributor = False
    for event, elem in ET.iterparse(stream, events=("start", "end")):
        tag = _local(elem.tag)
        if event == "start":
            if tag == "page":
                page, best = {"redirect": False}, None
            elif tag == "revision":
                rev = {}
            elif tag == "contributor":
                in_contributor = True
            continue
        if page is None:
            elem.clear()
            continue
        if tag == "contributor":
            in_contributor = False
        elif in_contributor:
            pass
        elif rev is not None and tag != "revision":
            if tag == "id":
                rev["revid"] = int(elem.text or 0)
            elif tag == "parentid":
                rev["parentid"] = int(elem.text or 0)
            elif tag in ("timestamp", "model", "sha1"):
                rev[tag] = elem.text
            elif tag == "text":
                rev["content"] = elem.text or ""
                rev["size"] = int(elem.get("bytes")) if elem.get("bytes") else None
                rev["deleted"] = elem.get("deleted") is not None
        elif tag == "revision" and rev is not None:
            if not rev.get("deleted") and (best is None or rev["revid"] > best["revid"]):
                best = rev
            rev = None
            elem.clear()
        elif tag == "title":
            page["title"] = elem.text
        elif tag == "ns":
            page["ns"] = int(elem.text or 0)
        elif tag == "id":
            page["pageid"] = int(elem.text or 0)
        elif tag == "redirect":
            page["redirect"] = True
        elif tag == "page":
            if best is not None:
                yield {**page, **best}
            page, best = None, None
            elem.clear()


def import_dump(
    wiki_key: str, dump: Path, source: str, base: Path, collected_at: str | None, force: bool = False
) -> dict:
    cfg = WIKIS[wiki_key]
    col = WikiCollector(cfg, base)
    col.state_dir.mkdir(parents=True, exist_ok=True)
    manifest = {r["pageid"]: r for r in read_jsonl(col.manifest_file)}
    seen_this_run: set[int] = set()
    stats = {"pages_in_dump": 0,"imported": 0, "kept_newer": 0, "skipped_namespace": 0}
    with open_dump(dump) as stream:
        for p in iter_latest_revisions(stream):
            stats["pages_in_dump"] += 1
            if p["ns"] not in cfg.namespaces:
                stats["skipped_namespace"] += 1
                continue
            manifest[p["pageid"]] = {"pageid": p["pageid"], "ns": p["ns"], "title": p["title"]}
            seen_before = p["pageid"] in seen_this_run
            seen_this_run.add(p["pageid"])
            path = col.page_path(p["ns"], p["pageid"])
            content = p.get("content", "")
            is_redirect = p["redirect"] or bool(REDIRECT_RE.match(content))
            if path.exists() and (not force or seen_before):
                old = json.loads(path.read_text(encoding="utf-8"))
                if old.get("revid", 0) >= p["revid"]:
                    stats["kept_newer"] += 1
                    continue
            page = WikiRawPage(
                wiki=cfg.wiki_id,
                source=source,
                pageid=p["pageid"],
                ns=p["ns"],
                title=p["title"],
                redirect=is_redirect,
                revid=p["revid"],
                parentid=p.get("parentid"),
                rev_timestamp=p.get("timestamp") or "",
                contentmodel=p.get("model"),
                sha1=p.get("sha1"),
                size=p.get("size"),
                content=content,
                collected_at=collected_at or utcnow(),
            )
            col.store(page)
            stats["imported"] += 1
            if stats["imported"] % 5000 == 0:
                log.info("importadas %d páginas", stats["imported"])
    stats["unique_pages_kept"] = len(seen_this_run)
    write_jsonl_atomic(col.manifest_file, sorted(manifest.values(), key=lambda r: r["pageid"]))
    state = col.load_state()
    imports = state.setdefault("xml_imports", [])
    imports.append({"file": str(dump), "source": source, "imported_at": utcnow(), **stats})
    state["manifest_count"] = len(manifest)
    col.save_state(state)
    log.info("dump %s: %s", dump.name, stats)
    report = col.verify()
    return {"import": stats, "verify": {k: v for k, v in report.items() if k != "not_stored_sample"}}


def run(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="compendium-tibia wiki-import-xml")
    parser.add_argument("wiki", choices=sorted(WIKIS))
    parser.add_argument("dump", type=Path)
    parser.add_argument("--source", default=None, help="URL de origem do dump (proveniência)")
    parser.add_argument("--collected-at", default=None, help="data do dump, ex.: 2026-10-12T00:00:00Z")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--force", action="store_true", help="regrava mesmo com revisão igual/mais nova")
    args = parser.parse_args(argv)
    setup_logging()
    if not args.dump.exists():
        print(f"arquivo não encontrado: {args.dump}", file=sys.stderr)
        return 2
    result = import_dump(
        args.wiki,
        args.dump,
        args.source or f"file:{args.dump.name}",
        args.data_dir or default_base_dir(),
        args.collected_at,
        force=args.force,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0
