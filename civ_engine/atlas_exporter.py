# -*- coding: utf-8 -*-
"""
Offline Zero-External-Dependency Interactive Historical Atlas Exporter (`atlas.html` v3.0).

Features:
- Embedded hand-painted fantasy terrain basemap (`assets/aether_terrain_map.webp`) + organic coastline
- Gap-free Sutherland-Hodgman Voronoi territories clipped to organic continent with smooth zoom & pan
- Top continental Hegemon badge + era Hegemon shift history
- 5-tab inspector with dedicated #2 tab 「文明演化志」 (all 19 civs: 9 Saintess civs + 10 neutral tribes,
  era stages, prosperity, mortal dynasty/ruler, dual-track race tier / maturation / bloodline cap + breakthrough,
  innate vs evolved traits, wonders, sealed/manifested relics, hero lineage, and one-click map highlight)
- Dynamic episode jump bar (All / Ep 1 0-200y / Ep 2 200-400y ...) + timeline slider with 5 milestone types
"""
from __future__ import annotations

import base64
import copy
import json
import os
from pathlib import Path
from typing import Any

from .ledger import CivLedger
from .models import ChronicleEvent, CivWorldState

DEFAULT_TERRAIN_MAP_PATH = Path(__file__).resolve().parent.parent / "assets" / "aether_terrain_map.webp"


def _load_terrain_map_data_uri(terrain_path: Path | None = None) -> str:
    p = terrain_path or DEFAULT_TERRAIN_MAP_PATH
    if not p.exists():
        alt = p.with_suffix(".png")
        if alt.exists():
            p = alt
        else:
            return ""
    raw = p.read_bytes()
    mime = "image/webp" if p.suffix.lower() == ".webp" else "image/png"
    return f"data:{mime};base64," + base64.b64encode(raw).decode("ascii")


def build_atlas_snapshot(
    state: CivWorldState,
    *,
    phase: str = "decade_close",
    note: str = "",
    year_events: list[ChronicleEvent] | None = None,
) -> dict[str, Any]:
    """Capture a self-contained v2 map + civilization evolution + Hegemon frame."""
    provs: dict[str, dict[str, Any]] = {}
    for pid, p in sorted(state.provinces.items()):
        provs[pid] = {
            "owner": p.owner_civ_id,
            "pop": int(p.population),
            "mana": int(p.mana_density),
            "scorched": bool(p.scorched),
            "wonders": list(p.wonders),
            "is_capital": bool(p.is_capital),
        }

    civs: dict[str, dict[str, Any]] = {}
    for cid, c in sorted(state.civilizations.items()):
        civs[cid] = {
            "name": c.name,
            "race": c.race_name,
            "color": c.color,
            "is_player": bool(c.is_player),
            "saintess_id": c.saintess_id,
            "capital": c.capital_province,
            "pop": int(c.population),
            "mana": int(c.mana_crystals),
            "faith": int(c.faith),
            "mil": int(c.military_power),
            "race_tier": int(c.race_tier),
            "initial_cap": int(c.initial_bloodline_cap),
            "bloodline_cap": int(c.bloodline_cap),
            "effective_ceiling": int(c.effective_race_ceiling(state.year)),
            "maturation_years": int(c.maturation_years),
            "evo_progress": int(c.bloodline_evolution_progress),
            "era_stage": c.current_era_stage(),
            "stages": list(c.civilization_stages),
            "growth_profile": c.growth_profile,
            "bloodline_path": c.bloodline_path,
            "initial_traits": list(c.initial_traits),
            "traits": list(c.traits),
            "prosperity": c.prosperity_state,
            "dynasty": c.current_dynasty,
            "ruler": c.mortal_ruler,
            "evolution_log": copy.deepcopy(c.evolution_log[-30:]),
            "status": c.status,
            "overlord": c.overlord,
            "stance": c.stance,
            "provinces": len(state.civ_provinces(cid)),
            "extinct_year": c.extinct_year,
            "rebirth_count": int(getattr(c, "rebirth_count", 0)),
            "rebirth_sanctuary_until": int(getattr(c, "rebirth_sanctuary_until", -1)),
        }

    saintesses: dict[str, dict[str, Any]] = {}
    for sid, s in sorted(state.saintesses.items()):
        saintesses[sid] = {
            "name": s.name,
            "nickname": s.nickname,
            "civ_id": s.civ_id,
            "tier": int(s.tier),
            "lifespan": round(float(s.lifespan_remaining), 1),
            "age": round(float(s.age), 1),
            "state": s.state,
            "next_wake": int(s.next_wake_year),
            "last_ascension": int(s.last_ascension_year),
            "sleep_count": int(s.sleep_count),
            "emergency_wakes": int(s.emergency_wake_count),
        }

    relics: list[dict[str, Any]] = []
    for r in sorted(state.relics.values(), key=lambda x: x.relic_id):
        host_t = CivLedger.civ_max_combat_tier(state, r.owner_civ_id) if r.owner_civ_id in state.civilizations else 1
        relics.append(
            {
                "id": r.relic_id,
                "name": r.name,
                "tier": int(r.tier),
                "eff_tier": int(r.effective_power_tier(host_t)),
                "sealed": bool(r.sealed),
                "province": r.province_id,
                "owner": r.owner_civ_id,
                "is_shard": bool(r.is_divinity_shard),
                "desc": r.power_desc,
            }
        )

    treaties: list[dict[str, Any]] = []
    for t in sorted(state.treaties.values(), key=lambda x: x.treaty_id):
        if t.status != "active":
            continue
        treaties.append(
            {
                "id": t.treaty_id,
                "kind": t.kind,
                "parties": list(t.parties),
                "terms": t.terms,
                "year": int(t.signed_year),
                "is_public": bool(t.is_public),
            }
        )

    calamities: list[dict[str, Any]] = []
    for cal in sorted(state.calamities.values(), key=lambda x: x.calamity_id):
        if cal.status != "active":
            continue
        calamities.append(
            {
                "id": cal.calamity_id,
                "name": cal.name,
                "kind": cal.kind,
                "tier": int(cal.tier),
                "hp": int(cal.hp),
                "max_hp": int(cal.max_hp),
                "provinces": list(cal.provinces),
                "desc": cal.desc,
            }
        )

    heroes: list[dict[str, Any]] = []
    for h in sorted(state.heroes.values(), key=lambda x: x.hero_id):
        heroes.append(
            {
                "id": h.hero_id,
                "civ_id": h.civ_id,
                "name": h.name,
                "title": h.title,
                "tier": int(h.tier),
                "age": int(h.age),
                "max_age": int(h.max_age),
                "loyalty": int(h.loyalty),
                "status": h.status,
                "born_year": int(h.born_year),
                "death_year": h.death_year,
            }
        )

    milestones: list[str] = []
    for ev in (year_events or []):
        if ev.type == "CIV_EXTINCTION":
            milestones.append("extinction")
        elif ev.type == "TIER_ASCENSION" and int((ev.payload or {}).get("to_tier", 0)) >= 9:
            milestones.append("ascension")
        elif ev.type in ("WORLD_ENDER_SPAWN", "EPOCH_LORD_SPAWN", "BOSS_SLAIN"):
            milestones.append("world_ender")
        elif ev.type == "BLOODLINE_EVOLVED":
            milestones.append("bloodline")
        elif ev.type == "HEGEMON_SHIFT":
            milestones.append("hegemon")

    cur_heg = (state.custom_data or {}).get("_current_hegemon")
    heg_hist = list((state.custom_data or {}).get("_hegemon_history") or [])

    return {
        "year": int(state.year),
        "phase": str(phase),
        "note": str(note or ""),
        "milestones": sorted(set(milestones)),
        "hegemon": copy.deepcopy(cur_heg) if isinstance(cur_heg, dict) else None,
        "hegemon_history": copy.deepcopy(heg_hist),
        "provinces": provs,
        "civilizations": civs,
        "saintesses": saintesses,
        "relics": relics,
        "treaties": treaties,
        "calamities": calamities,
        "heroes": heroes,
    }


def export_atlas_snapshots(snapshots: list[dict[str, Any]], output_path: Path | str) -> Path:
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(snapshots, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, out)
    return out


def _build_atlas_payload(
    state: CivWorldState,
    events: list[ChronicleEvent],
) -> dict[str, Any]:
    static_provinces: list[dict[str, Any]] = []
    for pid, p in sorted(state.provinces.items()):
        static_provinces.append(
            {
                "id": pid,
                "name": p.name,
                "x": float(p.x),
                "y": float(p.y),
                "terrain": p.terrain,
                "neighbors": list(p.neighbors),
                "resource": p.resource_tag,
            }
        )

    chronicle_feed: list[dict[str, Any]] = []
    for ev in events:
        if ev.type in ("SIM_START", "SIM_RESUMED", "PAUSED_SEALED"):
            continue
        item: dict[str, Any] = {
            "seq": int(ev.seq),
            "year": int(ev.year),
            "phase": ev.phase,
            "type": ev.type,
            "headline": ev.headline,
            "detail": ev.detail[:900] if ev.detail else "",
            "drama": int(ev.drama_score),
            "saintesses": list(ev.saintesses),
            "civs": list(ev.civs),
        }
        if ev.type == "SAINTESS_DESCENT":
            item["speech"] = str((ev.payload or {}).get("speech") or ev.detail or "")[:900]
            item["wake_reason"] = str((ev.payload or {}).get("wake_reason") or "")
        elif ev.type == "ASTRAL_CONCLAVE":
            item["topic"] = str((ev.payload or {}).get("topic") or "星界议会")
            item["transcript"] = [
                {
                    "speaker": str(t.get("speaker_name") or t.get("actor_id") or ""),
                    "text": str(t.get("text") or "")[:450],
                }
                for t in ((ev.payload or {}).get("transcript") or [])
                if isinstance(t, dict)
            ]
        chronicle_feed.append(item)

    snapshots = list(state.atlas_snapshots)
    if not snapshots:
        snapshots = [build_atlas_snapshot(state, phase="final", note=f"圣历 {state.year} 年终局态势")]

    ep_years = max(50, int((state.config or {}).get("episode_years", 200)))
    return {
        "world_id": state.world_id,
        "world_name": state.world_name,
        "continent_name": state.continent_name,
        "max_years": int(state.max_years),
        "final_year": int(state.year),
        "episode_years": ep_years,
        "static_provinces": static_provinces,
        "snapshots": snapshots,
        "events": chronicle_feed,
    }


def _safe_json_for_html(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False).replace("</", "<\\/")


