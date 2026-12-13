from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from compendium_tibia.schemas.hunt import HuntRecord, MinimapVisit

from .wiki_facts import COINS, Item, Place, WikiFacts

TILE = 256
MIN_PRECISION = 0.45
DJINN = {"Yaman": "djinn verde", "Alesar": "djinn verde", "Haroun": "djinn azul", "Nah'Bob": "djinn azul"}
TRAVELS = {"Rashid": "muda de cidade a cada dia"}
LAST_RESORT = {"Yasir"}
STARTER_TOWNS = {"Dawnport", "Rookgaard"}


@dataclass
class Stop:
    place: Place
    matched: list[str]
    owned: list[str]
    exclusive: list[str]
    seen_on_map: bool
    also: list[str] = field(default_factory=list)
    kills: int = 0
    xp: int = 0
    loot: float = 0

    @property
    def precision(self) -> float:
        return len(self.matched) / len(self.place.creatures)


@dataclass
class MapLeg:
    visits: list[MinimapVisit]
    places: list[str] = field(default_factory=list)
    nearby: bool = False


@dataclass
class Sale:
    npc: str
    where: str
    items: list[tuple[int, Item]]
    total: int
    conditional: list[str]


@dataclass
class HuntAnalysis:
    record: HuntRecord
    stops: list[Stop]
    scattered: Stop
    hints: dict[str, list[str]]
    legs: list[MapLeg]
    base_xp: int
    total_hp: int
    unknown_creatures: list[str]
    variants: list[tuple[str, str]]
    no_drop_stats: list[str]
    unknown_items: list[str]
    expected_loot: float
    boosted: list[tuple[str, str, int, float]]
    npc_total: int
    coins: int
    sales: list[Sale]
    market: list[tuple[int, Item, str]]
    potions: list[tuple[int, Item]]
    delivery: list[tuple[int, Item]]
    junk: list[tuple[int, Item]]
    left_behind: list[tuple[float, Item]]


def _near(place: Place, v: MinimapVisit, margin: int = 64) -> bool:
    return any(
        v.x - margin <= x < v.x + TILE + margin and v.y - margin <= y < v.y + TILE + margin
        for x, y, _ in place.coords[:1]
    )


def find_stops(record: HuntRecord, wiki: WikiFacts) -> tuple[list[Stop], list[str]]:
    names = {n.lower(): n for n in record.session.kills}
    spread = Counter(c for p in wiki.places for c in p.creatures)
    weight = {
        low: math.log1p(record.session.kills[n]) * math.log(1 + len(wiki.places) / max(spread[low], 1)) ** 2
        for low, n in names.items()
    }
    candidates = []
    for p in wiki.places:
        hit = p.creatures & names.keys()
        if len(hit) >= 2 and len(hit) / len(p.creatures) >= MIN_PRECISION:
            candidates.append((p, hit, any(_near(p, v) for v in record.minimap)))
    left, stops = set(names), []
    floor = 0.015 * sum(weight.values())
    while True:
        best, best_score = None, floor
        for p, hit, seen in candidates:
            fresh = hit & left
            score = sum(weight[c] for c in fresh) * (len(hit) / len(p.creatures)) ** 2 * (1.25 if seen else 1)
            if score > best_score and (len(fresh) >= 2 or any(spread[c] == 1 for c in fresh)):
                best, best_score = (p, hit, seen), score
        if not best:
            return stops, sorted(names[c] for c in left)
        p, hit, seen = best
        fresh = hit & left
        left -= fresh
        stops.append(
            Stop(
                p,
                sorted(names[c] for c in hit),
                sorted((names[c] for c in fresh), key=lambda n: (-record.session.kills[n], n)),
                sorted(names[c] for c in fresh if spread[c] == 1),
                seen,
                [
                    o.title
                    for o, o_hit, _ in candidates
                    if o is not p and fresh <= o_hit and len(o_hit) / len(o.creatures) >= len(hit) / len(p.creatures) - 0.1
                ][:3],
            )
        )


