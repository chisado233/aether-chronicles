# -*- coding: utf-8 -*-
"""
Health Auditor & Chronicle War Report Exporter for 《星骸纪元：九圣女文明史》.

Exports:
- `health_check.json`    (structured invariants, Fog-of-War leak count, WorldMaster & client stats, leaderboard)
- `chronicle_report.md`  (epic Markdown chronicle with 9 Saintesses Pantheon leaderboard, neutral fates,
                          relic holdings & seal states, tiered calamity logs, and decade-by-decade highlights + oracles)
"""
from __future__ import annotations

import json
import os
from collections import Counter
from pathlib import Path
from typing import Any

from .ledger import CivLedger
from .models import PROSPERITY_LABELS, ChronicleEvent, CivWorldState


def _format_contributors(state: CivWorldState, contributors: dict[str, int] | None) -> str:
    """P2-A: Render calamity damage contributors using Chinese civilization names instead of raw Python dicts."""
    if not contributors:
        return "暂无出战记录"
    ranked = sorted(contributors.items(), key=lambda kv: (-int(kv[1]), str(kv[0])))
    parts: list[str] = []
    for cid, dmg in ranked:
        if int(dmg) <= 0:
            continue
        civ = state.civilizations.get(cid)
        cname = civ.name if civ else str(cid)
        parts.append(f"{cname} {int(dmg)}")
    return " / ".join(parts) if parts else "暂无出战记录"


def _truncate_sentence(text: str, max_len: int = 160) -> str:
    """P2-A: Truncate oracle speech cleanly at sentence-ending punctuation without leaving broken half-phrases."""
    clean = " ".join(str(text or "").strip().split())
    if len(clean) <= max_len:
        return clean
    window = clean[:max_len]
    best = -1
    for punc in ("。", "！", "？", "；", "!", "?"):
        idx = window.rfind(punc)
        if idx > best:
            best = idx
    if best >= int(max_len * 0.4):
        return window[: best + 1]
    comma = max(window.rfind("，"), window.rfind("、"))
    if comma >= int(max_len * 0.5):
        return window[:comma] + "……"
    return window.rstrip("，、；：") + "……"


def load_events(events_path: Path | str) -> list[ChronicleEvent]:
    p = Path(events_path)
    if not p.is_file():
        return []
    out: list[ChronicleEvent] = []
    for raw_line in p.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(ChronicleEvent.from_dict(obj))
        except json.JSONDecodeError:
            continue
    return out


def build_leaderboard(state: CivWorldState) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for sid, s in state.saintesses.items():
        civ = state.civilizations.get(s.civ_id)
        provs = len(state.civ_provinces(s.civ_id))
        relics = state.civ_relics(s.civ_id)
        score = (
            s.tier * 1000
            + (5000 if s.tier >= 10 else 0)
            + (1800 if s.tier == 9 else 0)
            + provs * 220
            + len(relics) * 450
            + (int(civ.faith) if civ else 0)
            + (int(civ.military_power) if civ else 0)
            - (3000 if (civ and civ.status == "extinct") else 0)
        )
        rows.append(
            {
                "saintess_id": sid,
                "name": s.name,
                "nickname": s.nickname,
                "civ_id": s.civ_id,
                "civ_name": civ.name if civ else s.civ_id,
                "race_name": civ.race_name if civ else "",
                "tier": int(s.tier),
                "lifespan_remaining": round(float(s.lifespan_remaining), 1),
                "saintess_state": s.state,
                "civ_status": civ.status if civ else "unknown",
                "race_tier": int(civ.race_tier) if civ else 1,
                "initial_bloodline_cap": int(civ.initial_bloodline_cap) if civ else 5,
                "bloodline_cap": int(civ.bloodline_cap) if civ else 5,
                "maturation_years": int(civ.maturation_years) if civ else 180,
                "bloodline_evolution_progress": int(civ.bloodline_evolution_progress) if civ else 0,
                "era_stage": civ.current_era_stage() if civ else "",
                "prosperity_state": civ.prosperity_state if civ else "rising",
                "current_dynasty": civ.current_dynasty if civ else "",
                "mortal_ruler": civ.mortal_ruler if civ else "",
                "evolution_milestones_count": len(civ.evolution_log) if civ else 0,
                "provinces": provs,
                "population": int(civ.population) if civ else 0,
                "mana_crystals": int(civ.mana_crystals) if civ else 0,
                "faith": int(civ.faith) if civ else 0,
                "military_power": int(civ.military_power) if civ else 0,
                "relics_count": len(relics),
                "relic_names": [r.name for r in relics],
                "traits": list(civ.traits) if civ else [],
                "sleep_count": int(s.sleep_count),
                "emergency_wake_count": int(s.emergency_wake_count),
                "rebirth_count": int(getattr(civ, "rebirth_count", 0)) if civ else 0,
                "rebirth_sanctuary_until": int(getattr(civ, "rebirth_sanctuary_until", -1)) if civ else -1,
                "epic_score": int(score),
            }
        )
    rows.sort(
        key=lambda r: (
            1 if r["civ_status"] == "extinct" else 0,
            -r["tier"],
            -r["epic_score"],
            -r["provinces"],
            r["saintess_id"],
        )
    )
    for idx, r in enumerate(rows, start=1):
        r["rank"] = idx
    return rows


