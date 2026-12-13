from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

WikiId = Literal["tibiawiki_br", "tibiawiki_en"]


class WikiRawPage(BaseModel):
    schema_version: int = 1
    wiki: WikiId
    source: str
    pageid: int
    ns: int
    title: str
    redirect: bool = False
    revid: int
    parentid: int | None = None
    rev_timestamp: str
    contentmodel: str | None = None
    sha1: str | None = None
    size: int | None = None
    content: str
    collected_at: str
    status: Literal["observed"] = "observed"
