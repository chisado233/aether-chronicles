# -*- coding: utf-8 -*-
"""
Dual Geographic & Diplomatic Fog-of-War Briefing Builder + Runtime Leak Auditor.

Enforces strict information isolation for each Saintess:
- Exact hard ledger for own Saintess, civilization, owned provinces, held relics, alive heroes, and own treaties.
- Border neighbor provinces & scouted intel_provinces are visible; distant provinces remain in Fog of War
  (their exact mana_crystals, faith, hidden relics, and secret treaties are NEVER revealed).
- Runtime `audit_fog` guarantees 0 leaks of third-party private astral letters (with `twin_message_skips`),
  0 leaks of third-party secret treaties (`is_public=False`), and 0 leaks of third-party private_card_md lines.
"""
from __future__ import annotations

import re
from typing import Any, Iterable

from .ledger import CivLedger
from .models import PROSPERITY_LABELS, ChronicleEvent, CivWorldState

_SECTION_HEADERS: frozenset[str] = frozenset(
    {
        "【圣女密录·族运暗账】",
        "【外交心证】",
        "【后手与秘策】",
    }
)

_GENERIC_PLACEHOLDER_LINES: frozenset[str] = frozenset(
    {
        "- 核心战略：初临艾瑟尔大陆，先稳固疆土、积攒信仰与魔晶，伺机夺取周边圣物。",
        "- 尚未与远方诸圣女深入交锋，保持警惕。",
        "- 合理规划圣眠周期，保住寿元以图九阶半神乃至十阶真神。",
        "- 无。",
        "暂无",
        "无",
    }
)


def _normalize_text(text: str) -> str:
    return re.sub(r"[\s，。！？、；：,.!?;:\"'`~()（）【】\[\]]+", "", str(text or "")).strip().lower()


def compute_visible_provinces(
    state: CivWorldState,
    saintess_id: str,
) -> tuple[set[str], set[str], set[str]]:
    """Return ``(owned_ids, border_ids, intel_ids)`` for a Saintess."""
    s = state.saintesses.get(saintess_id)
    if s is None:
        return set(), set(), set()

    # Own provinces + vassal provinces
    my_civs = {s.civ_id}
    for cid, civ in state.civilizations.items():
        if civ.status == "vassal" and civ.overlord == s.civ_id:
            my_civs.add(cid)

    owned: set[str] = {
        pid for pid, p in state.provinces.items() if p.owner_civ_id in my_civs
    }
    border: set[str] = set()
    for pid in owned:
        prov = state.provinces.get(pid)
        if prov:
            for nb in prov.neighbors:
                if nb in state.provinces and nb not in owned:
                    border.add(nb)

    intel: set[str] = {
        pid
        for pid in s.intel_provinces
        if pid in state.provinces and pid not in owned and pid not in border
    }
    return owned, border, intel


def filter_visible_events(
    state: CivWorldState,
    saintess_id: str,
    events: Iterable[ChronicleEvent] | None,
) -> list[ChronicleEvent]:
    """Return ONLY chronicle events visible to ``saintess_id`` under fog-of-war."""
    if not events:
        return []
    owned, border, intel = compute_visible_provinces(state, saintess_id)
    vis_provs = owned | border | intel
    s = state.saintesses.get(saintess_id)
    my_civ = s.civ_id if s else ""

    out: list[ChronicleEvent] = []
    for ev in events:
        vis = str(ev.visibility or "public").lower()
        if vis == "public":
            out.append(ev)
        elif vis == "regional":
            if (
                saintess_id in ev.visible_to
                or saintess_id in ev.saintesses
                or (my_civ and my_civ in ev.civs)
                or (ev.province_id and ev.province_id in vis_provs)
            ):
                out.append(ev)
        elif vis == "private":
            if saintess_id in ev.visible_to:
                out.append(ev)
    return out


