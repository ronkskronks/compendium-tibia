from __future__ import annotations

from .hunt_analysis import HuntAnalysis, Stop, _n, task_levels

MIN_SALE = 1000


def _pct(part: float, whole: float) -> str:
    if not whole:
        return "0%"
    p = 100 * part / whole
    return f"{p:.0f}%" if p >= 1 else f"{p:.1f}%".replace(".", ",")


def _k(value: float) -> str:
    return f"{value / 1000:.0f}k" if abs(value) >= 1000 else f"{value:.0f}"


def _join(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} e {names[-1]}"


def _headline(a: HuntAnalysis) -> list[str]:
    s = a.record.session
    kills = sum(s.kills.values())
    out = []
    top = a.stops[:3]
    if not top or not a.base_xp:
        return [f"{_n(kills)} kills de {len(s.kills)} espécies. As criaturas não apontam um lugar claro."]
    if top[0].xp >= 0.7 * a.base_xp:
        out.append(
            f"Hunt concentrada em **{top[0].place.title}**: {_pct(top[0].xp, a.base_xp)} da XP de monstro "
            f"veio de lá. Foram {_n(kills)} kills de {len(s.kills)} espécies."
        )
    else:
        kind = "Foi um tour, não uma hunt parada" if len(a.stops) >= 5 else "A sessão se dividiu entre lugares"
        out.append(f"{kind}: {_n(kills)} kills de {len(s.kills)} espécies, em {len(a.stops)} lugares prováveis.")
        if len(top) > 1:
            xp, k = sum(t.xp for t in top), sum(t.kills for t in top)
            out.append(
                f"{_join([t.place.title for t in top])} deram {_pct(xp, a.base_xp)} da XP de monstro "
                f"com {_pct(k, kills)} das kills."
            )
    return out


def _character(a: HuntAnalysis) -> list[str]:
    s, c = a.record.session, a.record.character
    out = []
    if c:
        world = f" ({c.world})" if c.world else ""
        out.append(f"- **[fato]** O log do cliente mostra **{c.name}**{world} logado desde {c.login:%d/%m %H:%M:%S}.")
        if c.vocation:
            skills = f", com {_join(c.skills)} na barra de status" if c.skills else ""
            out.append(f"- **[dedução]** Vocação: **{c.vocation}**, pela letra inicial do preset da Wheel{skills}.")
    else:
        out.append("- Nenhum login no log do cliente cobre a sessão inteira, então o personagem fica em aberto.")
    if s.damage and a.total_hp:
        ratio = s.damage / a.total_hp
        base = f"o dano causado é {ratio:.0%} do HP somado de tudo que morreu"
        if ratio >= 0.9:
            out.append(f"- **[dedução]** Jogou solo: {base}.")
        else:
            out.append(f"- **[dedução]** Teve ajuda (party, summon ou outro jogador): {base}.")
    if s.damage and s.healing is not None:
        ratio = s.healing / s.damage
        note = " Pouco apanho para o lugar." if ratio < 0.1 else " Apanhou bastante." if ratio > 0.5 else ""
        out.append(f"- **[fato]** A cura foi {ratio:.0%} do dano causado.{note}")
    return out


def _route(a: HuntAnalysis) -> list[str]:
    out = []
    if a.legs:
        out += [
            "Horários da última gravação de cada quadrante do minimapa. Área revisitada depois da sessão "
            "perde o horário, então a lista pode ter buracos.",
            "",
            "| Horário | Andares (z) | Lugares possíveis |",
            "|---|---|---|",
        ]
        for leg in a.legs:
            first, last = f"{leg.visits[0].at:%H:%M}", f"{leg.visits[-1].at:%H:%M}"
            when = first if first == last else f"{first} a {last}"
            floors = sorted({v.z for v in leg.visits})
            span = str(floors[0]) if len(floors) == 1 else f"{floors[0]} a {floors[-1]}"
            v = leg.visits[0]
            where = ", ".join(leg.places) or f"sem lugar na wiki (perto de {v.x + 128},{v.y + 128},{v.z})"
            out.append(f"| {when} | {span} | {'perto de ' if leg.nearby else ''}{where} |")
    else:
        out.append("O minimapa não guarda mais nenhum horário desta sessão.")
    out += ["", "Pelas criaturas mortas, do que mais deu XP para o que menos deu:", ""]
    for st in a.stops:
        city = f" ({st.place.city})" if st.place.city else ""
        line = f"- **{st.place.title}**{city}: {len(st.matched)} das {len(st.place.creatures)} espécies de lá morreram"
        if st.exclusive:
            line += f"; na wiki, {_join(st.exclusive)} só aparece na lista de lá"
        if st.seen_on_map:
            line += "; o minimapa registra passagem pela região"
        if st.also:
            line += f"; {_join(st.also)} explica{'m' if len(st.also) > 1 else ''} igualmente bem"
        out.append(line + ".")
    if a.hints:
        out += ["", "Espécies sem lugar definido, com 15 kills ou mais:", ""]
        for n, spots in a.hints.items():
            out.append(f"- {n} ({a.record.session.kills[n]}): {', '.join(spots) or 'a wiki não diz onde'}.")
    return out


