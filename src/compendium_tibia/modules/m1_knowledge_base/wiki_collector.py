from __future__ import annotations

import argparse
import json
import logging
import os
import random
import sys
import threading
import time
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

import httpx

from compendium_tibia.schemas.wiki_raw import WikiRawPage

USER_AGENT = "CompendiumTibiaCollector/0.1 (personal offline archive; MediaWiki API client; python-httpx)"
RETRYABLE_HTTP = {429, 500, 502, 503, 504, 520, 521, 522, 524}
RETRYABLE_API = {"maxlag", "ratelimited", "readonly", "internal_api_error_DBQueryError"}


@dataclass(frozen=True)
class WikiConfig:
    key: str
    wiki_id: str
    api_url: str
    namespaces: tuple[int, ...]


WIKIS: dict[str, WikiConfig] = {
    "br": WikiConfig(
        key="br",
        wiki_id="tibiawiki_br",
        api_url="https://www.tibiawiki.com.br/api.php",
        namespaces=(0, 4, 10, 12, 14, 274),
    ),
    "en": WikiConfig(
        key="en",
        wiki_id="tibiawiki_en",
        api_url="https://tibia.fandom.com/api.php",
        namespaces=(0, 4, 10, 12, 14, 112, 114, 420, 828, 2900),
    ),
}


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def write_json_atomic(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        json.dump(obj, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


def write_jsonl_atomic(path: Path, rows: Iterable[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".tmp{os.getpid()}")
    with tmp.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    os.replace(tmp, path)


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


class ApiError(RuntimeError):
    pass


class MediaWikiClient:
    def __init__(
        self,
        api_url: str,
        *,
        min_interval: float = 1.0,
        maxlag: int = 5,
        max_retries: int = 10,
        transport: httpx.BaseTransport | None = None,
        log: logging.Logger | None = None,
    ) -> None:
        self.api_url = api_url
        self.min_interval = min_interval
        self.maxlag = maxlag
        self.max_retries = max_retries
        self.log = log or logging.getLogger(__name__)
        self.requests = 0
        self._last = 0.0
        self.http = httpx.Client(
            headers={"User-Agent": USER_AGENT},
            timeout=httpx.Timeout(90.0, connect=20.0),
            follow_redirects=True,
            transport=transport,
        )

    def close(self) -> None:
        self.http.close()

    @staticmethod
    def _retry_after(resp: httpx.Response) -> float | None:
        value = resp.headers.get("Retry-After")
        try:
            return float(value) if value else None
        except ValueError:
            return None

    def get(self, params: dict[str, Any]) -> dict:
        full = {"format": "json", "formatversion": "2", "maxlag": str(self.maxlag), **params}
        attempt = 0
        while True:
            wait = self._last + self.min_interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()
            self.requests += 1
            retry_after: float | None = None
            try:
                resp = self.http.get(self.api_url, params=full)
            except httpx.TransportError as exc:
                problem = f"falha de transporte: {exc!r}"
            else:
                if resp.status_code == 200:
                    try:
                        data = resp.json()
                    except ValueError:
                        problem = "resposta não é JSON"
                    else:
                        err = data.get("error")
                        if not err:
                            return data
                        code = err.get("code", "")
                        if code not in RETRYABLE_API:
                            raise ApiError(f"{code}: {err.get('info')}")
                        problem = f"erro da API {code}"
                        retry_after = self._retry_after(resp)
                elif resp.status_code in RETRYABLE_HTTP:
                    problem = f"HTTP {resp.status_code}"
                    retry_after = self._retry_after(resp)
                else:
                    raise ApiError(f"HTTP {resp.status_code} em {resp.url}")
            attempt += 1
            if attempt > self.max_retries:
                raise ApiError(f"desisti após {self.max_retries} tentativas: {problem}")
            delay = retry_after if retry_after is not None else min(300.0, 2.0**attempt + random.uniform(0, 1))
            self.log.warning("%s; tentativa %d/%d em %.0fs", problem, attempt, self.max_retries, delay)
            time.sleep(delay)


class WikiCollector:
    def __init__(
        self,
        cfg: WikiConfig,
        base_dir: Path,
        *,
        client: MediaWikiClient | None = None,
        batch_size: int = 50,
        min_interval: float = 1.0,
    ) -> None:
        self.cfg = cfg
        self.root = base_dir / cfg.key
        self.pages_dir = self.root / "pages"
        self.state_dir = self.root / "state"
        self.batch_size = batch_size
        self.log = logging.getLogger(f"wiki.{cfg.key}")
        self.client = client or MediaWikiClient(cfg.api_url, min_interval=min_interval, log=self.log)

    def page_path(self, ns: int, pageid: int) -> Path:
        return self.pages_dir / f"ns{ns}" / f"{pageid // 1000:04d}" / f"{pageid}.json"

    @property
    def state_file(self) -> Path:
        return self.state_dir / "state.json"

    @property
    def manifest_file(self) -> Path:
        return self.state_dir / "manifest.jsonl"

    def load_state(self) -> dict:
        if self.state_file.exists():
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        return {"wiki": self.cfg.wiki_id, "source": self.cfg.api_url}

    def save_state(self, state: dict) -> None:
        write_json_atomic(self.state_file, state)

    def stored_pageids(self) -> set[int]:
        if not self.pages_dir.exists():
            return set()
        return {int(p.stem) for p in self.pages_dir.glob("ns*/*/*.json")}

    def snapshot_siteinfo(self) -> dict:
        data = self.client.get(
            {"action": "query", "meta": "siteinfo", "siprop": "general|namespaces|statistics"}
        )
        info = data["query"]
        write_json_atomic(self.state_dir / "siteinfo.json", {"collected_at": utcnow(), **info})
        return info

    def list_namespace(self, ns: int) -> Iterator[dict]:
        params = {"action": "query", "list": "allpages", "apnamespace": ns, "aplimit": "max"}
        cont: dict = {}
        while True:
            data = self.client.get({**params, **cont})
            yield from data.get("query", {}).get("allpages", [])
            if "continue" not in data:
                return
            cont = data["continue"]

    def build_manifest(self, server_time: str) -> list[dict]:
        rows: list[dict] = []
        seen: set[int] = set()
        for ns in self.cfg.namespaces:
            n_before = len(rows)
            for p in self.list_namespace(ns):
                if p["pageid"] in seen:
                    continue
                seen.add(p["pageid"])
                rows.append({"pageid": p["pageid"], "ns": p["ns"], "title": p["title"]})
            self.log.info("listagem ns%d: %d páginas", ns, len(rows) - n_before)
        write_jsonl_atomic(self.manifest_file, rows)
        state = self.load_state()
        state.update(
            {
                "listing_completed_at": utcnow(),
                "listing_server_time": server_time,
                "namespaces": list(self.cfg.namespaces),
                "manifest_count": len(rows),
            }
        )
        self.save_state(state)
        return rows

    def fetch_batch(self, pageids: list[int]) -> tuple[list[WikiRawPage], list[dict], list[int]]:
        data = self.client.get(
            {
                "action": "query",
                "prop": "info|revisions",
                "rvprop": "ids|timestamp|content|contentmodel|sha1|size",
                "rvslots": "main",
                "pageids": "|".join(str(i) for i in pageids),
            }
        )
        collected_at = utcnow()
        done: list[WikiRawPage] = []
        missing: list[dict] = []
        got: set[int] = set()
        for p in data.get("query", {}).get("pages", []):
            pid = p.get("pageid")
            if pid is None:
                continue
            if p.get("missing") or p.get("invalid"):
                missing.append({"pageid": pid, "title": p.get("title"), "seen_at": collected_at})
                got.add(pid)
                continue
            revs = p.get("revisions") or []
            if not revs:
                continue
            rev = revs[0]
            slot = rev.get("slots", {}).get("main", {})
            if "content" not in slot:
                continue
            done.append(
                WikiRawPage(
                    wiki=self.cfg.wiki_id,
                    source=self.cfg.api_url,
                    pageid=pid,
                    ns=p["ns"],
                    title=p["title"],
                    redirect=bool(p.get("redirect", False)),
                    revid=rev["revid"],
                    parentid=rev.get("parentid"),
                    rev_timestamp=rev["timestamp"],
                    contentmodel=slot.get("contentmodel") or p.get("contentmodel"),
                    sha1=rev.get("sha1"),
                    size=rev.get("size"),
                    content=slot["content"],
                    collected_at=collected_at,
                )
            )
            got.add(pid)
        retry = [i for i in pageids if i not in got]
        return done, missing, retry

    def store(self, page: WikiRawPage) -> None:
        write_json_atomic(self.page_path(page.ns, page.pageid), page.model_dump())

    def collect(self, *, relist: bool = False) -> dict:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(self.state_dir / "collector.log", encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        self.log.addHandler(fh)
        try:
            info = self.snapshot_siteinfo()
            state = self.load_state()
            if relist or "listing_completed_at" not in state or not self.manifest_file.exists():
                self.log.info("listando páginas dos namespaces %s", self.cfg.namespaces)
                manifest = self.build_manifest(info["general"].get("time", utcnow()))
            else:
                manifest = read_jsonl(self.manifest_file)
                self.log.info("manifest existente: %d páginas", len(manifest))

            stored = self.stored_pageids()
            missing_known = {r["pageid"] for r in read_jsonl(self.state_dir / "missing.jsonl")}
            pending = [r["pageid"] for r in manifest if r["pageid"] not in stored and r["pageid"] not in missing_known]
            total = len(manifest)
            self.log.info("já armazenadas: %d | pendentes: %d | total: %d", total - len(pending), len(pending), total)

            attempts: Counter[int] = Counter()
            queue = list(pending)
            n_done = 0
            t0 = time.monotonic()
            last_report = t0
            while queue:
                if attempts[queue[0]] >= 2:
                    batch, queue = queue[:1], queue[1:]
                else:
                    batch, queue = queue[: self.batch_size], queue[self.batch_size :]
                try:
                    done, missing, retry = self.fetch_batch(batch)
                except ApiError as exc:
                    self.log.error("lote falhou (%s); pageids %s..%s", exc, batch[0], batch[-1])
                    done, missing, retry = [], [], batch
                for page in done:
                    self.store(page)
                for m in missing:
                    append_jsonl(self.state_dir / "missing.jsonl", m)
                n_done += len(done) + len(missing)
                requeue = []
                for pid in retry:
                    attempts[pid] += 1
                    if attempts[pid] > 4:
                        append_jsonl(self.state_dir / "failed.jsonl", {"pageid": pid, "at": utcnow()})
                        self.log.error("pageid %d sem conteúdo após várias tentativas", pid)
                    else:
                        requeue.append(pid)
                queue = requeue + queue
                now = time.monotonic()
                if now - last_report > 60 or not queue:
                    rate = n_done / max(now - t0, 1e-6)
                    eta = len(queue) / rate / 60 if rate else float("inf")
                    self.log.info(
                        "progresso: +%d nesta execução | faltam %d | %.1f pág/s | ETA %.0f min | %d requisições",
                        n_done, len(queue), rate, eta, self.client.requests,
                    )
                    last_report = now

            state = self.load_state()
            state["content_completed_at"] = utcnow()
            self.save_state(state)
            return self.verify()
        finally:
            self.log.removeHandler(fh)
            fh.close()

    def verify(self) -> dict:
        manifest = read_jsonl(self.manifest_file)
        siteinfo_path = self.state_dir / "siteinfo.json"
        siteinfo = json.loads(siteinfo_path.read_text(encoding="utf-8")) if siteinfo_path.exists() else {}
        missing = {r["pageid"] for r in read_jsonl(self.state_dir / "missing.jsonl")}
        failed = {r["pageid"] for r in read_jsonl(self.state_dir / "failed.jsonl")}

        per_ns: dict[str, dict[str, int]] = {}
        stored_ids: set[int] = set()
        total_bytes = 0
        ns0_articles = 0
        redirects = 0
        for path in self.pages_dir.glob("ns*/*/*.json"):
            total_bytes += path.stat().st_size
            stored_ids.add(int(path.stem))
        for path in self.pages_dir.glob("ns0/*/*.json"):
            with path.open(encoding="utf-8") as fh:
                if json.load(fh).get("redirect"):
                    redirects += 1
                else:
                    ns0_articles += 1

        not_stored = []
        for row in manifest:
            d = per_ns.setdefault(f"ns{row['ns']}", {"listed": 0, "stored": 0})
            d["listed"] += 1
            if row["pageid"] in stored_ids:
                d["stored"] += 1
            elif row["pageid"] not in missing:
                not_stored.append(row)

        stats = siteinfo.get("statistics", {})
        report = {
            "wiki": self.cfg.wiki_id,
            "verified_at": utcnow(),
            "manifest_pages": len(manifest),
            "stored_pages": len(stored_ids),
            "per_namespace": per_ns,
            "ns0_non_redirect": ns0_articles,
            "ns0_redirects": redirects,
            "siteinfo_articles": stats.get("articles"),
            "siteinfo_pages_all_namespaces": stats.get("pages"),
            "deleted_since_listing": len(missing),
            "failed": len(failed - stored_ids),
            "not_stored": len(not_stored),
            "not_stored_sample": not_stored[:20],
            "bytes_on_disk": total_bytes,
        }
        write_json_atomic(self.state_dir / "report.json", report)
        self.log.info(
            "verificação: %d/%d armazenadas, ns0 artigos=%d (siteinfo=%s), redirects=%d, faltando=%d, %.1f MB",
            len(stored_ids), len(manifest), ns0_articles, stats.get("articles"), redirects,
            len(not_stored), total_bytes / 1e6,
        )
        return report


def default_base_dir() -> Path:
    return Path.cwd() / "data" / "raw" / "wikis"


def setup_logging() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        datefmt="%H:%M:%S",
        stream=sys.stdout,
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)


def run(argv: list[str] | None = None, *, verify_only: bool = False) -> int:
    parser = argparse.ArgumentParser(prog="compendium-tibia wiki-collect")
    parser.add_argument("wikis", nargs="*", default=["br", "en"], choices=sorted(WIKIS))
    parser.add_argument("--relist", action="store_true", help="refaz a listagem de páginas")
    parser.add_argument("--data-dir", type=Path, default=None)
    parser.add_argument("--batch-size", type=int, default=50)
    parser.add_argument("--interval", type=float, default=1.0, help="segundos entre requisições por wiki")
    args = parser.parse_args(argv)
    setup_logging()

    base = args.data_dir or default_base_dir()
    if not (Path.cwd() / "pyproject.toml").exists() and args.data_dir is None:
        print("Rode a partir da raiz do projeto (onde está o pyproject.toml).", file=sys.stderr)
        return 2

    collectors = [
        WikiCollector(WIKIS[k], base, batch_size=min(args.batch_size, 50), min_interval=args.interval)
        for k in dict.fromkeys(args.wikis)
    ]
    reports: dict[str, dict] = {}
    errors: dict[str, BaseException] = {}

    def work(c: WikiCollector) -> None:
        try:
            reports[c.cfg.key] = c.verify() if verify_only else c.collect(relist=args.relist)
        except BaseException as exc:
            errors[c.cfg.key] = exc
            c.log.exception("coleta interrompida")
        finally:
            c.client.close()

    threads = [threading.Thread(target=work, args=(c,), daemon=True) for c in collectors]
    for t in threads:
        t.start()
    try:
        while any(t.is_alive() for t in threads):
            for t in threads:
                t.join(timeout=0.5)
    except KeyboardInterrupt:
        print("\nInterrompido. Rode o mesmo comando para continuar de onde parou.", file=sys.stderr)
        return 130

    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "not_stored_sample"} for k, v in reports.items()}, indent=2, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(run())