def build_inbox_md(state: CivWorldState, saintess_id: str, max_items: int = 8) -> str:
    """Render ``saintess_id``'s strictly private astral inbox as Markdown."""
    s = state.saintesses.get(saintess_id)
    if s is None or not s.inbox:
        return "暂无星界密信。"
    lines: list[str] = []
    for msg in s.inbox[-max_items:]:
        tag = "未读" if not msg.read else "已读"
        if msg.sender_id in state.saintesses:
            sender = f"{state.saintesses[msg.sender_id].name}（{state.saintesses[msg.sender_id].nickname}）"
        elif msg.sender_id == "system":
            sender = "星球意志·艾瑟尔"
        else:
            sender = msg.sender_id
        lines.append(f"- [{tag}][圣历 {msg.year} 年] 来自 {sender}：{msg.content}")
    return "\n".join(lines)


def _civ_label(state: CivWorldState, cid: str) -> str:
    if not cid:
        return "无主荒野"
    c = state.civilizations.get(cid)
    if c is None:
        return cid
    return f"{c.name}({c.race_name})"


def _rough_strength_band(power: int) -> str:
    if power >= 900:
        return "雄踞一方（极强）"
    if power >= 550:
        return "兵强马壮（强）"
    if power >= 320:
        return "军势稳健（中）"
    return "兵力薄弱（弱）"