def _area_table(a: HuntAnalysis) -> list[str]:
    out = ["| Lugar | Kills | XP base | % da XP | Loot NPC esperado | Espécies contadas aqui |", "|---|---|---|---|---|---|"]
    rows: list[Stop] = [*a.stops, *([a.scattered] if a.scattered.kills else [])]
    for st in rows:
        names = ", ".join(st.owned[:5]) + (f" e mais {len(st.owned) - 5}" if len(st.owned) > 5 else "")
        out.append(
            f"| {st.place.title} | {_n(st.kills)} | {_n(st.xp)} | {_pct(st.xp, a.base_xp)} | ~{_k(st.loot)} | {names} |"
        )
    return out


def _xp(a: HuntAnalysis) -> list[str]:
    s = a.record.session
    if s.raw_xp is None:
        return [f"As kills somam {_n(a.base_xp)} de XP base. A exportação não traz a Raw XP."]
    extra = s.raw_xp - a.base_xp
    out = [f"As kills somam {_n(a.base_xp)} de XP base e a Raw XP foi {_n(s.raw_xp)}."]
    if a.unknown_creatures:
        out[0] += f" Sem XP na wiki: {_join(a.unknown_creatures)}."
    if extra > 0.05 * s.raw_xp:
        out += ["", f"**Sobram {_n(extra)} ({_pct(extra, s.raw_xp)})** que os monstros não explicam.", ""]
        levels = [f"{n} no level ~{lv}" for n, lv in task_levels(extra)]
        if levels:
            out.append(
                "- **[hipótese]** XP de tasks do Task Board. Se fosse só weekly task, pela fórmula da wiki "
                f"seriam {' ou '.join(levels)}."
            )
        else:
            out.append("- **[hipótese]** XP de task ou quest.")
        if a.boosted:
            names = sorted({c for c, *_ in a.boosted})
            out.append(f"- **[hipótese]** Boosted creature também dobra a XP; veja {_join(names)} em Dinheiro.")
    elif extra < -0.05 * s.raw_xp:
        out += ["", f"A Raw XP ficou {_n(-extra)} abaixo da soma, o que combina com XP dividida em party."]
    else:
        out += ["", "As duas contas batem: a XP veio dos monstros."]
    if s.xp is not None and s.xp > s.raw_xp:
        bonus = s.xp - s.raw_xp
        out += ["", f"Os bônus somaram {_n(bonus)} por cima da Raw ({_pct(bonus, s.raw_xp)})."]
        if a.base_xp and bonus < 0.45 * a.base_xp:
            out[-1] += f" Com stamina verde (+50%), isso cobre {_pct(2 * bonus, a.base_xp)} da XP de monstro."
    return out