def audit_health(
    state: CivWorldState,
    events: list[ChronicleEvent],
    *,
    client_stats: dict[str, Any] | None = None,
    fog_audit: dict[str, Any] | None = None,
    world_master: Any = None,
) -> dict[str, Any]:
    event_counts = Counter(e.type for e in events)
    fog = dict(fog_audit or {"checks": 0, "leaks": 0, "twin_message_skips": 0})
    fog_ok = int(fog.get("leaks", 0)) == 0

    world_enders = [
        c for c in state.calamities.values() if c.kind in ("world_ender", "apocalypse_god")
    ]
    epoch_lords = [c for c in state.calamities.values() if c.kind == "epoch_lord"]
    regional_cals = [c for c in state.calamities.values() if c.kind == "regional"]
    extinct_civs = [c.civ_id for c in state.civilizations.values() if c.status == "extinct"]
    alive_saintesses = [s.saintess_id for s in state.saintesses.values() if s.is_alive()]
    god_saintesses = [s.saintess_id for s in state.saintesses.values() if s.tier >= 10]
    demigod_saintesses = [s.saintess_id for s in state.saintesses.values() if s.tier == 9]

    wm_stats = world_master.get_stats() if world_master is not None and hasattr(world_master, "get_stats") else {}
    cur_heg = (state.custom_data or {}).get("_current_hegemon")
    heg_hist = list((state.custom_data or {}).get("_hegemon_history") or [])

    return {
        "world_id": state.world_id,
        "world_name": state.world_name,
        "status": "PAUSED_SEALED" if state.paused_reason else "COMPLETED",
        "paused_reason": state.paused_reason,
        "years_completed": int(state.year),
        "max_years": int(state.max_years),
        "provinces_total": len(state.provinces),
        "relics_total": len(state.relics),
        "atlas_snapshots_count": len(state.atlas_snapshots),
        "saintesses_total_count": len(state.saintesses),
        "saintesses_alive_count": len(alive_saintesses),
        "saintesses_god": god_saintesses,
        "saintesses_demigod": demigod_saintesses,
        "extinct_civs": extinct_civs,
        "world_enders_spawned": len(world_enders),
        "world_enders_slain": sum(1 for w in world_enders if w.status == "slain"),
        "epoch_lords_spawned": len(epoch_lords),
        "epoch_lords_slain": sum(1 for w in epoch_lords if w.status == "slain"),
        "regional_calamities_spawned": len(regional_cals),
        "regional_calamities_slain": sum(1 for w in regional_cals if w.status == "slain"),
        "current_hegemon": cur_heg,
        "hegemon_shifts_count": len(heg_hist),
        "hegemon_history": heg_hist,
        "fog_audit": {
            "ok": fog_ok,
            "checks": int(fog.get("checks", 0)),
            "leaks": int(fog.get("leaks", 0)),
            "twin_message_skips": int(fog.get("twin_message_skips", 0)),
        },
        "world_master_stats": wm_stats,
        "client_stats": dict(client_stats or {}),
        "event_counts": dict(sorted(event_counts.items())),
        "leaderboard": build_leaderboard(state),
    }