def build_saintess_briefing(
    state: CivWorldState,
    saintess_id: str,
    events: Iterable[ChronicleEvent] | None = None,
    *,
    wake_reason: str = "",
) -> str:
    """Build a crisp (~2,000-3,200 char) fog-filtered briefing for a waking Saintess."""
    s = state.saintesses.get(saintess_id)
    if s is None:
        return ""
    civ = state.civilizations.get(s.civ_id)
    if civ is None:
        return ""

    owned_ids, border_ids, intel_ids = compute_visible_provinces(state, saintess_id)
    elapsed = max(0, int(state.year - s.last_wake_year))

    sections: list[str] = []

    # 1. Awakening banner & slumber delta
    if state.year == 0:
        banner = (
            f"### 【创世降临 · 圣历 0 年】\n"
            f"星球意志「艾瑟尔」降下神性火种，你作为 **{civ.name}（{civ.race_name}）** 的初始圣女首次降临人间！"
        )
    else:
        reason_part = f"（唤醒缘由：{wake_reason}）" if wake_reason else ""
        banner = (
            f"### 【苏醒时刻 · 圣历 {state.year} 年】\n"
            f"距离你上次降临/入眠已过去 **{elapsed} 年**，此刻是圣历 **{state.year} 年**{reason_part}！"
        )
    sections.append(banner)

    # 1.5 Own Civilization Evolution & Rise/Fall Dashboard (v2 top panel)
    eff_ceiling = civ.effective_race_ceiling(state.year)
    max_s_tier = min(10, min(int(civ.bloodline_cap) + 1, eff_ceiling + 2))
    era_stage = civ.current_era_stage()
    prosp_lbl = PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)
    init_set = set(civ.initial_traits or [])
    innate_traits = [t for t in civ.traits if t in init_set] or list(civ.initial_traits)
    evolved_traits = [t for t in civ.traits if t not in init_set]
    cap_hint = (
        "（⚠ 已触及当前血脉天花板，须推进血脉破限工程打破上限！）"
        if civ.race_tier >= civ.bloodline_cap
        else (
            f"（受自然成长期制约，圣历{state.year}年最高可至 Lv.{eff_ceiling}）"
            if eff_ceiling < civ.bloodline_cap
            else ""
        )
    )
    evo_panel = [
        f"### 【本族演化与兴衰面板 · {civ.name}（{civ.race_name}）】",
        f"- **文明时代形态**：**「{era_stage}」** | **国运兴衰**：**{prosp_lbl}** | **凡人王朝与执政者**：{civ.current_dynasty or '初创执政院'} · {civ.mortal_ruler or '长老会'}",
        (
            f"- **血脉与发育双轨**：族阶 **`Lv.{civ.race_tier}`** / 自然成熟上限 **`Lv.{eff_ceiling}`** / "
            f"血脉上限 **`Cap.{civ.bloodline_cap}`**（初始 Cap.{civ.initial_bloodline_cap} · 满熟周期 {civ.maturation_years} 年）| "
            f"血脉破限进度 **`{civ.bloodline_evolution_progress}%`**{cap_hint}"
        ),
        f"- **血脉演进路线**：{civ.bloodline_path or '本族自主演化'}（{civ.growth_profile or '稳步成长'}）",
        (
            f"- **先天底色特质**：{'、'.join(innate_traits) if innate_traits else '暂无'} | "
            f"**已演化后天特质**：{'、'.join(evolved_traits) if evolved_traits else '尚未破限烙印'}"
        ),
    ]
    eco_tags = CivLedger.describe_ecology_constraints(state, civ)
    if eco_tags:
        evo_panel.append(f"- **本族生态物理限制**：{' / '.join(eco_tags)}（演化对应特质或升至高阶方可突破）")
    if civ.evolution_log:
        recent_evo = civ.evolution_log[-3:]
        ms_str = "；".join(f"[圣历{e.get('year', 0)}年]{e.get('title', '')}" for e in recent_evo)
        evo_panel.append(f"- **最近演化里程碑**：{ms_str}")

    # Public continental Hegemon rivalry banner (100% fog-safe: uses public territory/relic/tier gap only!)
    cur_heg = (state.custom_data or {}).get("_current_hegemon")
    if isinstance(cur_heg, dict) and cur_heg.get("civ_id") in state.civilizations:
        heg_cid = str(cur_heg["civ_id"])
        heg_civ = state.civilizations[heg_cid]
        heg_s = state.saintess_by_civ(heg_cid)
        heg_provs = len(state.civ_provinces(heg_cid))
        heg_relics = len(state.civ_relics(heg_cid))
        heg_tier = int(heg_s.tier) if heg_s else 1
        reign_y = max(0, int(state.year) - int(cur_heg.get("since_year", state.year)))
        if heg_cid == civ.civ_id:
            overload_warn = (
                "（⚠ 帝国过载警告：连霸多年或疆土极度膨胀，警惕边疆叛乱、内政反噬与诸国合纵围剿！）"
                if (reign_y >= 30 or heg_provs >= 9)
                else "（诸强正虎视眈眈，务必以强势扩张与血脉突破守住霸权！）"
            )
            evo_panel.append(
                f"- **👑 当世大陆霸主**：你正加冕当世霸主（已称霸 `{reign_y}` 年 · 实控 `{heg_provs}` 省 / `{heg_relics}` 件圣物）{overload_warn}"
            )
        else:
            my_provs = len(owned_ids)
            my_relics = len(state.civ_relics(civ.civ_id))
            evo_panel.append(
                f"- **⚔ 当世大陆霸主与差距**：**{heg_civ.name}**（{heg_s.name if heg_s else ''} · 「{heg_civ.current_era_stage()}」，已称霸 `{reign_y}` 年 · `{heg_provs}` 省 / `{heg_relics}` 件圣物 / 圣女 Lv.{heg_tier}）"
                f" | 你与霸主差距：行省 `{my_provs - heg_provs:+d}`、圣物 `{my_relics - heg_relics:+d}`、圣女阶位 `{s.tier - heg_tier:+d}` —— 切忌坐视其独大，积极合纵反霸、抢夺圣物或趁虚出击！"
            )
    sections.append("\n".join(evo_panel))

    # 2. World Ender / Epoch Lord red alert (always globally visible)
    active_wes = state.active_world_enders()
    active_els = state.active_epoch_lords()
    if active_wes:
        we_lines = ["### 【灭世警报 · 世界毁灭者降临！】"]
        for we in active_wes:
            p_names = "、".join(
                state.provinces[pid].name for pid in we.provinces if pid in state.provinces
            )
            kind_lbl = "虚空终极星神" if we.kind == "apocalypse_god" else "世界毁灭者"
            we_lines.append(
                f"- **{we.name}**（{we.tier} 阶{kind_lbl} | HP `{we.hp}/{we.max_hp}` | 肆虐区域：{p_names}）：{we.desc}"
            )
        sections.append("\n".join(we_lines))
    elif active_els:
        el_lines = ["### 【纪元大劫警报 · 灾厄领主现世！】"]
        for el in active_els:
            p_names = "、".join(
                state.provinces[pid].name for pid in el.provinces if pid in state.provinces
            )
            el_lines.append(
                f"- **{el.name}**（{el.tier} 阶纪元灾厄领主 | HP `{el.hp}/{el.max_hp}` | 肆虐区域：{p_names}）：{el.desc}"
            )
        sections.append("\n".join(el_lines))

    # 3. Public headlines & macro continental board (fog-safe: no distant exact mana/faith/secret relics)
    pub_lines = ["### 【公开大陆编年史头条与可见近期事件】"]
    recent_pub = state.public_headlines[-6:]
    if recent_pub:
        for h in recent_pub:
            pub_lines.append(f"- {h}")
    else:
        pub_lines.append("- 蒙昧纪元初开，九大圣女文明与十大中立土著初现艾瑟尔大陆。")

    vis_events = filter_visible_events(state, saintess_id, events)
    recent_vis = [e for e in vis_events if e.type not in ("SIM_START", "ATLAS_TICK")][-5:]
    if recent_vis:
        for ev in recent_vis:
            pub_lines.append(f"- [圣历{ev.year}年] {ev.headline}")

    # Macro board: public province counts, era stages & extinct civs ONLY (no hidden stats)
    board_bits: list[str] = []
    for sid_other, s_other in state.saintesses.items():
        c_other = state.civilizations.get(s_other.civ_id)
        if not c_other:
            continue
        pcount = len(state.civ_provinces(c_other.civ_id))
        if c_other.status == "extinct":
            board_bits.append(f"{s_other.name}({c_other.race_name}:已灭族)")
        else:
            st_tag = "真神" if s_other.tier >= 10 else ("半神" if s_other.tier == 9 else f"{s_other.tier}阶")
            sl_tag = "圣眠" if s_other.state == "sleeping" else ("陨落" if s_other.state == "fallen" else "清醒")
            board_bits.append(
                f"{s_other.name}({c_other.race_name}·{c_other.current_era_stage()}/{st_tag}/{sl_tag}/{pcount}省)"
            )
    pub_lines.append("- **九圣女公开声望格局**：" + " | ".join(board_bits))
    sections.append("\n".join(pub_lines))

    # 4. Own Exact Hard Ledger (NO internal pXX_ / relic_ / tr_ machine IDs exposed to Saintess!)
    life_str = "永生(99999年)" if s.tier >= 10 else f"{s.lifespan_remaining:.1f} 年"
    conds_str = "；".join(s.wake_conditions) if s.wake_conditions else "未设"
    last_asc_txt = f"圣历{s.last_ascension_year}年" if s.last_ascension_year >= 0 else "尚未破境"
    own_lines = [
        f"### 【本族精确硬台账 · {civ.name}（{civ.race_name}）】",
        (
            f"- **圣女自身**：{s.name}（{s.nickname}）| 阶位 **`Lv.{s.tier}/10`**（受本族血脉发育约束当前最高可冲 `Lv.{max_s_tier}`，上次破境：{last_asc_txt}）"
            f" | 剩余寿元 **`{life_str}`** | 年龄 `{s.age:.0f}岁` | 已圣眠 `{s.sleep_count}次` / 敲钟 `{s.emergency_wake_count}次`"
        ),
        f"- **当前圣钟紧急唤醒条件**：{conds_str}",
        f"- **文明国力**：人口 `{civ.population:,}` | 魔晶 `{civ.mana_crystals}` | 信仰 `{civ.faith}` | 军力 `{civ.military_power}` | 族阶 `Lv.{civ.race_tier}/Cap.{civ.bloodline_cap}` | 政治状态 `{civ.status}`"
        + (f"（宗主：{_civ_label(state, civ.overlord)}）" if civ.overlord else ""),
    ]

    # Owned provinces (Chinese names only, hide internal pXX_xxx IDs!)
    own_provs = [state.provinces[pid] for pid in sorted(owned_ids)]
    prov_strs: list[str] = []
    for p in own_provs:
        cap = "★首都" if p.is_capital else ""
        sc = "[焦土]" if p.scorched else ""
        w = f" 奇观:{','.join(p.wonders)}" if p.wonders else ""
        prov_strs.append(
            f"**{p.name}**{cap}{sc}({p.terrain},人口{p.population:,},魔脉{p.mana_density},{p.resource_tag}{w})"
        )
    own_lines.append(f"- **本族实控行省（{len(own_provs)} 块）**：" + ("；".join(prov_strs) if prov_strs else "无！濒临灭族！"))

    # Held relics (Chinese names only, showing Law 5 manifested tier / seal state)
    held_relics = state.civ_relics(civ.civ_id)
    host_t = CivLedger.civ_max_combat_tier(state, civ.civ_id)
    if held_relics:
        r_strs = []
        for r in held_relics:
            if r.is_divinity_shard and r.sealed:
                r_strs.append(f"「{r.name}」(Lv.{r.tier}·太古封印中)")
            else:
                eff_t = r.effective_power_tier(host_t)
                tier_txt = f"显化Lv.{eff_t}/本源Lv.{r.tier}" if eff_t < r.tier else f"Lv.{r.tier}"
                r_strs.append(f"「{r.name}」({tier_txt}:{r.power_desc})")
        own_lines.append("- **本族持有圣物**：" + "；".join(r_strs))
    else:
        own_lines.append("- **本族持有圣物**：暂无（夺取周边圣物可大幅助益破境渡劫、血脉破限与冲刺 9/10 阶！）")

    # Alive heroes
    heroes = state.civ_heroes(civ.civ_id, alive_only=True)
    if heroes:
        h_strs = [f"{h.name}·{h.title}({h.tier}阶,{h.age}/{h.max_age}岁,忠诚{h.loyalty})" for h in heroes]
        own_lines.append("- **在世具名英雄**：" + "；".join(h_strs))
    else:
        own_lines.append("- **在世具名英雄**：暂无。")

    # Own treaties & wars (both public and private treaties we are a party to!)
    own_treaties = [
        t for t in state.treaties.values() if t.status == "active" and civ.civ_id in t.parties
    ]
    if own_treaties:
        t_strs = []
        for t in own_treaties:
            others = "、".join(_civ_label(state, p) for p in t.parties if p != civ.civ_id)
            vis_tag = "私密" if not t.is_public else "公开"
            t_strs.append(f"[{t.kind}/{vis_tag}] 对 {others}（{t.terms}）")
        own_lines.append("- **本族外交条约与战事**：" + "；".join(t_strs))
    else:
        own_lines.append("- **本族外交条约与战事**：暂无有效条约或战争。")

    sections.append("\n".join(own_lines))

    # 5. Geographic Fog-Filtered Neighbors & Scouted Intel (Chinese names only, hide pXX_xxx!)
    fog_lines = ["### 【视野情报 · 边境邻省与斥候探明区域】"]
    for pid in sorted(border_ids):
        p = state.provinces[pid]
        owner_str = _civ_label(state, p.owner_civ_id)
        if p.owner_civ_id in state.civilizations:
            oc = state.civilizations[p.owner_civ_id]
            owner_str += f" [{_rough_strength_band(oc.military_power)}]"
        rel_here = [r for r in state.relics.values() if r.province_id == pid]
        rel_tag = (
            " | 感应圣物:"
            + ",".join(
                f"「{r.name}」{'[太古封印]' if (r.is_divinity_shard and r.sealed) else ''}"
                for r in rel_here
            )
            if rel_here
            else ""
        )
        fog_lines.append(
            f"- [边境] **{p.name}**({p.terrain},魔脉{p.mana_density},{p.resource_tag}) — 归属：{owner_str}{rel_tag}"
        )

    for pid in sorted(intel_ids):
        p = state.provinces[pid]
        owner_str = _civ_label(state, p.owner_civ_id)
        rel_here = [r for r in state.relics.values() if r.province_id == pid]
        rel_tag = (
            " | 圣物情报:"
            + ",".join(
                f"「{r.name}」{'[太古封印]' if (r.is_divinity_shard and r.sealed) else ''}"
                for r in rel_here
            )
            if rel_here
            else ""
        )
        fog_lines.append(f"- [斥候探明] **{p.name}**({p.terrain}) — 归属：{owner_str}{rel_tag}")

    hidden_count = max(0, len(state.provinces) - len(owned_ids) - len(border_ids) - len(intel_ids))
    fog_lines.append(
        f"- （其余 **{hidden_count}** 块远方行省笼罩在战争迷雾中：远方文明的精确魔晶、信仰、私密同盟与隐藏圣物均不可见。）"
    )

    # Public third-party treaties
    pub_third = [
        t
        for t in state.treaties.values()
        if t.status == "active" and t.is_public and civ.civ_id not in t.parties
    ]
    if pub_third:
        pt_strs = [
            f"[{t.kind}] {' vs '.join(_civ_label(state, p) for p in t.parties)}（{t.terms}）"
            for t in pub_third[-6:]
        ]
        fog_lines.append("- **公开大陆外交/战报**：" + "；".join(pt_strs))
    sections.append("\n".join(fog_lines))

    # 6. Private Astral Inbox (keep literal substring `私信收件箱` for driver deduplication!)
    sections.append(f"### 【星界私信收件箱】\n{build_inbox_md(state, saintess_id, max_items=8)}")

    # 7. Own Private Card & Memories
    card_lines = ["### 【你的私有圣女密录与近期记忆】"]
    if s.private_card_md.strip():
        card_lines.append(s.private_card_md.strip()[:700])
    if s.memories:
        card_lines.append("**近期记忆**：")
        for m in s.memories[-6:]:
            card_lines.append(f"- {m}")
    sections.append("\n".join(card_lines))

    return "\n\n".join(sections)


