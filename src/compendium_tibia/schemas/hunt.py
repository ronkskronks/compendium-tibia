from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class HuntSession(BaseModel):
    start: datetime
    end: datetime
    raw_xp: int | None = None
    xp: int | None = None
    loot: int | None = None
    supplies: int | None = None
    balance: int | None = None
    damage: int | None = None
    healing: int | None = None
    kills: dict[str, int]
    items: dict[str, int] = {}

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600


class MinimapVisit(BaseModel):
    x: int
    y: int
    z: int
    at: datetime


class CharacterClue(BaseModel):
    name: str
    world: str | None = None
    login: datetime
    logout: datetime | None = None
    character_id: str | None = None
    vocation: str | None = None
    skills: list[str] = []


class HuntRecord(BaseModel):
    schema_version: int = 1
    source: str = "tibia_client:hunt_analyzer"
    status: str = "observed"
    collected_at: datetime
    session: HuntSession
    character: CharacterClue | None = None
    minimap: list[MinimapVisit] = []