def export_health_check(health: dict[str, Any], output_path: Path | str) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(health, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, out)
    return out


def export_chronicle_report(
    state: CivWorldState,
    events: list[ChronicleEvent],
    health: dict[str, Any],
    output_path: Path | str,
) -> Path:
    """Export human-readable v2 Markdown chronicle war report archived by 200-year episodes."""
    lb = health.get("leaderboard") or build_leaderboard(state)
    cur_heg = health.get("current_hegemon") or (state.custom_data or {}).get("_current_hegemon")
    heg_hist = health.get("hegemon_history") or (state.custom_data or {}).get("_hegemon_history") or []
    heg_line = (
        f"{cur_heg['civ_name']}（{cur_heg.get('saintess_name', '')} · 「{cur_heg.get('era_stage', '')}」，累计更迭 {len(heg_hist)} 任）"
        if isinstance(cur_heg, dict) and cur_heg.get("civ_name")
        else "暂无定尊"
    )
    ep_years = max(50, int((state.config or {}).get("episode_years", 200)))

    s_total = len(state.saintesses)
    lines: list[str] = [
        f"# 《{state.world_name}》文明编年史战报（圣历 0 – {state.year} 年）",
        "",
        f"- **运行 ID**：`{state.world_id}` | **推演跨度**：圣历 0 年 → 圣历 {state.year} 年（目标 {state.max_years} 年，每期 {ep_years} 年）",
        f"- **大陆版图**：{len(state.provinces)} 块海陆行省 | **圣物与神格碎片**：{len(state.relics)} 件 | **历史地图快照**：{len(state.atlas_snapshots)} 帧",
        f"- **当世大陆霸主**：**{heg_line}**",
        f"- **存活圣女**：{health.get('saintesses_alive_count', 0)}/{s_total} | **真神**：{len(health.get('saintesses_god') or [])} | **半神**：{len(health.get('saintesses_demigod') or [])} | **灭族文明**：{len(health.get('extinct_civs') or [])}",
        f"- **天灾与灭世危机**：区域天灾 {health.get('regional_calamities_spawned', 0)}/{health.get('regional_calamities_slain', 0)} 平定 | 纪元领主 {health.get('epoch_lords_spawned', 0)}/{health.get('epoch_lords_slain', 0)} 斩首 | 世界毁灭者 {health.get('world_enders_spawned', 0)}/{health.get('world_enders_slain', 0)} 击杀",
        f"- **战争迷雾审计**：检查 {health['fog_audit']['checks']} 次，泄露 **{health['fog_audit']['leaks']}** 次（孪生广播跳过 {health['fog_audit']['twin_message_skips']} 次）",
        "",
        "---",
        "",
        "## 一、九大文明圣女终局诸神榜",
        "",
        "| 排名 | 圣女 | 文明与种族 | 时代形态 | 兴衰 | 圣女阶位 | 族阶/血脉上限 | 剩余寿元 | 行省 | 人口 | 信仰 | 军力 | 圣物 |",
        "|:-:|---|---|---|:-:|:-:|:-:|:-:|--:|--:|--:|--:|--:|",
    ]

    for r in lb:
        life_txt = "永生" if r["tier"] >= 10 else f"{r['lifespan_remaining']:.1f}年"
        max_rb = int((state.config.get("physics") or {}).get("max_saintess_rebirths", 2))
        rb_c = int(r.get("rebirth_count", 0))
        if r["civ_status"] == "extinct":
            prosp_txt = f"永久退场({rb_c}/{max_rb})" if rb_c >= max_rb else f"残党潜伏({rb_c}/{max_rb})"
        else:
            base_p = PROSPERITY_LABELS.get(r.get("prosperity_state", "rising"), str(r.get("prosperity_state", "")))
            prosp_txt = f"{base_p}·涅槃{rb_c}/{max_rb}" if rb_c > 0 else base_p
        blood_txt = f"Lv.{r.get('race_tier', 1)}/Cap.{r.get('bloodline_cap', 5)} (初{r.get('initial_bloodline_cap', 5)})"
        lines.append(
            f"| #{r['rank']} | {r['name']}（{r['nickname']}） | {r['civ_name']}·{r['race_name']} "
            f"| {r.get('era_stage', '')} | {prosp_txt} | Lv.{r['tier']} | {blood_txt} | {life_txt} "
            f"| {r['provinces']} | {r['population']:,} | {r['faith']} | {r['military_power']} | {r['relics_count']} |"
        )

    lines.extend(["", "## 二、历代大陆霸主更迭志", ""])
    if not heg_hist:
        lines.append("- 本纪元暂未产生大陆霸主更迭记录。")
    else:
        for idx, h in enumerate(heg_hist, start=1):
            end_txt = f"圣历 {h['end_year']} 年" if h.get("end_year") is not None else "至今"
            from_txt = f"（取代 {h['from_civ_name']}）" if h.get("from_civ_name") else "（初代霸主）"
            lines.append(
                f"- **第 {idx} 任**：圣历 {h['year']} 年 – {end_txt} · **{h['civ_name']}**（{h.get('saintess_name', '')} · {h.get('era_stage', '')}）{from_txt} · 霸权分 `{h.get('score', 0)}`"
            )

    lines.extend(["", "## 三、文明演化志与里程碑摘要（九圣女文明）", ""])
    for r in lb:
        civ = state.civilizations.get(r["civ_id"])
        if not civ:
            continue
        prosp_txt = PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)
        recent_ms = "；".join(
            f"[圣历{e.get('year', 0)}年]{e.get('title', '')}" for e in civ.evolution_log[-4:]
        ) or "暂无"
        lines.append(
            f"- **{civ.name}（{civ.race_name}）** · 时代「{civ.current_era_stage()}」· {prosp_txt} · 王朝 `{civ.current_dynasty or '-'}`（{civ.mortal_ruler or '-'}）"
        )
        lines.append(
            f"  - 血脉曲线：初始 Cap.{civ.initial_bloodline_cap} → 当前 Cap.{civ.bloodline_cap}（族阶 Lv.{civ.race_tier} / 满熟周期 {civ.maturation_years} 年 / 破限进度 {civ.bloodline_evolution_progress}%）"
        )
        lines.append(f"  - 特质链：{'、'.join(civ.traits) if civ.traits else '暂无'}")
        lines.append(f"  - 演化里程碑：{recent_ms}")

    lines.extend(["", "## 四、十大中立土著文明命运", ""])
    for cid, civ in sorted(state.civilizations.items()):
        if civ.is_player:
            continue
        pcount = len(state.civ_provinces(cid))
        prosp_txt = PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)
        st = (
            f"已灭族（圣历{civ.extinct_year}年）"
            if civ.status == "extinct"
            else f"{civ.current_era_stage()}·{prosp_txt}（{pcount}省 / 族阶Lv.{civ.race_tier}/Cap.{civ.bloodline_cap} / 军力{civ.military_power}）"
        )
        lines.append(f"- **{civ.name}（{civ.race_name}）**：{st}")

    lines.extend(["", "## 五、先天圣物与神格碎片终局归属", ""])
    for r in sorted(state.relics.values(), key=lambda x: x.relic_id):
        owner = state.civilizations[r.owner_civ_id].name if r.owner_civ_id in state.civilizations else "无主散落"
        pname = state.provinces[r.province_id].name if r.province_id in state.provinces else r.province_id
        if r.is_divinity_shard and r.sealed:
            tier_lbl = f"Lv.{r.tier}·太古封印中"
        elif r.owner_civ_id in state.civilizations:
            ht = CivLedger.civ_max_combat_tier(state, r.owner_civ_id)
            eff = r.effective_power_tier(ht)
            tier_lbl = f"显化Lv.{eff}/本源Lv.{r.tier}" if eff < r.tier else f"Lv.{r.tier}"
        else:
            tier_lbl = f"Lv.{r.tier}"
        lines.append(f"- **「{r.name}」**（{tier_lbl}）：归属 **{owner}** · 位于 {pname}")

    lines.extend(["", "## 六、天灾、纪元灾厄领主与世界毁灭者档案", ""])
    _CAL_KIND_ZH = {
        "regional": "区域天灾",
        "epoch_lord": "纪元灾厄领主",
        "world_ender": "世界毁灭者",
        "apocalypse_god": "虚空终极星神",
    }
    all_cals = sorted(state.calamities.values(), key=lambda c: (c.spawn_year, c.calamity_id))
    if not all_cals:
        lines.append("- 本纪元暂未记录重大天灾或世界毁灭者降临。")
    else:
        for w in all_cals:
            k_lbl = _CAL_KIND_ZH.get(w.kind, w.kind)
            contrib_txt = _format_contributors(state, w.contributors)
            lines.append(
                f"- **[{k_lbl}]「{w.name}」**（Lv.{w.tier}，圣历 {w.spawn_year} 年降临）：状态 `{w.status}` | 剩余 HP `{w.hp}/{w.max_hp}` | 战功贡献榜：{contrib_txt}"
            )

    lines.extend(["", "## 七、分期编年史与圣女高光摘录", ""])
    years_seen = sorted({e.year for e in events if e.type not in ("SIM_START", "SIM_RESUMED", "SIM_END")})
    current_ep = -1
    for yr in years_seen:
        ep_num = 1 if yr == 0 else ((yr - 1) // ep_years) + 1
        if ep_num != current_ep:
            current_ep = ep_num
            ep_start = (ep_num - 1) * ep_years
            ep_end = ep_num * ep_years
            lines.append(f"### 第 {ep_num} 期（圣历 {ep_start} – {ep_end} 年）")
            lines.append("")
        yr_evs = [e for e in events if e.year == yr]
        lines.append(f"#### 圣历 {yr} 年")
        for ev in yr_evs:
            if ev.type == "DECADE_CHRONICLE":
                lines.append(f"> **【编年史官】** {ev.headline}")
            elif ev.type in (
                "WORLD_ENDER_SPAWN",
                "EPOCH_LORD_SPAWN",
                "REGIONAL_CALAMITY_SPAWN",
                "BOSS_SLAIN",
                "CIV_EXTINCTION",
                "TIER_ASCENSION",
                "SAINTESS_MORTAL_END",
                "BLOODLINE_EVOLVED",
                "HEGEMON_SHIFT",
                "EMERGENCY_WAKEUP",
            ):
                lines.append(f"- **{ev.headline}**")
            elif ev.type == "SAINTESS_DESCENT":
                sid = (ev.payload or {}).get("saintess_id", "")
                sname = state.saintesses[sid].name if sid in state.saintesses else sid
                speech = _truncate_sentence(str((ev.payload or {}).get("speech") or ""), max_len=160)
                lines.append(f"- [{sname}降临] {ev.headline}")
                if speech:
                    lines.append(f"  - 原声神谕：「{speech}」")
            elif ev.type == "ASTRAL_CONCLAVE":
                lines.append(f"- [星界议会] {ev.headline}")
        lines.append("")

    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".md.tmp")
    tmp.write_text("\n".join(lines).strip() + "\n", encoding="utf-8")
    os.replace(tmp, out)
    return out