def audit_fog(
    state: CivWorldState,
    saintess_id: str,
    briefing_md: str,
    *,
    audit_store: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Runtime Fog-of-War leak auditor checking inbox, private treaties, and private cards."""
    s = state.saintesses.get(saintess_id)
    if s is None:
        return {"ok": True, "leaks": [], "twin_message_skips": 0}

    my_civ_id = s.civ_id
    briefing_text = str(briefing_md or "")
    briefing_norm = _normalize_text(briefing_text)
    public_treaty_terms = [
        str(t.terms or "") for t in state.treaties.values() if t.is_public
    ]
    public_corpus = "\n".join(
        [state.public_chronicle_md or "", *state.public_headlines, *public_treaty_terms]
    )
    public_norm = _normalize_text(public_corpus)
    own_card_norm = _normalize_text(s.private_card_md or "")
    own_mem_norm = _normalize_text("\n".join(s.memories))

    # Legitimately known astral messages (received OR sent by saintess_id)
    known_msg_norms: list[str] = []
    for m in s.inbox:
        nm = _normalize_text(m.content)
        if nm:
            known_msg_norms.append(nm)
    for other_sid, other in state.saintesses.items():
        if other_sid == saintess_id:
            continue
        for m in other.inbox:
            if m.sender_id == saintess_id:
                nm = _normalize_text(m.content)
                if nm:
                    known_msg_norms.append(nm)

    leaks: list[dict[str, Any]] = []
    twin_skips = 0

    for other_sid, other in state.saintesses.items():
        if other_sid == saintess_id:
            continue

        # 1. Third-party private astral messages
        for msg in other.inbox:
            if msg.sender_id == saintess_id or msg.recipient_id == saintess_id:
                continue
            raw_content = str(msg.content or "").strip()
            msg_norm = _normalize_text(raw_content)
            if len(msg_norm) < 12:
                continue
            if msg_norm in public_norm:
                continue
            is_twin = any(
                (msg_norm == km)
                or (len(msg_norm) >= 12 and msg_norm in km)
                or (len(km) >= 12 and km in msg_norm)
                for km in known_msg_norms
            )
            if is_twin:
                twin_skips += 1
                continue
            if raw_content in briefing_text or msg_norm in briefing_norm:
                leaks.append(
                    {
                        "kind": "third_party_inbox_leak",
                        "viewer": saintess_id,
                        "owner": other_sid,
                        "msg_id": msg.msg_id,
                        "snippet": raw_content[:80],
                    }
                )

        # 2. Exclusive lines from other Saintess's private_card_md
        for raw_line in (other.private_card_md or "").splitlines():
            line = raw_line.strip()
            if not line or line in _SECTION_HEADERS or line in _GENERIC_PLACEHOLDER_LINES:
                continue
            line_norm = _normalize_text(line)
            if len(line_norm) < 16:
                continue
            if (
                line_norm in public_norm
                or line_norm in own_card_norm
                or line_norm in own_mem_norm
                or any(line_norm in km for km in known_msg_norms)
            ):
                continue
            if line in briefing_text or line_norm in briefing_norm:
                leaks.append(
                    {
                        "kind": "private_card_leak",
                        "viewer": saintess_id,
                        "owner": other_sid,
                        "snippet": line[:80],
                    }
                )

        # 3. Optional test secret marker
        marker = str((other.meta or {}).get("secret_marker") or "").strip()
        if marker and marker in briefing_text:
            leaks.append(
                {
                    "kind": "secret_marker_leak",
                    "viewer": saintess_id,
                    "owner": other_sid,
                    "snippet": marker[:80],
                }
            )

    # 4. Third-party private treaties (is_public=False)
    for tr in state.treaties.values():
        if tr.is_public:
            continue
        if my_civ_id in tr.parties:
            continue
        tid = str(tr.treaty_id or "").strip()
        if len(tid) >= 6 and tid in briefing_text:
            leaks.append(
                {
                    "kind": "private_treaty_leak",
                    "viewer": saintess_id,
                    "parties": list(tr.parties),
                    "treaty_id": tid,
                    "snippet": tid[:80],
                }
            )
            continue
        raw_terms = str(tr.terms or "").strip()
        terms_norm = _normalize_text(raw_terms)
        if (
            len(terms_norm) >= 14
            and terms_norm not in public_norm
            and terms_norm not in own_card_norm
            and terms_norm not in own_mem_norm
            and not any(terms_norm in km for km in known_msg_norms)
            and (raw_terms in briefing_text or terms_norm in briefing_norm)
        ):
            leaks.append(
                {
                    "kind": "private_treaty_terms_leak",
                    "viewer": saintess_id,
                    "parties": list(tr.parties),
                    "treaty_id": tid,
                    "snippet": raw_terms[:80],
                }
            )

    if isinstance(audit_store, dict):
        audit_store["checks"] = int(audit_store.get("checks", 0)) + 1
        audit_store["leaks"] = int(audit_store.get("leaks", 0)) + len(leaks)
        audit_store["twin_message_skips"] = int(audit_store.get("twin_message_skips", 0)) + twin_skips
        if leaks:
            details = audit_store.setdefault("details", [])
            if isinstance(details, list):
                details.extend(leaks)

    return {
        "ok": len(leaks) == 0,
        "leaks": leaks,
        "twin_message_skips": twin_skips,
    }
