import json

import httpx

from compendium_tibia.modules.m1_knowledge_base.wiki_collector import (
    MediaWikiClient,
    WikiCollector,
    WikiConfig,
)

CFG = WikiConfig(key="t", wiki_id="tibiawiki_br", api_url="https://wiki.test/api.php", namespaces=(0,))


def make_handler():
    calls = {"content": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        q = dict(request.url.params)
        if q.get("meta") == "siteinfo":
            return httpx.Response(200, json={"query": {"general": {"time": "2026-01-01T00:00:00Z"}, "statistics": {"articles": 2}}})
        if q.get("list") == "allpages":
            if "apcontinue" not in q:
                return httpx.Response(200, json={"continue": {"apcontinue": "B", "continue": "-||"},
                                                 "query": {"allpages": [{"pageid": 1, "ns": 0, "title": "A"}]}})
            return httpx.Response(200, json={"query": {"allpages": [{"pageid": 2, "ns": 0, "title": "B"},
                                                                    {"pageid": 3, "ns": 0, "title": "C"}]}})
        if q.get("prop") == "info|revisions":
            calls["content"] += 1
            if calls["content"] == 1:
                return httpx.Response(200, headers={"Retry-After": "0"}, json={"error": {"code": "maxlag"}})
            ids = [int(i) for i in q["pageids"].split("|")]
            pages = []
            for i in ids:
                if i == 3:
                    pages.append({"pageid": 3, "missing": True, "title": "C"})
                elif i == 2 and calls["content"] == 2:
                    pages.append({"pageid": 2, "ns": 0, "title": "B"})
                else:
                    pages.append({"pageid": i, "ns": 0, "title": "AB"[i - 1], "redirect": i == 2,
                                  "revisions": [{"revid": 10 + i, "parentid": 0, "timestamp": "2026-01-01T00:00:00Z",
                                                 "sha1": "x", "size": 3,
                                                 "slots": {"main": {"contentmodel": "wikitext", "content": "{{X}}"}}}]})
            return httpx.Response(200, json={"query": {"pages": pages}})
        return httpx.Response(404)

    return handler


def test_collect_resumes_truncation_and_missing(tmp_path):
    client = MediaWikiClient(CFG.api_url, min_interval=0, transport=httpx.MockTransport(make_handler()))
    col = WikiCollector(CFG, tmp_path, client=client)
    report = col.collect()

    assert report["manifest_pages"] == 3
    assert report["stored_pages"] == 2
    assert report["deleted_since_listing"] == 1
    assert report["not_stored"] == 0
    assert report["ns0_redirects"] == 1
    page = json.loads(col.page_path(0, 1).read_text(encoding="utf-8"))
    assert page["content"] == "{{X}}" and page["revid"] == 11 and page["wiki"] == "tibiawiki_br"

    before = client.requests
    col.collect()
    assert client.requests - before == 1