def _money(a: HuntAnalysis) -> list[str]:
    s = a.record.session
    out = []
    if s.loot is not None and s.supplies is not None:
        h = s.hours or 1
        net, npc_net = s.loot - s.supplies, a.npc_total - s.supplies
        out += [
            "| | Analyzer | Vendendo tudo para NPC |",
            "|---|---|---|",
            f"| Loot | {_n(s.loot)} | {_n(a.npc_total)} |",
            f"| Supplies | {_n(s.supplies)} | {_n(s.supplies)} |",
            f"| Lucro | {_n(net)} | {_n(npc_net)} |",
            f"| Lucro/h | ~{_k(net / h)} | ~{_k(npc_net / h)} |",
            "",
            f"- {_n(a.coins)} do loot é moeda.",
        ]
    if a.expected_loot:
        ratio = a.npc_total / a.expected_loot
        luck = "dentro do normal" if 0.85 <= ratio <= 1.15 else "acima do normal" if ratio > 1 else "abaixo do normal"
        out.append(f"- Loot {luck}: {_k(a.npc_total)} contra ~{_k(a.expected_loot)} esperados, a preço de NPC.")
    if a.potions:
        count = sum(q for q, _ in a.potions)
        cost = sum(q * i.npc_price for q, i in a.potions)
        out.append(f"- {count} poções dropadas: NPC não compra, mas custariam {_n(cost)} para comprar.")
    for creature, item, got, expected in a.boosted:
        out.append(
            f"- **[hipótese]** {creature} com loot acima do normal ({got} {item}, ~{expected:.0f} esperados): "
            "boosted ou prey de loot."
        )
    if a.market:
        out += ["", "### Conferir no Market antes de vender", ""]
        out += [f"- {q}x {i.name}: {why}." for q, i, why in a.market]
    cut = min(MIN_SALE, sum(x.total for x in a.sales) // 20)
    big = [x for x in a.sales if x.total >= cut]
    if big:
        out += ["", "### NPC", "", *(["Sem os itens da lista acima.", ""] if a.market else []), "| NPC | Onde | Total | O quê |", "|---|---|---|---|"]
        for x in big:
            names = ", ".join(f"{q} {i.name}" for q, i in x.items[:6])
            more = f" e mais {len(x.items) - 6}" if len(x.items) > 6 else ""
            rank = ""
            if x.conditional:
                rank = " (exige rank)" if len(x.conditional) == len(x.items) else " (parte exige rank)"
            out.append(f"| {x.npc}{rank} | {x.where} | {_n(x.total)} | {names}{more} |")
        rest = sum(x.total for x in a.sales) - sum(x.total for x in big)
        if rest:
            out += ["", f"O resto, espalhado por NPCs que pagariam menos de {_n(cut)} cada, soma {_n(rest)}."]
    if a.delivery:
        out += ["", "### Servem para Delivery Task", "", ", ".join(f"{q} {i.name}" for q, i in a.delivery) + "."]
    if a.left_behind:
        out += ["", "### Esperado, mas fora do loot", ""]
        out.append("Pela quantidade de kills deveriam ter caído. Ou ficaram no chão, ou a lista de loot os ignora: ")
        out[-1] += ", ".join(f"~{q:.0f} {i.name} ({_n(i.npc_value)} gp)" for q, i in a.left_behind) + "."
    if a.junk:
        out += ["", "### Quase sem valor em NPC (até 10 gp cada)", "", ", ".join(i.name for _, i in a.junk) + "."]
    return out


def render(a: HuntAnalysis) -> str:
    s = a.record.session
    minutes = round((s.end - s.start).total_seconds() // 60)
    out = [
        f"# Sessão de {s.start:%d/%m/%Y}, {s.start:%H:%M} às {s.end:%H:%M} ({minutes // 60}h{minutes % 60:02d})",
        "",
        "Gerado por `compendium-tibia hunt-report` a partir da TibiaWiki local e dos arquivos do cliente.",
        "**[fato]** saiu direto dos dados, **[dedução]** é cruzamento, **[hipótese]** não dá para confirmar.",
        "",
        "## Conclusão",
        "",
        *_headline(a),
    ]
    for title, body in (
        ("Quem jogou", _character(a)),
        ("Por onde passou", _route(a)),
        ("O que rendeu", _area_table(a)),
        ("XP", _xp(a)),
        ("Dinheiro", _money(a)),
    ):
        out += ["", f"## {title}", "", *body]
    out += [
        "",
        "## Limites",
        "",
        "- Cada espécie é contada em um lugar só, mesmo quando existe em vários. Com isso a XP por lugar é aproximada.",
        "- O projeto não tem preço de Market. Os valores de NPC e as taxas de drop são os da wiki EN.",
    ]
    if a.variants:
        names = [f"{n} ({v})" for n, v in a.variants]
        out.append(f"- Nome do analyzer associado a uma variante da wiki: {_join(names)}.")
    if a.unknown_items:
        out.append(f"- Itens que não achei na wiki, contados como 0: {_join(a.unknown_items)}.")
    if a.no_drop_stats:
        out.append(f"- Sem estatística de drop na wiki: {_join(a.no_drop_stats)}.")
    return "\n".join(out) + "\n"