def map_legs(record: HuntRecord, wiki: WikiFacts, stops: list[Stop]) -> list[MapLeg]:
    legs: list[MapLeg] = []
    for v in record.minimap:
        last = legs[-1].visits if legs else []
        touching = any(abs(v.x - o.x) <= TILE and abs(v.y - o.y) <= TILE for o in last)
        if touching and (v.at - last[-1].at).total_seconds() <= 20 * 60:
            last.append(v)
        else:
            legs.append(MapLeg([v]))
    killed = {n.lower() for n in record.session.kills}
    chosen = {s.place.title for s in stops}
    for leg in legs:
        near = []
        for p in wiki.places:
            hit = len(p.creatures & killed)
            if hit and any(_near(p, v) for v in leg.visits):
                near.append((p.title in chosen, hit / len(p.creatures) * math.log1p(hit), p.title))
        near.sort(reverse=True)
        leg.places = [t for is_stop, score, t in near if is_stop or score >= 0.5][:3]
        if not leg.places:
            leg.places = [s.place.title for s in stops if any(_near(s.place, v, TILE // 2) for v in leg.visits)]
            leg.nearby = bool(leg.places)
    return legs


def plan_sales(items: dict[str, int], wiki: WikiFacts) -> list[Sale]:
    left = {n: wiki.item(n) for n in items if wiki.item(n).buyers and wiki.item(n).npc_value and n not in COINS}
    sales = []
    while left:
        totals: dict[str, int] = defaultdict(int)
        for n, it in left.items():
            for b in it.buyers:
                if wiki.npc_city(b) not in STARTER_TOWNS:
                    totals[b] += items[n] * it.npc_value
        if not totals:
            break
        npc = max(totals, key=lambda b: (b not in LAST_RESORT, totals[b], b))
        lot = [(items[n], it) for n, it in left.items() if npc in it.buyers]
        for _, it in lot:
            del left[it.name]
        lot.sort(key=lambda e: -e[0] * e[1].npc_value)
        where = TRAVELS.get(npc) or ", ".join(x for x in (wiki.npc_city(npc), DJINN.get(npc, "")) if x)
        sales.append(Sale(npc, where, lot, totals[npc], [it.name for _, it in lot if npc in it.conditional]))
    return sales


def canonical(record: HuntRecord, wiki: WikiFacts) -> tuple[HuntRecord, list[tuple[str, str]]]:
    kills: Counter[str] = Counter()
    items: Counter[str] = Counter()
    variants = []
    for name, q in record.session.kills.items():
        title = wiki.creature_title(name)
        kills[title] += q
        if title.lower() != name.lower():
            variants.append((name, title))
    for name, q in record.session.items.items():
        items[wiki.item_title(name)] += q
    session = record.session.model_copy(update={"kills": dict(kills), "items": dict(items)})
    return record.model_copy(update={"session": session}), variants


def analyze(record: HuntRecord, wiki: WikiFacts) -> HuntAnalysis:
    record, variants = canonical(record, wiki)
    s = record.session
    facts = {n: wiki.creature(n) for n in s.kills}
    value = lambda name: wiki.item(name).npc_value
    per_kill = {n: sum(q * value(i) for i, q in wiki.drops(n).items()) for n in s.kills}

    stops, rest = find_stops(record, wiki)
    scattered = Stop(Place("Espalhadas", "", set(map(str.lower, rest)) or {""}, []), rest, rest, [], False)
    for stop in [*stops, scattered]:
        for n in stop.owned:
            stop.kills += s.kills[n]
            stop.xp += s.kills[n] * facts[n].exp
            stop.loot += s.kills[n] * per_kill[n]
    stops.sort(key=lambda st: (-st.xp, -st.kills))

    expected: dict[str, dict[str, float]] = defaultdict(dict)
    for n, k in s.kills.items():
        for i, q in wiki.drops(n).items():
            expected[i][n] = q * k
    boosted = []
    for i, src in expected.items():
        top, share = max(src.items(), key=lambda e: e[1])
        total = sum(src.values())
        got = s.items.get(i, 0)
        if i not in COINS and total >= 8 and share / total >= 0.85 and got / total >= 1.7:
            boosted.append((top, i, got, total))

    market, potions, delivery, junk = [], [], [], []
    for n, q in s.items.items():
        it = wiki.item(n)
        if n in COINS:
            continue
        if it.delivery:
            delivery.append((q, it))
        if it.kind == "Liquids" and not it.npc_value and it.npc_price:
            potions.append((q, it))
        elif it.npc_value and it.npc_price >= 10 * it.npc_value and it.npc_price >= 5000:
            market.append((q, it, f"NPC paga {_n(it.npc_value)} e vende a {_n(it.npc_price)}"))
        elif it.npc_value >= 5000 and it.value_max >= 1.5 * it.npc_value:
            market.append((q, it, f"NPC paga {_n(it.npc_value)}, a wiki estima até {_n(it.value_max)}"))
        elif not it.npc_value and it.marketable and not it.npc_price and it.kind not in ("Food", "Distance Weapons"):
            market.append((q, it, "nenhum NPC compra"))
        elif it.npc_value <= 10 and not it.delivery:
            junk.append((q, it))
    market.sort(key=lambda e: -e[1].npc_value)
    delivery.sort(key=lambda e: -e[0])

    left_behind = [
        (total, wiki.item(i))
        for i, src in expected.items()
        if (total := sum(src.values())) >= 3 and i not in s.items and wiki.item(i).npc_value * total >= 300
    ]
    left_behind.sort(key=lambda e: -e[0] * e[1].npc_value)

    coins = sum(q * COINS[n] for n, q in s.items.items() if n in COINS)
    return HuntAnalysis(
        record=record,
        stops=stops,
        scattered=scattered,
        hints={n: wiki.habitats(n) for n in rest if s.kills[n] >= 15},
        legs=map_legs(record, wiki, stops),
        base_xp=sum(k * facts[n].exp for n, k in s.kills.items()),
        total_hp=sum(k * facts[n].hp for n, k in s.kills.items()),
        unknown_creatures=sorted(n for n, f in facts.items() if not f.source),
        variants=variants,
        unknown_items=sorted(n for n in s.items if n not in COINS and not wiki.item(n).kind),
        no_drop_stats=sorted(n for n in s.kills if not wiki.drops(n)),
        expected_loot=sum(s.kills[n] * per_kill[n] for n in s.kills),
        boosted=boosted,
        npc_total=sum(q * value(n) for n, q in s.items.items()),
        coins=coins,
        sales=plan_sales({n: q for n, q in s.items.items() if n not in {i.name for _, i, _ in market}}, wiki),
        market=market,
        potions=potions,
        delivery=delivery,
        junk=junk,
        left_behind=left_behind,
    )


def task_levels(extra_xp: int, limit: int = 3) -> list[tuple[int, int]]:
    out = []
    for n in range(1, limit + 1):
        level = round(extra_xp / n / 1994.008)
        if 83 <= level <= 999:
            out.append((n, level))
    return out


def _n(value: float) -> str:
    return f"{round(value):,}".replace(",", ".")