_ATLAS_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>__WORLD_NAME__ · 艾瑟尔奇幻大陆与文明演化图谱</title>
<style>
  :root {
    --bg-deep: #091221;
    --bg-panel: #101a2e;
    --bg-card: #17243d;
    --bg-card-alt: #132036;
    --border-gold: #c9a255;
    --border-soft: rgba(201, 162, 85, 0.28);
    --text-main: #f0e6d2;
    --text-muted: #9fb0cb;
    --accent-gold: #f5c451;
    --accent-amber: #fb923c;
    --accent-purple: #c084fc;
    --accent-crimson: #ef4444;
    --accent-sky: #38bdf8;
    --accent-emerald: #34d399;
  }
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: "Microsoft YaHei", "PingFang SC", "Noto Sans SC", system-ui, sans-serif;
    background: radial-gradient(circle at 25% 18%, #162845 0%, var(--bg-deep) 78%);
    color: var(--text-main);
    height: 100vh;
    overflow: hidden;
    display: flex;
    flex-direction: column;
  }
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 9px 16px;
    background: linear-gradient(90deg, #0b1426 0%, #162440 52%, #0b1426 100%);
    border-bottom: 1px solid var(--border-soft);
    gap: 10px;
    flex-shrink: 0;
  }
  .brand { display: flex; align-items: baseline; gap: 10px; }
  .brand h1 {
    font-size: 17px;
    letter-spacing: 0.8px;
    color: var(--accent-gold);
    text-shadow: 0 0 14px rgba(245, 196, 81, 0.32);
  }
  .brand .sub { font-size: 11.5px; color: var(--text-muted); }
  .hdr-badges { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  .badge {
    padding: 4px 10px;
    border-radius: 999px;
    background: rgba(255,255,255,0.06);
    border: 1px solid var(--border-soft);
    font-size: 11.5px;
    color: var(--text-main);
  }
  .badge.year { background: rgba(245, 196, 81, 0.16); color: var(--accent-gold); font-weight: 700; }
  .badge.hegemon {
    background: linear-gradient(90deg, rgba(245, 158, 11, 0.25), rgba(250, 204, 21, 0.18));
    border-color: #f59e0b;
    color: #fef08a;
    font-weight: 700;
    cursor: pointer;
  }
  .badge.hegemon:hover { background: rgba(245, 158, 11, 0.38); }
  .badge.danger { background: rgba(239, 68, 68, 0.22); border-color: #ef4444; color: #fecaca; font-weight: 700; }

  .workspace {
    flex: 1;
    min-height: 0;
    display: grid;
    grid-template-columns: minmax(520px, 1.45fr) minmax(380px, 1.05fr);
    gap: 0;
  }
  .map-stage {
    position: relative;
    background: radial-gradient(ellipse at 50% 48%, #102644 0%, #071222 100%);
    border-right: 1px solid var(--border-soft);
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
    padding: 8px;
    user-select: none;
  }
  #atlas-svg {
    width: 100%;
    height: 100%;
    max-width: 1120px;
    max-height: 780px;
    border: 1px solid rgba(201, 162, 85, 0.45);
    border-radius: 12px;
    box-shadow: 0 14px 44px rgba(0, 0, 0, 0.6), inset 0 0 46px rgba(6, 16, 32, 0.78);
    background: #0a1b33;
    cursor: grab;
  }
  #atlas-svg.dragging { cursor: grabbing; }

  .zoom-controls {
    position: absolute;
    top: 16px;
    right: 16px;
    display: flex;
    gap: 4px;
    align-items: center;
    background: rgba(9, 18, 33, 0.88);
    border: 1px solid var(--border-soft);
    border-radius: 8px;
    padding: 4px 6px;
    z-index: 6;
  }
  .zoom-btn {
    background: rgba(255,255,255,0.06);
    border: 1px solid rgba(201,162,85,0.3);
    color: var(--text-main);
    font-size: 12px;
    font-weight: 700;
    padding: 3px 8px;
    border-radius: 5px;
    cursor: pointer;
  }
  .zoom-btn:hover { border-color: var(--accent-gold); color: var(--accent-gold); }
  .zoom-btn.mode-btn.active { background: rgba(245,196,81,0.22); border-color: var(--accent-gold); color: var(--accent-gold); font-weight: 700; }
  .zoom-readout { font-size: 11px; color: var(--text-muted); min-width: 38px; text-align: center; }

  .boss-banner {
    position: absolute;
    top: 16px;
    left: 50%;
    transform: translateX(-50%);
    background: rgba(127, 29, 29, 0.93);
    border: 1px solid #f87171;
    border-radius: 10px;
    padding: 7px 14px;
    min-width: 280px;
    max-width: 72%;
    box-shadow: 0 6px 24px rgba(239, 68, 68, 0.45);
    z-index: 5;
    display: none;
  }
  .boss-banner .boss-title { font-size: 12.5px; font-weight: 700; color: #fee2e2; display: flex; justify-content: space-between; gap: 12px; }
  .boss-hp-track { height: 7px; background: rgba(0,0,0,0.45); border-radius: 4px; margin-top: 5px; overflow: hidden; }
  .boss-hp-fill { height: 100%; background: linear-gradient(90deg, #ef4444, #f97316); transition: width 0.25s ease; }

  .map-legend {
    position: absolute;
    left: 16px;
    bottom: 14px;
    background: rgba(9, 18, 33, 0.86);
    border: 1px solid var(--border-soft);
    border-radius: 8px;
    padding: 5px 10px;
    font-size: 11px;
    color: var(--text-muted);
    display: flex;
    gap: 9px;
    flex-wrap: wrap;
    pointer-events: none;
  }
  .legend-dot { display: inline-block; width: 8px; height: 8px; border-radius: 50%; margin-right: 4px; vertical-align: middle; }

  #map-tooltip {
    position: absolute;
    pointer-events: none;
    background: rgba(8, 15, 28, 0.96);
    border: 1px solid var(--border-gold);
    border-radius: 8px;
    padding: 8px 11px;
    font-size: 12px;
    line-height: 1.5;
    color: var(--text-main);
    box-shadow: 0 8px 24px rgba(0,0,0,0.65);
    max-width: 290px;
    display: none;
    z-index: 20;
  }

  .side-panel {
    display: flex;
    flex-direction: column;
    min-height: 0;
    background: var(--bg-panel);
  }
  .tabs {
    display: grid;
    grid-template-columns: repeat(5, 1fr);
    border-bottom: 1px solid var(--border-soft);
    background: #0c1526;
    flex-shrink: 0;
  }
  .tab-btn {
    border: none;
    background: transparent;
    color: var(--text-muted);
    padding: 10px 4px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
    border-bottom: 2px solid transparent;
    transition: all 0.15s ease;
    white-space: nowrap;
  }
  .tab-btn:hover { color: var(--text-main); background: rgba(255,255,255,0.03); }
  .tab-btn.active { color: var(--accent-gold); border-bottom-color: var(--accent-gold); background: rgba(245, 196, 81, 0.09); }
  .tab-body {
    flex: 1;
    min-height: 0;
    overflow-y: auto;
    padding: 11px 13px;
    display: flex;
    flex-direction: column;
    gap: 9px;
  }
  .tab-body::-webkit-scrollbar { width: 7px; }
  .tab-body::-webkit-scrollbar-thumb { background: rgba(201,162,85,0.32); border-radius: 4px; }

  .card {
    background: var(--bg-card);
    border: 1px solid rgba(255,255,255,0.08);
    border-radius: 9px;
    padding: 10px 12px;
  }
  .card.highlight { border-color: var(--border-gold); background: linear-gradient(180deg, rgba(245,196,81,0.11), rgba(23,36,61,0.96)); }
  .card.danger { border-color: rgba(239, 68, 68, 0.65); background: rgba(127, 29, 29, 0.26); }
  .card-hdr { display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; flex-wrap: wrap; }
  .card-title { font-size: 13.5px; font-weight: 700; color: var(--text-main); }
  .pill {
    font-size: 11px;
    padding: 2px 7px;
    border-radius: 999px;
    background: rgba(255,255,255,0.09);
    color: var(--text-main);
    white-space: nowrap;
    display: inline-block;
  }
  .pill.awake { background: rgba(245, 196, 81, 0.22); color: #fde68a; }
  .pill.sleeping { background: rgba(129, 140, 248, 0.22); color: #c7d2fe; }
  .pill.god { background: rgba(250, 204, 21, 0.35); color: #fef08a; border: 1px solid #facc15; }
  .pill.fallen { background: rgba(100, 116, 139, 0.28); color: #94a3b8; }
  .pill.war { background: rgba(239, 68, 68, 0.25); color: #fca5a5; }
  .pill.ally { background: rgba(16, 185, 129, 0.25); color: #6ee7b7; }
  .pill.prosp-golden_age { background: rgba(245, 196, 81, 0.26); color: #fde047; border: 1px solid rgba(245,196,81,0.5); }
  .pill.prosp-rising { background: rgba(52, 211, 153, 0.22); color: #6ee7b7; }
  .pill.prosp-revival { background: rgba(192, 132, 252, 0.24); color: #e9d5ff; }
  .pill.prosp-stagnant { background: rgba(148, 163, 184, 0.22); color: #cbd5e1; }
  .pill.prosp-turmoil { background: rgba(251, 146, 60, 0.26); color: #fed7aa; }
  .pill.prosp-decline { background: rgba(239, 68, 68, 0.28); color: #fca5a5; }
  .pill.stage { background: rgba(56, 189, 248, 0.18); color: #bae6fd; border: 1px solid rgba(56,189,248,0.4); font-weight: 700; }

  .meta-row { font-size: 12px; color: var(--text-muted); line-height: 1.55; }
  .speech-box {
    margin-top: 6px;
    padding: 8px 10px;
    border-left: 3px solid var(--border-gold);
    background: rgba(9, 15, 28, 0.56);
    border-radius: 0 6px 6px 0;
    font-size: 12.2px;
    line-height: 1.6;
    color: #f4efe4;
  }
  .life-bar { height: 5px; background: rgba(255,255,255,0.1); border-radius: 3px; overflow: hidden; margin: 5px 0; }
  .life-fill { height: 100%; border-radius: 3px; }

  /* Civilization Evolution Tab Styles */
  .civ-picker-group { margin-bottom: 6px; }
  .civ-picker-label { font-size: 11px; color: var(--text-muted); margin-bottom: 4px; font-weight: 600; }
  .civ-chips { display: flex; flex-wrap: wrap; gap: 5px; }
  .civ-chip {
    border: 1px solid rgba(255,255,255,0.14);
    background: rgba(12, 20, 36, 0.72);
    color: var(--text-main);
    padding: 3px 8px;
    border-radius: 999px;
    font-size: 11px;
    cursor: pointer;
    display: inline-flex;
    align-items: center;
    gap: 5px;
    transition: all 0.12s ease;
  }
  .civ-chip:hover { border-color: var(--accent-gold); }
  .civ-chip.active { background: rgba(245, 196, 81, 0.22); border-color: var(--accent-gold); color: #fef08a; font-weight: 700; }
  .civ-chip.extinct { opacity: 0.48; text-decoration: line-through; }

  .stage-ladder { display: grid; grid-template-columns: repeat(5, 1fr); gap: 4px; margin: 7px 0; }
  .stage-step {
    padding: 4px 3px;
    border-radius: 5px;
    text-align: center;
    font-size: 10.5px;
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(255,255,255,0.08);
    color: #7c8da8;
    line-height: 1.25;
  }
  .stage-step.reached { background: rgba(56, 189, 248, 0.14); border-color: rgba(56, 189, 248, 0.35); color: #bae6fd; }
  .stage-step.current { background: rgba(245, 196, 81, 0.24); border-color: var(--accent-gold); color: #fef08a; font-weight: 700; }

  .tier-slots { display: grid; grid-template-columns: repeat(10, 1fr); gap: 3px; margin: 6px 0; }
  .tier-slot {
    height: 16px;
    border-radius: 3px;
    font-size: 10px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 700;
    border: 1px solid rgba(255,255,255,0.08);
    background: rgba(0,0,0,0.28);
    color: #475569;
  }
  .tier-slot.filled { background: linear-gradient(180deg, #38bdf8, #0284c7); color: #fff; border-color: #7dd3fc; }
  .tier-slot.ceiling { background: rgba(52, 211, 153, 0.25); color: #6ee7b7; border-color: rgba(52, 211, 153, 0.55); }
  .tier-slot.cap { background: rgba(245, 196, 81, 0.18); color: #fde68a; border-color: rgba(245, 196, 81, 0.45); }

  .evo-prog-track { height: 9px; background: rgba(0,0,0,0.42); border-radius: 5px; overflow: hidden; margin: 5px 0; border: 1px solid rgba(192,132,252,0.3); }
  .evo-prog-fill { height: 100%; background: linear-gradient(90deg, #8b5cf6, #ec4899, #f59e0b); transition: width 0.2s ease; }

  .stat-grid { display: grid; grid-template-columns: repeat(5, 1fr); gap: 5px; margin-top: 6px; }
  .stat-box { background: rgba(9, 15, 28, 0.55); border: 1px solid rgba(255,255,255,0.07); border-radius: 6px; padding: 5px 4px; text-align: center; }
  .stat-box .sv { font-size: 12.5px; font-weight: 700; color: var(--text-main); }
  .stat-box .sk { font-size: 10px; color: var(--text-muted); margin-top: 1px; }

  .traits { display: flex; gap: 5px; flex-wrap: wrap; margin-top: 5px; }
  .trait-chip { font-size: 11px; padding: 2px 7px; border-radius: 4px; background: rgba(255,255,255,0.07); color: #cbd5e1; }
  .trait-chip.innate { background: rgba(245, 196, 81, 0.14); border: 1px solid rgba(245, 196, 81, 0.4); color: #fde68a; }
  .trait-chip.evolved { background: rgba(192, 132, 252, 0.18); border: 1px solid rgba(192, 132, 252, 0.5); color: #e9d5ff; }

  .evo-timeline-item { padding: 5px 0 5px 9px; border-left: 2px solid rgba(201,162,85,0.4); margin-top: 5px; font-size: 11.8px; }
  .evo-timeline-item.breakthrough { border-left-color: #c084fc; }
  .evo-timeline-item.hegemon { border-left-color: #f59e0b; }
  .evo-timeline-item.backlash { border-left-color: #ef4444; }

  .timeline-footer {
    flex-shrink: 0;
    background: #0b1323;
    border-top: 1px solid var(--border-soft);
    padding: 7px 16px 10px;
    display: flex;
    flex-direction: column;
    gap: 6px;
  }
  .episode-bar { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; }
  .ep-label { font-size: 11px; color: var(--text-muted); margin-right: 4px; }
  .ep-btn {
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(201,162,85,0.25);
    color: var(--text-muted);
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11px;
    cursor: pointer;
  }
  .ep-btn:hover { color: var(--text-main); border-color: var(--accent-gold); }
  .ep-btn.active { background: rgba(245,196,81,0.2); border-color: var(--accent-gold); color: var(--accent-gold); font-weight: 700; }

  .timeline-bar { display: flex; align-items: center; gap: 10px; }
  .ctrl-btn {
    background: var(--bg-card);
    border: 1px solid var(--border-soft);
    color: var(--text-main);
    padding: 5px 11px;
    border-radius: 7px;
    font-size: 12px;
    font-weight: 600;
    cursor: pointer;
  }
  .ctrl-btn:hover { border-color: var(--accent-gold); color: var(--accent-gold); }
  .ctrl-btn.primary { background: rgba(245, 196, 81, 0.18); border-color: var(--accent-gold); color: var(--accent-gold); }
  .slider-wrap { flex: 1; position: relative; padding-top: 10px; }
  #timeline-slider { width: 100%; accent-color: var(--accent-gold); cursor: pointer; }
  .milestone-track { position: absolute; top: 0; left: 6px; right: 6px; height: 10px; pointer-events: none; }
  .ms-dot { position: absolute; width: 7px; height: 7px; border-radius: 50%; transform: translateX(-50%); top: 1px; }
  .ms-dot.extinction { background: #94a3b8; border: 1px solid #fff; }
  .ms-dot.ascension { background: #facc15; box-shadow: 0 0 6px #facc15; }
  .ms-dot.world_ender { background: #ef4444; box-shadow: 0 0 7px #ef4444; }
  .ms-dot.bloodline { background: #c084fc; box-shadow: 0 0 6px #c084fc; }
  .ms-dot.hegemon { background: #fb923c; box-shadow: 0 0 6px #fb923c; }
  .year-readout { min-width: 145px; text-align: right; font-size: 12.5px; color: var(--accent-gold); font-weight: 700; }

  .prov-poly { cursor: pointer; transition: opacity 0.15s ease, stroke-width 0.15s ease; }
  .prov-poly:hover { stroke: #fef08a !important; stroke-width: 2.2 !important; }
  .prov-poly.selected { stroke: #ffffff !important; stroke-width: 2.8 !important; }
  .prov-poly.civ-focus { stroke: #facc15 !important; stroke-width: 2.5 !important; }
  @keyframes pulseRing {
    0% { opacity: 0.92; transform: scale(1); }
    50% { opacity: 0.35; transform: scale(1.22); }
    100% { opacity: 0.92; transform: scale(1); }
  }
  .pulse-ring { transform-box: fill-box; transform-origin: center; animation: pulseRing 2.1s infinite ease-in-out; }
</style>
</head>
<body>
<header>
  <div class="brand">
    <h1 id="hdr-title">__WORLD_NAME__</h1>
    <span class="sub" id="hdr-sub">艾瑟尔奇幻大陆 · 44行省 · 千年文明演化图谱</span>
  </div>
  <div class="hdr-badges">
    <span class="badge year" id="hdr-year">圣历 0 年</span>
    <span class="badge hegemon" id="hdr-hegemon" title="点击查看当世大陆霸主文明演化志">👑 霸主：待定</span>
    <span class="badge" id="hdr-alive">存活圣女 9/9</span>
    <span class="badge" id="hdr-relics">圣物 14</span>
    <span class="badge danger" id="hdr-boss" style="display:none;">世界毁灭者警报</span>
  </div>
</header>

<div class="workspace">
  <div class="map-stage">
    <div class="zoom-controls">
      <button class="zoom-btn" id="btn-zoom-in" title="放大">+</button>
      <span class="zoom-readout" id="zoom-readout">100%</span>
      <button class="zoom-btn" id="btn-zoom-out" title="缩小">−</button>
      <button class="zoom-btn" id="btn-zoom-reset" title="重置视野">复位</button>
      <span style="width:1px;height:16px;background:rgba(201,162,85,0.3);margin:0 2px;"></span>
      <button class="zoom-btn mode-btn active" data-mode="illustrated" title="手绘地形叠加半透明政区">绘本叠加</button>
      <button class="zoom-btn mode-btn" data-mode="terrain" title="纯粹欣赏手绘奇幻地形">纯地形</button>
      <button class="zoom-btn mode-btn" data-mode="political" title="高对比政区疆域视图">纯政区</button>
    </div>

    <div class="boss-banner" id="boss-banner">
      <div class="boss-title">
        <span id="boss-name">世界毁灭者</span>
        <span id="boss-hp-text">HP 0/0</span>
      </div>
      <div class="boss-hp-track"><div class="boss-hp-fill" id="boss-hp-fill" style="width:100%"></div></div>
    </div>

    <svg id="atlas-svg" viewBox="0 0 1000 700" preserveAspectRatio="xMidYMid meet">
      <defs>
        <radialGradient id="ocean-bg" cx="50%" cy="48%" r="65%">
          <stop offset="0%" stop-color="#123052"/>
          <stop offset="65%" stop-color="#0b1f38"/>
          <stop offset="100%" stop-color="#061224"/>
        </radialGradient>
        <pattern id="sea-waves" width="44" height="22" patternUnits="userSpaceOnUse">
          <path d="M0 11 Q11 5 22 11 T44 11" fill="none" stroke="rgba(125,211,252,0.11)" stroke-width="1"/>
        </pattern>
        <pattern id="scorched-hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="8" stroke="rgba(15,23,42,0.68)" stroke-width="3"/>
        </pattern>
        <radialGradient id="god-glow" cx="50%" cy="50%" r="50%">
          <stop offset="0%" stop-color="#fef08a" stop-opacity="0.95"/>
          <stop offset="100%" stop-color="#f59e0b" stop-opacity="0"/>
        </radialGradient>
        <filter id="coast-glow" x="-10%" y="-10%" width="120%" height="120%">
          <feGaussianBlur stdDeviation="4" result="blur"/>
          <feMerge><feMergeNode in="blur"/><feMergeNode in="SourceGraphic"/></feMerge>
        </filter>
        <clipPath id="mainland-clip">
          <path id="mainland-clip-path" d=""/>
        </clipPath>
        <clipPath id="sea-domain-clip">
          <path id="sea-domain-clip-path" d=""/>
        </clipPath>
      </defs>

      <!-- Fixed Ocean Backdrop -->
      <rect x="0" y="0" width="1000" height="700" fill="url(#ocean-bg)"/>
      <rect x="0" y="0" width="1000" height="700" fill="url(#sea-waves)"/>

      <!-- Zoomable & Pannable Fantasy Continent Viewport -->
      <g id="map-viewport">
        <image id="terrain-basemap" href="__TERRAIN_MAP_URI__" x="0" y="0" width="1000" height="700" preserveAspectRatio="none" pointer-events="none"/>
        <g id="layer-bathymetry" pointer-events="none"></g>
        <g id="layer-sea-territories" clip-path="url(#sea-domain-clip)"></g>
        <g id="layer-land-voronoi" clip-path="url(#mainland-clip)"></g>
        <g id="layer-archipelago" pointer-events="none"></g>
        <g id="layer-coastline" pointer-events="none"></g>
        <g id="layer-roads" pointer-events="none"></g>
        <g id="layer-diplomacy" pointer-events="none"></g>
        <g id="layer-calamities" pointer-events="none"></g>
        <g id="layer-labels" pointer-events="none"></g>
        <g id="layer-relics"></g>
        <g id="layer-saintesses"></g>
      </g>

      <!-- Fixed Antique Compass Rose & Cartouche -->
      <g transform="translate(946,646)" opacity="0.65" pointer-events="none">
        <circle r="29" fill="rgba(8,16,30,0.72)" stroke="#c9a255" stroke-width="1.1"/>
        <circle r="23" fill="none" stroke="rgba(201,162,85,0.35)" stroke-width="0.7" stroke-dasharray="2,2"/>
        <polygon points="0,-24 5,-5 0,0 -5,-5" fill="#f5c451"/>
        <polygon points="0,24 5,5 0,0 -5,5" fill="#94a3b8"/>
        <polygon points="-24,0 -5,-5 0,0 -5,5" fill="#94a3b8"/>
        <polygon points="24,0 5,-5 0,0 5,5" fill="#94a3b8"/>
        <text x="0" y="-31" text-anchor="middle" fill="#f5c451" font-size="10" font-weight="700">N</text>
      </g>
    </svg>

    <div class="map-legend">
      <span><i class="legend-dot" style="background:#f5c451"></i>清醒圣女</span>
      <span><i class="legend-dot" style="background:#818cf8"></i>圣眠中</span>
      <span><i class="legend-dot" style="background:#facc15;box-shadow:0 0 6px #facc15"></i>十阶真神</span>
      <span><i class="legend-dot" style="background:#38bdf8"></i>圣物/碎片</span>
      <span><i class="legend-dot" style="background:#c084fc"></i>血脉破限</span>
      <span><i class="legend-dot" style="background:#fb923c"></i>霸主更迭</span>
      <span><i class="legend-dot" style="background:#ef4444"></i>战火/毁灭者</span>
    </div>
    <div id="map-tooltip"></div>
  </div>

  <aside class="side-panel">
    <div class="tabs">
      <button class="tab-btn active" data-tab="chronicle">编年史</button>
      <button class="tab-btn" data-tab="evolution">文明演化志</button>
      <button class="tab-btn" data-tab="saintesses">九圣女榜</button>
      <button class="tab-btn" data-tab="diplomacy">外交圣物</button>
      <button class="tab-btn" data-tab="provinces">地块土著</button>
    </div>
    <div class="tab-body" id="tab-body"></div>
  </aside>
</div>

<div class="timeline-footer">
  <div class="episode-bar" id="episode-bar"></div>
  <div class="timeline-bar">
    <button class="ctrl-btn" id="btn-prev" title="上一帧">◀</button>
    <button class="ctrl-btn primary" id="btn-play">▶ 播放</button>
    <button class="ctrl-btn" id="btn-next" title="下一帧">▶</button>
    <button class="ctrl-btn" id="btn-speed">1x</button>
    <div class="slider-wrap">
      <div class="milestone-track" id="milestone-track"></div>
      <input type="range" id="timeline-slider" min="0" max="0" value="0" step="1">
    </div>
    <div class="year-readout" id="year-readout">圣历 0 年</div>
  </div>
</div>

<script id="atlas-data" type="application/json">__ATLAS_JSON__</script>
<script>
(function() {
  const DATA = JSON.parse(document.getElementById("atlas-data").textContent);
  const PROVINCES = DATA.static_provinces || [];
  const SNAPSHOTS = DATA.snapshots || [];
  const EVENTS = DATA.events || [];
  const EPISODE_YEARS = Math.max(50, DATA.episode_years || 200);
  const PROV_MAP = {};
  PROVINCES.forEach(p => { PROV_MAP[p.id] = p; });

  const TERRAIN_NAMES = {
    ocean: "深海", reef: "珊瑚礁", coast: "海岸", plains: "平原",
    forest: "古林", mountain: "山脉", volcano: "火山", desert: "沙漠",
    tundra: "永冻原", rift: "裂谷", sky_spire: "浮空塔", underdark: "幽暗地窟"
  };
  const STATE_LABELS = {
    awake: ["清醒", "awake"],
    sleeping: ["圣眠", "sleeping"],
    ascended_god: ["十阶真神", "god"],
    fallen: ["陨落", "fallen"]
  };
  const PHASE_LABELS = {
    genesis_open: "创世初开",
    genesis_end: "创世定局",
    decade_open: "十年风云",
    decade_close: "十年收官",
    final: "终局定榜"
  };
  const PROSP_LABELS = {
    golden_age: "黄金盛世",
    rising: "稳步崛起",
    stagnant: "守成停滞",
    turmoil: "内乱分裂",
    decline: "灾变衰退",
    revival: "浴火重生"
  };

  let curIdx = Math.max(0, SNAPSHOTS.length - 1);
  let activeTab = "chronicle";
  let selectedProvId = PROVINCES.length ? PROVINCES[0].id : "";
  let selectedCivId = "civ_human";
  let highlightSelectedCiv = true;
  let activeEpisode = 0; // 0 = All, 1 = 0..200, 2 = 200..400, ...
  const HAS_TERRAIN_ART = Boolean(document.getElementById("terrain-basemap") && document.getElementById("terrain-basemap").getAttribute("href"));
  let mapMode = HAS_TERRAIN_ART ? "illustrated" : "political"; // "illustrated" | "terrain" | "political"
  let playTimer = null;
  let speedIdx = 0;
  const SPEEDS = [1, 2, 4];

  // Deterministic organic fantasy coastline enclosing all 40 mainland provinces
  // with natural bays, peninsulas, straits, and headlands (all land province centers strictly inside)
  const MAINLAND_POINTS = [
    [206, 138], [244, 108], [278, 72], [322, 54], [372, 62],
    [418, 42], [468, 38], [520, 50], [568, 34], [620, 44],
    [668, 66], [716, 54], [768, 64], [826, 78], [888, 60],
    [946, 66], [968, 106], [954, 158], [964, 212], [960, 266],
    [934, 308], [948, 358], [970, 428], [976, 486], [952, 536],
    [926, 588], [884, 628], [834, 622], [790, 594], [744, 616],
    [694, 592], [648, 606], [596, 620], [552, 648], [506, 678],
    [452, 676], [412, 642], [364, 632], [312, 622], [268, 638],
    [212, 626], [156, 618], [108, 592], [64, 558], [52, 514],
    [76, 472], [74, 426], [104, 382], [126, 336], [152, 294],
    [164, 250], [186, 206], [188, 168]
  ];

  // Organic maritime boundary for NW ocean/reef provinces
  const SEA_DOMAIN_POINTS = [
    [26, 36], [116, 26], [220, 32], [250, 82], [224, 140],
    [194, 210], [160, 286], [98, 304], [42, 284], [26, 216], [22, 126]
  ];

  // Handcrafted organic island clusters for NW sea/reef provinces
  const ARCHIPELAGO_ISLANDS = [
    [[96, 122], [122, 108], [152, 118], [158, 144], [134, 162], [104, 152]],
    [[166, 54], [192, 46], [212, 60], [202, 82], [174, 78]],
    [[56, 58], [82, 50], [98, 68], [86, 88], [60, 82]],
    [[54, 232], [78, 224], [96, 244], [84, 264], [58, 256]]
  ];

  function smoothClosedPath(pts) {
    if (!pts || pts.length < 3) return "";
    const n = pts.length;
    let d = "";
    for (let i = 0; i < n; i++) {
      const p0 = pts[(i - 1 + n) % n];
      const p1 = pts[i];
      const p2 = pts[(i + 1) % n];
      const mx1 = (p0[0] + p1[0]) * 0.5;
      const my1 = (p0[1] + p1[1]) * 0.5;
      const mx2 = (p1[0] + p2[0]) * 0.5;
      const my2 = (p1[1] + p2[1]) * 0.5;
      if (i === 0) d += "M " + mx1.toFixed(1) + " " + my1.toFixed(1) + " ";
      d += "Q " + p1[0].toFixed(1) + " " + p1[1].toFixed(1) + " " + mx2.toFixed(1) + " " + my2.toFixed(1) + " ";
    }
    return d + "Z";
  }

  const MAINLAND_PATH_D = smoothClosedPath(MAINLAND_POINTS);
  const SEA_DOMAIN_PATH_D = smoothClosedPath(SEA_DOMAIN_POINTS);
  document.getElementById("mainland-clip-path").setAttribute("d", MAINLAND_PATH_D);
  document.getElementById("sea-domain-clip-path").setAttribute("d", SEA_DOMAIN_PATH_D);

  // Exact Sutherland-Hodgman half-plane clipping Voronoi polygon builder (zero deps!)
  function clipPolygonHalfPlane(poly, ax, ay, bx, by) {
    if (!poly.length) return [];
    const mx = (ax + bx) * 0.5;
    const my = (ay + by) * 0.5;
    const nx = bx - ax;
    const ny = by - ay;
    const inside = (pt) => ((pt[0] - mx) * nx + (pt[1] - my) * ny) <= 1e-6;
    const intersect = (p1, p2) => {
      const d1 = (p1[0] - mx) * nx + (p1[1] - my) * ny;
      const d2 = (p2[0] - mx) * nx + (p2[1] - my) * ny;
      const t = d1 / (d1 - d2 + 1e-12);
      return [p1[0] + t * (p2[0] - p1[0]), p1[1] + t * (p2[1] - p1[1])];
    };
    const out = [];
    for (let i = 0; i < poly.length; i++) {
      const curr = poly[i];
      const prev = poly[(i + poly.length - 1) % poly.length];
      const cIn = inside(curr);
      const pIn = inside(prev);
      if (cIn) {
        if (!pIn) out.push(intersect(prev, curr));
        out.push(curr);
      } else if (pIn) {
        out.push(intersect(prev, curr));
      }
    }
    return out;
  }

  function computeVoronoiCells() {
    const cells = {};
    const box = [[14, 14], [986, 14], [986, 686], [14, 686]];
    for (let i = 0; i < PROVINCES.length; i++) {
      const a = PROVINCES[i];
      let poly = box.slice();
      for (let j = 0; j < PROVINCES.length; j++) {
        if (i === j) continue;
        const b = PROVINCES[j];
        poly = clipPolygonHalfPlane(poly, a.x, a.y, b.x, b.y);
        if (!poly.length) break;
      }
      cells[a.id] = poly;
    }
    return cells;
  }

  const VORONOI = computeVoronoiCells();
  const SVG_NS = "http://www.w3.org/2000/svg";
  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const k in attrs) el.setAttribute(k, attrs[k]);
    return el;
  }
  function escHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  // Render static fantasy bathymetry & coastline frame once
  function initStaticCartography() {
    const gBath = document.getElementById("layer-bathymetry");
    const gArch = document.getElementById("layer-archipelago");
    const gCoast = document.getElementById("layer-coastline");

    [
      { sw: 34, stroke: "rgba(56, 189, 248, 0.06)" },
      { sw: 20, stroke: "rgba(56, 189, 248, 0.09)" },
      { sw: 10, stroke: "rgba(186, 230, 253, 0.14)" }
    ].forEach(ring => {
      gBath.appendChild(svgEl("path", {
        d: MAINLAND_PATH_D,
        fill: "none",
        stroke: ring.stroke,
        "stroke-width": ring.sw,
        "stroke-linejoin": "round"
      }));
    });
    gBath.appendChild(svgEl("path", {
      d: MAINLAND_PATH_D,
      fill: "#1a283f",
      stroke: "none"
    }));

    ARCHIPELAGO_ISLANDS.forEach(isl => {
      const d = smoothClosedPath(isl);
      gArch.appendChild(svgEl("path", {
        d: d,
        fill: "rgba(214, 194, 152, 0.22)",
        stroke: "rgba(226, 200, 140, 0.55)",
        "stroke-width": "1.3"
      }));
    });

    gCoast.appendChild(svgEl("path", {
      d: MAINLAND_PATH_D,
      fill: "none",
      stroke: "#d8b467",
      "stroke-width": "2.1",
      "stroke-linejoin": "round",
      opacity: "0.85"
    }));
    gCoast.appendChild(svgEl("path", {
      d: SEA_DOMAIN_PATH_D,
      fill: "none",
      stroke: "rgba(125, 211, 252, 0.28)",
      "stroke-width": "1.1",
      "stroke-dasharray": "5,4"
    }));
  }

  // Smooth Wheel Zoom & Mouse Drag Pan
  let zoom = 1.0;
  let panX = 0.0;
  let panY = 0.0;
  let isDragging = false;
  let dragMoved = false;
  let dragStartClientX = 0;
  let dragStartClientY = 0;
  let dragStartPanX = 0;
  let dragStartPanY = 0;

  const svgNode = document.getElementById("atlas-svg");
  const viewportNode = document.getElementById("map-viewport");
  const zoomReadout = document.getElementById("zoom-readout");

  function clampViewport() {
    zoom = Math.max(0.75, Math.min(3.2, zoom));
    const maxPanX = 650 * zoom;
    const maxPanY = 480 * zoom;
    panX = Math.max(-maxPanX, Math.min(maxPanX, panX));
    panY = Math.max(-maxPanY, Math.min(maxPanY, panY));
  }
  function applyViewportTransform() {
    clampViewport();
    viewportNode.setAttribute(
      "transform",
      "translate(" + panX.toFixed(1) + "," + panY.toFixed(1) + ") scale(" + zoom.toFixed(3) + ")"
    );
    zoomReadout.textContent = Math.round(zoom * 100) + "%";
  }
  function clientToSvg(clientX, clientY) {
    const rect = svgNode.getBoundingClientRect();
    const sx = ((clientX - rect.left) / Math.max(1, rect.width)) * 1000;
    const sy = ((clientY - rect.top) / Math.max(1, rect.height)) * 700;
    return [sx, sy];
  }
  function zoomAroundPoint(factor, cx, cy) {
    const oldZoom = zoom;
    const nextZoom = Math.max(0.75, Math.min(3.2, oldZoom * factor));
    const ratio = nextZoom / oldZoom;
    panX = cx - (cx - panX) * ratio;
    panY = cy - (cy - panY) * ratio;
    zoom = nextZoom;
    applyViewportTransform();
  }

  svgNode.addEventListener("wheel", (e) => {
    e.preventDefault();
    const pt = clientToSvg(e.clientX, e.clientY);
    const factor = e.deltaY < 0 ? 1.15 : 0.87;
    zoomAroundPoint(factor, pt[0], pt[1]);
  }, { passive: false });

  svgNode.addEventListener("mousedown", (e) => {
    if (e.button !== 0) return;
    isDragging = true;
    dragMoved = false;
    dragStartClientX = e.clientX;
    dragStartClientY = e.clientY;
    dragStartPanX = panX;
    dragStartPanY = panY;
    svgNode.classList.add("dragging");
  });
  window.addEventListener("mousemove", (e) => {
    if (!isDragging) return;
    const dxPx = e.clientX - dragStartClientX;
    const dyPx = e.clientY - dragStartClientY;
    if (Math.hypot(dxPx, dyPx) > 4) dragMoved = true;
    const rect = svgNode.getBoundingClientRect();
    panX = dragStartPanX + (dxPx / Math.max(1, rect.width)) * 1000;
    panY = dragStartPanY + (dyPx / Math.max(1, rect.height)) * 700;
    applyViewportTransform();
  });
  window.addEventListener("mouseup", () => {
    if (!isDragging) return;
    isDragging = false;
    svgNode.classList.remove("dragging");
  });

  document.getElementById("btn-zoom-in").addEventListener("click", () => zoomAroundPoint(1.22, 500, 350));
  document.getElementById("btn-zoom-out").addEventListener("click", () => zoomAroundPoint(0.82, 500, 350));
  document.getElementById("btn-zoom-reset").addEventListener("click", () => { zoom = 1.0; panX = 0; panY = 0; applyViewportTransform(); });

  function syncMapModeUI() {
    const basemap = document.getElementById("terrain-basemap");
    const gBath = document.getElementById("layer-bathymetry");
    const gArch = document.getElementById("layer-archipelago");
    const gCoast = document.getElementById("layer-coastline");
    const showArt = HAS_TERRAIN_ART && mapMode !== "political";
    if (basemap) basemap.style.display = showArt ? "inline" : "none";
    if (gBath) gBath.style.display = showArt ? "none" : "inline";
    if (gArch) gArch.style.display = showArt ? "none" : "inline";
    if (gCoast) gCoast.style.opacity = showArt ? (mapMode === "terrain" ? "0.18" : "0.42") : "1.0";
    document.querySelectorAll(".mode-btn").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.mode === mapMode);
    });
  }
  document.querySelectorAll(".mode-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      mapMode = btn.dataset.mode || "illustrated";
      if (!HAS_TERRAIN_ART && mapMode !== "political") mapMode = "political";
      syncMapModeUI();
      renderAll();
    });
  });

  const tooltip = document.getElementById("map-tooltip");
  function showTip(evt, html) {
    if (isDragging && dragMoved) return;
    tooltip.innerHTML = html;
    tooltip.style.display = "block";
    const stage = document.querySelector(".map-stage").getBoundingClientRect();
    let lx = evt.clientX - stage.left + 14;
    let ly = evt.clientY - stage.top + 14;
    if (lx + 280 > stage.width) lx = Math.max(8, lx - 295);
    if (ly + 150 > stage.height) ly = Math.max(8, ly - 160);
    tooltip.style.left = lx + "px";
    tooltip.style.top = ly + "px";
  }
  function hideTip() { tooltip.style.display = "none"; }

  // Dynamic Episode Jump Bar
  function buildEpisodeBar() {
    const bar = document.getElementById("episode-bar");
    const maxYr = SNAPSHOTS.length ? SNAPSHOTS[SNAPSHOTS.length - 1].year : 0;
    const epCount = Math.max(1, Math.ceil(Math.max(1, maxYr) / EPISODE_YEARS));
    let html = "<span class='ep-label'>分期快跳：</span>";
    html += "<button class='ep-btn" + (activeEpisode === 0 ? " active" : "") + "' data-ep='0'>全纪元 (0-" + maxYr + "年)</button>";
    for (let ep = 1; ep <= epCount; ep++) {
      const y0 = (ep - 1) * EPISODE_YEARS;
      const y1 = ep * EPISODE_YEARS;
      html += "<button class='ep-btn" + (activeEpisode === ep ? " active" : "") + "' data-ep='" + ep + "'>第" + ep + "期 " + y0 + "-" + y1 + "年</button>";
    }
    bar.innerHTML = html;
    bar.querySelectorAll(".ep-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        activeEpisode = parseInt(btn.dataset.ep, 10) || 0;
        if (activeEpisode > 0) {
          const y0 = (activeEpisode - 1) * EPISODE_YEARS;
          const y1 = activeEpisode * EPISODE_YEARS;
          // Jump to end of episode if available, else first snapshot inside episode
          let targetIdx = -1;
          for (let i = SNAPSHOTS.length - 1; i >= 0; i--) {
            if (SNAPSHOTS[i].year >= y0 && SNAPSHOTS[i].year <= y1) { targetIdx = i; break; }
          }
          if (targetIdx >= 0) curIdx = targetIdx;
        }
        buildEpisodeBar();
        renderAll();
      });
    });
  }

  function renderMilestones() {
    const track = document.getElementById("milestone-track");
    track.innerHTML = "";
    if (SNAPSHOTS.length <= 1) return;
    SNAPSHOTS.forEach((snap, idx) => {
      const ms = snap.milestones || [];
      if (!ms.length) return;
      const pct = (idx / (SNAPSHOTS.length - 1)) * 100;
      const kind = ms.includes("world_ender")
        ? "world_ender"
        : (ms.includes("ascension")
          ? "ascension"
          : (ms.includes("hegemon")
            ? "hegemon"
            : (ms.includes("bloodline") ? "bloodline" : "extinction")));
      const dot = document.createElement("div");
      dot.className = "ms-dot " + kind;
      dot.style.left = pct + "%";
      track.appendChild(dot);
    });
  }

  function renderMap(snap) {
    const gSea = document.getElementById("layer-sea-territories");
    const gLand = document.getElementById("layer-land-voronoi");
    const gRoads = document.getElementById("layer-roads");
    const gDip = document.getElementById("layer-diplomacy");
    const gCal = document.getElementById("layer-calamities");
    const gLbl = document.getElementById("layer-labels");
    const gRel = document.getElementById("layer-relics");
    const gSnt = document.getElementById("layer-saintesses");
    gSea.innerHTML = ""; gLand.innerHTML = ""; gRoads.innerHTML = ""; gDip.innerHTML = "";
    gCal.innerHTML = ""; gLbl.innerHTML = ""; gRel.innerHTML = ""; gSnt.innerHTML = "";

    const civs = snap.civilizations || {};
    const provStates = snap.provinces || {};
    const focusCiv = (activeTab === "evolution" && highlightSelectedCiv && selectedCivId) ? selectedCivId : "";

    // 1. Voronoi cells split cleanly into maritime vs organic mainland clip
    PROVINCES.forEach(p => {
      const poly = VORONOI[p.id] || [];
      if (!poly.length) return;
      const ps = provStates[p.id] || {};
      const owner = ps.owner ? civs[ps.owner] : null;
      const isSea = (p.terrain === "ocean" || p.terrain === "reef");
      const targetLayer = isSea ? gSea : gLand;

      let fill = isSea ? "#153658" : "#bfa980";
      let fillOp = isSea ? 0.42 : 0.34;
      let strokeCol = isSea ? "rgba(125,211,252,0.34)" : "rgba(241,226,193,0.38)";
      let strokeW = 1.0;
      const showArt = HAS_TERRAIN_ART && mapMode !== "political";
      if (showArt) {
        if (mapMode === "terrain") {
          fill = owner ? (owner.color || fill) : "transparent";
          fillOp = 0.0;
          strokeCol = owner ? (owner.color || "rgba(255,245,220,0.28)") : "rgba(255,245,220,0.16)";
          strokeW = owner ? 1.15 : 0.6;
        } else {
          // Illustrated overlay: let hand-painted forests, snow mountains, volcanoes & ocean shine right through!
          fill = owner ? (owner.color || fill) : "transparent";
          if (owner) {
            fillOp = owner.is_player ? (isSea ? 0.28 : 0.36) : (isSea ? 0.18 : 0.24);
            strokeCol = owner.color || "rgba(255,248,220,0.55)";
            strokeW = owner.is_player ? 1.65 : 1.1;
          } else {
            fillOp = 0.0;
            strokeCol = isSea ? "rgba(186,230,253,0.22)" : "rgba(255,245,220,0.24)";
            strokeW = 0.7;
          }
        }
      } else if (owner) {
        fill = owner.color || fill;
        fillOp = owner.is_player ? (isSea ? 0.42 : 0.74) : (isSea ? 0.30 : 0.46);
      }
      const isFocused = focusCiv && ps.owner === focusCiv;
      if (focusCiv && !isFocused) {
        fillOp = showArt ? Math.max(0.0, fillOp * 0.35) : Math.max(0.14, fillOp * 0.45);
      } else if (isFocused) {
        fillOp = showArt ? Math.min(0.58, fillOp + 0.18) : Math.min(0.92, fillOp + 0.16);
      }

      const pts = poly.map(pt => pt[0].toFixed(1) + "," + pt[1].toFixed(1)).join(" ");
      const el = svgEl("polygon", {
        points: pts,
        fill: fill,
        "fill-opacity": fillOp.toFixed(2),
        stroke: isFocused ? "#facc15" : strokeCol,
        "stroke-width": p.id === selectedProvId ? "2.8" : (isFocused ? "2.6" : strokeW.toFixed(2)),
        "stroke-dasharray": isSea ? "4,3" : "none",
        class: "prov-poly" + (p.id === selectedProvId ? " selected" : "") + (isFocused ? " civ-focus" : "")
      });
      el.addEventListener("mousemove", (e) => {
        const oName = owner ? (owner.name + "（" + owner.race + " · " + (owner.era_stage || "") + "）") : "无主荒野/秘境";
        const sc = ps.scorched ? "<br><span style='color:#fca5a5'>⚠ 焦土重创状态</span>" : "";
        const w = (ps.wonders && ps.wonders.length) ? ("<br>奇观：" + escHtml(ps.wonders.join("、"))) : "";
        showTip(e, "<b>" + escHtml(p.name) + "</b> [" + (TERRAIN_NAMES[p.terrain] || p.terrain) + "]<br>归属：" + escHtml(oName) + "<br>人口：" + (ps.pop || 0).toLocaleString() + " | 魔脉：" + (ps.mana || 5) + "<br>特产：" + escHtml(p.resource) + w + sc);
      });
      el.addEventListener("mouseleave", hideTip);
      el.addEventListener("click", () => {
        if (dragMoved) return;
        selectedProvId = p.id;
        if (ps.owner && civs[ps.owner]) {
          selectedCivId = ps.owner;
        }
        if (activeTab !== "evolution") activeTab = "provinces";
        syncTabs();
        renderAll();
      });
      targetLayer.appendChild(el);

      if (ps.scorched) {
        targetLayer.appendChild(svgEl("polygon", {
          points: pts,
          fill: "url(#scorched-hatch)",
          "pointer-events": "none"
        }));
      }
    });

    // 2. Subtle land roads & dashed maritime sea lanes
    const drawnEdges = new Set();
    PROVINCES.forEach(p => {
      (p.neighbors || []).forEach(nbId => {
        const key = p.id < nbId ? (p.id + "|" + nbId) : (nbId + "|" + p.id);
        if (drawnEdges.has(key) || !PROV_MAP[nbId]) return;
        drawnEdges.add(key);
        const nb = PROV_MAP[nbId];
        const seaLink = (p.terrain === "ocean" || p.terrain === "reef" || nb.terrain === "ocean" || nb.terrain === "reef");
        gRoads.appendChild(svgEl("line", {
          x1: p.x, y1: p.y, x2: nb.x, y2: nb.y,
          stroke: seaLink ? "rgba(125,211,252,0.22)" : "rgba(255,245,220,0.09)",
          "stroke-width": seaLink ? "1.1" : "0.8",
          "stroke-dasharray": seaLink ? "4,4" : "none"
        }));
      });
    });

    // 3. Wars & Public Alliances arcs
    (snap.treaties || []).forEach(tr => {
      if (!tr.is_public && tr.kind !== "war") return;
      if (!tr.parties || tr.parties.length < 2) return;
      const cA = civs[tr.parties[0]];
      const cB = civs[tr.parties[1]];
      if (!cA || !cB || !PROV_MAP[cA.capital] || !PROV_MAP[cB.capital]) return;
      const pA = PROV_MAP[cA.capital];
      const pB = PROV_MAP[cB.capital];
      const mx = (pA.x + pB.x) * 0.5;
      const my = (pA.y + pB.y) * 0.5 - 26;
      const isWar = tr.kind === "war";
      if (!isWar && tr.kind !== "alliance") return;
      gDip.appendChild(svgEl("path", {
        d: "M " + pA.x + " " + pA.y + " Q " + mx + " " + my + " " + pB.x + " " + pB.y,
        fill: "none",
        stroke: isWar ? "#ef4444" : "#facc15",
        "stroke-width": isWar ? "2.4" : "1.8",
        "stroke-dasharray": isWar ? "7,5" : "none",
        opacity: isWar ? "0.88" : "0.65"
      }));
    });

    // 4. Active World Enders, Epoch Lords & Regional Calamities
    const activeWEs = (snap.calamities || []).filter(c => c.kind === "world_ender" || c.kind === "apocalypse_god" || c.kind === "epoch_lord");
    const banner = document.getElementById("boss-banner");
    const hdrBoss = document.getElementById("hdr-boss");
    if (activeWEs.length) {
      const b = activeWEs[0];
      const bTag = b.kind === "apocalypse_god" ? "虚空终极星神" : (b.kind === "epoch_lord" ? "纪元灾厄领主" : "世界毁灭者");
      banner.style.display = "block";
      hdrBoss.style.display = "inline-block";
      hdrBoss.textContent = "⚠ " + b.name + " HP " + b.hp + "/" + b.max_hp;
      document.getElementById("boss-name").textContent = "⚠ " + bTag + " · " + b.name + " (Lv." + b.tier + ")";
      document.getElementById("boss-hp-text").textContent = "HP " + b.hp + " / " + b.max_hp;
      document.getElementById("boss-hp-fill").style.width = Math.max(2, Math.round((b.hp / Math.max(1, b.max_hp)) * 100)) + "%";
    } else {
      banner.style.display = "none";
      hdrBoss.style.display = "none";
    }
    (snap.calamities || []).forEach(cal => {
      (cal.provinces || []).forEach(pid => {
        const p = PROV_MAP[pid];
        if (!p) return;
        const isMajor = (cal.kind === "world_ender" || cal.kind === "apocalypse_god" || cal.kind === "epoch_lord");
        gCal.appendChild(svgEl("circle", {
          cx: p.x, cy: p.y, r: isMajor ? "26" : "18",
          fill: "rgba(239, 68, 68, 0.22)",
          stroke: "#ef4444", "stroke-width": "2.2",
          class: "pulse-ring"
        }));
      });
    });

    // 5. Province Labels
    PROVINCES.forEach(p => {
      const ps = provStates[p.id] || {};
      const txt = svgEl("text", {
        x: p.x, y: p.y + 16,
        "text-anchor": "middle",
        fill: "#f8f1df",
        "font-size": ps.is_capital ? "10.2" : "8.9",
        "font-weight": ps.is_capital ? "700" : "500",
        stroke: "rgba(7,14,26,0.92)",
        "stroke-width": "2.8",
        "paint-order": "stroke"
      });
      txt.textContent = p.name;
      gLbl.appendChild(txt);
    });

    // 6. Holy Relics markers
    const relicOffset = {};
    (snap.relics || []).forEach(r => {
      const p = PROV_MAP[r.province];
      if (!p) return;
      const k = relicOffset[r.province] || 0;
      relicOffset[r.province] = k + 1;
      const rx = p.x + 15 + (k % 3) * 10;
      const ry = p.y - 12 - Math.floor(k / 3) * 10;
      const gem = svgEl("polygon", {
        points: rx + "," + (ry - 6) + " " + (rx + 5) + "," + ry + " " + rx + "," + (ry + 6) + " " + (rx - 5) + "," + ry,
        fill: r.is_shard ? "#facc15" : "#38bdf8",
        stroke: "#091221", "stroke-width": "1.2",
        style: "cursor:pointer"
      });
      gem.addEventListener("mousemove", (e) => {
        const own = r.owner && civs[r.owner] ? civs[r.owner].name : "无主待探索";
        const tierTxt = (r.is_shard && r.sealed)
          ? ("Lv." + r.tier + " · 太古封印中")
          : ((r.eff_tier && r.eff_tier < r.tier) ? ("显化Lv." + r.eff_tier + "/本源Lv." + r.tier) : ("Lv." + r.tier));
        showTip(e, "<b>◆ " + escHtml(r.name) + "</b> (" + tierTxt + ")<br>当前归属：" + escHtml(own) + "<br>落位：" + escHtml(p.name) + "<br>" + escHtml(r.desc));
      });
      gem.addEventListener("mouseleave", hideTip);
      gRel.appendChild(gem);
    });

    // 7. 9 Saintess Sanctuary Beacons (Bug #22: fallen tombstones offset underneath, living beacons on top!)
    const sMap = snap.saintesses || {};
    const hegCid = (snap.hegemon && snap.hegemon.civ_id) ? snap.hegemon.civ_id : "";
    const byProv = {};
    Object.keys(sMap).forEach(sid => {
      const s = sMap[sid];
      const civ = civs[s.civ_id];
      if (!civ) return;
      const p = PROV_MAP[civ.capital];
      if (!p) return;
      if (!byProv[civ.capital]) byProv[civ.capital] = { living: [], fallen: [] };
      const isFallen = (s.state === "fallen" || civ.status === "extinct");
      if (isFallen) byProv[civ.capital].fallen.push({ sid, s, civ, p });
      else byProv[civ.capital].living.push({ sid, s, civ, p });
    });

    function bindSaintessEvents(g, s, civ, isHeg) {
      g.addEventListener("mousemove", (e) => {
        const stLbl = (STATE_LABELS[s.state] || [s.state])[0];
        const lTxt = s.tier >= 10 ? "永生(99999年)" : (s.lifespan + " 年");
        const pLbl = PROSP_LABELS[civ.prosperity] || civ.prosperity || "";
        showTip(e, "<b>" + (isHeg ? "👑 " : "") + escHtml(s.name) + "（" + escHtml(s.nickname) + "）</b><br>" + escHtml(civ.name) + " · " + escHtml(civ.race) + " · 「" + escHtml(civ.era_stage || "") + "」<br>圣女 Lv." + s.tier + "/10 | 族阶 Lv." + (civ.race_tier || 1) + "/Cap." + (civ.bloodline_cap || 5) + " | " + escHtml(pLbl) + "<br>状态：" + stLbl + " | 寿元：" + lTxt + "<br>行省：" + civ.provinces + " | 军力：" + civ.mil + " | 信仰：" + civ.faith);
      });
      g.addEventListener("mouseleave", hideTip);
      g.addEventListener("click", () => {
        if (dragMoved) return;
        selectedCivId = s.civ_id;
        activeTab = "evolution";
        syncTabs();
        renderAll();
      });
    }

    // Pass 1 (bottom layer): Fallen Saintesses
    Object.keys(byProv).forEach(pid => {
      const grp = byProv[pid];
      const hasLiving = grp.living.length > 0;
      grp.fallen.forEach((item, fIdx) => {
        const s = item.s;
        const civ = item.civ;
        const p = item.p;
        if (hasLiving) {
          const fx = p.x - 16 - (fIdx * 12);
          const fy = p.y - 16;
          const g = svgEl("g", {
            transform: "translate(" + fx.toFixed(1) + "," + fy.toFixed(1) + ")",
            opacity: "0.62",
            class: "saintess-tombstone",
            style: "cursor:pointer"
          });
          g.appendChild(svgEl("circle", {
            r: "5.2",
            fill: "#334155",
            stroke: "#94a3b8",
            "stroke-width": "1.1"
          }));
          const cross = svgEl("text", {
            x: 0, y: 2.8, "text-anchor": "middle", fill: "#e2e8f0",
            "font-size": "7.5", "font-weight": "700", "pointer-events": "none"
          });
          cross.textContent = "†";
          g.appendChild(cross);
          bindSaintessEvents(g, s, civ, false);
          gSnt.appendChild(g);
        } else {
          const fx = p.x + (grp.fallen.length > 1 ? ((fIdx - (grp.fallen.length - 1) * 0.5) * 16) : 0);
          const fy = p.y - 4;
          const g = svgEl("g", {
            transform: "translate(" + fx.toFixed(1) + "," + fy.toFixed(1) + ")",
            opacity: "0.78",
            class: "saintess-tombstone",
            style: "cursor:pointer"
          });
          g.appendChild(svgEl("circle", {
            r: "7.5",
            fill: "#475569",
            stroke: "#cbd5e1",
            "stroke-width": "1.3"
          }));
          const cross = svgEl("text", {
            x: 0, y: 3, "text-anchor": "middle", fill: "#e2e8f0",
            "font-size": "8.5", "font-weight": "700", "pointer-events": "none"
          });
          cross.textContent = "†";
          g.appendChild(cross);
          const tag = svgEl("text", {
            x: 0, y: -11, "text-anchor": "middle",
            fill: "#94a3b8", "font-size": "9.0", "font-weight": "600",
            stroke: "#07101f", "stroke-width": "2.4", "paint-order": "stroke"
          });
          tag.textContent = "†" + s.name;
          g.appendChild(tag);
          bindSaintessEvents(g, s, civ, false);
          gSnt.appendChild(g);
        }
      });
    });

    // Pass 2 (top layer): Living Saintesses (symmetrical ±11px spread if multiple share a province)
    Object.keys(byProv).forEach(pid => {
      const grp = byProv[pid];
      const nLiv = grp.living.length;
      grp.living.forEach((item, lIdx) => {
        const s = item.s;
        const civ = item.civ;
        const p = item.p;
        const isHeg = (s.civ_id === hegCid && civ.status !== "extinct");
        const offsetX = nLiv > 1 ? ((lIdx - (nLiv - 1) * 0.5) * 22) : 0;
        const lx = p.x + offsetX;
        const ly = p.y - 4;
        const g = svgEl("g", {
          transform: "translate(" + lx.toFixed(1) + "," + ly.toFixed(1) + ")",
          class: "saintess-living",
          style: "cursor:pointer"
        });
        if (s.state === "ascended_god") {
          g.appendChild(svgEl("circle", { r: "21", fill: "url(#god-glow)", class: "pulse-ring" }));
        } else if (isHeg) {
          g.appendChild(svgEl("circle", { r: "16", fill: "none", stroke: "#fbbf24", "stroke-width": "2.4", class: "pulse-ring" }));
        } else if (s.state === "awake") {
          g.appendChild(svgEl("circle", { r: "13.5", fill: "none", stroke: "#f5c451", "stroke-width": "1.8", class: "pulse-ring" }));
        } else if (s.state === "sleeping") {
          g.appendChild(svgEl("circle", { r: "12.5", fill: "none", stroke: "#818cf8", "stroke-width": "1.5", "stroke-dasharray": "3,2" }));
        }
        g.appendChild(svgEl("circle", {
          r: "8.5",
          fill: civ.color || "#6366f1",
          stroke: isHeg ? "#fef08a" : "#ffffff",
          "stroke-width": isHeg ? "2.2" : "1.6"
        }));
        const badge = svgEl("text", {
          x: 0, y: 3, "text-anchor": "middle", fill: "#ffffff",
          "font-size": "8.5", "font-weight": "700", "pointer-events": "none"
        });
        badge.textContent = s.tier;
        g.appendChild(badge);

        const tag = svgEl("text", {
          x: 0, y: -13, "text-anchor": "middle",
          fill: isHeg ? "#fde047" : "#fef08a",
          "font-size": "9.8", "font-weight": "700",
          stroke: "#07101f", "stroke-width": "2.8", "paint-order": "stroke"
        });
        tag.textContent = (isHeg ? "👑" : "") + s.name + " Lv." + s.tier;
        g.appendChild(tag);

        // Lifespan bar under beacon
        const lifePct = s.tier >= 10 ? 1 : Math.max(0, Math.min(1, s.lifespan / 300));
        g.appendChild(svgEl("rect", { x: -14, y: 9, width: 28, height: 3, rx: 1.5, fill: "rgba(0,0,0,0.68)" }));
        g.appendChild(svgEl("rect", {
          x: -14, y: 9, width: (28 * lifePct).toFixed(1), height: 3, rx: 1.5,
          fill: s.tier >= 10 ? "#facc15" : (s.lifespan < 45 ? "#ef4444" : "#34d399")
        }));

        bindSaintessEvents(g, s, civ, isHeg);
        gSnt.appendChild(g);
      });
    });
  }

  function renderEvolutionTab(snap) {
    const civs = snap.civilizations || {};
    const sMap = snap.saintesses || {};
    const provStates = snap.provinces || {};
    const allIds = Object.keys(civs);
    if (!civs[selectedCivId] && allIds.length) {
      selectedCivId = allIds.find(id => civs[id].is_player) || allIds[0];
    }

    const playerIds = allIds.filter(id => civs[id].is_player).sort((a, b) => (civs[a].initial_cap - civs[b].initial_cap) || a.localeCompare(b));
    const neutralIds = allIds.filter(id => !civs[id].is_player).sort((a, b) => (civs[b].initial_cap - civs[a].initial_cap) || a.localeCompare(b));

    let html = "";

    // 1. Era Hegemon & Shift History card
    const heg = snap.hegemon;
    const hegHist = (snap.hegemon_history || []).filter(h => h.year <= snap.year);
    html += "<div class='card highlight'>";
    html += "<div class='card-hdr'><span class='card-title'>👑 当世大陆霸主与更迭志</span><span class='pill'>累计 " + hegHist.length + " 任</span></div>";
    if (heg && heg.civ_name) {
      html += "<div class='meta-row'>当世霸主：<b style='color:#fde047;cursor:pointer' data-jump-civ='" + escHtml(heg.civ_id) + "'>" + escHtml(heg.civ_name) + "</b>（" + escHtml(heg.saintess_name || "") + " · 「" + escHtml(heg.era_stage || "") + "」· 霸权分 " + (heg.score || 0) + "）</div>";
    } else {
      html += "<div class='meta-row'>群雄初立，尚待加冕初代大陆霸主。</div>";
    }
    if (hegHist.length) {
      const chain = hegHist.slice(-5).map((h, i) => {
        const endT = (h.end_year != null && h.end_year <= snap.year) ? ("-" + h.end_year) : "-今";
        return "<span class='pill' style='cursor:pointer;margin:2px 3px 0 0' data-jump-civ='" + escHtml(h.civ_id) + "'>y" + h.year + endT + " " + escHtml(h.civ_name) + "</span>";
      }).join("");
      html += "<div style='margin-top:4px'>" + chain + "</div>";
    }
    html += "</div>";

    // 2. 19-Civilization Selector Chips
    html += "<div class='card'>";
    html += "<div class='civ-picker-group'><div class='civ-picker-label'>九大圣女文明（按先天血脉上限 3→8 阶排序）</div><div class='civ-chips'>";
    playerIds.forEach(cid => {
      const c = civs[cid];
      const cls = "civ-chip" + (cid === selectedCivId ? " active" : "") + (c.status === "extinct" ? " extinct" : "");
      html += "<button class='" + cls + "' data-pick-civ='" + escHtml(cid) + "'><i class='legend-dot' style='background:" + (c.color || "#6366f1") + ";margin-right:0'></i>" + escHtml(c.race) + " Cap." + (c.bloodline_cap || 5) + "</button>";
    });
    html += "</div></div>";
    html += "<div class='civ-picker-group' style='margin-bottom:0'><div class='civ-picker-label'>十大中立古族（先天上限 8→4 阶）</div><div class='civ-chips'>";
    neutralIds.forEach(cid => {
      const c = civs[cid];
      const cls = "civ-chip" + (cid === selectedCivId ? " active" : "") + (c.status === "extinct" ? " extinct" : "");
      html += "<button class='" + cls + "' data-pick-civ='" + escHtml(cid) + "'><i class='legend-dot' style='background:" + (c.color || "#64748b") + ";margin-right:0'></i>" + escHtml(c.race) + " Cap." + (c.bloodline_cap || 5) + "</button>";
    });
    html += "</div></div></div>";

    // 3. Detailed Evolution Dossier for Selected Civilization
    const c = civs[selectedCivId];
    if (!c) return html;
    const saintess = c.saintess_id ? sMap[c.saintess_id] : null;
    const prospKey = c.prosperity || "rising";
    const prospLbl = PROSP_LABELS[prospKey] || prospKey;
    const stages = (c.stages && c.stages.length) ? c.stages : ["蒙昧部落", "城邦联邦", "古国帝国", "高阶圣域", "登神神国"];
    const curStageIdx = Math.max(0, Math.min(stages.length - 1, Math.floor((Math.max(1, c.race_tier || 1) - 1) / 2)));

    html += "<div class='card' style='border-left:4px solid " + (c.color || "#f5c451") + "'>";
    html += "<div class='card-hdr'>";
    html += "<span class='card-title'>" + escHtml(c.name) + "（" + escHtml(c.race) + "）</span>";
    html += "<div><span class='pill stage'>" + escHtml(c.era_stage || stages[curStageIdx]) + "</span> ";
    if ((c.rebirth_count || 0) > 0) {
      html += "<span class='pill' style='background:rgba(249,115,22,.22);border:1px solid #fb923c;color:#fed7aa'>🔥涅槃 " + c.rebirth_count + "/2</span> ";
    }
    if ((c.rebirth_sanctuary_until || -1) > (snap.year || 0)) {
      html += "<span class='pill' style='background:rgba(56,189,248,.18);border:1px solid #38bdf8;color:#bae6fd'>🛡护火至Y" + c.rebirth_sanctuary_until + "</span> ";
    }
    html += (c.status === "extinct" ? "<span class='pill fallen'>" + ((c.rebirth_count || 0) >= 2 ? "永久退场" : "残党潜伏") + "</span>" : "<span class='pill prosp-" + escHtml(prospKey) + "'>" + escHtml(prospLbl) + "</span>") + "</div>";
    html += "</div>";

    const sLine = saintess
      ? ("圣女：" + escHtml(saintess.name) + "（" + escHtml(saintess.nickname) + "）Lv." + saintess.tier + " · 寿元 " + (saintess.tier >= 10 ? "永生" : saintess.lifespan + "年"))
      : "中立原生古族 · 无圣女火种";
    html += "<div class='meta-row'>" + sLine + " | <label style='cursor:pointer;color:#fde68a'><input type='checkbox' id='chk-hl-civ'" + (highlightSelectedCiv ? " checked" : "") + "> 地图高亮疆域</label></div>";
    html += "<div class='meta-row'>凡人王朝：<b>" + escHtml(c.dynasty || "初创执政院") + "</b> · 当代执政者：<b>" + escHtml(c.ruler || "长老会") + "</b></div>";

    // 5-stage era ladder
    html += "<div class='stage-ladder'>";
    stages.forEach((stName, idx) => {
      const cls = idx === curStageIdx ? "stage-step current" : (idx < curStageIdx ? "stage-step reached" : "stage-step");
      html += "<div class='" + cls + "'>" + escHtml(stName) + "</div>";
    });
    html += "</div>";

    // Dual-track Bloodline & Maturation Meter (10 slots)
    const rt = c.race_tier || 1;
    const effC = c.effective_ceiling || rt;
    const cap = c.bloodline_cap || 5;
    const initCap = c.initial_cap || cap;
    const prog = c.evo_progress || 0;
    html += "<div class='meta-row' style='margin-top:6px'><b>血脉发育双轨</b>：族阶 <b style='color:#38bdf8'>Lv." + rt + "</b> / 本纪元自然成熟上限 <b style='color:#6ee7b7'>Lv." + effC + "</b> / 当前血脉上限 <b style='color:#fde047'>Cap." + cap + "</b>（初始 Cap." + initCap + " · 满熟周期 " + (c.maturation_years || 180) + "年）</div>";
    html += "<div class='tier-slots'>";
    for (let t = 1; t <= 10; t++) {
      let cls = "tier-slot";
      if (t <= rt) cls += " filled";
      else if (t <= effC) cls += " ceiling";
      else if (t <= cap) cls += " cap";
      html += "<div class='" + cls + "'>" + t + "</div>";
    }
    html += "</div>";

    html += "<div class='meta-row'><b>血脉破限工程进度</b>：" + prog + "% · 路线：" + escHtml(c.bloodline_path || "自主演化") + "</div>";
    html += "<div class='evo-prog-track'><div class='evo-prog-fill' style='width:" + Math.max(0, Math.min(100, prog)) + "%'></div></div>";
    if (c.growth_profile) {
      html += "<div class='meta-row' style='font-size:11.2px;color:#93c5fd'>" + escHtml(c.growth_profile) + "</div>";
    }

    // Compact 5 stats
    html += "<div class='stat-grid'>"
      + "<div class='stat-box'><div class='sv'>" + (c.provinces || 0) + "</div><div class='sk'>实控行省</div></div>"
      + "<div class='stat-box'><div class='sv'>" + (c.pop >= 10000 ? (c.pop / 10000).toFixed(1) + "万" : (c.pop || 0)) + "</div><div class='sk'>总人口</div></div>"
      + "<div class='stat-box'><div class='sv'>" + (c.mana || 0) + "</div><div class='sk'>魔晶</div></div>"
      + "<div class='stat-box'><div class='sv'>" + (c.faith || 0) + "</div><div class='sk'>信仰</div></div>"
      + "<div class='stat-box'><div class='sv'>" + (c.mil || 0) + "</div><div class='sk'>军力</div></div>"
      + "</div>";

    // Innate vs Evolved Bloodline Traits
    const initSet = new Set(c.initial_traits || []);
    const allTraits = c.traits || [];
    const innate = allTraits.filter(t => initSet.has(t));
    const evolved = allTraits.filter(t => !initSet.has(t));
    html += "<div class='meta-row' style='margin-top:7px'><b>先天特质</b> vs <b style='color:#d8b4fe'>后天演化破限特质</b>：</div>";
    html += "<div class='traits'>";
    innate.forEach(t => { html += "<span class='trait-chip innate'>先天 · " + escHtml(t) + "</span>"; });
    evolved.forEach(t => { html += "<span class='trait-chip evolved'>✦ 破限 · " + escHtml(t) + "</span>"; });
    if (!innate.length && !evolved.length) html += "<span class='trait-chip'>暂无特质</span>";
    html += "</div></div>";

    // 4. Wonders, Relics & Hero Lineage (alive & fallen)
    const ownedWonders = [];
    Object.keys(provStates).forEach(pid => {
      const ps = provStates[pid];
      if (ps.owner === selectedCivId && ps.wonders && ps.wonders.length) {
        const pn = PROV_MAP[pid] ? PROV_MAP[pid].name : pid;
        ps.wonders.forEach(w => ownedWonders.push(w + "（" + pn + "）"));
      }
    });
    const heldRelics = (snap.relics || []).filter(r => r.owner === selectedCivId);
    const civHeroes = (snap.heroes || []).filter(h => h.civ_id === selectedCivId);
    const aliveH = civHeroes.filter(h => h.status === "alive");
    const fallenH = civHeroes.filter(h => h.status !== "alive");

    html += "<div class='card'>";
    html += "<div class='card-hdr'><span class='card-title'>奇观 · 圣物 · 英雄谱系</span><span class='pill'>在世 " + aliveH.length + " / 故去 " + fallenH.length + "</span></div>";
    html += "<div class='meta-row'><b>持有圣物</b>：" + (heldRelics.length ? heldRelics.map(r => "<span style='color:" + (r.is_shard ? "#facc15" : "#38bdf8") + "'>「" + escHtml(r.name) + "」</span>").join("、") : "暂无") + "</div>";
    html += "<div class='meta-row'><b>帝国奇观</b>：" + (ownedWonders.length ? escHtml(ownedWonders.join("、")) : "暂无") + "</div>";
    if (aliveH.length) {
      html += "<div class='meta-row' style='margin-top:4px'><b>在世英杰</b>：" + aliveH.map(h => escHtml(h.name) + "·" + escHtml(h.title) + "(Lv." + h.tier + "," + h.age + "/" + h.max_age + "岁)").join("；") + "</div>";
    }
    if (fallenH.length) {
      html += "<div class='meta-row' style='margin-top:3px;color:#8fa0b8'><b>故去先烈</b>：" + fallenH.slice(-6).map(h => escHtml(h.name) + "·" + escHtml(h.title) + "(Lv." + h.tier + ",卒于y" + (h.death_year != null ? h.death_year : "?") + ")").join("；") + "</div>";
    }
    html += "</div>";

    // 5. Civilization Exclusive Evolution Timeline
    const logs = (c.evolution_log || []).filter(item => {
      if (item.year > snap.year) return false;
      if (activeEpisode > 0) {
        const y0 = (activeEpisode - 1) * EPISODE_YEARS;
        const y1 = activeEpisode * EPISODE_YEARS;
        return item.year >= y0 && item.year <= y1;
      }
      return true;
    }).slice().reverse();
    html += "<div class='card'><div class='card-hdr'><span class='card-title'>本族兴衰与演化时间线</span><span class='pill'>" + logs.length + " 项里程碑</span></div>";
    if (!logs.length) {
      html += "<div class='meta-row'>该区间内暂无记录。</div>";
    } else {
      logs.forEach(item => {
        const kCls = item.kind === "bloodline_breakthrough"
          ? " breakthrough"
          : ((item.kind === "hegemon_crown" || item.kind === "hegemon_lost")
            ? " hegemon"
            : (item.kind === "bloodline_backlash" ? " backlash" : ""));
        html += "<div class='evo-timeline-item" + kCls + "'><b>[圣历 " + item.year + " 年] " + escHtml(item.title) + "</b>"
          + (item.detail ? ("<div class='meta-row' style='font-size:11.3px'>" + escHtml(item.detail) + "</div>") : "")
          + "</div>";
      });
    }
    html += "</div>";

    return html;
  }

  function renderSidePanel(snap) {
    const body = document.getElementById("tab-body");
    const civs = snap.civilizations || {};
    const sMap = snap.saintesses || {};

    if (activeTab === "evolution") {
      body.innerHTML = renderEvolutionTab(snap);
      body.querySelectorAll("[data-pick-civ]").forEach(btn => {
        btn.addEventListener("click", () => {
          selectedCivId = btn.dataset.pickCiv;
          renderAll();
        });
      });
      body.querySelectorAll("[data-jump-civ]").forEach(el => {
        el.addEventListener("click", () => {
          selectedCivId = el.dataset.jumpCiv;
          renderAll();
        });
      });
      const chk = document.getElementById("chk-hl-civ");
      if (chk) {
        chk.addEventListener("change", (e) => {
          highlightSelectedCiv = !!e.target.checked;
          renderMap(snap);
        });
      }
      return;
    }

    if (activeTab === "chronicle") {
      const yearEvents = EVENTS.filter(e => e.year === snap.year);
      let html = "<div class='card highlight'><div class='card-hdr'><span class='card-title'>圣历 " + snap.year + " 年 · " + (PHASE_LABELS[snap.phase] || snap.phase) + "</span><span class='pill'>" + yearEvents.length + " 条记录</span></div><div class='meta-row'>" + escHtml(snap.note || "艾瑟尔大陆风云演进中。") + "</div></div>";
      if (!yearEvents.length) {
        html += "<div class='card'><div class='meta-row'>本年份暂无详细史料事件。</div></div>";
      } else {
        yearEvents.forEach(ev => {
          const isDanger = (ev.type === "CIV_EXTINCTION" || ev.type === "WORLD_ENDER_SPAWN" || ev.type === "SAINTESS_MORTAL_END");
          const isHighlight = (ev.type === "HEGEMON_SHIFT" || ev.type === "BLOODLINE_EVOLVED" || ev.type === "TIER_ASCENSION");
          html += "<div class='card" + (isDanger ? " danger" : (isHighlight ? " highlight" : "")) + "'>";
          html += "<div class='card-hdr'><span class='card-title'>" + escHtml(ev.phase || ev.type) + "</span><span class='pill'>圣历 " + ev.year + " 年</span></div>";
          html += "<div class='meta-row' style='color:#f1e8d6'>" + escHtml(ev.headline) + "</div>";
          if (ev.speech) {
            html += "<div class='speech-box'>" + escHtml(ev.speech) + "</div>";
          } else if (ev.transcript && ev.transcript.length) {
            html += "<div class='speech-box'>" + ev.transcript.map(t => "<b>" + escHtml(t.speaker) + "：</b>" + escHtml(t.text)).join("<br>") + "</div>";
          } else if (ev.detail && ev.type !== "DECADE_CHRONICLE") {
            html += "<div class='meta-row' style='margin-top:4px'>" + escHtml(ev.detail) + "</div>";
          }
          html += "</div>";
        });
      }
      body.innerHTML = html;
      return;
    }

    if (activeTab === "saintesses") {
      const list = Object.keys(sMap).map(sid => ({ sid, s: sMap[sid], c: civs[sMap[sid].civ_id] || {} }));
      list.sort((a, b) => (b.s.tier - a.s.tier) || ((b.c.race_tier || 0) - (a.c.race_tier || 0)) || ((b.c.provinces || 0) - (a.c.provinces || 0)));
      const hegCid = (snap.hegemon && snap.hegemon.civ_id) ? snap.hegemon.civ_id : "";
      body.innerHTML = list.map((item, idx) => {
        const s = item.s; const c = item.c;
        const st = STATE_LABELS[s.state] || [s.state, ""];
        const extTag = c.status === "extinct" ? " <span class='pill fallen'>已灭族</span>" : "";
        const hegTag = (s.civ_id === hegCid && c.status !== "extinct") ? " <span class='pill prosp-golden_age'>👑当世霸主</span>" : "";
        const lifeTxt = s.tier >= 10 ? "永生真神" : (s.lifespan + " 年");
        const pct = s.tier >= 10 ? 100 : Math.max(0, Math.min(100, Math.round(s.lifespan / 3.5)));
        const relicsHeld = (snap.relics || []).filter(r => r.owner === s.civ_id);
        return "<div class='card' style='border-left:4px solid " + (c.color || "#64748b") + ";cursor:pointer' data-open-evo='" + escHtml(s.civ_id) + "'>"
          + "<div class='card-hdr'><span class='card-title'>#" + (idx + 1) + " " + escHtml(s.name) + "（" + escHtml(c.race || "") + "）</span>"
          + "<div><span class='pill " + st[1] + "'>Lv." + s.tier + " · " + st[0] + "</span>" + hegTag + extTag + "</div></div>"
          + "<div class='meta-row'>" + escHtml(c.name || "") + " · 「" + escHtml(c.era_stage || "") + "」 | 族阶 Lv." + (c.race_tier || 1) + "/Cap." + (c.bloodline_cap || 5) + "（破限 " + (c.evo_progress || 0) + "%）</div>"
          + "<div class='meta-row'>寿元：" + lifeTxt + " | 圣眠 " + s.sleep_count + " 次 / 敲钟 " + s.emergency_wakes + " 次 | 兴衰：" + escHtml(PROSP_LABELS[c.prosperity] || c.prosperity || "") + "</div>"
          + "<div class='life-bar'><div class='life-fill' style='width:" + pct + "%;background:" + (c.color || "#f5c451") + "'></div></div>"
          + "<div class='meta-row'>行省 <b>" + (c.provinces || 0) + "</b> | 人口 " + (c.pop || 0).toLocaleString() + " | 魔晶 " + (c.mana || 0) + " | 信仰 " + (c.faith || 0) + " | 军力 " + (c.mil || 0) + " | 圣物 " + relicsHeld.length + "</div>"
          + "<div class='traits'>" + (c.traits || []).map(t => "<span class='trait-chip'>" + escHtml(t) + "</span>").join("") + "</div>"
          + "</div>";
      }).join("");
      body.querySelectorAll("[data-open-evo]").forEach(card => {
        card.addEventListener("click", () => {
          selectedCivId = card.dataset.openEvo;
          activeTab = "evolution";
          syncTabs();
          renderAll();
        });
      });
      return;
    }

    if (activeTab === "diplomacy") {
      const wars = (snap.treaties || []).filter(t => t.kind === "war");
      const pacts = (snap.treaties || []).filter(t => t.kind !== "war" && t.is_public);
      const labelC = (cid) => civs[cid] ? civs[cid].name : cid;
      let html = "<div class='card'><div class='card-hdr'><span class='card-title'>活跃战事与公开外交</span><span class='pill'>" + (wars.length + pacts.length) + " 项</span></div>";
      if (!wars.length && !pacts.length) {
        html += "<div class='meta-row'>当前暂无活跃战争或公开条约。</div>";
      } else {
        wars.forEach(w => {
          html += "<div class='meta-row' style='margin-top:5px'><span class='pill war'>战争</span> " + w.parties.map(labelC).map(escHtml).join(" ⚔ ") + " — " + escHtml(w.terms) + "</div>";
        });
        pacts.forEach(p => {
          html += "<div class='meta-row' style='margin-top:5px'><span class='pill ally'>" + escHtml(p.kind) + "</span> " + p.parties.map(labelC).map(escHtml).join(" & ") + " — " + escHtml(p.terms) + "</div>";
        });
      }
      html += "</div>";
      html += "<div class='card'><div class='card-hdr'><span class='card-title'>先天圣物与神格碎片总表</span><span class='pill'>" + (snap.relics || []).length + " 件</span></div>";
      (snap.relics || []).forEach(r => {
        const pName = PROV_MAP[r.province] ? PROV_MAP[r.province].name : r.province;
        const oName = r.owner && civs[r.owner] ? civs[r.owner].name : "无主秘境";
        const tierTxt = (r.is_shard && r.sealed)
          ? ("Lv." + r.tier + "·太古封印")
          : ((r.eff_tier && r.eff_tier < r.tier) ? ("显化Lv." + r.eff_tier + "/本源Lv." + r.tier) : ("Lv." + r.tier));
        html += "<div class='meta-row' style='padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.06)'>"
          + "<b style='color:" + (r.is_shard ? "#facc15" : "#38bdf8") + "'>" + escHtml(r.name) + "</b> (" + tierTxt + ") — "
          + escHtml(oName) + " · 位于 " + escHtml(pName) + "</div>";
      });
      html += "</div>";
      body.innerHTML = html;
      return;
    }

    // Tab 5: Provinces & 10 Neutral Native Civs
    const sel = PROV_MAP[selectedProvId] || PROVINCES[0];
    const ps = sel ? ((snap.provinces || {})[sel.id] || {}) : {};
    const owner = ps.owner ? civs[ps.owner] : null;
    const relHere = (snap.relics || []).filter(r => sel && r.province === sel.id);
    let html = "";
    if (sel) {
      html += "<div class='card highlight'><div class='card-hdr'><span class='card-title'>选中行省：" + escHtml(sel.name) + "</span><span class='pill'>" + (TERRAIN_NAMES[sel.terrain] || sel.terrain) + "</span></div>"
        + "<div class='meta-row'>归属：<b>" + escHtml(owner ? (owner.name + "（" + owner.race + " · " + (owner.era_stage || "") + "）") : "无主荒野") + "</b></div>"
        + "<div class='meta-row'>人口：" + (ps.pop || 0).toLocaleString() + " | 魔脉浓度：" + (ps.mana || 5) + "/10 | 特产：" + escHtml(sel.resource) + "</div>"
        + "<div class='meta-row'>状态：" + (ps.scorched ? "焦土重创" : "正常") + (ps.wonders && ps.wonders.length ? (" | 奇观：" + escHtml(ps.wonders.join("、"))) : "") + "</div>"
        + "<div class='meta-row'>圣物：" + (relHere.length ? relHere.map(r => escHtml(r.name)).join("、") : "无") + "</div>"
        + "<div class='meta-row'>邻省：" + (sel.neighbors || []).map(id => PROV_MAP[id] ? escHtml(PROV_MAP[id].name) : id).join("、") + "</div></div>";
    }
    html += "<div class='card'><div class='card-hdr'><span class='card-title'>十大中立土著文明态势</span><span class='pill'>点击查看演化志</span></div>";
    Object.keys(civs).filter(cid => !civs[cid].is_player).sort((a, b) => (civs[b].bloodline_cap || 0) - (civs[a].bloodline_cap || 0)).forEach(cid => {
      const nc = civs[cid];
      const st = nc.status === "extinct"
        ? "<span class='pill fallen'>已灭族</span>"
        : ("<span class='pill'>" + nc.provinces + "省 · Lv." + (nc.race_tier || 1) + "/Cap." + (nc.bloodline_cap || 5) + " · 军力" + nc.mil + "</span>");
      html += "<div class='meta-row' style='padding:5px 0;border-bottom:1px solid rgba(255,255,255,0.06);cursor:pointer' data-open-neutral='" + escHtml(cid) + "'>"
        + "<i class='legend-dot' style='background:" + (nc.color || "#64748b") + "'></i><b>" + escHtml(nc.name) + "（" + escHtml(nc.race) + "）</b> " + st
        + "<br><span style='font-size:11px;color:#94a3b8'>" + escHtml(nc.era_stage || "") + " · " + escHtml(nc.stance || "") + "</span></div>";
    });
    html += "</div>";
    body.innerHTML = html;
    body.querySelectorAll("[data-open-neutral]").forEach(el => {
      el.addEventListener("click", () => {
        selectedCivId = el.dataset.openNeutral;
        activeTab = "evolution";
        syncTabs();
        renderAll();
      });
    });
  }

  function syncTabs() {
    document.querySelectorAll(".tab-btn").forEach(btn => {
      btn.classList.toggle("active", btn.dataset.tab === activeTab);
    });
  }

  function renderAll() {
    if (!SNAPSHOTS.length) return;
    curIdx = Math.max(0, Math.min(SNAPSHOTS.length - 1, curIdx));
    const snap = SNAPSHOTS[curIdx];
    const slider = document.getElementById("timeline-slider");
    slider.max = String(Math.max(0, SNAPSHOTS.length - 1));
    slider.value = String(curIdx);

    const sValues = Object.values(snap.saintesses || {});
    const aliveS = sValues.filter(s => s.state !== "fallen").length;
    const totalS = sValues.length || 9;
    document.getElementById("hdr-year").textContent = "圣历 " + snap.year + " 年 · " + (PHASE_LABELS[snap.phase] || snap.phase);
    document.getElementById("hdr-alive").textContent = "存活圣女 " + aliveS + "/" + totalS;
    document.getElementById("hdr-relics").textContent = "圣物 " + (snap.relics || []).length;
    document.getElementById("year-readout").textContent = "圣历 " + snap.year + " 年 (" + (curIdx + 1) + "/" + SNAPSHOTS.length + ")";

    const hdrHeg = document.getElementById("hdr-hegemon");
    if (snap.hegemon && snap.hegemon.civ_name) {
      hdrHeg.textContent = "👑 霸主：" + snap.hegemon.civ_name + "（" + (snap.hegemon.saintess_name || "") + "）";
      hdrHeg.dataset.hegCid = snap.hegemon.civ_id || "";
    } else {
      hdrHeg.textContent = "👑 霸主：群雄未定";
      hdrHeg.dataset.hegCid = "";
    }

    renderMap(snap);
    renderSidePanel(snap);
  }

  document.getElementById("hdr-hegemon").addEventListener("click", (e) => {
    const cid = e.currentTarget.dataset.hegCid;
    if (cid) selectedCivId = cid;
    activeTab = "evolution";
    syncTabs();
    renderAll();
  });

  document.querySelectorAll(".tab-btn").forEach(btn => {
    btn.addEventListener("click", () => {
      activeTab = btn.dataset.tab;
      syncTabs();
      renderAll();
    });
  });

  document.getElementById("timeline-slider").addEventListener("input", (e) => {
    curIdx = parseInt(e.target.value, 10) || 0;
    renderAll();
  });
  document.getElementById("btn-prev").addEventListener("click", () => { curIdx = Math.max(0, curIdx - 1); renderAll(); });
  document.getElementById("btn-next").addEventListener("click", () => { curIdx = Math.min(SNAPSHOTS.length - 1, curIdx + 1); renderAll(); });

  const btnPlay = document.getElementById("btn-play");
  function stopPlay() {
    if (playTimer) { clearInterval(playTimer); playTimer = null; }
    btnPlay.textContent = "▶ 播放";
  }
  function startPlay() {
    stopPlay();
    if (curIdx >= SNAPSHOTS.length - 1) curIdx = 0;
    btnPlay.textContent = "⏸ 暂停";
    const interval = Math.max(250, Math.round(1100 / SPEEDS[speedIdx]));
    playTimer = setInterval(() => {
      if (curIdx < SNAPSHOTS.length - 1) {
        curIdx += 1;
        renderAll();
      } else {
        stopPlay();
      }
    }, interval);
  }
  btnPlay.addEventListener("click", () => { if (playTimer) stopPlay(); else startPlay(); });
  document.getElementById("btn-speed").addEventListener("click", (e) => {
    speedIdx = (speedIdx + 1) % SPEEDS.length;
    e.target.textContent = SPEEDS[speedIdx] + "x";
    if (playTimer) startPlay();
  });

  initStaticCartography();
  syncMapModeUI();
  buildEpisodeBar();
  renderMilestones();
  applyViewportTransform();
  renderAll();
})();
</script>
</body>
</html>
"""


def export_atlas_html(
    state: CivWorldState,
    events: list[ChronicleEvent],
    output_path: Path | str,
    *,
    terrain_map_path: Path | None = None,
) -> Path:
    """Export standalone zero-external-link interactive `atlas.html` with embedded hand-painted terrain."""
    payload = _build_atlas_payload(state, events)
    terrain_uri = _load_terrain_map_data_uri(terrain_map_path)
    html_str = (
        _ATLAS_HTML_TEMPLATE.replace("__WORLD_NAME__", state.world_name)
        .replace("__TERRAIN_MAP_URI__", terrain_uri)
        .replace("__ATLAS_JSON__", _safe_json_for_html(payload))
    )
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".html.tmp")
    tmp.write_text(html_str, encoding="utf-8")
    os.replace(tmp, out)
    return out
