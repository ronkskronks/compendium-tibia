from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

TaskLevel = Literal["Beginner", "Adept", "Expert", "Master"]
Tier = Literal["S", "A", "B", "C", "D", "E"]


class Source(BaseModel):
    source: str
    url: str
    revision: str
    license: str | None = None
    collected_at: str
    status: Literal["confirmed", "divergent", "outdated", "estimated", "observed"]
    note: str | None = None


class RespawnPlace(BaseModel):
    region: str
    x: int
    y: int
    z: int
    count: int


class CreatureRespawn(BaseModel):
    name: str
    race_id: int | None = None
    difficulty: str
    occurrence: str
    levels: list[TaskLevel]
    tier: Tier | None
    spawn_count: int
    spawn_source: Literal["canary", "tibiopedia"] | None
    spawn_counts: dict[str, int]
    wiki_pageid: int
    wiki_revid: int
    status: Literal["confirmed", "observed"]
    places: list[RespawnPlace]
    spawns: list[str]


class RespawnDataset(BaseModel):
    schema_version: int = 1
    sources: dict[str, Source]
    tiers: list[Tier]
    creatures: list[CreatureRespawn]
