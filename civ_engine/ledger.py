# -*- coding: utf-8 -*-
"""
MVU Hard Ledger Physics, Validation, 12 Worldview Physical Laws, Extinction Engine, and True PRNG Dice Roller.

All AI WorldMaster patches pass through this deterministic Python gatekeeper:
- Law 1: 4-tier dynamic calamity/boss pool anchored strictly to `continent_top_tier` & year
- Law 2: Cross-tier combat gap damage cap + military backlash & capital siege protection
- Law 3: Ecological terrain physiology hard locks (ocean/reef, aquatic inland, sky_spire)
- Law 4: Territory expansion topological adjacency / maritime landing / flying-range reachability
- Law 5: Companion relic manifested scaling & 9-tier divinity shard primordial seal gate
- Law 6: 10 neutral tribes synchronous millennial evolution
- Law 7: Hero tier & species natural lifespan hard binding + non-empty bio
- Law 8: Saintess racial-faith resonance catch-up (never weaker than own `race_tier`)
- Law 9: True awake descent lifespan drain (-3y normal / -5y crisis) + millennial bonus table
- Law 10: Hegemon 12% defense hysteresis band
- Law 11: Species natural population growth rate cap
- Law 12: Mandatory protective emergency bell on capital loss or 1-province brink
"""
from __future__ import annotations

import collections
import copy
import math
import random
import re
from typing import Any

from .models import (
    PROSPERITY_LABELS,
    VALID_PROSPERITY_STATES,
    Calamity,
    CivWorldState,
    Hero,
    HolyRelic,
    Treaty,
)

MIN_OWNED_PROVINCE_POP: int = 800
MIN_DEVOUR_PROVINCE_POP: int = 500

DEFAULT_TIER_LIFESPAN_BONUS: dict[int, float] = {
    2: 30.0,
    3: 45.0,
    4: 65.0,
    5: 90.0,
    6: 130.0,
    7: 180.0,
    8: 260.0,
    9: 600.0,
    10: 99999.0,
}

DEFAULT_BLOODLINE_BY_CAP: dict[int, tuple[int, int, int]] = {
    3: (400, 300, 46),
    4: (440, 340, 50),
    5: (560, 440, 55),
    6: (720, 580, 62),
    7: (920, 750, 68),
    8: (1150, 950, 74),
    9: (1400, 1180, 80),
}

AQUATIC_CIV_IDS: frozenset[str] = frozenset({"civ_mermaid", "neutral_naga"})
NATIVE_FLYING_CIV_IDS: frozenset[str] = frozenset(
    {"civ_angel", "civ_dragon", "civ_milky_dragon", "neutral_demons"}
)
DEEP_SEA_TRAIT_RE = re.compile(r"深海|两栖|渊鲸|踏浪|避水")
LAND_ADAPT_TRAIT_RE = re.compile(r"两栖|踏陆|化形|陆行|登岸")
FLIGHT_TRAIT_RE = re.compile(r"飞行|浮空|空艇|星门|羽翼|光翼|翼")

SPECIES_POP_GROWTH_CAPS: dict[str, float] = {
    "civ_human": 0.22,
    "neutral_orcs": 0.22,
    "neutral_goblins": 0.22,
    "civ_catfolk": 0.16,
    "civ_mermaid": 0.16,
    "civ_milky_dragon": 0.16,
    "neutral_naga": 0.16,
    "civ_fox": 0.12,
    "civ_moon_elf": 0.10,
    "civ_vampire": 0.10,
    "neutral_dwarves": 0.10,
    "neutral_drow": 0.10,
    "neutral_forest_elves": 0.10,
    "neutral_golem_spire": 0.10,
    "neutral_demons": 0.10,
    "neutral_undead": 0.10,
    "civ_dragon": 0.06,
    "civ_angel": 0.06,
    "neutral_titans": 0.06,
}

_WONDER_GENERIC_WORDS_RE = re.compile(
    r"([一二三四五六七八九十百千万0-9]+阶|圣历\d+年?|第[一二三四五六七八九十0-9]+[代期座]|"
    r"奇观|圣坛|祭坛|神殿|圣殿|神庙|大殿|高塔|法塔|尖塔|巨城|堡垒|要塞|法阵|广场|学院|圣所|宫殿|图书馆|观测台|星台|灯塔|回廊|之|的|大|巨|古|新|初|终|真|圣|·|\s+)"
)
_WONDER_GENERIC_CHARS: frozenset[str] = frozenset(
    set("坛殿塔城碑门港阵阁台院宫苑观祠陵墓堡塞桥廊厅堂池园阶之的馆")
)
_WONDER_BUILDING_SUFFIX_RE = re.compile(
    r"(圣殿|神殿|神庙|祭坛|圣坛|法塔|高塔|尖塔|要塞|堡垒|图书馆|观测台|星台|灯塔|回廊|圣所|宫殿)$"
)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_EN_HERO_NAME_MAP: dict[str, str] = {
    "sariel": "萨列尔",
    "aurelius": "奥勒留",
    "arthur": "亚瑟",
    "lancelot": "兰斯洛特",
    "gabriel": "加百列",
    "michael": "米迦勒",
    "raphael": "拉斐尔",
    "uriel": "乌列尔",
    "seraphina": "塞拉菲娜",
    "valerius": "瓦莱里乌斯",
    "cassian": "卡西安",
    "lyra": "莱拉",
    "elara": "艾拉拉",
    "thorin": "索林",
    "kaelen": "凯伦",
    "sylvanas": "希尔瓦娜",
    "dracula": "德古拉",
    "vlad": "弗拉德",
    "lucian": "卢修斯",
    "morgana": "莫甘娜",
    "galahad": "加拉哈德",
    "tristan": "特里斯坦",
    "roland": "罗兰",
    "leon": "莱昂",
    "marcus": "马库斯",
    "titus": "提图斯",
    "orion": "奥利安",
    "zephyr": "泽菲尔",
    "solaris": "索拉里斯",
    "nyx": "尼克斯",
    "freya": "芙蕾雅",
    "odin": "奥丁",
    "viktor": "维克托",
    "victor": "维克托",
    "helena": "海伦娜",
    "alaric": "阿拉里克",
    "cedric": "塞德里克",
    "dante": "但丁",
    "fiona": "菲奥娜",
    "gideon": "基甸",
    "iris": "伊丽丝",
    "julian": "朱利安",
    "kieran": "基兰",
    "lilith": "莉莉丝",
    "magnus": "马格努斯",
    "nero": "尼禄",
    "oswald": "奥斯瓦尔德",
    "rowan": "罗文",
    "sebastian": "塞巴斯蒂安",
    "thalia": "塔利亚",
    "valeria": "瓦莱丽亚",
    "xavier": "泽维尔",
}
_ZH_HERO_FALLBACK_POOL: tuple[str, ...] = (
    "奥古斯",
    "赛琳娜",
    "莱茵哈特",
    "卡斯帕",
    "芙蕾雅",
    "伊格纳斯",
    "洛兰特",
    "墨菲斯",
    "瓦尔基里",
    "苏尔特",
    "艾尔文",
    "塞巴斯",
    "阿德里安",
    "维多利亚",
    "罗德里克",
    "亚历山大",
)


def _safe_int(val: Any, default: int = 0) -> int:
    """Bug #21: Coerce malformed LLM JSON values (None, bool, '+500', '12.0', '大量', '四阶') safely to int."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, int):
        return val
    if isinstance(val, float):
        if math.isnan(val) or math.isinf(val):
            return default
        return int(round(val))
    s = str(val).strip()
    if not s:
        return default
    try:
        return int(s)
    except ValueError:
        pass
    try:
        f = float(s)
        if math.isnan(f) or math.isinf(f):
            return default
        return int(round(f))
    except ValueError:
        pass
    m = re.match(r"^[+-]?\d+(?:\.\d+)?", s)
    if m:
        try:
            return int(round(float(m.group(0))))
        except ValueError:
            return default
    return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    """Bug #21: Coerce malformed LLM JSON values safely to float."""
    if val is None or isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        f = float(val)
        return default if (math.isnan(f) or math.isinf(f)) else f
    s = str(val).strip()
    if not s:
        return default
    try:
        f = float(s)
        return default if (math.isnan(f) or math.isinf(f)) else f
    except ValueError:
        m = re.match(r"^[+-]?\d+(?:\.\d+)?", s)
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return default
        return default


def _localize_hero_name(name: str, civ: Any) -> str:
    """Bug #15: Ensure recruited heroes never carry bare English names."""
    clean = str(name or "").strip()
    if not clean:
        return "无名英雄"
    if _CJK_RE.search(clean):
        return clean
    tokens = [t for t in re.split(r"[\s·•\-—_()]+", clean) if t]
    for tok in tokens:
        mapped = _EN_HERO_NAME_MAP.get(tok.lower())
        if mapped:
            return mapped
    digest = sum(ord(ch) * (i + 1) for i, ch in enumerate(clean.lower()))
    base_zh = _ZH_HERO_FALLBACK_POOL[digest % len(_ZH_HERO_FALLBACK_POOL)]
    race_tag = str(getattr(civ, "race_name", "") or "")[:1]
    return f"{base_zh}·{race_tag}裔" if race_tag else base_zh

DEFAULT_TIER_COOLDOWN: dict[int, int] = {
    2: 20,
    3: 20,
    4: 30,
    5: 30,
    6: 40,
    7: 40,
    8: 50,
    9: 50,
    10: 50,
}

DEFAULT_TIER_TRIBULATION_THRESHOLD: dict[int, int] = {
    2: 25,
    3: 32,
    4: 38,
    5: 45,
    6: 50,
    7: 55,
    8: 60,
    9: 68,
    10: 75,
}

DEFAULT_TIER_FAITH_COST: dict[int, int] = {
    2: 80,
    3: 120,
    4: 180,
    5: 260,
    6: 360,
    7: 480,
    8: 650,
    9: 900,
    10: 1500,
}

DEFAULT_TIER_MANA_COST: dict[int, int] = {
    2: 80,
    3: 130,
    4: 200,
    5: 300,
    6: 420,
    7: 560,
    8: 750,
    9: 1000,
    10: 1600,
}

BILATERAL_TREATY_KINDS: frozenset[str] = frozenset(
    {
        "diplomatic_ties",
        "alliance",
        "non_aggression",
        "trade_relic_pact",
        "vassal",
    }
)

ALL_TREATY_KINDS: frozenset[str] = BILATERAL_TREATY_KINDS | frozenset({"war"})


def _get_physics(state: CivWorldState) -> dict[str, Any]:
    return (state.config or {}).get("physics") or {}


def _tier_table_val(
    state: CivWorldState,
    table_key: str,
    defaults: dict[int, Any],
    target_tier: int,
    fallback: Any,
) -> Any:
    phys = _get_physics(state)
    raw = phys.get(table_key) or {}
    if target_tier in raw:
        return raw[target_tier]
    if str(target_tier) in raw:
        return raw[str(target_tier)]
    return defaults.get(target_tier, fallback)


def _tier_bonus(state: CivWorldState, target_tier: int) -> float:
    return float(_tier_table_val(state, "tier_lifespan_bonus", DEFAULT_TIER_LIFESPAN_BONUS, target_tier, 50.0))


def _tier_cooldown(state: CivWorldState, target_tier: int) -> int:
    return int(_tier_table_val(state, "tier_ascension_cooldown", DEFAULT_TIER_COOLDOWN, target_tier, 30))


def _tier_tribulation_threshold(state: CivWorldState, target_tier: int) -> int:
    return int(
        _tier_table_val(
            state,
            "tier_tribulation_thresholds",
            DEFAULT_TIER_TRIBULATION_THRESHOLD,
            target_tier,
            45,
        )
    )


def _tier_faith_cost(state: CivWorldState, target_tier: int) -> int:
    return int(_tier_table_val(state, "tier_faith_cost", DEFAULT_TIER_FAITH_COST, target_tier, 200))


def _tier_mana_cost(state: CivWorldState, target_tier: int) -> int:
    return int(_tier_table_val(state, "tier_mana_cost", DEFAULT_TIER_MANA_COST, target_tier, 200))


def _bloodline_evo_requirements(state: CivWorldState, cur_cap: int) -> tuple[int, int, int]:
    """P1-D: Return ``(mana_cost, faith_cost, roll_threshold)`` for breaking past ``cur_cap``."""
    phys = _get_physics(state)
    be_cfg = phys.get("bloodline_evolution") or {}
    by_cap = be_cfg.get("by_cap") or {}
    entry = by_cap.get(cur_cap) if cur_cap in by_cap else by_cap.get(str(cur_cap))
    if isinstance(entry, dict):
        return (
            int(entry.get("mana_cost", 400)),
            int(entry.get("faith_cost", 300)),
            int(entry.get("threshold", 46)),
        )
    if cur_cap in DEFAULT_BLOODLINE_BY_CAP:
        return DEFAULT_BLOODLINE_BY_CAP[cur_cap]
    mana_base = int(be_cfg.get("mana_cost_base", 180))
    mana_step = int(be_cfg.get("mana_cost_per_cap", 110))
    faith_base = int(be_cfg.get("faith_cost_base", 140))
    faith_step = int(be_cfg.get("faith_cost_per_cap", 90))
    roll_base = int(be_cfg.get("roll_threshold_base", 28))
    roll_step = int(be_cfg.get("roll_threshold_per_cap", 6))
    return (
        mana_base + cur_cap * mana_step,
        faith_base + cur_cap * faith_step,
        roll_base + cur_cap * roll_step,
    )


class EpochDiceRoller:
    """True PRNG dice roller driving decade fortune, bloodline evolution, calamities, battles, and tribulations."""

    @staticmethod
    def _band_for_d100(val: int) -> str:
        if val >= 91:
            return "天眷大吉"
        if val >= 70:
            return "气运顺遂"
        if val >= 36:
            return "平稳演进"
        if val >= 16:
            return "波折暗涌"
        return "凶兆灾厄"

    @staticmethod
    def roll_decade_dice(
        rng: random.Random,
        state: CivWorldState,
        silent_decades: int = 0,
    ) -> dict[str, Any]:
        civ_rolls: dict[str, dict[str, Any]] = {}
        for cid, civ in sorted(state.civilizations.items()):
            if civ.status == "extinct":
                continue
            d100 = rng.randint(1, 100)
            mut_d100 = rng.randint(1, 100)
            evo_d100 = rng.randint(1, 100)
            civ_rolls[cid] = {
                "d100": d100,
                "band": EpochDiceRoller._band_for_d100(d100),
                "mutation_d100": mut_d100,
                "evolution_d100": evo_d100,
            }

        phys = _get_physics(state)
        epoch_min_year = int(phys.get("epoch_lord_min_year", 220))
        we_min_year = int(phys.get("world_ender_min_year", 420))
        apoc_min_year = int(phys.get("apocalypse_god_min_year", 700))
        we_cooldown_decades = int(phys.get("world_ender_cooldown_decades", 6))
        has_active_we = bool(state.active_world_enders())
        has_active_epoch = bool(state.active_epoch_lords())
        top_tier = CivLedger.continent_top_tier(state)

        # Law 1: Strict dynamic anchoring to continent_top_tier & year!
        # Tier <= 4 (Era 1, 0-250y): ONLY Lv.3-5 regional calamities allowed!
        can_world_ender = (top_tier >= 7 and state.year >= we_min_year) or (
            top_tier >= 9 and state.year >= apoc_min_year
        )
        can_epoch_lord = (top_tier >= 5 and state.year >= epoch_min_year)

        if not can_world_ender or has_active_we or int(silent_decades) < we_cooldown_decades:
            we_prob = 0.0
        else:
            we_prob = min(0.75, 0.16 + 0.08 * max(0, int(silent_decades) - we_cooldown_decades))

        we_roll = rng.random()
        trigger_world_ender = (we_prob > 0.0) and (we_roll < we_prob)

        if (
            trigger_world_ender
            or not can_epoch_lord
            or has_active_we
            or has_active_epoch
            or int(silent_decades) < max(4, we_cooldown_decades - 1)
        ):
            el_prob = 0.0
        else:
            el_prob = min(0.55, 0.18 + 0.07 * max(0, int(silent_decades) - 4))

        el_roll = rng.random()
        trigger_epoch_lord = (el_prob > 0.0) and (el_roll < el_prob)

        regional_roll = rng.random()
        trigger_regional = (
            (not trigger_world_ender)
            and (not trigger_epoch_lord)
            and (state.year >= 20)
            and (not state.active_regional_calamities())
            and (regional_roll < 0.34)
        )

        return {
            "year": int(state.year),
            "continent_top_tier": top_tier,
            "civ_rolls": civ_rolls,
            "epoch_lord_min_year": epoch_min_year,
            "epoch_lord_prob": round(el_prob, 3),
            "trigger_epoch_lord": trigger_epoch_lord,
            "world_ender_min_year": we_min_year,
            "world_ender_prob": round(we_prob, 3),
            "world_ender_roll": round(we_roll, 4),
            "trigger_world_ender": trigger_world_ender,
            "trigger_regional": trigger_regional,
            "calamity_d100": rng.randint(1, 100),
        }

    @staticmethod
    def roll_descent_dice(rng: random.Random) -> dict[str, int]:
        return {
            "action_d100": rng.randint(1, 100),
            "war_d100": rng.randint(1, 100),
            "tribulation_d100": rng.randint(1, 100),
            "relic_d100": rng.randint(1, 100),
            "evolution_d100": rng.randint(1, 100),
        }

    @staticmethod
    def roll_conclave_dice(rng: random.Random) -> dict[str, int]:
        return {
            "diplomacy_d100": rng.randint(1, 100),
            "drama_d100": rng.randint(1, 100),
        }


class CivLedger:
    """Deterministic MVU Hard Ledger engine with atomic rollback & invariant enforcement."""

    # ------------------------------------------------------------------
    # Atomic Snapshot & Rollback (for GM 1-round self-correction retry)
    # ------------------------------------------------------------------
    @staticmethod
    def snapshot_state(state: CivWorldState) -> dict[str, Any]:
        return {
            "year": int(state.year),
            "public_chronicle_md": state.public_chronicle_md,
            "public_headlines": list(state.public_headlines),
            "provinces": {k: v.to_dict() for k, v in state.provinces.items()},
            "civilizations": {k: v.to_dict() for k, v in state.civilizations.items()},
            "saintesses": {k: v.to_dict() for k, v in state.saintesses.items()},
            "heroes": {k: v.to_dict() for k, v in state.heroes.items()},
            "relics": {k: v.to_dict() for k, v in state.relics.items()},
            "treaties": {k: v.to_dict() for k, v in state.treaties.items()},
            "calamities": {k: v.to_dict() for k, v in state.calamities.items()},
            "custom_data": copy.deepcopy(state.custom_data),
        }

    @staticmethod
    def restore_state(state: CivWorldState, snap: dict[str, Any]) -> None:
        restored = CivWorldState.from_dict(
            {
                "world_id": state.world_id,
                "world_name": state.world_name,
                "continent_name": state.continent_name,
                "max_years": state.max_years,
                "event_seq": state.event_seq,
                **snap,
            }
        )
        state.year = restored.year
        state.public_chronicle_md = restored.public_chronicle_md
        state.public_headlines = restored.public_headlines
        state.provinces = restored.provinces
        state.civilizations = restored.civilizations
        state.saintesses = restored.saintesses
        state.heroes = restored.heroes
        state.relics = restored.relics
        state.treaties = restored.treaties
        state.calamities = restored.calamities
        state.custom_data = restored.custom_data

    # ------------------------------------------------------------------
    # Time, Lifespan, Slumber & Natural Hero Aging Physics
    # ------------------------------------------------------------------
    @staticmethod
    def advance_time_physics(state: CivWorldState, dt_years: int | float) -> dict[str, Any]:
        """Advance world clock by ``dt_years``, applying exact lifespan drain & hero aging."""
        dt = float(dt_years)
        if dt <= 0:
            return {"dt_years": 0, "mortal_ends": [], "hero_deaths": [], "expired_treaties": []}

        phys = _get_physics(state)
        divisor = max(1.0, float(phys.get("slumber_drain_divisor", 15.0)))
        state.year = int(state.year + round(dt))
        # Law 11 P2 polish: record decade-start province populations to enforce cumulative decade growth cap
        state.custom_data["_decade_base_year"] = int(state.year)
        state.custom_data["_decade_base_prov_pop"] = {
            pid: int(p.population) for pid, p in state.provinces.items()
        }

        mortal_ends: list[dict[str, Any]] = []
        hero_deaths: list[dict[str, Any]] = []
        expired_treaties: list[dict[str, Any]] = []

        # 1. Saintess lifespan drain
        for sid, s in sorted(state.saintesses.items()):
            if s.state == "fallen":
                continue
            s.age = round(s.age + dt, 1)
            if s.tier >= 10 or s.state == "ascended_god":
                s.state = "ascended_god"
                s.lifespan_remaining = 99999.0
                continue

            if s.state == "sleeping":
                drain = dt / divisor
            else:
                drain = dt

            s.lifespan_remaining = round(max(0.0, s.lifespan_remaining - drain), 1)
            if s.lifespan_remaining <= 0.0:
                s.lifespan_remaining = 0.0
                s.state = "fallen"
                # Check if civ has an alive hero to inherit the torch spark
                civ_heroes = state.civ_heroes(s.civ_id, alive_only=True)
                successor = max(civ_heroes, key=lambda h: (h.tier, h.loyalty)) if civ_heroes else None
                successor_info: dict[str, Any] | None = None
                if successor is not None:
                    sciv = state.civilizations.get(s.civ_id)
                    # Special case (Bug #15): dying Saintess torch inheritance grants +1 divine spark
                    # allowed up to min(bloodline_cap, race_tier + 1); ordinary recruit/promote stays <= race_tier.
                    cap_limit = (
                        max(1, min(int(sciv.bloodline_cap), int(sciv.race_tier) + 1))
                        if sciv
                        else 9
                    )
                    successor.tier = min(cap_limit, successor.tier + 1)
                    successor.loyalty = 100
                    successor_info = {
                        "hero_id": successor.hero_id,
                        "name": successor.name,
                        "title": successor.title,
                        "new_tier": successor.tier,
                    }
                mortal_ends.append(
                    {
                        "event": "SAINTESS_MORTAL_END",
                        "saintess_id": sid,
                        "name": s.name,
                        "civ_id": s.civ_id,
                        "year": state.year,
                        "tier": s.tier,
                        "age": s.age,
                        "torch_successor": successor_info,
                    }
                )

        # 2. Mortal hero natural aging
        for hid, h in sorted(state.heroes.items()):
            if h.status != "alive":
                continue
            h.age += int(round(dt))
            if h.age >= h.max_age:
                h.status = "dead"
                h.death_year = state.year
                civ = state.civilizations.get(h.civ_id)
                civ_name = civ.name if civ else h.civ_id
                eulogy = (
                    f"圣历 {state.year} 年，{civ_name}的{h.tier}阶名将「{h.name}·{h.title}」"
                    f"享年 {h.age} 岁寿终正寝，一代传奇谢幕。"
                )
                hero_deaths.append(
                    {
                        "event": "HERO_NATURAL_DEATH",
                        "hero_id": hid,
                        "civ_id": h.civ_id,
                        "name": h.name,
                        "title": h.title,
                        "tier": h.tier,
                        "age": h.age,
                        "eulogy": eulogy,
                    }
                )

        # 3. Expire time-limited treaties cleanly & liberate expired vassals (Bug #8)
        for tid, tr in sorted(state.treaties.items()):
            if tr.status == "active" and tr.expires_year is not None and state.year >= tr.expires_year:
                tr.status = "expired"
                if tr.kind == "vassal" and len(tr.parties) >= 2:
                    CivLedger._release_vassal_if_no_active_treaty(state, tr.parties[1])
                expired_treaties.append(
                    {"treaty_id": tid, "kind": tr.kind, "parties": list(tr.parties)}
                )

        return {
            "dt_years": dt,
            "new_year": state.year,
            "mortal_ends": mortal_ends,
            "hero_deaths": hero_deaths,
            "expired_treaties": expired_treaties,
        }

    @staticmethod
    def apply_emergency_wakeup(
        state: CivWorldState,
        saintess_id: str,
        reason: str = "圣钟强行唤醒",
        *,
        apply_penalty: bool = True,
    ) -> dict[str, Any]:
        """Force-wake a sleeping Saintess with deterministic -3.0y slumber-break backlash."""
        s = state.saintesses.get(saintess_id)
        if s is None or not s.is_alive():
            return {"ok": False, "status": "SAINTESS_UNAVAILABLE", "saintess_id": saintess_id}

        phys = _get_physics(state)
        penalty = float(phys.get("emergency_wake_penalty", 3.0)) if apply_penalty else 0.0
        was_sleeping = s.state == "sleeping"

        actual_penalty = 0.0
        if was_sleeping and s.tier < 10 and s.state != "ascended_god":
            actual_penalty = penalty
            s.lifespan_remaining = round(max(0.0, s.lifespan_remaining - actual_penalty), 1)
            s.emergency_wake_count += 1
        elif was_sleeping:
            s.emergency_wake_count += 1

        mortal_end = False
        if s.tier < 10 and s.lifespan_remaining <= 0.0:
            s.lifespan_remaining = 0.0
            s.state = "fallen"
            mortal_end = True
        else:
            if s.tier < 10:
                s.state = "awake"
            s.last_wake_year = state.year
            s.next_wake_year = state.year

        return {
            "ok": not mortal_end,
            "status": "SAINTESS_MORTAL_END" if mortal_end else "WOKE_EMERGENCY",
            "saintess_id": saintess_id,
            "was_sleeping": was_sleeping,
            "penalty_years": actual_penalty,
            "lifespan_remaining": s.lifespan_remaining,
            "reason": reason,
        }

    @staticmethod
    def put_saintess_to_sleep(
        state: CivWorldState,
        saintess_id: str,
        sleep_years: int,
        wake_conditions: list[str] | None = None,
    ) -> dict[str, Any]:
        """Put a Saintess into astral slumber (or keep an ascended god scheduled)."""
        s = state.saintesses.get(saintess_id)
        if s is None or not s.is_alive():
            return {"ok": False, "status": "SAINTESS_UNAVAILABLE", "saintess_id": saintess_id}

        phys = _get_physics(state)
        min_y = int(phys.get("min_sleep_years", 10))
        max_y = int(phys.get("max_sleep_years", 60))
        default_y = int(phys.get("default_sleep_years", 20))
        # Clamp and align to decade grid (>= 0; 0 means stay awake!)
        req = _safe_int(sleep_years, default_y)
        if req <= 0:
            if s.tier < 10:
                s.state = "awake"
            s.next_wake_year = state.year + int(state.config.get("decade_step", 10))
            if wake_conditions:
                s.wake_conditions = [str(x).strip() for x in wake_conditions if str(x).strip()][:5]
            return {
                "ok": True,
                "status": "STAY_AWAKE",
                "saintess_id": saintess_id,
                "sleep_years": 0,
                "next_wake_year": s.next_wake_year,
            }

        clamped = max(min_y, min(max_y, req))
        # Round to nearest 10-year tick so schedule aligns cleanly with decade engine
        aligned = max(10, int(round(clamped / 10.0) * 10))
        if s.tier < 10:
            s.state = "sleeping"
        s.sleep_count += 1
        s.next_wake_year = state.year + aligned
        if wake_conditions:
            cleaned = [str(x).strip() for x in wake_conditions if str(x).strip()][:5]
            if cleaned:
                s.wake_conditions = cleaned
        return {
            "ok": True,
            "status": "ENTERED_SLUMBER",
            "saintess_id": saintess_id,
            "sleep_years": aligned,
            "next_wake_year": s.next_wake_year,
            "wake_conditions": list(s.wake_conditions),
        }

    # ------------------------------------------------------------------
    # Population, Capital & Vassal Invariant Helpers (P1-2, Bug #8, Bug #10)
    # ------------------------------------------------------------------
    @staticmethod
    def sync_civ_populations(
        state: CivWorldState,
        civ_ids: set[str] | list[str] | None = None,
    ) -> None:
        """Keep ``civ.population == sum(owned provinces' population)`` strictly invariant (extinct == 0)."""
        targets = (
            [cid for cid in civ_ids if cid in state.civilizations]
            if civ_ids is not None
            else list(state.civilizations.keys())
        )
        for cid in targets:
            civ = state.civilizations[cid]
            if civ.status == "extinct":
                civ.population = 0
                continue
            owned = state.civ_provinces(cid)
            civ.population = sum(max(0, int(p.population)) for p in owned)

    @staticmethod
    def _release_vassal_if_no_active_treaty(state: CivWorldState, vassal_cid: str) -> bool:
        """Bug #8: Restore vassal to active independent status when no active vassal treaty remains."""
        vc = state.civilizations.get(vassal_cid)
        if vc is None or vc.status == "extinct":
            return False
        if vc.status != "vassal" and not vc.overlord:
            return False
        active_overlord = ""
        for t in state.treaties.values():
            if (
                t.status == "active"
                and t.kind == "vassal"
                and len(t.parties) >= 2
                and t.parties[1] == vassal_cid
                and t.parties[0] in state.civilizations
                and state.civilizations[t.parties[0]].status != "extinct"
            ):
                active_overlord = t.parties[0]
                break
        if active_overlord:
            vc.status = "vassal"
            vc.overlord = active_overlord
            return False
        vc.status = "active"
        vc.overlord = ""
        return True

    @staticmethod
    def enforce_capital_invariants(state: CivWorldState) -> None:
        """Bug #10: Guarantee unowned/extinct provinces have is_capital=False and every living civ
        with >= 1 province has EXACTLY 1 ecologically legal capital (relocating to highest-pop habitable province)."""
        for p in state.provinces.values():
            if not p.owner_civ_id or p.owner_civ_id not in state.civilizations:
                p.is_capital = False
            elif state.civilizations[p.owner_civ_id].status == "extinct":
                p.is_capital = False

        for cid, civ in sorted(state.civilizations.items()):
            if civ.status == "extinct":
                # Keep historical capital_province for atlas tombstone; never leave ghost is_capital=True
                continue
            owned = state.civ_provinces(cid)
            if not owned:
                continue
            need_land = not CivLedger.has_deep_sea_access(civ)
            cur_cap = state.provinces.get(civ.capital_province)
            cur_valid = (
                cur_cap is not None
                and cur_cap.owner_civ_id == cid
                and (not need_land or cur_cap.terrain not in ("ocean", "reef"))
            )
            if cur_valid:
                chosen = cur_cap
            else:
                habitable = [p for p in owned if p.terrain not in ("ocean", "reef")] if need_land else list(owned)
                pool = habitable if habitable else list(owned)
                chosen = min(pool, key=lambda p: (-int(p.population), p.province_id))
                civ.capital_province = chosen.province_id
            for p in owned:
                p.is_capital = (p.province_id == chosen.province_id)

        # Also keep every owned relic physically anchored on a province owned by its holder
        for r in state.relics.values():
            if not r.owner_civ_id:
                continue
            oc = state.civilizations.get(r.owner_civ_id)
            if oc is None or oc.status == "extinct":
                r.owner_civ_id = ""
                continue
            owned_p = state.civ_provinces(r.owner_civ_id)
            if not owned_p:
                continue
            owned_ids = {p.province_id for p in owned_p}
            if r.province_id not in owned_ids:
                r.province_id = oc.capital_province if oc.capital_province in owned_ids else owned_p[0].province_id

    # ------------------------------------------------------------------
    # v3.0 Physical Logic Hard Laws Helpers (Laws 1, 2, 3, 4, 5, 7, 8, 9, 11, 12)
    # ------------------------------------------------------------------
    @staticmethod
    def continent_top_tier(state: CivWorldState) -> int:
        """Law 1: Highest living player tier across all active Saintess civilizations."""
        top = 1
        for cid, civ in state.civilizations.items():
            if not civ.is_player or civ.status == "extinct":
                continue
            top = max(top, int(civ.race_tier))
            s = state.saintess_by_civ(cid)
            if s and s.is_alive():
                top = max(top, int(s.tier))
        return top

    @staticmethod
    def civ_max_combat_tier(state: CivWorldState, cid: str) -> int:
        """Return max(saintess.tier, civ.race_tier) for ``cid``."""
        civ = state.civilizations.get(cid)
        if civ is None or civ.status == "extinct":
            return 1
        top = max(1, int(civ.race_tier))
        s = state.saintess_by_civ(cid)
        if s and s.is_alive():
            top = max(top, int(s.tier))
        return top

    @staticmethod
    def has_deep_sea_access(civ: Any) -> bool:
        """Law 3: Only aquatic races or civs with deep-sea/amphibious traits may occupy ocean/reef."""
        if civ.civ_id in AQUATIC_CIV_IDS:
            return True
        return any(DEEP_SEA_TRAIT_RE.search(str(t)) for t in (civ.traits or []))

    @staticmethod
    def has_inland_access(civ: Any) -> bool:
        """Law 3: Aquatic races require an amphibious/land-walking trait before occupying inland provinces."""
        if civ.civ_id not in AQUATIC_CIV_IDS:
            return True
        return any(LAND_ADAPT_TRAIT_RE.search(str(t)) for t in (civ.traits or []))

    @staticmethod
    def has_sky_access(state: CivWorldState, civ: Any) -> bool:
        """Law 3: sky_spire requires native flyers, max tier >= 4, or flight/airship trait."""
        if civ.civ_id in NATIVE_FLYING_CIV_IDS:
            return True
        if CivLedger.civ_max_combat_tier(state, civ.civ_id) >= 4:
            return True
        return any(FLIGHT_TRAIT_RE.search(str(t)) for t in (civ.traits or []))

    @staticmethod
    def describe_ecology_constraints(state: CivWorldState, civ: Any) -> list[str]:
        """Short Chinese ecological constraint tags for GM & Saintess briefings."""
        tags: list[str] = []
        if not CivLedger.has_deep_sea_access(civ):
            tags.append("禁深海(ocean/reef)")
        if not CivLedger.has_inland_access(civ):
            tags.append("仅控海域海岸/禁内陆")
        if not CivLedger.has_sky_access(state, civ):
            tags.append("禁攻浮岛(sky_spire)")
        return tags

    @staticmethod
    def check_terrain_physiology(
        state: CivWorldState,
        civ: Any,
        prov: Any,
    ) -> dict[str, Any] | None:
        """Law 3: Enforce the three ecological terrain physiology hard locks."""
        terrain = str(prov.terrain or "").strip().lower()
        if terrain in ("ocean", "reef") and not CivLedger.has_deep_sea_access(civ):
            return {
                "ok": False,
                "status": "TERRAIN_PHYSIOLOGY_BLOCKED",
                "province_id": prov.province_id,
                "civ_id": civ.civ_id,
                "terrain": terrain,
                "detail": (
                    f"生态生理硬锁：{civ.name}（{civ.race_name}）既非海洋族也无深海/两栖特质，"
                    f"严禁占领深海/珊瑚礁行省「{prov.name}」！"
                ),
            }
        if terrain not in ("ocean", "reef", "coast") and not CivLedger.has_inland_access(civ):
            return {
                "ok": False,
                "status": "AQUATIC_INLAND_BLOCKED",
                "province_id": prov.province_id,
                "civ_id": civ.civ_id,
                "terrain": terrain,
                "detail": (
                    f"海洋族上岸硬锁：{civ.name}（{civ.race_name}）尚未演化出两栖/化形/踏陆特质，"
                    f"仅限控制海域与海岸，严禁占领内陆行省「{prov.name}」({terrain})！"
                ),
            }
        if terrain == "sky_spire" and not CivLedger.has_sky_access(state, civ):
            return {
                "ok": False,
                "status": "SKY_ACCESS_BLOCKED",
                "province_id": prov.province_id,
                "civ_id": civ.civ_id,
                "terrain": terrain,
                "detail": (
                    f"天空浮岛硬锁：{civ.name}（{civ.race_name}）非飞行族、最高战力不足 4 阶且无飞行/浮空/空艇特质，"
                    f"严禁纯步兵徒步攻占天空浮岛「{prov.name}」！"
                ),
            }
        return None

    @staticmethod
    def is_province_reachable(
        state: CivWorldState,
        cid: str,
        target_pid: str,
    ) -> bool:
        """Law 4: Target must be (1) direct neighbor, (2) maritime landing (both coastal/sea), or (3) flying <= 2 hops."""
        owned = state.civ_provinces(cid)
        if not owned:
            return True
        owned_ids = {p.province_id for p in owned}
        if target_pid in owned_ids:
            return True
        target = state.provinces.get(target_pid)
        if target is None:
            return False

        # (1) Direct adjacency
        if any(nb in owned_ids for nb in target.neighbors):
            return True

        # (2) Maritime amphibious landing: attacker has coastal/sea province AND target is coastal/sea
        sea_terrains = ("coast", "ocean", "reef")
        attacker_has_port = any(p.terrain in sea_terrains for p in owned)
        if attacker_has_port and target.terrain in sea_terrains:
            return True

        # (3) Native flying species (or flight trait) within <= 2 graph hops
        civ = state.civilizations.get(cid)
        is_flyer = bool(
            civ
            and (
                cid in NATIVE_FLYING_CIV_IDS
                or any(FLIGHT_TRAIT_RE.search(str(t)) for t in (civ.traits or []))
            )
        )
        if is_flyer:
            visited: set[str] = set(owned_ids)
            queue: collections.deque[tuple[str, int]] = collections.deque(
                (pid, 0) for pid in owned_ids
            )
            while queue:
                cur_pid, dist = queue.popleft()
                if dist >= 2:
                    continue
                cur_p = state.provinces.get(cur_pid)
                if not cur_p:
                    continue
                for nb in cur_p.neighbors:
                    if nb == target_pid:
                        return True
                    if nb not in visited:
                        visited.add(nb)
                        queue.append((nb, dist + 1))

        return False

    @staticmethod
    def species_max_pop_growth_pct(civ: Any) -> float:
        """Law 11: Maximum positive natural population growth fraction per decade."""
        if civ.civ_id in SPECIES_POP_GROWTH_CAPS:
            return SPECIES_POP_GROWTH_CAPS[civ.civ_id]
        mat = int(getattr(civ, "maturation_years", 180))
        if mat <= 95:
            return 0.22
        if mat <= 160:
            return 0.16
        if mat <= 200:
            return 0.12
        if mat <= 320:
            return 0.10
        return 0.06

    @staticmethod
    def _max_remaining_pop_gain(state: CivWorldState, prov: Any, owner_civ: Any) -> int:
        """Law 11 cumulative decade cap: prevent multi-op compounding beyond species_max_pop_growth_pct."""
        growth_pct = CivLedger.species_max_pop_growth_pct(owner_civ)
        single_cap = int(max(1000, int(prov.population)) * growth_pct)
        cd = state.custom_data if isinstance(state.custom_data, dict) else {}
        if cd.get("_decade_base_year") == int(state.year):
            base_map = cd.get("_decade_base_prov_pop")
            if isinstance(base_map, dict) and prov.province_id in base_map:
                base_pop = max(1000, int(base_map[prov.province_id]))
                decade_ceiling = base_pop + int(base_pop * growth_pct)
                rem = max(0, decade_ceiling - int(prov.population))
                return min(single_cap, rem)
        return single_cap

    @staticmethod
    def hero_lifespan_bounds(civ: Any) -> tuple[int, int, int, int]:
        """Law 7: Return ``(min_recruit_age, max_recruit_age, min_max_age, max_lifespan_cap)``."""
        cid = civ.civ_id
        mat = int(getattr(civ, "maturation_years", 180))
        if cid in ("civ_dragon", "civ_angel", "neutral_titans") or mat >= 400:
            return (50, 150, 420, 900)
        if (
            cid
            in (
                "civ_moon_elf",
                "civ_vampire",
                "neutral_forest_elves",
                "neutral_golem_spire",
                "neutral_demons",
                "neutral_undead",
                "neutral_naga",
            )
            or mat >= 220
        ):
            return (35, 90, 220, 420)
        if cid in ("civ_mermaid", "civ_fox", "neutral_dwarves", "neutral_drow") or mat >= 130:
            return (25, 50, 120, 190)
        return (20, 35, 65, 95)

    @staticmethod
    def _wonder_core_chars(name: str) -> set[str]:
        cleaned = _WONDER_GENERIC_WORDS_RE.sub("", str(name or "").strip())
        chars: set[str] = set()
        for ch in cleaned:
            if "\u4e00" <= ch <= "\u9fff" and ch not in _WONDER_GENERIC_CHARS:
                chars.add(ch)
        return chars

    @staticmethod
    def find_synonym_wonder(existing_wonders: list[str], new_wonder: str) -> str | None:
        """P2-B + Bug #16: Detect reskinned synonym wonders on the same province
        (either >=2 shared core chars OR same building suffix + >=1 shared core char)."""
        new_str = str(new_wonder or "").strip()
        new_core = CivLedger._wonder_core_chars(new_str)
        if not new_core:
            return None
        m_new = _WONDER_BUILDING_SUFFIX_RE.search(new_str)
        new_suf = m_new.group(1) if m_new else ""
        for ex in existing_wonders:
            ex_str = str(ex or "").strip()
            ex_core = CivLedger._wonder_core_chars(ex_str)
            if not ex_core:
                continue
            overlap = new_core & ex_core
            if len(overlap) >= 2:
                return ex
            if len(overlap) >= 1 and new_suf:
                m_ex = _WONDER_BUILDING_SUFFIX_RE.search(ex_str)
                if m_ex and m_ex.group(1) == new_suf:
                    return ex
        return None

    @staticmethod
    def sync_saintess_racial_resonance(state: CivWorldState) -> list[dict[str, Any]]:
        """Law 8: Ensure no living Saintess is ever weaker than her own race's ``race_tier`` (up to mortal peak Lv.8).

        Bug #23 Guard: Automatic racial resonance is hard-capped at Lv.8; Lv.9 Demigod and Lv.10 True God
        MUST NEVER be granted for free via racial resonance and must pass `apply_tier_ops` relic/faith/tribulation gates!
        """
        events: list[dict[str, Any]] = []
        for sid, s in sorted(state.saintesses.items()):
            if not s.is_alive():
                continue
            civ = state.civilizations.get(s.civ_id)
            if civ is None or civ.status == "extinct":
                continue
            max_res_tier = min(8, int(civ.race_tier))
            if int(s.tier) < max_res_tier:
                old_t = int(s.tier)
                target_t = max_res_tier
                total_bonus = 0.0
                for step_t in range(old_t + 1, target_t + 1):
                    total_bonus += _tier_bonus(state, step_t)
                s.tier = target_t
                s.last_ascension_year = int(state.year)
                s.lifespan_remaining = round(s.lifespan_remaining + total_bonus, 1)
                civ.append_evolution_log(
                    state.year,
                    "ascension",
                    f"血脉反哺共鸣：圣女{s.name}追平族阶 Lv.{target_t}",
                    (
                        f"{civ.name}全族族阶晋升 Lv.{civ.race_tier}，族群血脉与万民信仰反哺圣女共鸣突破 "
                        f"Lv.{old_t}→Lv.{target_t}（延寿 +{total_bonus:.0f} 年）。"
                    ),
                )
                events.append(
                    {
                        "ok": True,
                        "status": "RACIAL_RESONANCE_ASCENSION",
                        "saintess_id": sid,
                        "civ_id": civ.civ_id,
                        "saintess_name": s.name,
                        "civ_name": civ.name,
                        "from_tier": old_t,
                        "to_tier": target_t,
                        "lifespan_bonus": total_bonus,
                        "lifespan_remaining": s.lifespan_remaining,
                        "reason": "血脉反哺共鸣",
                    }
                )
        return events

    @staticmethod
    def apply_descent_awake_drain(
        state: CivWorldState,
        saintess_id: str,
        *,
        is_crisis: bool = False,
    ) -> dict[str, Any]:
        """Law 9: Deduct real awake governance/war lifespan cost (-3y normal, -5y crisis) on descent close."""
        s = state.saintesses.get(saintess_id)
        if s is None or not s.is_alive():
            return {"ok": False, "drain_years": 0.0, "mortal_end": False}
        if s.tier >= 10 or s.state == "ascended_god":
            s.lifespan_remaining = 99999.0
            return {
                "ok": True,
                "drain_years": 0.0,
                "is_crisis": bool(is_crisis),
                "lifespan_remaining": 99999.0,
                "mortal_end": False,
            }
        phys = _get_physics(state)
        drain = float(
            phys.get("descent_awake_drain_crisis", 5.0)
            if is_crisis
            else phys.get("descent_awake_drain_normal", 3.0)
        )
        s.lifespan_remaining = round(max(0.0, s.lifespan_remaining - drain), 1)
        mortal_end = False
        if s.lifespan_remaining <= 0.0:
            s.lifespan_remaining = 0.0
            s.state = "fallen"
            mortal_end = True
        return {
            "ok": True,
            "drain_years": drain,
            "is_crisis": bool(is_crisis),
            "lifespan_remaining": s.lifespan_remaining,
            "mortal_end": mortal_end,
        }

    @staticmethod
    def detect_mandatory_emergency_bells(
        state: CivWorldState,
        pre_capitals: dict[str, str],
        pre_prov_counts: dict[str, int],
        *,
        skip_sids: set[str] | None = None,
    ) -> list[dict[str, str]]:
        """Law 12: 100% auto-trigger protective emergency bell if a sleeping Saintess's civ
        lost its capital this turn OR dropped to <= 1 province."""
        skip = skip_sids or set()
        triggered: list[dict[str, str]] = []
        for cid, civ in sorted(state.civilizations.items()):
            if not civ.is_player or civ.status == "extinct":
                continue
            s = state.saintess_by_civ(cid)
            if s is None or not s.is_alive() or s.state != "sleeping" or s.saintess_id in skip:
                continue
            cur_provs = state.civ_provinces(cid)
            cur_cnt = len(cur_provs)
            pre_cnt = int(pre_prov_counts.get(cid, cur_cnt))
            pre_cap = str(pre_capitals.get(cid) or "")
            lost_capital = bool(
                pre_cap
                and pre_cap in state.provinces
                and state.provinces[pre_cap].owner_civ_id != cid
            )
            dropped_to_one = (cur_cnt == 1 and pre_cnt >= 2)
            if lost_capital:
                cap_name = state.provinces[pre_cap].name if pre_cap in state.provinces else pre_cap
                triggered.append(
                    {
                        "saintess_id": s.saintess_id,
                        "reason": f"护国圣钟自鸣：首都「{cap_name}」沦陷，家国危在旦夕！",
                    }
                )
            elif dropped_to_one:
                triggered.append(
                    {
                        "saintess_id": s.saintess_id,
                        "reason": f"护国圣钟自鸣：{civ.name}疆土连失跌至仅剩 1 省，濒临灭族绝境！",
                    }
                )
        return triggered

    # ------------------------------------------------------------------
    # Tier Ascension & Anti-Cheat Gate (v2 Bloodline-Bound + Cooldown + Tribulation Dice)
    # ------------------------------------------------------------------
    @staticmethod
    def attempt_ascension(
        state: CivWorldState,
        saintess_id: str,
        *,
        dice: dict[str, Any] | None = None,
        reason: str = "破境渡劫",
    ) -> dict[str, Any]:
        """Convenience single-Saintess ascension wrapper delegating to ``apply_tier_ops``."""
        recs = CivLedger.apply_tier_ops(
            state,
            [{"saintess_id": saintess_id, "delta": 1, "reason": reason}],
            acting_sid=saintess_id,
            dice=dice,
        )
        return recs[0] if recs else {"ok": False, "status": "NO_OP", "saintess_id": saintess_id}

    @staticmethod
    def apply_tier_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        acting_sid: str | None = None,
        dice: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Apply tier breakthrough ops with strict v2 bloodline ceiling, cooldown, cost, tribulation dice, and Tier 9/10 prereqs."""
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        phys = _get_physics(state)
        demigod_min_faith = int(phys.get("demigod_min_faith", 900))
        god_min_faith = int(phys.get("god_min_faith", 1500))
        acted_sids: set[str] = set()

        for raw in ops:
            if not isinstance(raw, dict):
                continue
            sid = state.resolve_saintess_id(
                raw.get("saintess_id") or raw.get("actor_id") or acting_sid or ""
            )
            if not sid or sid not in state.saintesses:
                receipts.append(
                    {"ok": False, "status": "UNKNOWN_SAINTESS", "detail": f"未知圣女 {raw.get('saintess_id')!r}"}
                )
                continue
            if acting_sid and sid != acting_sid:
                receipts.append(
                    {
                        "ok": False,
                        "status": "UNAUTHORIZED_TIER_OP",
                        "saintess_id": sid,
                        "detail": f"单人降临回合禁止修改他人({sid})阶位",
                    }
                )
                continue

            s = state.saintesses[sid]
            if not s.is_alive():
                receipts.append(
                    {"ok": False, "status": "SAINTESS_FALLEN", "saintess_id": sid, "detail": "陨落圣女无法破境"}
                )
                continue

            if sid in acted_sids:
                receipts.append(
                    {
                        "ok": False,
                        "status": "TIER_JUMP_REJECTED",
                        "saintess_id": sid,
                        "detail": "单次降临最多只能突破 +1 阶，禁止连跳多阶！",
                    }
                )
                continue

            cur = int(s.tier)
            if "target_tier" in raw and raw["target_tier"] is not None:
                target = _safe_int(raw["target_tier"], cur)
            else:
                delta = _safe_int(raw.get("delta", 1), 1)
                target = cur + delta

            if target <= cur:
                receipts.append(
                    {
                        "ok": False,
                        "status": "INVALID_TIER_DELTA",
                        "saintess_id": sid,
                        "detail": f"目标阶位 {target} 不高于当前 {cur} 阶",
                    }
                )
                continue
            if target > 10:
                receipts.append(
                    {
                        "ok": False,
                        "status": "MAX_TIER_REACHED",
                        "saintess_id": sid,
                        "detail": "10 阶真神已是最高阶位",
                    }
                )
                continue
            if target - cur > 1:
                receipts.append(
                    {
                        "ok": False,
                        "status": "TIER_JUMP_REJECTED",
                        "saintess_id": sid,
                        "detail": f"禁止跨级跳阶：当前 {cur} 阶，单次降临最多突破至 {cur + 1} 阶，拒绝跳至 {target} 阶！",
                    }
                )
                continue

            civ = state.civilizations.get(s.civ_id)
            if civ is None or civ.status == "extinct":
                receipts.append(
                    {"ok": False, "status": "EXTINCT_CIV", "saintess_id": sid, "detail": "文明已灭绝，无法破境"}
                )
                continue

            civ_faith = int(civ.faith)
            civ_mana = int(civ.mana_crystals)
            held_relics = [
                r for r in state.civ_relics(s.civ_id) if not (r.is_divinity_shard and r.sealed)
            ]
            eff_ceiling = civ.effective_race_ceiling(state.year)
            is_resonance_catchup = target <= int(civ.race_tier) and target < 9

            # 1. Bloodline & Maturation Binding Gate
            max_allowed = min(10, min(int(civ.bloodline_cap) + 1, eff_ceiling + 2))
            if not is_resonance_catchup and target > max_allowed:
                receipts.append(
                    {
                        "ok": False,
                        "status": "BLOODLINE_CEILING_LOCKED",
                        "saintess_id": sid,
                        "target_tier": target,
                        "max_allowed": max_allowed,
                        "bloodline_cap": civ.bloodline_cap,
                        "effective_ceiling": eff_ceiling,
                        "detail": (
                            f"圣女阶位受本族血脉与发育牵制：{civ.name}当前血脉上限 Cap.{civ.bloodline_cap}、"
                            f"圣历{state.year}年自然成熟上限 Lv.{eff_ceiling}，最高仅允许冲击 Lv.{max_allowed}！"
                            "请先推动本族成长或完成血脉破限工程！"
                        ),
                    }
                )
                continue

            # 2. Tier Ascension Cooldown Gate (bypassed during Law 8 racial resonance catch-up)
            cooldown = _tier_cooldown(state, target)
            if not is_resonance_catchup and s.last_ascension_year >= 0 and (state.year - s.last_ascension_year) < cooldown:
                elapsed_cd = state.year - s.last_ascension_year
                receipts.append(
                    {
                        "ok": False,
                        "status": "ASCENSION_COOLDOWN",
                        "saintess_id": sid,
                        "cooldown_required": cooldown,
                        "elapsed_years": elapsed_cd,
                        "detail": (
                            f"破境冷却未满：上次破境为圣历 {s.last_ascension_year} 年，冲击 Lv.{target} "
                            f"需间隔至少 {cooldown} 年（距今仅 {elapsed_cd} 年）！"
                        ),
                    }
                )
                continue

            # 3. Tier 9 Demigod hard prerequisite
            if target == 9:
                missing_9: list[str] = []
                if civ.bloodline_cap < 8:
                    missing_9.append(f"血脉上限>=8(当前{civ.bloodline_cap})")
                if civ.race_tier < 7:
                    missing_9.append(f"族阶>=7(当前{civ.race_tier})")
                if len(held_relics) < 1:
                    missing_9.append("持有至少1件已解封圣物/神格碎片(当前0)")
                if civ_faith < demigod_min_faith:
                    missing_9.append(f"信仰>={demigod_min_faith}(当前{civ_faith})")
                if missing_9:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "DEMIGOD_PREREQ_UNMET",
                            "saintess_id": sid,
                            "detail": "冲击 9 阶半神硬门槛未满：" + "、".join(missing_9),
                        }
                    )
                    continue

            # 4. Tier 10 True God hard prerequisite
            if target == 10:
                if cur != 9:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "TIER_JUMP_REJECTED",
                            "saintess_id": sid,
                            "detail": "必须先达 9 阶半神方可叩击 10 阶真神之门！",
                        }
                    )
                    continue
                missing_10: list[str] = []
                if civ.bloodline_cap < 9:
                    missing_10.append(f"血脉上限>=9(当前{civ.bloodline_cap})")
                if civ.race_tier < 8:
                    missing_10.append(f"族阶>=8(当前{civ.race_tier})")
                if len(held_relics) < 2:
                    missing_10.append(f"持有至少2件已解封圣物/神格碎片(当前{len(held_relics)})")
                if civ_faith < god_min_faith:
                    missing_10.append(f"信仰>={god_min_faith}(当前{civ_faith})")
                if missing_10:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "TRUE_GOD_PREREQ_UNMET",
                            "saintess_id": sid,
                            "detail": "冲击 10 阶真神硬门槛未满：" + "、".join(missing_10),
                        }
                    )
                    continue

            # 5. Tier Faith & Mana Cost Gate (waived for Law 8 racial resonance catch-up)
            faith_cost = 0 if is_resonance_catchup else _tier_faith_cost(state, target)
            mana_cost = 0 if is_resonance_catchup else _tier_mana_cost(state, target)
            if not is_resonance_catchup and (civ_faith < faith_cost or civ_mana < mana_cost):
                receipts.append(
                    {
                        "ok": False,
                        "status": "ASCENSION_COST_UNMET",
                        "saintess_id": sid,
                        "faith_cost": faith_cost,
                        "mana_cost": mana_cost,
                        "detail": (
                            f"冲击 Lv.{target} 消耗底蕴不足：需信仰 >= {faith_cost}（当前 {civ_faith}）、"
                            f"魔晶 >= {mana_cost}（当前 {civ_mana}）！"
                        ),
                    }
                )
                continue

            # 6. Hard Tribulation Dice Gate (waived for Law 8 racial resonance catch-up)
            trib_roll: int | None = None
            if isinstance(dice, dict) and dice.get("tribulation_d100") is not None:
                trib_roll = _safe_int(dice["tribulation_d100"], 0)
            elif raw.get("tribulation_d100") is not None:
                trib_roll = _safe_int(raw["tribulation_d100"], 0)

            relic_bonus = min(15, len(held_relics) * 5)
            trib_threshold = _tier_tribulation_threshold(state, target)
            if not is_resonance_catchup and trib_roll is not None and (trib_roll + relic_bonus) < trib_threshold:
                receipts.append(
                    {
                        "ok": False,
                        "status": "TRIBULATION_FAILED",
                        "saintess_id": sid,
                        "target_tier": target,
                        "tribulation_d100": trib_roll,
                        "relic_bonus": relic_bonus,
                        "threshold": trib_threshold,
                        "detail": (
                            f"渡劫天雷未过！渡劫骰 {trib_roll} + 圣物庇佑 {relic_bonus} = {trib_roll + relic_bonus} "
                            f"< 冲 Lv.{target} 硬阈值 {trib_threshold}，严禁低骰强行破境！"
                        ),
                    }
                )
                continue

            # Apply deterministic breakthrough, deduct costs, update cooldown & lifespan extension
            civ.faith = max(0, civ.faith - faith_cost)
            civ.mana_crystals = max(0, civ.mana_crystals - mana_cost)
            s.tier = target
            s.last_ascension_year = int(state.year)
            acted_sids.add(sid)
            bonus = _tier_bonus(state, target)
            if target >= 10:
                s.lifespan_remaining = 99999.0
                s.state = "ascended_god"
            else:
                s.lifespan_remaining = round(s.lifespan_remaining + bonus, 1)

            # Respect effective_race_ceiling when圣女反哺本族族阶 (never smuggle past bloodline/maturation cap!)
            old_stage = civ.current_era_stage()
            if civ.status != "extinct":
                civ.race_tier = max(civ.race_tier, min(eff_ceiling, max(1, target - 1)))
                new_stage = civ.current_era_stage()
                if new_stage != old_stage:
                    civ.append_evolution_log(
                        state.year,
                        "stage_shift",
                        f"文明跃迁：{old_stage} → {new_stage}",
                        f"随圣女破境与族阶晋升 Lv.{civ.race_tier}，迈入全新文明时代。",
                    )
                civ.append_evolution_log(
                    state.year,
                    "ascension",
                    f"圣女{s.name}破境登临 Lv.{target}",
                    f"消耗信仰 {faith_cost}、魔晶 {mana_cost}，延寿 +{bonus:.0f} 年（{raw.get('reason') or '渡劫成功'}）。",
                )

            receipts.append(
                {
                    "ok": True,
                    "status": "ASCENDED_TRUE_GOD" if target == 10 else ("ASCENDED_DEMIGOD" if target == 9 else "TIER_UP"),
                    "saintess_id": sid,
                    "from_tier": cur,
                    "to_tier": target,
                    "faith_spent": faith_cost,
                    "mana_spent": mana_cost,
                    "lifespan_bonus": bonus,
                    "lifespan_remaining": s.lifespan_remaining,
                    "reason": str(raw.get("reason") or "破境渡劫成功"),
                }
            )

        return receipts

    # ------------------------------------------------------------------
    # Province Ops (P1-2 Population Sync + P2-3 Wonder Cap & Capture Throttle)
    # ------------------------------------------------------------------
    @staticmethod
    def apply_province_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        last_conquerors: dict[str, str] | None = None,
        max_captures: int | None = None,
        dice: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        phys = _get_physics(state)
        max_wonders = max(1, int(phys.get("max_wonders_per_province", 4)))
        captures_done = 0
        affected_civs: set[str] = set()

        for raw in ops:
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "capture").strip().lower()
            pid = str(raw.get("province_id") or "").strip()
            prov = state.provinces.get(pid)
            if prov is None:
                receipts.append(
                    {"ok": False, "status": "UNKNOWN_PROVINCE", "detail": f"未知行省 {pid!r}"}
                )
                continue

            if op in ("capture", "colonize", "transfer"):
                raw_to = raw.get("to_civ") or raw.get("owner_civ_id") or ""
                if raw_to == "" and op == "transfer":
                    old_owner = prov.owner_civ_id
                    prov.owner_civ_id = ""
                    prov.is_capital = False
                    if old_owner:
                        affected_civs.add(old_owner)
                    receipts.append(
                        {"ok": True, "status": "PROVINCE_ABANDONED", "province_id": pid, "from_civ": old_owner}
                    )
                    continue

                to_cid = state.resolve_civ_id(str(raw_to))
                if not to_cid or to_cid not in state.civilizations:
                    receipts.append(
                        {"ok": False, "status": "UNKNOWN_CIV", "province_id": pid, "detail": f"未知目标文明 {raw_to!r}"}
                    )
                    continue
                target_civ = state.civilizations[to_cid]
                if target_civ.status == "extinct":
                    receipts.append(
                        {"ok": False, "status": "EXTINCT_CIV", "province_id": pid, "detail": f"已灭绝文明 {to_cid} 不可领地扩张"}
                    )
                    continue

                old_owner = prov.owner_civ_id
                if old_owner != to_cid:
                    # Law 3: Ecological Terrain Physiology Hard Lock (ocean/reef, aquatic inland, sky_spire)
                    eco_err = CivLedger.check_terrain_physiology(state, target_civ, prov)
                    if eco_err is not None:
                        receipts.append(eco_err)
                        continue

                if op in ("capture", "colonize") and old_owner != to_cid:
                    # Law 4: Topological Adjacency / Maritime Landing / Flying Range Reachability
                    if not CivLedger.is_province_reachable(state, to_cid, pid):
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNREACHABLE_PROVINCE",
                                "province_id": pid,
                                "civ_id": to_cid,
                                "detail": (
                                    f"疆域拓扑可达硬锁：{target_civ.name}与目标行省「{prov.name}」({prov.terrain})既不接壤，"
                                    "也无海路登陆条件或飞行两跳航程，严禁隔国飞地瞬移占领！"
                                ),
                            }
                        )
                        continue

                    # Law 2: Cross-Tier Capital Siege Protection (Bug #19 hardened)
                    if (
                        old_owner
                        and old_owner in state.civilizations
                        and (prov.is_capital or state.civilizations[old_owner].capital_province == pid)
                    ):
                        def_civ = state.civilizations[old_owner]
                        if int(def_civ.race_tier) - int(target_civ.race_tier) >= 2:
                            in_crisis = def_civ.prosperity_state in ("decline", "turmoil")
                            req_siege_mil = int(def_civ.military_power * 0.85)
                            if not in_crisis:
                                receipts.append(
                                    {
                                        "ok": False,
                                        "status": "TIER_GAP_SIEGE_BLOCKED",
                                        "province_id": pid,
                                        "attacker_civ": to_cid,
                                        "defender_civ": old_owner,
                                        "detail": (
                                            f"跨阶攻城代差硬锁：防守方{def_civ.name}族阶 Lv.{def_civ.race_tier} "
                                            f"高出进攻方{target_civ.name}(Lv.{target_civ.race_tier}) 至少 2 阶且国运稳固，"
                                            f"禁止单回合直接吞并防守方首都「{prov.name}」！"
                                        ),
                                    }
                                )
                                continue
                            if int(target_civ.military_power) < req_siege_mil:
                                receipts.append(
                                    {
                                        "ok": False,
                                        "status": "TIER_GAP_SIEGE_BLOCKED",
                                        "province_id": pid,
                                        "attacker_civ": to_cid,
                                        "defender_civ": old_owner,
                                        "required_military": req_siege_mil,
                                        "attacker_military": int(target_civ.military_power),
                                        "detail": (
                                            f"跨阶攻城攻坚硬锁：即便防守方{def_civ.name}(Lv.{def_civ.race_tier})陷入动荡，"
                                            f"进攻方{target_civ.name}(Lv.{target_civ.race_tier})军力 {target_civ.military_power} "
                                            f"仍不足防守方 85%({req_siege_mil})，禁止强破首都「{prov.name}」！"
                                        ),
                                    }
                                )
                                continue

                    # Law 13a & 13b: Rebirth Sanctuary Protection (20y) & Last-Province Final Bastion
                    if old_owner and old_owner in state.civilizations:
                        def_civ = state.civilizations[old_owner]
                        if def_civ.is_player and def_civ.status != "extinct":
                            def_owned_cnt = len(state.civ_provinces(old_owner))
                            if def_owned_cnt <= 1:
                                # 13a. 20-year Rebirth Sanctuary prevents spawn-camp extinction right after rebirth!
                                sanc_until = int(getattr(def_civ, "rebirth_sanctuary_until", -1))
                                if sanc_until > int(state.year):
                                    receipts.append(
                                        {
                                            "ok": False,
                                            "status": "REBIRTH_SANCTUARY_PROTECTED",
                                            "province_id": pid,
                                            "attacker_civ": to_cid,
                                            "defender_civ": old_owner,
                                            "sanctuary_until": sanc_until,
                                            "detail": (
                                                f"残党护火期硬锁：{def_civ.name}刚于残党起义中火种涅槃，"
                                                f"末省新都「{prov.name}」受神性护火期庇佑至圣历 {sanc_until} 年，"
                                                "严禁落地 20 年内直接灭国（可改写边境消耗战或掠夺资源）！"
                                            ),
                                        }
                                    )
                                    continue
                                # 13b. Last-Province Final Bastion: conquering a player's final province requires
                                # overwhelming force (>=1.25x military) OR decisive siege war_roll >= 60!
                                if isinstance(dice, dict):
                                    req_ratio = float(phys.get("last_province_siege_mil_ratio", 1.25))
                                    req_roll = int(phys.get("last_province_siege_war_roll", 60))
                                    req_mil = int(math.ceil(max(1, int(def_civ.military_power)) * req_ratio))
                                    atk_mil = int(target_civ.military_power)
                                    siege_roll: int | None = None
                                    if dice.get("war_d100") is not None:
                                        siege_roll = _safe_int(dice["war_d100"], 0)
                                    else:
                                        crm = dice.get("civ_rolls")
                                        if isinstance(crm, dict) and to_cid in crm and isinstance(crm[to_cid], dict):
                                            if crm[to_cid].get("action_d100") is not None:
                                                siege_roll = _safe_int(crm[to_cid]["action_d100"], 0)
                                    if siege_roll is not None and atk_mil < req_mil and siege_roll < req_roll:
                                        receipts.append(
                                            {
                                                "ok": False,
                                                "status": "LAST_PROVINCE_BASTION_HELD",
                                                "province_id": pid,
                                                "attacker_civ": to_cid,
                                                "defender_civ": old_owner,
                                                "attacker_military": atk_mil,
                                                "required_military": req_mil,
                                                "war_roll": siege_roll,
                                                "required_roll": req_roll,
                                                "detail": (
                                                    f"末省决死壁垒：{def_civ.name}仅余最后 1 省首都「{prov.name}」，"
                                                    f"凡人举国血战死守！灭国总攻须满足军力 >= {req_mil}（当前 {atk_mil}）"
                                                    f"或战骰 >= {req_roll}（当前 {siege_roll}），请改为围城消耗军力/人口！"
                                                ),
                                            }
                                        )
                                        continue

                    if max_captures is not None and captures_done >= max_captures:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "EXPANSION_CAP_EXCEEDED",
                                "province_id": pid,
                                "max_captures": max_captures,
                                "detail": (
                                    f"单次常规降临最多夺取或开拓 {max_captures} 块行省，"
                                    f"拒绝超额占领「{prov.name}」（请留待后续纪元或灭世决战）！"
                                ),
                            }
                        )
                        continue
                    captures_done += 1

                if old_owner and old_owner != to_cid and last_conquerors is not None:
                    last_conquerors[old_owner] = to_cid

                prov.owner_civ_id = to_cid
                if old_owner:
                    affected_civs.add(old_owner)
                affected_civs.add(to_cid)

                if raw.get("scorched") is True:
                    prov.scorched = True
                if raw.get("note"):
                    prov.note = str(raw["note"])[:160]

                # Reassign old owner's capital to highest-population habitable province (Law 3 + Bug #10)
                if old_owner and old_owner != to_cid and old_owner in state.civilizations:
                    old_civ = state.civilizations[old_owner]
                    if old_civ.capital_province == pid:
                        prov.is_capital = False
                        rem = state.civ_provinces(old_owner)
                        if rem:
                            if not CivLedger.has_deep_sea_access(old_civ):
                                habitable = [p for p in rem if p.terrain not in ("ocean", "reef")]
                            else:
                                habitable = list(rem)
                            pool = habitable if habitable else list(rem)
                            chosen_cap = min(pool, key=lambda p: (-int(p.population), p.province_id))
                            for rp in rem:
                                rp.is_capital = (rp.province_id == chosen_cap.province_id)
                            old_civ.capital_province = chosen_cap.province_id

                # Claim any unclaimed relics located on the newly captured province (Law 5: respect primordial seal on divinity shards!)
                host_t = CivLedger.civ_max_combat_tier(state, to_cid)
                for r in state.relics.values():
                    if r.province_id == pid and (not r.owner_civ_id or r.owner_civ_id == old_owner):
                        if not r.owner_civ_id or op == "capture":
                            if r.is_divinity_shard and r.sealed:
                                if r.is_unlockable(state.year, host_t):
                                    r.sealed = False
                                    r.owner_civ_id = to_cid
                                    r.history.append(
                                        f"圣历{state.year}年随{prov.name}破封显世并归属{target_civ.name}"
                                    )
                                else:
                                    # Still sealed! Cannot be claimed by low-tier early civ
                                    if r.owner_civ_id == old_owner and op == "capture":
                                        r.owner_civ_id = ""
                            else:
                                r.owner_civ_id = to_cid
                                r.history.append(f"圣历{state.year}年随{prov.name}归属{target_civ.name}")

                receipts.append(
                    {
                        "ok": True,
                        "status": "PROVINCE_CAPTURED" if old_owner else "PROVINCE_COLONIZED",
                        "province_id": pid,
                        "province_name": prov.name,
                        "from_civ": old_owner,
                        "to_civ": to_cid,
                        "reason": str(raw.get("reason") or ""),
                    }
                )

            elif op == "scorched":
                prov.scorched = bool(raw.get("value", True))
                receipts.append(
                    {"ok": True, "status": "PROVINCE_SCORCHED", "province_id": pid, "scorched": prov.scorched}
                )

            elif op == "heal":
                prov.scorched = False
                receipts.append(
                    {"ok": True, "status": "PROVINCE_HEALED", "province_id": pid}
                )

            elif op == "add_wonder":
                wname = str(raw.get("wonder") or raw.get("name") or "").strip()
                if not wname:
                    receipts.append({"ok": False, "status": "EMPTY_WONDER", "province_id": pid})
                    continue
                if wname in prov.wonders:
                    receipts.append(
                        {"ok": True, "status": "WONDER_ALREADY_EXISTS", "province_id": pid, "wonder": wname}
                    )
                    continue
                syn_match = CivLedger.find_synonym_wonder(prov.wonders, wname)
                if syn_match is not None:
                    receipts.append(
                        {
                            "ok": True,
                            "status": "WONDER_SYNONYM_SKIPPED",
                            "province_id": pid,
                            "wonder": wname,
                            "duplicate_of": syn_match,
                            "detail": f"行省「{prov.name}」已有同义奇观「{syn_match}」，自动跳过换皮堆砌「{wname}」。",
                        }
                    )
                    continue
                if len(prov.wonders) >= max_wonders:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "WONDER_LIMIT_REACHED",
                            "province_id": pid,
                            "wonder": wname,
                            "max_wonders": max_wonders,
                            "detail": f"行省「{prov.name}」奇观数量已达上限（最多 {max_wonders} 座），请另择行省建设！",
                        }
                    )
                    continue
                prov.wonders.append(wname)
                receipts.append(
                    {"ok": True, "status": "WONDER_BUILT", "province_id": pid, "wonder": wname}
                )

            elif op == "population_delta":
                delta = _safe_int(raw.get("delta", 0), 0)
                clamped = False
                if delta > 0 and prov.owner_civ_id in state.civilizations:
                    owner_civ = state.civilizations[prov.owner_civ_id]
                    max_gain = CivLedger._max_remaining_pop_gain(state, prov, owner_civ)
                    if delta > max_gain:
                        delta = max_gain
                        clamped = True
                if delta < 0 and prov.owner_civ_id:
                    # Bug #2: Protect owned provinces from single-turn wipeout (max -45%, hard floor MIN_OWNED_PROVINCE_POP)
                    max_loss = int(prov.population * 0.45)
                    if delta < -max_loss:
                        delta = -max_loss
                        clamped = True
                    prov.population = max(MIN_OWNED_PROVINCE_POP, prov.population + delta)
                else:
                    prov.population = max(0, prov.population + delta)
                if prov.owner_civ_id:
                    affected_civs.add(prov.owner_civ_id)
                receipts.append(
                    {
                        "ok": True,
                        "status": "PROVINCE_POP_UPDATED",
                        "province_id": pid,
                        "population": prov.population,
                        "pop_growth_clamped": clamped,
                    }
                )
            else:
                receipts.append(
                    {"ok": False, "status": "UNSUPPORTED_PROVINCE_OP", "province_id": pid, "op": op}
                )

        if affected_civs:
            CivLedger.sync_civ_populations(state, affected_civs)
        # Bug #10: Always enforce global capital uniqueness & ecological legality after province ops
        CivLedger.enforce_capital_invariants(state)

        return receipts

    # ------------------------------------------------------------------
    # Civilization Ops (v2 Bloodline Evolution, Maturation Ceiling & Era Governance)
    # ------------------------------------------------------------------
    @staticmethod
    def _apply_race_tier_change(
        state: CivWorldState,
        civ: Any,
        delta: int,
    ) -> dict[str, Any]:
        cid = civ.civ_id
        if delta > 1:
            return {
                "ok": False,
                "status": "RACE_TIER_JUMP_REJECTED",
                "civ_id": cid,
                "detail": "种族阶位单次最多 +1",
            }
        if delta <= 0:
            return {"ok": True, "status": "RACE_TIER_UNCHANGED", "civ_id": cid, "race_tier": civ.race_tier}

        target_rt = int(civ.race_tier) + delta
        eff_ceiling = civ.effective_race_ceiling(state.year)
        if civ.race_tier >= civ.bloodline_cap or target_rt > civ.bloodline_cap:
            return {
                "ok": False,
                "status": "BLOODLINE_CAP_REACHED",
                "civ_id": cid,
                "race_tier": civ.race_tier,
                "bloodline_cap": civ.bloodline_cap,
                "detail": (
                    f"{civ.name}已触及当前血脉上限 Cap.{civ.bloodline_cap}（族阶 Lv.{civ.race_tier}），"
                    "必须先推进血脉破限工程（bloodline_progress_delta / evolve_bloodline）打破上限！"
                ),
            }
        if target_rt > eff_ceiling:
            return {
                "ok": False,
                "status": "MATURATION_LOCKED",
                "civ_id": cid,
                "race_tier": civ.race_tier,
                "effective_ceiling": eff_ceiling,
                "maturation_years": civ.maturation_years,
                "detail": (
                    f"{civ.name}尚处自然成长成熟期（满熟周期 {civ.maturation_years} 年），"
                    f"圣历 {state.year} 年自然成熟上限为 Lv.{eff_ceiling}，暂不可升至 Lv.{target_rt}！"
                ),
            }

        # Bug #23 Guard: Mortal species race_tier peaks at Lv.8; Lv.9/10 divine-kin race_tier
        # requires the civ's own living Saintess to first legally ascend to Lv.9 Demigod / Lv.10 True God!
        if target_rt >= 9:
            if not civ.is_player:
                return {
                    "ok": False,
                    "status": "MORTAL_RACE_TIER_CAP",
                    "civ_id": cid,
                    "race_tier": civ.race_tier,
                    "detail": f"凡俗中立古族{civ.name}最高族阶止步于 Lv.8 巅峰圣域，无圣女引神无法迈入 Lv.{target_rt}！",
                }
            s_owner = state.saintess_by_civ(cid)
            if s_owner is None or not s_owner.is_alive() or int(s_owner.tier) < target_rt:
                s_cur_t = int(s_owner.tier) if (s_owner and s_owner.is_alive()) else 0
                return {
                    "ok": False,
                    "status": "DIVINE_ASCENSION_REQUIRED",
                    "civ_id": cid,
                    "race_tier": civ.race_tier,
                    "target_race_tier": target_rt,
                    "saintess_tier": s_cur_t,
                    "detail": (
                        f"神裔族阶硬锁：{civ.name}族阶迈入 Lv.{target_rt} 须先由圣女持圣物、聚信仰并通过渡劫"
                        f"登临 Lv.{target_rt} {'半神' if target_rt == 9 else '真神'}（当前圣女 Lv.{s_cur_t}），禁止借族阶白嫖封神！"
                    ),
                }

        old_stage = civ.current_era_stage()
        civ.race_tier = min(10, target_rt)
        new_stage = civ.current_era_stage()
        if new_stage != old_stage:
            civ.append_evolution_log(
                state.year,
                "stage_shift",
                f"文明时代跃迁：{old_stage} → {new_stage}",
                f"族阶晋升 Lv.{civ.race_tier}（血脉上限 Cap.{civ.bloodline_cap}），迈入全新时代形态。",
            )
        return {
            "ok": True,
            "status": "RACE_TIER_UPDATED",
            "civ_id": cid,
            "race_tier": civ.race_tier,
            "era_stage": new_stage,
        }

    @staticmethod
    def _apply_era_metadata_fields(state: CivWorldState, civ: Any, raw: dict[str, Any]) -> None:
        """Apply optional v2 prosperity_state, current_dynasty, mortal_ruler, evolution_milestone fields."""
        if raw.get("prosperity_state"):
            ps = str(raw["prosperity_state"]).strip().lower()
            if ps in VALID_PROSPERITY_STATES and ps != civ.prosperity_state:
                old_lbl = PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)
                new_lbl = PROSPERITY_LABELS.get(ps, ps)
                civ.prosperity_state = ps
                civ.append_evolution_log(
                    state.year,
                    "prosperity_shift",
                    f"国运流转：{old_lbl} → {new_lbl}",
                    str(raw.get("reason") or f"文明步入「{new_lbl}」阶段。"),
                )

        dyn = str(raw.get("current_dynasty") or "").strip()
        ruler = str(raw.get("mortal_ruler") or "").strip()
        dyn_changed = bool(dyn and dyn != civ.current_dynasty)
        ruler_changed = bool(ruler and ruler != civ.mortal_ruler)
        if dyn_changed:
            civ.current_dynasty = dyn[:80]
        if ruler_changed:
            civ.mortal_ruler = ruler[:80]
        if dyn_changed or ruler_changed:
            civ.append_evolution_log(
                state.year,
                "dynasty_shift",
                f"政权更迭：{civ.current_dynasty or '新朝'} · {civ.mortal_ruler or '新执政者'}",
                str(raw.get("reason") or "凡人王朝世代交替。"),
            )

        ms = raw.get("evolution_milestone")
        ms_kind = "milestone"
        ms_title = ""
        ms_detail = ""
        if isinstance(ms, str) and ms.strip():
            ms_title = ms.strip()[:120]
            ms_detail = str(raw.get("reason") or "")
        elif isinstance(ms, dict) and str(ms.get("title") or "").strip():
            ms_kind = str(ms.get("kind") or "milestone")
            ms_title = str(ms["title"]).strip()[:120]
            ms_detail = str(ms.get("detail") or raw.get("reason") or "")
        if ms_title:
            # P3 polish: Guard evolution_milestone text against unachieved Cap/Tier claims
            combined_ms = f"{ms_title} {ms_detail}"
            neg_re = re.compile(r"(未成|失败|受挫|尚差|锁顶|受限|仍为|停滞|冲击|准备|筹备|逼近|欲|试图)")
            if not neg_re.search(combined_ms):
                s_obj = state.saintess_by_civ(civ.civ_id)
                actual_best = max(int(civ.race_tier), int(s_obj.tier) if (s_obj and s_obj.is_alive()) else 0)
                cap_m = re.search(r"(?:破限至|打破上限至|解锁血脉上限|Cap\.)\s*(10|[1-9])", combined_ms, re.I)
                tier_m = re.search(
                    r"(?:破境|破入|无劫破境|渡劫入|渡劫破入|晋升|登临|突破至|踏入|迈入|跨入|升至)\s*(?:Lv\.?|L)?\s*(10|[1-9]|[一二三四五六七八九十])\s*阶?",
                    combined_ms,
                    re.I,
                )
                mismatch = False
                if cap_m and int(cap_m.group(1)) > int(civ.bloodline_cap):
                    mismatch = True
                if tier_m:
                    _zh_t = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
                    raw_tv = tier_m.group(1)
                    tv = _zh_t[raw_tv] if raw_tv in _zh_t else int(raw_tv)
                    if tv > actual_best:
                        mismatch = True
                if mismatch:
                    note = f"【台账实核：当前实际族阶Lv.{civ.race_tier}/圣女Lv.{actual_best}/血脉上限Cap.{civ.bloodline_cap}】"
                    if note not in ms_detail:
                        ms_detail = f"{ms_detail} {note}".strip()
            civ.append_evolution_log(state.year, ms_kind, ms_title, ms_detail)

    @staticmethod
    def apply_civ_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        dice: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        phys = _get_physics(state)
        be_cfg = phys.get("bloodline_evolution") or {}
        be_prog_req = int(be_cfg.get("progress_threshold", 80))
        be_fail_prog_pen = int(be_cfg.get("failure_progress_penalty", 20))
        be_fail_res_ratio = float(be_cfg.get("failure_resource_ratio", 0.5))

        for raw in ops:
            if not isinstance(raw, dict):
                continue
            cid = state.resolve_civ_id(str(raw.get("civ_id") or raw.get("saintess_id") or ""))
            if not cid or cid not in state.civilizations:
                receipts.append(
                    {"ok": False, "status": "UNKNOWN_CIV", "detail": f"未知文明 {raw.get('civ_id')!r}"}
                )
                continue
            civ = state.civilizations[cid]
            if civ.status == "extinct":
                receipts.append(
                    {"ok": False, "status": "EXTINCT_CIV", "civ_id": cid, "detail": f"{civ.name} 已灭绝"}
                )
                continue

            op = str(raw.get("op") or "delta").strip().lower()
            if op == "spend_mana":
                cost = max(0, _safe_int(raw.get("amount", 0), 0))
                if civ.mana_crystals < cost:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "INSUFFICIENT_MANA",
                            "civ_id": cid,
                            "detail": f"{civ.name} 魔晶不足（需要 {cost}，仅有 {civ.mana_crystals}）",
                        }
                    )
                    continue
                civ.mana_crystals -= cost
                receipts.append(
                    {"ok": True, "status": "MANA_SPENT", "civ_id": cid, "amount": cost, "balance": civ.mana_crystals}
                )
            elif op == "delta":
                pop_d = _safe_int(raw.get("population_delta", 0), 0)
                mana_d = _safe_int(raw.get("mana_delta", 0), 0)
                faith_d = _safe_int(raw.get("faith_delta", 0), 0)
                mil_d = _safe_int(raw.get("military_delta", 0), 0)
                bp_d = _safe_int(raw.get("bloodline_progress_delta", 0), 0)
                rt_d = _safe_int(raw.get("race_tier_delta", 0), 0)

                # Validate race_tier_delta before mutating anything
                if rt_d != 0:
                    rt_rec = CivLedger._apply_race_tier_change(state, civ, rt_d)
                    if not rt_rec["ok"]:
                        receipts.append(rt_rec)
                        continue

                # Clamp single-op inflation bounds for stability
                mana_d = max(-5000, min(2000, mana_d))
                faith_d = max(-2000, min(1500, faith_d))
                mil_d = max(-3000, min(1500, mil_d))
                bp_d = max(-40, min(35, bp_d))

                owned = state.civ_provinces(cid)

                # Bug #6: Protect delta ops from single-turn zeroing of military/mana/faith
                if mil_d < 0:
                    mil_d = max(-int(civ.military_power * 0.50), mil_d)
                    garrison_floor = 60 * max(1, len(owned))
                    civ.military_power = max(garrison_floor, civ.military_power + mil_d)
                else:
                    civ.military_power = max(0, civ.military_power + mil_d)

                if mana_d < 0:
                    mana_d = max(-int(civ.mana_crystals * 0.60), mana_d)
                civ.mana_crystals = max(0, civ.mana_crystals + mana_d)

                if faith_d < 0:
                    faith_d = max(-int(civ.faith * 0.60), faith_d)
                civ.faith = max(0, civ.faith + faith_d)

                if bp_d != 0:
                    civ.bloodline_evolution_progress = max(
                        0, min(100, int(civ.bloodline_evolution_progress) + bp_d)
                    )

                # Bugs #1 & #5: Proportional population distribution with per-province Law 11 cap & MIN_OWNED_PROVINCE_POP floor
                pop_clamped = False
                if owned and pop_d != 0:
                    total_pop = sum(max(0, int(p.population)) for p in owned)
                    growth_pct = CivLedger.species_max_pop_growth_pct(civ)
                    if pop_d > 0:
                        max_pop_gain = int(max(1000, total_pop) * growth_pct)
                        if pop_d > max_pop_gain:
                            pop_d = max_pop_gain
                            pop_clamped = True
                    else:
                        # Single-turn max population loss -35% (never instant-wipe multi-province empires!)
                        max_pop_loss = int(total_pop * 0.35)
                        if pop_d < -max_pop_loss:
                            pop_d = -max_pop_loss
                            pop_clamped = True

                    if total_pop > 0:
                        for p in owned:
                            share = int(round(pop_d * p.population / total_pop))
                            if pop_d > 0:
                                prov_max_gain = CivLedger._max_remaining_pop_gain(state, p, civ)
                                if share > prov_max_gain:
                                    share = prov_max_gain
                                    pop_clamped = True
                                p.population = p.population + max(0, share)
                            else:
                                p.population = max(MIN_OWNED_PROVINCE_POP, p.population + share)
                    else:
                        n_owned = len(owned)
                        for p in owned:
                            share = int(round(pop_d / n_owned))
                            if pop_d > 0:
                                prov_max_gain = CivLedger._max_remaining_pop_gain(state, p, civ)
                                p.population = p.population + min(prov_max_gain, max(0, share))
                            else:
                                p.population = max(MIN_OWNED_PROVINCE_POP, p.population)
                    CivLedger.sync_civ_populations(state, {cid})
                elif not owned:
                    civ.population = 0

                CivLedger._apply_era_metadata_fields(state, civ, raw)

                receipts.append(
                    {
                        "ok": True,
                        "status": "CIV_DELTA_APPLIED",
                        "civ_id": cid,
                        "population": civ.population,
                        "mana_crystals": civ.mana_crystals,
                        "faith": civ.faith,
                        "military_power": civ.military_power,
                        "race_tier": civ.race_tier,
                        "bloodline_cap": civ.bloodline_cap,
                        "bloodline_evolution_progress": civ.bloodline_evolution_progress,
                        "prosperity_state": civ.prosperity_state,
                        "pop_growth_clamped": pop_clamped,
                        "reason": str(raw.get("reason") or ""),
                    }
                )
            elif op == "evolve_bloodline":
                cur_cap = int(civ.bloodline_cap)
                if cur_cap >= 10:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "MAX_BLOODLINE_CAP_REACHED",
                            "civ_id": cid,
                            "detail": f"{civ.name}血脉上限已达巅峰 10 阶！",
                        }
                    )
                    continue

                # Must be approaching/hitting current bloodline ceiling before breaking past it
                min_rt_for_break = max(2, cur_cap - 1)
                if int(civ.race_tier) < min_rt_for_break:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "BLOODLINE_NOT_AT_CAP",
                            "civ_id": cid,
                            "race_tier": civ.race_tier,
                            "bloodline_cap": cur_cap,
                            "detail": (
                                f"{civ.name}当前族阶 Lv.{civ.race_tier} 尚未触及先天血脉上限 Cap.{cur_cap}"
                                f"（须先自然成长至至少 Lv.{min_rt_for_break} 逼近天花板，方可启动血脉破限）！"
                            ),
                        }
                    )
                    continue

                # P1-D: Smooth Cap.3/4/5... bloodline breakthrough cost & roll threshold table
                base_mana_req, base_faith_req, threshold = _bloodline_evo_requirements(state, cur_cap)
                mana_cost = max(base_mana_req, _safe_int(raw.get("mana_cost"), 0))
                faith_cost = max(base_faith_req, _safe_int(raw.get("faith_cost"), 0))
                prog = int(civ.bloodline_evolution_progress)
                high_resource_override = (
                    prog >= 50
                    and civ.mana_crystals >= int(mana_cost * 1.5)
                    and civ.faith >= int(faith_cost * 1.5)
                )
                if prog < be_prog_req and not high_resource_override:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "BLOODLINE_PROGRESS_INSUFFICIENT",
                            "civ_id": cid,
                            "progress": prog,
                            "required": be_prog_req,
                            "detail": (
                                f"{civ.name}血脉破限进度不足（当前 {prog}%，需 >= {be_prog_req}%，"
                                f"或 >=50% 且支付 1.5 倍魔晶信仰强冲）！"
                            ),
                        }
                    )
                    continue

                actual_mana_cost = int(mana_cost * 1.5) if (prog < be_prog_req and high_resource_override) else mana_cost
                actual_faith_cost = int(faith_cost * 1.5) if (prog < be_prog_req and high_resource_override) else faith_cost
                if civ.mana_crystals < actual_mana_cost or civ.faith < actual_faith_cost:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "BLOODLINE_RESOURCE_INSUFFICIENT",
                            "civ_id": cid,
                            "mana_cost": actual_mana_cost,
                            "faith_cost": actual_faith_cost,
                            "detail": (
                                f"{civ.name}启动血脉破限资源不足：需魔晶 >= {actual_mana_cost}（当前 {civ.mana_crystals}）、"
                                f"信仰 >= {actual_faith_cost}（当前 {civ.faith}）！"
                            ),
                        }
                    )
                    continue

                # Determine deterministic Python evolution_d100 roll
                evo_roll: int | None = None
                if isinstance(dice, dict):
                    civ_roll_map = dice.get("civ_rolls")
                    if isinstance(civ_roll_map, dict) and cid in civ_roll_map:
                        ev_val = civ_roll_map[cid].get("evolution_d100")
                        if ev_val is not None:
                            evo_roll = _safe_int(ev_val, 60)
                    if evo_roll is None and dice.get("evolution_d100") is not None:
                        evo_roll = _safe_int(dice["evolution_d100"], 60)
                if evo_roll is None and raw.get("evolution_d100") is not None:
                    evo_roll = _safe_int(raw["evolution_d100"], 60)
                if evo_roll is None:
                    evo_roll = 60

                progress_bonus = 15 if prog >= 100 else (8 if prog >= 90 else 0)
                unsealed_relics = [
                    r for r in state.civ_relics(cid) if not (r.is_divinity_shard and r.sealed)
                ]
                relic_bonus = min(15, len(unsealed_relics) * 6)

                if evo_roll + progress_bonus + relic_bonus >= threshold:
                    civ.mana_crystals = max(0, civ.mana_crystals - actual_mana_cost)
                    civ.faith = max(0, civ.faith - actual_faith_cost)
                    civ.bloodline_cap = min(10, cur_cap + 1)
                    civ.bloodline_evolution_progress = 0
                    new_trait = str(raw.get("new_trait") or raw.get("trait") or "").strip()
                    if not new_trait:
                        path_head = (civ.bloodline_path or civ.race_name)[:6]
                        new_trait = f"{path_head}·破限{civ.bloodline_cap}阶"
                    if new_trait not in civ.traits:
                        civ.traits.append(new_trait)
                        if len(civ.traits) > 12:
                            civ.traits = civ.traits[-12:]
                    if civ.prosperity_state in ("stagnant", "turmoil", "decline"):
                        civ.prosperity_state = "revival"
                    civ.append_evolution_log(
                        state.year,
                        "bloodline_breakthrough",
                        f"血脉破限成功：Cap.{cur_cap} → Cap.{civ.bloodline_cap}",
                        f"消耗魔晶 {actual_mana_cost}、信仰 {actual_faith_cost}（破限骰 {evo_roll}+{progress_bonus + relic_bonus}>={threshold}），烙印新特质「{new_trait}」。",
                    )
                    receipts.append(
                        {
                            "ok": True,
                            "status": "BLOODLINE_EVOLVED",
                            "civ_id": cid,
                            "civ_name": civ.name,
                            "race_name": civ.race_name,
                            "from_cap": cur_cap,
                            "to_cap": civ.bloodline_cap,
                            "trait": new_trait,
                            "roll": evo_roll,
                            "threshold": threshold,
                            "mana_spent": actual_mana_cost,
                            "faith_spent": actual_faith_cost,
                        }
                    )
                else:
                    # P1-D: Failure deducts ONLY half resources and -20% progress (no full wipe!)
                    fail_mana = int(round(actual_mana_cost * be_fail_res_ratio))
                    fail_faith = int(round(actual_faith_cost * be_fail_res_ratio))
                    civ.mana_crystals = max(0, civ.mana_crystals - fail_mana)
                    civ.faith = max(0, civ.faith - fail_faith)
                    civ.bloodline_evolution_progress = max(20, prog - be_fail_prog_pen)
                    backlash = evo_roll <= 18
                    if backlash:
                        civ.prosperity_state = "turmoil" if evo_roll > 8 else "decline"
                    civ.append_evolution_log(
                        state.year,
                        "bloodline_backlash" if backlash else "milestone",
                        f"血脉破限受挫（冲击 Cap.{cur_cap + 1} 失败）",
                        (
                            f"破限骰 {evo_roll}+{progress_bonus + relic_bonus}<{threshold}，消耗半额魔晶 {fail_mana}/信仰 {fail_faith}，"
                            f"进度回落至 {civ.bloodline_evolution_progress}%"
                            + (f"，引发血脉反噬转入「{PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)}」！" if backlash else "。")
                        ),
                    )
                    receipts.append(
                        {
                            "ok": True,
                            "status": "BLOODLINE_EVOLUTION_FAILED",
                            "civ_id": cid,
                            "civ_name": civ.name,
                            "race_name": civ.race_name,
                            "cap": cur_cap,
                            "progress_remaining": civ.bloodline_evolution_progress,
                            "roll": evo_roll,
                            "bonus": progress_bonus + relic_bonus,
                            "threshold": threshold,
                            "mana_spent": fail_mana,
                            "faith_spent": fail_faith,
                            "backlash": backlash,
                            "prosperity_state": civ.prosperity_state,
                        }
                    )
            elif op == "add_trait":
                trait = str(raw.get("trait") or "").strip()
                if trait and trait not in civ.traits:
                    civ.traits.append(trait)
                    if len(civ.traits) > 12:
                        civ.traits = civ.traits[-12:]
                receipts.append({"ok": True, "status": "TRAIT_ADDED", "civ_id": cid, "trait": trait})
            elif op == "remove_trait":
                trait = str(raw.get("trait") or "").strip()
                if trait in civ.traits:
                    civ.traits.remove(trait)
                receipts.append({"ok": True, "status": "TRAIT_REMOVED", "civ_id": cid, "trait": trait})
            elif op == "race_tier_up":
                delta = _safe_int(raw.get("delta", 1), 1)
                receipts.append(CivLedger._apply_race_tier_change(state, civ, delta))
            elif op in ("update_era", "set_prosperity", "set_dynasty", "add_milestone"):
                CivLedger._apply_era_metadata_fields(state, civ, raw)
                receipts.append(
                    {
                        "ok": True,
                        "status": "CIV_ERA_UPDATED",
                        "civ_id": cid,
                        "prosperity_state": civ.prosperity_state,
                        "current_dynasty": civ.current_dynasty,
                        "mortal_ruler": civ.mortal_ruler,
                    }
                )
            else:
                receipts.append({"ok": False, "status": "UNSUPPORTED_CIV_OP", "civ_id": cid, "op": op})

        return receipts

    # ------------------------------------------------------------------
    # Relic Ops (Unique physical slot, zero duplication)
    # ------------------------------------------------------------------
    @staticmethod
    def apply_relic_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        acting_civ_id: str | None = None,
        consented_civs: set[str] | None = None,
        enforce_consent: bool = False,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        consented = set(consented_civs or set())
        if acting_civ_id:
            consented.add(acting_civ_id)

        for raw in ops:
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "transfer").strip().lower()
            rid = str(raw.get("relic_id") or "").strip()

            if op == "spawn_reward":
                if not rid or rid in state.relics:
                    receipts.append({"ok": False, "status": "RELIC_DUPLICATE_OR_EMPTY", "relic_id": rid})
                    continue
                to_cid = state.resolve_civ_id(str(raw.get("owner_civ_id") or "")) or ""
                pid = str(raw.get("province_id") or "").strip()
                if not pid and to_cid and to_cid in state.civilizations:
                    pid = state.civilizations[to_cid].capital_province
                relic = HolyRelic(
                    relic_id=rid,
                    name=str(raw.get("name") or rid),
                    kind="divinity_shard" if raw.get("is_divinity_shard", True) else "holy_relic",
                    tier=max(1, min(10, _safe_int(raw.get("tier", 10), 10))),
                    province_id=pid,
                    owner_civ_id=to_cid,
                    power_desc=str(raw.get("power_desc") or "弑杀世界毁灭者所得神格碎片"),
                    is_divinity_shard=bool(raw.get("is_divinity_shard", True)),
                    history=[f"圣历{state.year}年由讨伐世界毁灭者降世"],
                )
                state.relics[rid] = relic
                receipts.append({"ok": True, "status": "RELIC_SPAWNED", "relic_id": rid, "owner_civ_id": to_cid})
                continue

            relic = state.relics.get(rid)
            if relic is None:
                receipts.append(
                    {"ok": False, "status": "RELIC_NOT_FOUND", "relic_id": rid, "detail": f"圣物 {rid!r} 不存在"}
                )
                continue

            if op == "drop":
                pid = str(raw.get("province_id") or relic.province_id or "").strip()
                if pid and pid not in state.provinces:
                    receipts.append({"ok": False, "status": "UNKNOWN_PROVINCE", "relic_id": rid})
                    continue
                relic.owner_civ_id = ""
                if pid:
                    relic.province_id = pid
                relic.history.append(f"圣历{state.year}年散落于{state.provinces[relic.province_id].name if relic.province_id in state.provinces else '废墟'}")
                receipts.append({"ok": True, "status": "RELIC_DROPPED", "relic_id": rid, "province_id": relic.province_id})
                continue

            to_cid = state.resolve_civ_id(str(raw.get("to_civ") or raw.get("owner_civ_id") or ""))
            if not to_cid or to_cid not in state.civilizations:
                receipts.append({"ok": False, "status": "UNKNOWN_CIV", "relic_id": rid})
                continue
            target_civ = state.civilizations[to_cid]
            if target_civ.status == "extinct":
                receipts.append({"ok": False, "status": "EXTINCT_CIV", "relic_id": rid})
                continue

            old_owner = relic.owner_civ_id
            # Law 5: Sealed 9-tier divinity shards cannot be claimed/transferred before Year 200 unless host_tier >= 5
            if relic.is_divinity_shard and relic.sealed:
                host_t = CivLedger.civ_max_combat_tier(state, to_cid)
                if not relic.is_unlockable(state.year, host_t):
                    receipts.append(
                        {
                            "ok": False,
                            "status": "DIVINITY_SHARD_SEALED",
                            "relic_id": rid,
                            "relic_name": relic.name,
                            "year": state.year,
                            "host_tier": host_t,
                            "detail": (
                                f"太古神格封印硬锁：9 阶神格碎片「{relic.name}」处于太古封印态，"
                                f"须圣历 200 年后或拾取方最高阶位 >= 5 阶方可解封易主（当前圣历 {state.year} 年 / {target_civ.name} Lv.{host_t}）！"
                            ),
                        }
                    )
                    continue
                relic.sealed = False
                relic.history.append(f"圣历{state.year}年由{target_civ.name}破除太古封印，神格碎片显世！")

            # Consent check if peacefully transferring another active player Saintess's relic in solo turn
            if (
                enforce_consent
                and op == "transfer"
                and old_owner
                and old_owner != to_cid
                and old_owner not in consented
                and old_owner in state.civilizations
                and state.civilizations[old_owner].is_player
                and state.civilizations[old_owner].status != "extinct"
                and not bool(raw.get("pre_agreed_contract", False))
            ):
                receipts.append(
                    {
                        "ok": False,
                        "status": "UNAUTHORIZED_RELIC_TRANSFER",
                        "relic_id": rid,
                        "detail": f"单人回合禁止未经 {old_owner} 同意强行划转其圣物「{relic.name}」",
                    }
                )
                continue

            relic.owner_civ_id = to_cid
            # P2-2: Always migrate relic coordinate into a province owned by the new holder
            req_pid = str(raw.get("province_id") or "").strip()
            if req_pid in state.provinces and state.provinces[req_pid].owner_civ_id == to_cid:
                relic.province_id = req_pid
            elif (
                target_civ.capital_province in state.provinces
                and state.provinces[target_civ.capital_province].owner_civ_id == to_cid
            ):
                relic.province_id = target_civ.capital_province
            else:
                owned_p = state.civ_provinces(to_cid)
                if owned_p:
                    relic.province_id = owned_p[0].province_id
            relic.history.append(
                f"圣历{state.year}年归入{target_civ.name}（{raw.get('reason') or op}）"
            )
            receipts.append(
                {
                    "ok": True,
                    "status": "RELIC_TRANSFERRED",
                    "relic_id": rid,
                    "relic_name": relic.name,
                    "from_civ": old_owner,
                    "to_civ": to_cid,
                    "province_id": relic.province_id,
                }
            )

        return receipts

    # ------------------------------------------------------------------
    # Diplomacy Ops + Anti-Unilateral Bilateral Treaty Guard
    # ------------------------------------------------------------------
    @staticmethod
    def apply_diplomacy_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        acting_civ_id: str | None = None,
        consented_civs: set[str] | None = None,
        enforce_consent: bool = False,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        consented = set(consented_civs or set())
        if acting_civ_id:
            consented.add(acting_civ_id)

        for idx, raw in enumerate(ops):
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "sign").strip().lower()

            if op in ("break", "break_treaty", "end_war", "peace"):
                tid = str(raw.get("treaty_id") or "").strip()
                tr = state.treaties.get(tid)
                if tr is None:
                    receipts.append(
                        {"ok": False, "status": "TREATY_NOT_FOUND", "detail": f"条约 {tid!r} 不存在"}
                    )
                    continue
                if enforce_consent:
                    if acting_civ_id and acting_civ_id not in tr.parties:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNAUTHORIZED_BILATERAL_TREATY",
                                "treaty_id": tid,
                                "detail": f"旁观者 {acting_civ_id} 无权撕毁或结束他国条约 {tid}",
                            }
                        )
                        continue
                    if not acting_civ_id:
                        unauth_break = [
                            p
                            for p in tr.parties
                            if p not in consented
                            and p in state.civilizations
                            and state.civilizations[p].is_player
                            and state.civilizations[p].status != "extinct"
                        ]
                        if unauth_break and (op in ("end_war", "peace") or not any(p in consented for p in tr.parties)):
                            receipts.append(
                                {
                                    "ok": False,
                                    "status": "UNAUTHORIZED_CONCLAVE_PARTY",
                                    "treaty_id": tid,
                                    "unauthorized": unauth_break,
                                    "allowed_consented": sorted(consented),
                                    "detail": (
                                        f"星界议会无权替未参会文明 {unauth_break} 更改条约 {tid}！"
                                        f"本场仅允许在 {sorted(consented)} 间结算。"
                                    ),
                                }
                            )
                            continue
                # Ending a war peacefully between two active Saintesses requires mutual consent / pre_agreed_contract
                if op in ("end_war", "peace") and tr.kind == "war" and enforce_consent:
                    unconsented_players = [
                        p
                        for p in tr.parties
                        if p not in consented
                        and p in state.civilizations
                        and state.civilizations[p].is_player
                        and state.civilizations[p].status != "extinct"
                    ]
                    if unconsented_players and not bool(raw.get("pre_agreed_contract", False)):
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNAUTHORIZED_BILATERAL_TREATY",
                                "treaty_id": tid,
                                "detail": f"单人回合禁止未经敌方圣女({unconsented_players})同意单方面停战媾和，请发星界密信或在星界议会当面议和！",
                            }
                        )
                        continue
                    tr.status = "peace"
                else:
                    tr.status = "broken"
                # Bug #8: Liberate vassal cleanly whenever any vassal treaty ends (broken or peace)
                if tr.kind == "vassal" and len(tr.parties) >= 2:
                    CivLedger._release_vassal_if_no_active_treaty(state, tr.parties[1])
                receipts.append(
                    {"ok": True, "status": "TREATY_UPDATED", "treaty_id": tid, "new_status": tr.status}
                )
                continue

            # Sign / declare_war
            kind = str(raw.get("kind") or ("war" if op == "declare_war" else "diplomatic_ties")).strip().lower()
            if op == "declare_war":
                kind = "war"
            if kind not in ALL_TREATY_KINDS:
                receipts.append(
                    {"ok": False, "status": "INVALID_TREATY_KIND", "detail": f"不支持的条约类型 {kind!r}"}
                )
                continue

            raw_parties = raw.get("parties") or []
            if isinstance(raw_parties, str):
                raw_parties = [raw_parties]
            elif not isinstance(raw_parties, list):
                raw_parties = []
            parties: list[str] = []
            for p_tok in raw_parties:
                rc = state.resolve_civ_id(str(p_tok))
                if rc and rc not in parties:
                    parties.append(rc)
            if acting_civ_id and len(parties) == 1 and acting_civ_id not in parties:
                parties.insert(0, acting_civ_id)

            # Vassal direction normalization: honor explicit overlord/vassal fields AND auto-fix
            # Chinese "A向B称藩" / "A称藩于B" reversed party order so overlord is ALWAYS parties[0]!
            vassal_direction_normalized = False
            if kind == "vassal":
                exp_ov = state.resolve_civ_id(str(raw.get("overlord") or raw.get("overlord_civ_id") or ""))
                exp_va = state.resolve_civ_id(str(raw.get("vassal") or raw.get("vassal_civ_id") or ""))
                if exp_ov and exp_va and exp_ov != exp_va:
                    if parties[:2] != [exp_ov, exp_va]:
                        vassal_direction_normalized = True
                    parties = [exp_ov, exp_va]
                elif len(parties) >= 2:
                    terms_probe = str(raw.get("terms") or "").strip()
                    if terms_probe:
                        p0, p1 = parties[0], parties[1]

                        def _civ_aliases(cid_x: str) -> list[str]:
                            cx = state.civilizations.get(cid_x)
                            if not cx:
                                return [cid_x]
                            out = [cid_x, cx.name, cx.race_name]
                            if cx.is_player and cx.saintess_id in state.saintesses:
                                sx = state.saintesses[cx.saintess_id]
                                out.extend([sx.name, sx.nickname, sx.saintess_id])
                            short_map = {
                                "civ_human": ["白银", "人族", "联邦", "千问"],
                                "civ_angel": ["炽光", "云巅", "天使", "圣域", "克洛德"],
                                "civ_dragon": ["赤金", "古龙", "龙庭", "龙族", "索尔"],
                                "civ_fox": ["青丘", "九尾", "赤焰", "狐族"],
                                "civ_moon_elf": ["银月", "双月", "月庭", "月精灵"],
                                "civ_milky_dragon": ["奶龙", "绒光", "圣国", "豆包"],
                                "civ_mermaid": ["深海", "潮汐", "人鱼"],
                                "civ_vampire": ["猩红", "永夜", "血廷", "血庭", "血族"],
                                "civ_catfolk": ["星月", "猫邦", "灵猫", "猫族", "杰米妮", "哈基米"],
                            }
                            out.extend(short_map.get(cid_x, []))
                            return [t for t in out if t and len(t) >= 2]

                        def _match_side(seg: str, cid_x: str, other_cid: str) -> bool:
                            # Longest-token masked match between (cid_x, other_cid) to prevent 奶龙 vs 龙族 collisions
                            toks = [(t, cid_x) for t in _civ_aliases(cid_x)] + [(t, other_cid) for t in _civ_aliases(other_cid)]
                            toks.sort(key=lambda kv: (-len(kv[0]), kv[1]))
                            masked = seg
                            hits: set[str] = set()
                            for tok, owner_c in toks:
                                if tok in masked:
                                    hits.add(owner_c)
                                    masked = masked.replace(tok, " ")
                            return cid_x in hits

                        # Pattern A: "<vassal> 向 <overlord> 称藩/臣服/俯首/效忠/投降/归附/纳贡/请降"
                        #         or "<vassal> 称藩于/臣服于/俯首于/归附于/效忠于 <overlord>"
                        m_sub1 = re.search(
                            r"([^，。；：,\n]{1,24})向([^，。；：,\n]{1,24})(?:称藩|臣服|俯首|效忠|投降|归附|纳贡|请降|献土称藩)",
                            terms_probe,
                        )
                        m_sub2 = re.search(
                            r"([^，。；：,\n]{1,24})(?:称藩于|臣服于|俯首于|归附于|效忠于|投降于)([^，。；：,\n]{1,24})",
                            terms_probe,
                        )
                        m_dom = re.search(
                            r"([^，。；：,\n]{1,24})(?:纳|收服|迫使|令|降服)([^，。；：,\n]{1,24})(?:为藩|称藩|臣服|为附庸|作附庸)",
                            terms_probe,
                        )
                        swap_needed = False
                        if m_sub1:
                            lhs, rhs = m_sub1.group(1), m_sub1.group(2)
                            if _match_side(lhs, p0, p1) and _match_side(rhs, p1, p0) and not (_match_side(lhs, p1, p0) and _match_side(rhs, p0, p1)):
                                swap_needed = True
                        elif m_sub2:
                            lhs, rhs = m_sub2.group(1), m_sub2.group(2)
                            if _match_side(lhs, p0, p1) and _match_side(rhs, p1, p0) and not (_match_side(lhs, p1, p0) and _match_side(rhs, p0, p1)):
                                swap_needed = True
                        elif m_dom:
                            lhs, rhs = m_dom.group(1), m_dom.group(2)
                            if _match_side(lhs, p1, p0) and _match_side(rhs, p0, p1) and not (_match_side(lhs, p0, p1) and _match_side(rhs, p1, p0)):
                                swap_needed = True
                        if swap_needed:
                            parties = [p1, p0] + parties[2:]
                            vassal_direction_normalized = True

            if len(parties) < 2:
                receipts.append(
                    {"ok": False, "status": "INVALID_TREATY_PARTIES", "detail": f"条约需要至少两方有效文明：{raw_parties!r}"}
                )
                continue

            # Check no extinct parties
            extinct_p = [p for p in parties if state.civilizations[p].status == "extinct"]
            if extinct_p:
                receipts.append(
                    {"ok": False, "status": "EXTINCT_PARTY", "detail": f"不可与已灭绝文明签约/宣战：{extinct_p}"}
                )
                continue

            # P0-1: Strict consent enforcement in BOTH solo Saintess descents AND Astral Conclaves!
            if enforce_consent:
                if acting_civ_id:
                    if acting_civ_id not in parties:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNAUTHORIZED_BILATERAL_TREATY",
                                "detail": f"单人回合禁止替他人({parties})签署条约！",
                            }
                        )
                        continue
                    if kind in BILATERAL_TREATY_KINDS:
                        unconsented_players = [
                            p
                            for p in parties
                            if p != acting_civ_id
                            and p not in consented
                            and state.civilizations[p].is_player
                        ]
                        if unconsented_players and not bool(raw.get("pre_agreed_contract", False)):
                            receipts.append(
                                {
                                    "ok": False,
                                    "status": "UNAUTHORIZED_BILATERAL_TREATY",
                                    "kind": kind,
                                    "parties": parties,
                                    "detail": (
                                        f"单人降临回合严禁未经对方圣女({unconsented_players})同意单方面强签双边条约 `{kind}`！"
                                        "请改用 `astral_messages` 发送结盟/交易邀请，或等待星界议会当面签约。"
                                    ),
                                }
                            )
                            continue
                else:
                    # Astral Conclave mode (acting_civ_id is None): every active player party MUST be in consented!
                    unauthorized_players = [
                        p
                        for p in parties
                        if p not in consented
                        and state.civilizations[p].is_player
                        and state.civilizations[p].status != "extinct"
                    ]
                    if unauthorized_players:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNAUTHORIZED_CONCLAVE_PARTY",
                                "kind": kind,
                                "parties": parties,
                                "unauthorized": unauthorized_players,
                                "allowed_consented": sorted(consented),
                                "detail": (
                                    f"星界议会签约方违规：{unauthorized_players} 并非本场议会与会文明！"
                                    f"本场允许签约的精确 civ_id 仅为 {sorted(consented)}，请核对 civ_id 映射后重试！"
                                ),
                            }
                        )
                        continue

            # Bug #9a: Reject circular vassalage chains (e.g. A->B->A or self-vassalage)
            if kind == "vassal":
                overlord_id, vassal_id = parties[0], parties[1]
                cur = overlord_id
                seen_chain: set[str] = set()
                circular = (overlord_id == vassal_id)
                while cur and not circular:
                    if cur == vassal_id or cur in seen_chain:
                        circular = True
                        break
                    seen_chain.add(cur)
                    cur_civ = state.civilizations.get(cur)
                    cur = cur_civ.overlord if cur_civ else ""
                if circular:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "CIRCULAR_VASSALAGE",
                            "kind": kind,
                            "parties": parties,
                            "detail": f"禁止循环附庸：{overlord_id} 不可将上级宗主或附庸环路成员 {vassal_id} 收为附庸！",
                        }
                    )
                    continue

            exp_yr_raw = raw.get("expires_year")
            exp_yr: int | None = None
            if exp_yr_raw is not None:
                exp_yr = _safe_int(exp_yr_raw, state.year + 30)
            elif raw.get("duration_years") is not None:
                dur = _safe_int(raw.get("duration_years"), 0)
                if dur > 0:
                    exp_yr = state.year + dur
            is_public = True if kind == "war" else bool(raw.get("is_public", True))
            terms_str = str(raw.get("terms") or f"{kind} 条约")

            # Bug #9b: Deduplicate active treaties of same kind & parties -> refresh in place!
            existing_tr: Treaty | None = None
            for cand_tr in state.treaties.values():
                if cand_tr.status != "active" or cand_tr.kind != kind:
                    continue
                if kind == "vassal":
                    if len(cand_tr.parties) >= 2 and (cand_tr.parties[0], cand_tr.parties[1]) == (parties[0], parties[1]):
                        existing_tr = cand_tr
                        break
                else:
                    if frozenset(cand_tr.parties) == frozenset(parties):
                        existing_tr = cand_tr
                        break

            if existing_tr is not None:
                if raw.get("terms"):
                    existing_tr.terms = terms_str
                if exp_yr is not None:
                    existing_tr.expires_year = exp_yr
                if kind != "war" and "is_public" in raw:
                    existing_tr.is_public = bool(raw["is_public"])
                target_tid = existing_tr.treaty_id
                tr_status_code = "TREATY_REFRESHED"
            else:
                tid = str(raw.get("treaty_id") or "").strip()
                if not tid or tid in state.treaties:
                    seq = len(state.treaties) + 1 + idx
                    tid = f"tr_y{state.year}_{kind}_{seq}"
                    while tid in state.treaties:
                        seq += 1
                        tid = f"tr_y{state.year}_{kind}_{seq}"

                tr = Treaty(
                    treaty_id=tid,
                    kind=kind,
                    parties=parties,
                    terms=terms_str,
                    signed_year=state.year,
                    expires_year=exp_yr,
                    status="active",
                    is_public=is_public,
                )
                state.treaties[tid] = tr
                target_tid = tid
                tr_status_code = "WAR_DECLARED" if kind == "war" else "TREATY_SIGNED"

            # If declaring war, automatically break any active peaceful bilateral treaty between the pair (Bug #8/#9)
            if kind == "war":
                pset = set(parties)
                for other_tr in state.treaties.values():
                    if (
                        other_tr.treaty_id != target_tid
                        and other_tr.status == "active"
                        and other_tr.kind in BILATERAL_TREATY_KINDS
                        and (pset.issubset(set(other_tr.parties)) or set(other_tr.parties).issubset(pset))
                    ):
                        other_tr.status = "broken"
                        if other_tr.kind == "vassal" and len(other_tr.parties) >= 2:
                            CivLedger._release_vassal_if_no_active_treaty(state, other_tr.parties[1])

            # Bug #9c: Signing peaceful bilateral treaty automatically ends any active war between the parties!
            if kind in BILATERAL_TREATY_KINDS:
                pset = set(parties)
                for other_tr in state.treaties.values():
                    if (
                        other_tr.treaty_id != target_tid
                        and other_tr.status == "active"
                        and other_tr.kind == "war"
                        and set(other_tr.parties).issubset(pset)
                    ):
                        other_tr.status = "peace"

            # If signing vassal treaty: parties[0] = overlord, parties[1] = vassal
            if kind == "vassal" and len(parties) >= 2:
                overlord_id, vassal_id = parties[0], parties[1]
                # Replace any previous active vassal treaty binding vassal_id to a different overlord
                for other_tr in state.treaties.values():
                    if (
                        other_tr.treaty_id != target_tid
                        and other_tr.status == "active"
                        and other_tr.kind == "vassal"
                        and len(other_tr.parties) >= 2
                        and other_tr.parties[1] == vassal_id
                        and other_tr.parties[0] != overlord_id
                    ):
                        other_tr.status = "broken"
                vc = state.civilizations[vassal_id]
                vc.status = "vassal"
                vc.overlord = overlord_id

            receipts.append(
                {
                    "ok": True,
                    "status": tr_status_code,
                    "treaty_id": target_tid,
                    "kind": kind,
                    "parties": parties,
                    "is_public": state.treaties[target_tid].is_public,
                }
            )

        return receipts

    # ------------------------------------------------------------------
    # Hero Ops (P1-4 Same-Civ Name Dedup -> Promote + Bloodline Cap Bound)
    # ------------------------------------------------------------------
    @staticmethod
    def _hero_base_name(name: str) -> str:
        clean = str(name or "").strip()
        for sep in ("·", "•", "-", "—", " ", "("):
            if sep in clean:
                clean = clean.split(sep, 1)[0].strip()
        return clean.lower()

    @staticmethod
    def apply_hero_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        for idx, raw in enumerate(ops):
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "recruit").strip().lower()
            if op in ("recruit", "spawn"):
                cid = state.resolve_civ_id(str(raw.get("civ_id") or raw.get("saintess_id") or ""))
                if not cid or cid not in state.civilizations or state.civilizations[cid].status == "extinct":
                    receipts.append({"ok": False, "status": "UNKNOWN_OR_EXTINCT_CIV"})
                    continue
                civ = state.civilizations[cid]
                # Law 7 + Bug #15: Hero tier hard-bound to min(bloodline_cap, race_tier) & species lifespan
                hero_tier_cap = max(1, min(int(civ.bloodline_cap), int(civ.race_tier)))
                min_age, max_rec_age, min_max_age, max_life_cap = CivLedger.hero_lifespan_bounds(civ)
                req_name = _localize_hero_name(str(raw.get("name") or "无名英雄").strip(), civ)
                req_title = str(raw.get("title") or "先驱战将").strip()
                req_tier = max(1, min(hero_tier_cap, _safe_int(raw.get("tier", max(1, int(civ.race_tier))), max(1, int(civ.race_tier)))))
                req_base = CivLedger._hero_base_name(req_name)

                # P1-4: Deduplicate alive same-name (or same primary base name) hero -> promote/update title!
                existing: Hero | None = None
                for eh in state.civ_heroes(cid, alive_only=True):
                    if eh.name.strip().lower() == req_name.lower() or (
                        req_base and len(req_base) >= 2 and CivLedger._hero_base_name(eh.name) == req_base
                    ):
                        existing = eh
                        break

                if existing is not None:
                    if req_title and req_title != "先驱战将":
                        existing.title = req_title
                    if raw.get("bio"):
                        existing.bio = str(raw["bio"])[:200]
                    elif not existing.bio.strip():
                        existing.bio = (
                            f"{civ.name}（{civ.race_name}）{existing.tier}阶{existing.title}，于{civ.current_era_stage()}时期扬名护国。"
                        )
                    new_tier = min(hero_tier_cap, max(existing.tier, min(existing.tier + 1, req_tier)))
                    existing.tier = new_tier
                    receipts.append(
                        {
                            "ok": True,
                            "status": "HERO_PROMOTED_DEDUP",
                            "hero_id": existing.hero_id,
                            "civ_id": cid,
                            "name": existing.name,
                            "title": existing.title,
                            "tier": existing.tier,
                        }
                    )
                    continue

                hid = str(raw.get("hero_id") or f"hero_y{state.year}_{len(state.heroes) + 1 + idx}").strip()
                if hid in state.heroes:
                    hid = f"{hid}_{len(state.heroes) + 1}"

                raw_age = raw.get("age")
                default_age = (min_age + max_rec_age) // 2
                age_val = _safe_int(raw_age, default_age) if raw_age is not None else default_age
                age_val = max(min_age, min(max_rec_age, age_val))

                raw_max_age = raw.get("max_age")
                default_max_age = (min_max_age + max_life_cap) // 2
                max_age_val = _safe_int(raw_max_age, default_max_age) if raw_max_age is not None else default_max_age
                max_age_val = max(max(min_max_age, age_val + 20), min(max_life_cap, max_age_val))

                raw_bio = str(raw.get("bio") or "").strip()
                if not raw_bio:
                    raw_bio = (
                        f"生于圣历{max(0, state.year - age_val)}年的{civ.name}（{civ.race_name}）"
                        f"{req_tier}阶{req_title}，在{civ.current_era_stage()}时期崛起沙场、辅佐族运。"
                    )

                h = Hero(
                    hero_id=hid,
                    civ_id=cid,
                    name=req_name,
                    title=req_title,
                    tier=req_tier,
                    age=age_val,
                    max_age=max_age_val,
                    loyalty=max(0, min(100, _safe_int(raw.get("loyalty", 82), 82))),
                    status="alive",
                    bio=raw_bio[:200],
                    born_year=state.year - age_val,
                )
                state.heroes[hid] = h
                receipts.append(
                    {
                        "ok": True,
                        "status": "HERO_RECRUITED",
                        "hero_id": hid,
                        "civ_id": cid,
                        "name": h.name,
                        "tier": h.tier,
                        "age": h.age,
                        "max_age": h.max_age,
                    }
                )
            else:
                hid = str(raw.get("hero_id") or "").strip()
                h = state.heroes.get(hid)
                if h is None:
                    receipts.append({"ok": False, "status": "HERO_NOT_FOUND", "hero_id": hid})
                    continue
                if op == "promote":
                    if h.status == "dead":
                        receipts.append({"ok": False, "status": "HERO_ALREADY_DEAD", "hero_id": hid})
                        continue
                    hciv = state.civilizations.get(h.civ_id)
                    cap_limit = (
                        max(1, min(int(hciv.bloodline_cap), int(hciv.race_tier)))
                        if hciv
                        else 9
                    )
                    if raw.get("title"):
                        h.title = str(raw["title"]).strip()
                    prev_t = h.tier
                    h.tier = min(cap_limit, h.tier + 1)
                    receipts.append(
                        {
                            "ok": True,
                            "status": "HERO_PROMOTED",
                            "hero_id": hid,
                            "tier": h.tier,
                            "capped_by_bloodline": (h.tier == prev_t and h.tier >= cap_limit),
                        }
                    )
                elif op in ("kill", "die"):
                    h.status = "dead"
                    h.death_year = state.year
                    receipts.append({"ok": True, "status": "HERO_KILLED", "hero_id": hid, "name": h.name})
                elif op in ("turn", "embrace", "defect"):
                    if h.status == "dead":
                        receipts.append({"ok": False, "status": "HERO_ALREADY_DEAD", "hero_id": hid})
                        continue
                    new_cid = state.resolve_civ_id(str(raw.get("to_civ") or raw.get("civ_id") or ""))
                    if not new_cid or new_cid not in state.civilizations:
                        receipts.append({"ok": False, "status": "UNKNOWN_CIV", "hero_id": hid})
                        continue
                    target_civ = state.civilizations[new_cid]
                    if target_civ.status == "extinct":
                        receipts.append({"ok": False, "status": "EXTINCT_CIV", "hero_id": hid})
                        continue
                    old_cid = h.civ_id
                    h.civ_id = new_cid
                    h.status = "alive"
                    h.loyalty = max(50, min(100, _safe_int(raw.get("loyalty", 75), 75)))
                    target_cap = max(1, min(int(target_civ.bloodline_cap), int(target_civ.race_tier)))
                    h.tier = min(h.tier, target_cap)
                    if op == "embrace":
                        h.max_age = max(h.max_age, 400)
                    receipts.append(
                        {
                            "ok": True,
                            "status": "HERO_TURNED",
                            "hero_id": hid,
                            "from_civ": old_cid,
                            "to_civ": new_cid,
                            "tier": h.tier,
                        }
                    )
                elif op == "rebel":
                    h.status = "rebel"
                    h.loyalty = 0
                    receipts.append({"ok": True, "status": "HERO_REBELLED", "hero_id": hid})
                else:
                    receipts.append({"ok": False, "status": "UNSUPPORTED_HERO_OP", "hero_id": hid, "op": op})

        return receipts

    # ------------------------------------------------------------------
    # Calamity, Epoch Lord & World Ender Boss Ops (Law 1 + Law 2 + P1-C)
    # ------------------------------------------------------------------
    @staticmethod
    def _is_calamity_tier_allowed(state: CivWorldState, tier: int, kind: str) -> bool:
        """Law 1: Strictly anchor calamity/boss tier to continent_top_tier & year."""
        phys = _get_physics(state)
        top_tier = CivLedger.continent_top_tier(state)
        epoch_min_y = int(phys.get("epoch_lord_min_year", 220))
        we_min_y = int(phys.get("world_ender_min_year", 420))
        apoc_min_y = int(phys.get("apocalypse_god_min_year", 700))

        if kind == "apocalypse_god" or tier >= 10:
            return top_tier >= 9 and state.year >= apoc_min_y
        if kind == "world_ender" or tier >= 8:
            return top_tier >= 7 and state.year >= we_min_y
        if kind == "epoch_lord" or tier >= 6:
            return top_tier >= 5 and state.year >= epoch_min_y
        return True

    @staticmethod
    def _instantiate_calamity(
        state: CivWorldState,
        template: dict[str, Any],
        default_kind: str,
    ) -> Calamity:
        base_id = str(template.get("id") or f"{default_kind}_boss")
        cid = f"{base_id}_y{state.year}"
        while cid in state.calamities:
            cid += "_x"
        kind = str(template.get("kind") or default_kind)
        max_hp = max(200, int(template.get("max_hp", 1000)))
        provs = [p for p in (template.get("spawn_provinces") or []) if p in state.provinces]
        if not provs and state.provinces:
            provs = [next(iter(state.provinces.keys()))]
        cal = Calamity(
            calamity_id=cid,
            name=str(template.get("name") or "灾厄异象"),
            kind=kind,
            tier=max(1, min(10, int(template.get("tier", 5)))),
            hp=max_hp,
            max_hp=max_hp,
            provinces=provs,
            spawn_year=state.year,
            status="active",
            desc=str(template.get("desc") or "灾厄降临艾瑟尔大陆！"),
            reward_relic=copy.deepcopy(template.get("reward_relic") or {}),
        )
        state.calamities[cid] = cal
        return cal

    @staticmethod
    def spawn_regional_calamity(
        state: CivWorldState,
        rng: random.Random,
        template: dict[str, Any] | None = None,
    ) -> Calamity | None:
        """Law 1: Spawn a Lv.3-5 regional calamity anchored to current continent_top_tier."""
        top_tier = CivLedger.continent_top_tier(state)
        pools = (state.config or {}).get("calamity_pools") or {}
        pool = list(pools.get("regional") or [])
        if template is None:
            if not pool:
                return None
            max_t = 5 if top_tier >= 4 else max(3, top_tier + 1)
            elig = [t for t in pool if int(t.get("tier", 4)) <= max_t] or pool
            used = {c.calamity_id.split("_y")[0] for c in state.calamities.values()}
            unused = [t for t in elig if str(t.get("id") or "") not in used]
            template = rng.choice(unused if unused else elig)
        return CivLedger._instantiate_calamity(state, template, "regional")

    @staticmethod
    def spawn_epoch_lord(
        state: CivWorldState,
        rng: random.Random,
        template: dict[str, Any] | None = None,
        *,
        force: bool = False,
    ) -> Calamity | None:
        """Law 1: Spawn a Lv.6-7 Epoch Lord (requires continent_top_tier >= 5 and year >= 220 unless force=True)."""
        if not force and not CivLedger._is_calamity_tier_allowed(state, 6, "epoch_lord"):
            return None
        pools = (state.config or {}).get("calamity_pools") or {}
        pool = list(pools.get("epoch_lord") or [])
        if template is None:
            if not pool:
                return None
            used = {c.calamity_id.split("_y")[0] for c in state.calamities.values()}
            unused = [t for t in pool if str(t.get("id") or "") not in used]
            template = rng.choice(unused if unused else pool)
        elif not force and not CivLedger._is_calamity_tier_allowed(
            state, int(template.get("tier", 6)), str(template.get("kind") or "epoch_lord")
        ):
            return None
        return CivLedger._instantiate_calamity(state, template, "epoch_lord")

    @staticmethod
    def spawn_world_ender(
        state: CivWorldState,
        rng: random.Random,
        template: dict[str, Any] | None = None,
        *,
        force: bool = False,
    ) -> Calamity | None:
        """Law 1: Spawn a Lv.8-9 World Ender (top_tier>=7 & year>=420) or Lv.10 Apocalypse God (top_tier>=9 & year>=700)."""
        pools = (state.config or {}).get("calamity_pools") or {}
        we_pool = list(pools.get("world_ender") or [])
        apoc_pool = list(pools.get("apocalypse_god") or [])
        legacy_pool = list((state.config or {}).get("world_enders") or [])

        if template is None:
            if force:
                candidates = we_pool + apoc_pool if (we_pool or apoc_pool) else legacy_pool
            else:
                used = {c.calamity_id.split("_y")[0] for c in state.calamities.values()}
                apoc_allowed = CivLedger._is_calamity_tier_allowed(state, 10, "apocalypse_god")
                we_allowed = CivLedger._is_calamity_tier_allowed(state, 8, "world_ender")
                unused_apoc = [t for t in apoc_pool if str(t.get("id") or "") not in used] if apoc_allowed else []
                if unused_apoc:
                    # In the Late Apocalypse Era (year>=700 & top_tier>=9), prioritize the unspawned Lv.10 Apocalypse God!
                    candidates = unused_apoc
                else:
                    candidates = []
                    if apoc_allowed:
                        candidates.extend(apoc_pool)
                    if we_allowed:
                        candidates.extend(we_pool)
                if not candidates and legacy_pool:
                    candidates = [
                        t
                        for t in legacy_pool
                        if CivLedger._is_calamity_tier_allowed(
                            state,
                            int(t.get("tier", 9)),
                            str(t.get("kind") or ("apocalypse_god" if int(t.get("tier", 9)) >= 10 else "world_ender")),
                        )
                    ]
            if not candidates:
                return None
            used = {c.calamity_id.split("_y")[0] for c in state.calamities.values()}
            unused = [t for t in candidates if str(t.get("id") or "") not in used]
            template = rng.choice(unused if unused else candidates)
        else:
            t_tier = int(template.get("tier", 9))
            t_kind = str(template.get("kind") or ("apocalypse_god" if t_tier >= 10 else "world_ender"))
            if not force and not CivLedger._is_calamity_tier_allowed(state, t_tier, t_kind):
                return None

        default_kind = "apocalypse_god" if int(template.get("tier", 9)) >= 10 else "world_ender"
        return CivLedger._instantiate_calamity(state, template, default_kind)

    @staticmethod
    def apply_calamity_ops(
        state: CivWorldState,
        ops: list[dict[str, Any]] | None,
        *,
        acting_civ_id: str | None = None,
        consented_civs: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        receipts: list[dict[str, Any]] = []
        if not isinstance(ops, list) or not ops:
            return receipts

        consented = set(consented_civs or set())
        if acting_civ_id:
            consented.add(acting_civ_id)

        for idx, raw in enumerate(ops):
            if not isinstance(raw, dict):
                continue
            op = str(raw.get("op") or "damage").strip().lower()
            if op == "spawn_regional":
                req_tier = _safe_int(raw.get("tier", 4), 4)
                top_tier = CivLedger.continent_top_tier(state)
                if req_tier >= 6 and top_tier <= 4:
                    receipts.append(
                        {
                            "ok": False,
                            "status": "CALAMITY_TIER_LOCKED",
                            "requested_tier": req_tier,
                            "continent_top_tier": top_tier,
                            "detail": (
                                f"天灾阶位动态铁律：当前大陆最高阶位仅 Lv.{top_tier}（第1期低阶时代），"
                                f"严禁刷出 Lv.{req_tier} 高阶灾厄/Boss（仅允许 Lv.3–5 区域天灾）！"
                            ),
                        }
                    )
                    continue
                cid = str(raw.get("calamity_id") or f"reg_y{state.year}_{len(state.calamities) + 1 + idx}").strip()
                raw_provs = raw.get("provinces")
                if not isinstance(raw_provs, list):
                    raw_provs = [raw_provs] if isinstance(raw_provs, str) else []
                provs = [str(p) for p in raw_provs if str(p) in state.provinces]
                # P2 polish: Deduplicate same-province active regional calamities
                if provs:
                    dup_cal = None
                    dup_provs: list[str] = []
                    for existing_cal in state.active_regional_calamities():
                        ov = [p for p in provs if p in (existing_cal.provinces or [])]
                        if ov:
                            dup_cal = existing_cal
                            dup_provs = ov
                            break
                    if dup_cal is not None:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "REGIONAL_CALAMITY_ALREADY_ACTIVE",
                                "provinces": dup_provs,
                                "existing_calamity_id": dup_cal.calamity_id,
                                "existing_name": dup_cal.name,
                                "detail": (
                                    f"行省 {dup_provs} 已存在活跃区域天灾「{dup_cal.name}」({dup_cal.calamity_id})，"
                                    "严禁在同行省换皮重复刷灾！请改用 damage 推进或清剿现有天灾。"
                                ),
                            }
                        )
                        continue
                max_hp = max(100, min(1400, _safe_int(raw.get("max_hp", 800), 800)))
                clamped_tier = max(3, min(5, req_tier))
                cal = Calamity(
                    calamity_id=cid,
                    name=str(raw.get("name") or "魔潮异象"),
                    kind="regional",
                    tier=clamped_tier,
                    hp=max_hp,
                    max_hp=max_hp,
                    provinces=provs,
                    spawn_year=state.year,
                    status="active",
                    desc=str(raw.get("desc") or ""),
                )
                state.calamities[cid] = cal
                receipts.append(
                    {
                        "ok": True,
                        "status": "REGIONAL_CALAMITY_SPAWNED",
                        "calamity_id": cid,
                        "name": cal.name,
                        "tier": cal.tier,
                    }
                )
                continue

            cid = str(raw.get("calamity_id") or "").strip()
            cal = state.calamities.get(cid)
            if cal is None and cid == "":
                active_any = (
                    state.active_world_enders()
                    or state.active_epoch_lords()
                    or state.active_regional_calamities()
                )
                if active_any:
                    cal = active_any[0]
                    cid = cal.calamity_id
            if cal is None:
                receipts.append({"ok": False, "status": "CALAMITY_NOT_FOUND", "calamity_id": cid})
                continue
            if cal.status != "active":
                receipts.append({"ok": False, "status": "CALAMITY_NOT_ACTIVE", "calamity_id": cid})
                continue

            if op == "damage":
                # P1-3: Support contributors_split (dict or list), auto-split conclave coalition damage,
                # and block solo descents from settling damage/kills on behalf of non-participating allies.
                split_map: dict[str, int] = {}
                raw_split = raw.get("contributors_split")
                if isinstance(raw_split, dict):
                    for k_tok, v_dmg in raw_split.items():
                        rc = state.resolve_civ_id(str(k_tok))
                        dv = max(0, _safe_int(v_dmg, 0))
                        if rc and dv > 0:
                            split_map[rc] = split_map.get(rc, 0) + dv
                elif isinstance(raw_split, list):
                    for item in raw_split:
                        if not isinstance(item, dict):
                            continue
                        rc = state.resolve_civ_id(str(item.get("civ_id") or item.get("attacker") or ""))
                        dv = max(0, _safe_int(item.get("damage", item.get("amount", 0)), 0))
                        if rc and dv > 0:
                            split_map[rc] = split_map.get(rc, 0) + dv

                dmg = max(0, _safe_int(raw.get("damage", raw.get("amount", 0)), 0))
                attacker = state.resolve_civ_id(str(raw.get("civ_id") or raw.get("attacker") or "")) or ""

                if split_map:
                    split_sum = sum(split_map.values())
                    if dmg > 0 and split_sum > 0 and split_sum != dmg and split_sum <= 100 and dmg > 100:
                        scaled: dict[str, int] = {}
                        rem = dmg
                        keys = list(split_map.keys())
                        for k_idx, k_cid in enumerate(keys):
                            val = rem if k_idx == len(keys) - 1 else int(round(dmg * split_map[k_cid] / split_sum))
                            scaled[k_cid] = max(0, val)
                            rem -= scaled[k_cid]
                        split_map = scaled
                    else:
                        dmg = split_sum
                elif attacker:
                    if dmg > 0:
                        split_map[attacker] = dmg
                elif acting_civ_id and dmg > 0:
                    attacker = acting_civ_id
                    split_map[acting_civ_id] = dmg
                elif consented and dmg > 0:
                    active_consented = sorted(
                        c
                        for c in consented
                        if c in state.civilizations and state.civilizations[c].status != "extinct"
                    )
                    if active_consented:
                        base_share = dmg // len(active_consented)
                        rem = dmg - base_share * len(active_consented)
                        for idx_c, c_cid in enumerate(active_consented):
                            split_map[c_cid] = base_share + (1 if idx_c < rem else 0)

                # Solo turn guard: forbid settling coalition damage/kills for unconsented player civs
                if acting_civ_id and split_map:
                    unauth_attackers = [
                        c
                        for c in split_map
                        if c != acting_civ_id
                        and c not in consented
                        and c in state.civilizations
                        and state.civilizations[c].is_player
                        and state.civilizations[c].status != "extinct"
                    ]
                    if unauth_attackers:
                        receipts.append(
                            {
                                "ok": False,
                                "status": "UNAUTHORIZED_COALITION_DAMAGE",
                                "calamity_id": cid,
                                "unauthorized": unauth_attackers,
                                "detail": (
                                    f"单人降临回合({acting_civ_id})禁止替未参战的他国联军({unauth_attackers})代结算伤害或击杀！"
                                    "请仅结算本族战果，联军总攻请在星界议会统一结算。"
                                ),
                            }
                        )
                        continue

                # Law 2: Cross-tier combat physical gap suppression & military backlash!
                tier_gap_suppressed = False
                backlash_civs: dict[str, int] = {}
                clamped_split: dict[str, int] = {}
                for c_cid, raw_c_dmg in split_map.items():
                    atk_tier = CivLedger.civ_max_combat_tier(state, c_cid)
                    gap = int(cal.tier) - atk_tier
                    eff_dmg = int(raw_c_dmg)
                    if gap >= 3:
                        cap_d = max(40, int(cal.max_hp * 0.04))
                        if eff_dmg > cap_d:
                            eff_dmg = cap_d
                            tier_gap_suppressed = True
                        atk_civ = state.civilizations.get(c_cid)
                        if atk_civ and atk_civ.status != "extinct":
                            mil_loss = max(30, int(atk_civ.military_power * 0.12))
                            atk_civ.military_power = max(0, atk_civ.military_power - mil_loss)
                            backlash_civs[c_cid] = mil_loss
                    elif gap == 2:
                        cap_d = max(80, int(cal.max_hp * 0.14))
                        if eff_dmg > cap_d:
                            eff_dmg = cap_d
                            tier_gap_suppressed = True
                    clamped_split[c_cid] = eff_dmg

                if clamped_split:
                    split_map = clamped_split
                    dmg = sum(clamped_split.values())

                cal.hp = max(0, cal.hp - dmg)
                for c_cid, c_dmg in split_map.items():
                    if c_dmg > 0:
                        cal.contributors[c_cid] = int(cal.contributors.get(c_cid, 0)) + int(c_dmg)

                if cal.hp <= 0:
                    cal.hp = 0
                    cal.status = "slain"
                    cal.end_year = state.year
                    reward_id = ""
                    winner_cid = ""
                    ranked = sorted(
                        cal.contributors.items(),
                        key=lambda kv: (-kv[1], kv[0]),
                    )
                    participants = [
                        cand_cid
                        for cand_cid, dval in ranked
                        if dval > 0 and cand_cid in state.civilizations
                    ]
                    for cand_cid, _ in ranked:
                        if cand_cid in state.civilizations and state.civilizations[cand_cid].status != "extinct":
                            winner_cid = cand_cid
                            break
                    if not winner_cid and attacker in state.civilizations:
                        winner_cid = attacker
                    if winner_cid and winner_cid not in participants:
                        participants.insert(0, winner_cid)

                    if cal.reward_relic:
                        base_rid = str(cal.reward_relic.get("id") or f"relic_{cal.calamity_id}")
                        reward_id = base_rid if base_rid not in state.relics else f"{base_rid}_y{state.year}"
                        is_shard = bool(
                            cal.reward_relic.get(
                                "is_divinity_shard", cal.kind in ("world_ender", "apocalypse_god")
                            )
                        )
                        spawn_rec = CivLedger.apply_relic_ops(
                            state,
                            [
                                {
                                    "op": "spawn_reward",
                                    "relic_id": reward_id,
                                    "name": cal.reward_relic.get("name") or f"{cal.name}秘宝",
                                    "tier": cal.reward_relic.get("tier", 10 if is_shard else 7),
                                    "owner_civ_id": winner_cid,
                                    "province_id": (
                                        state.civilizations[winner_cid].capital_province
                                        if winner_cid in state.civilizations
                                        else (cal.provinces[0] if cal.provinces else "")
                                    ),
                                    "power_desc": cal.reward_relic.get("power_desc") or "讨伐重大灾厄所得秘宝",
                                    "is_divinity_shard": is_shard,
                                }
                            ],
                        )
                        if not spawn_rec or not spawn_rec[0].get("ok"):
                            reward_id = ""

                    receipts.append(
                        {
                            "ok": True,
                            "status": "BOSS_SLAIN",
                            "calamity_id": cid,
                            "calamity_kind": cal.kind,
                            "calamity_tier": cal.tier,
                            "name": cal.name,
                            "damage": dmg,
                            "winner_civ_id": winner_cid,
                            "participants": participants,
                            "contributors": dict(cal.contributors),
                            "reward_relic_id": reward_id,
                            "tier_gap_suppressed": tier_gap_suppressed,
                            "backlash_civs": backlash_civs,
                        }
                    )
                else:
                    receipts.append(
                        {
                            "ok": True,
                            "status": "CALAMITY_DAMAGED",
                            "calamity_id": cid,
                            "calamity_kind": cal.kind,
                            "calamity_tier": cal.tier,
                            "name": cal.name,
                            "damage": dmg,
                            "contributors_added": dict(split_map),
                            "hp_remaining": cal.hp,
                            "max_hp": cal.max_hp,
                            "tier_gap_suppressed": tier_gap_suppressed,
                            "backlash_civs": backlash_civs,
                        }
                    )
            elif op == "devour_province":
                pid = str(raw.get("province_id") or "").strip()
                if pid in state.provinces:
                    prov = state.provinces[pid]
                    prov.scorched = True
                    if prov.owner_civ_id:
                        # Bug #3: Protect owned provinces from zeroing on devour (hard floor MIN_DEVOUR_PROVINCE_POP)
                        loss = min(int(prov.population * 0.45), max(0, prov.population - MIN_DEVOUR_PROVINCE_POP))
                        prov.population = max(MIN_DEVOUR_PROVINCE_POP, prov.population - loss)
                    else:
                        loss = min(prov.population, max(2000, int(prov.population * 0.45)))
                        prov.population = max(0, prov.population - loss)
                    if pid not in cal.provinces:
                        cal.provinces.append(pid)
                    if prov.owner_civ_id in state.civilizations:
                        CivLedger.sync_civ_populations(state, {prov.owner_civ_id})
                    receipts.append(
                        {"ok": True, "status": "PROVINCE_DEVOURED", "calamity_id": cid, "province_id": pid, "loss": loss}
                    )
                else:
                    receipts.append({"ok": False, "status": "UNKNOWN_PROVINCE", "calamity_id": cid})
            elif op == "end":
                cal.status = "ended"
                cal.end_year = state.year
                receipts.append({"ok": True, "status": "CALAMITY_ENDED", "calamity_id": cid})
            else:
                receipts.append({"ok": False, "status": "UNSUPPORTED_CALAMITY_OP", "calamity_id": cid, "op": op})

        return receipts

    # ------------------------------------------------------------------
    # Extinction Auto-Detection & Confiscation
    # ------------------------------------------------------------------
    @staticmethod
    def check_extinctions(
        state: CivWorldState,
        *,
        last_conquerors: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        """Bug #4/#7/#10: Strictly mark EXTINCT ONLY when len(owned_provs) == 0; self-heal dirty low pop
        on owned provinces, liberate vassals of extinct overlords, and enforce capital invariants."""
        conquerors = last_conquerors or {}
        extinctions: list[dict[str, Any]] = []

        for cid, civ in sorted(state.civilizations.items()):
            if civ.status == "extinct":
                continue
            owned_provs = state.civ_provinces(cid)
            if len(owned_provs) > 0:
                healed = False
                for p in owned_provs:
                    if int(p.population) < MIN_DEVOUR_PROVINCE_POP:
                        p.population = max(int(p.population), MIN_OWNED_PROVINCE_POP)
                        healed = True
                if healed or int(civ.population) <= 0 or int(civ.population) != sum(int(p.population) for p in owned_provs):
                    CivLedger.sync_civ_populations(state, {cid})
                continue

            reason = "失去全部行省"
            conqueror = str(conquerors.get(cid) or "").strip()
            if conqueror not in state.civilizations or state.civilizations[conqueror].status == "extinct" or conqueror == cid:
                conqueror = ""

            civ.status = "extinct"
            civ.population = 0
            civ.military_power = 0
            civ.overlord = ""
            civ.extinct_year = state.year
            civ.extinct_by = conqueror
            civ.rebirth_sanctuary_until = -1

            # Bug #7: Liberate all surviving vassals of this newly extinct overlord!
            for other_cid, other_civ in sorted(state.civilizations.items()):
                if other_cid == cid or other_civ.status == "extinct":
                    continue
                if other_civ.overlord == cid:
                    other_civ.overlord = ""
                    if other_civ.status == "vassal":
                        other_civ.status = "active"
                    other_civ.append_evolution_log(
                        state.year,
                        "independence",
                        f"宗主覆灭，重获独立（脱离{civ.name}）",
                        f"原宗主{civ.name}已于圣历 {state.year} 年灭族，{other_civ.name}解除附庸关系重获独立。",
                    )

            # Confiscate or scatter all relics owned by the extinct civ (Law 5: respect sealed divinity shards)
            transferred_relics: list[str] = []
            conq_tier = CivLedger.civ_max_combat_tier(state, conqueror) if conqueror else 1
            for r in state.civ_relics(cid):
                if r.is_divinity_shard and r.sealed and (not conqueror or not r.is_unlockable(state.year, conq_tier)):
                    r.owner_civ_id = ""
                    r.province_id = civ.capital_province or r.province_id
                    r.history.append(f"圣历{state.year}年{civ.name}灭族，太古封印神格碎片沉寂于原首都废墟")
                elif conqueror:
                    if r.is_divinity_shard and r.sealed:
                        r.sealed = False
                    r.owner_civ_id = conqueror
                    r.province_id = state.civilizations[conqueror].capital_province or r.province_id
                    r.history.append(
                        f"圣历{state.year}年{civ.name}灭族，圣物由征服者{state.civilizations[conqueror].name}缴获"
                    )
                else:
                    r.owner_civ_id = ""
                    r.province_id = civ.capital_province or r.province_id
                    r.history.append(f"圣历{state.year}年{civ.name}灭族，圣物散落原首都废墟")
                transferred_relics.append(r.relic_id)

            # End active treaties involving this civ & ensure vassal cleanup
            for tr in state.treaties.values():
                if tr.status == "active" and cid in tr.parties:
                    tr.status = "expired"
                    if tr.kind == "vassal" and len(tr.parties) >= 2 and tr.parties[1] != cid:
                        CivLedger._release_vassal_if_no_active_treaty(state, tr.parties[1])

            # Mark civ's Saintess as fallen
            fallen_saintess_id = ""
            if civ.is_player and civ.saintess_id in state.saintesses:
                s = state.saintesses[civ.saintess_id]
                s.state = "fallen"
                s.lifespan_remaining = 0.0
                fallen_saintess_id = s.saintess_id

            # Any alive heroes become dead/scattered
            for h in state.civ_heroes(cid, alive_only=True):
                h.status = "dead"
                h.death_year = state.year

            conq_name = state.civilizations[conqueror].name if conqueror else "天灾与历史洪流"
            phys_ext = _get_physics(state)
            max_rb = max(0, int(phys_ext.get("max_saintess_rebirths", 2)))
            rb_cd = max(10, int(phys_ext.get("remnant_rebirth_cooldown_years", 50)))
            rem_rb = max(0, max_rb - int(civ.rebirth_count)) if civ.is_player else 0
            if civ.is_player:
                if rem_rb > 0:
                    spark_note = f"（神性冷烬潜入流亡残党，{rb_cd} 年后有望涅槃复国，剩余涅槃 {rem_rb}/{max_rb} 次）"
                else:
                    spark_note = f"（已耗尽全部 {max_rb} 次涅槃，神性火种彻底熄灭、永久退场！）"
                civ.append_evolution_log(
                    state.year,
                    "extinction",
                    f"国灭火冷（亡于{conq_name}）",
                    f"失去全部行省覆灭。{spark_note}",
                )
            else:
                spark_note = ""
            extinctions.append(
                {
                    "event": "CIV_EXTINCTION",
                    "civ_id": cid,
                    "civ_name": civ.name,
                    "race_name": civ.race_name,
                    "is_player": civ.is_player,
                    "saintess_id": fallen_saintess_id,
                    "reason": reason,
                    "conqueror_civ_id": conqueror,
                    "conqueror_name": conq_name,
                    "transferred_relics": transferred_relics,
                    "rebirth_count": int(civ.rebirth_count),
                    "remaining_rebirths": rem_rb,
                    "permanent_elimination": bool(civ.is_player and rem_rb <= 0),
                    "year": state.year,
                    "headline": (
                        f"【灭族抹杀】圣历 {state.year} 年，{civ.name}（{civ.race_name}）因{reason}彻底覆灭于{conq_name}之手！{spark_note}"
                    ),
                }
            )

        # Bug #10: Always enforce global capital uniqueness after extinction processing
        CivLedger.enforce_capital_invariants(state)
        return extinctions

    # ------------------------------------------------------------------
    # Law 13: Remnant Torch Rebirth (50y Dormancy -> Exile Uprising, Max 2 Rebirths)
    # ------------------------------------------------------------------
    @staticmethod
    def process_remnant_rebirths(
        state: CivWorldState,
        rng: random.Random,
    ) -> list[dict[str, Any]]:
        """50 years after a player Saintess civilization falls, its dormant spark ignites a
        1-province remnant uprising (up to ``max_saintess_rebirths`` = 2 times per millennium).

        Strictly obeys Law 3 ecology, never eliminates a 1-province living civ or violates another
        civ's active 20-year sanctuary, preserves earned bloodline_cap, and grants 20y sanctuary."""
        phys = _get_physics(state)
        cooldown = max(10, int(phys.get("remnant_rebirth_cooldown_years", 50)))
        max_rebirths = max(0, int(phys.get("max_saintess_rebirths", 2)))
        sanctuary_years = max(0, int(phys.get("rebirth_sanctuary_years", 20)))
        if max_rebirths <= 0:
            return []

        rebirths: list[dict[str, Any]] = []
        s_cfg_map = (state.config or {}).get("saintesses") or {}
        cur_heg_cid = str(((state.custom_data or {}).get("_current_hegemon") or {}).get("civ_id") or "")

        _REBEL_HERO_NAMES = [
            ("烬誓", "护火大统领"),
            ("星岚", "复国先锋元帅"),
            ("霜戟", "流亡军团统帅"),
            ("赤霄", "破暗复仇执政"),
            ("沉渊", "残焰护国军师"),
            ("苍羽", "遗民光复战将"),
            ("凛歌", "血盟复国大将"),
            ("曦刃", "燃烬圣卫统领"),
            ("玄澜", "不灭火种骑士"),
        ]

        for cid, civ in sorted(state.civilizations.items()):
            if not civ.is_player or civ.status != "extinct":
                continue
            if civ.extinct_year is None:
                continue
            if int(civ.rebirth_count) >= max_rebirths:
                continue
            if int(state.year) < int(civ.extinct_year) + cooldown:
                continue
            s = state.saintesses.get(civ.saintess_id)
            if s is None:
                continue

            # Determine ecologically legal target liberation province without eliminating any 1-prov civ!
            orig_cap = str((s_cfg_map.get(civ.saintess_id) or {}).get("capital_province") or "")
            homeland_pids = [pid for pid in (orig_cap, civ.capital_province) if pid and pid in state.provinces]
            homeland_nbs: set[str] = set()
            for hpid in homeland_pids:
                hp = state.provinces.get(hpid)
                if hp:
                    homeland_nbs.update(hp.neighbors)

            def _is_legal_prov(p: Any) -> bool:
                return CivLedger.check_terrain_physiology(state, civ, p) is None

            def _can_liberate_from(owner_cid: str) -> bool:
                if not owner_cid:
                    return True
                oc = state.civilizations.get(owner_cid)
                if oc is None or oc.status == "extinct":
                    return True
                if int(getattr(oc, "rebirth_sanctuary_until", -1)) > int(state.year):
                    return False
                return len(state.civ_provinces(owner_cid)) >= 2

            target_prov = None
            uprising_mode = "unclaimed_frontier"

            # Priority 1: Unowned ecologically legal province (prefer homeland & neighbors)
            unowned_legal = [p for p in state.provinces.values() if not p.owner_civ_id and _is_legal_prov(p)]
            if unowned_legal:
                unowned_legal.sort(
                    key=lambda p: (
                        0 if p.province_id in homeland_pids else (1 if p.province_id in homeland_nbs else 2),
                        -int(p.population),
                        p.province_id,
                    )
                )
                target_prov = unowned_legal[0]
                uprising_mode = "unclaimed_homeland" if target_prov.province_id in homeland_pids else "unclaimed_frontier"

            # Priority 2: Ancestral homeland capital uprising (only if occupier has >= 2 provinces & no sanctuary)
            if target_prov is None:
                for hpid in homeland_pids:
                    hp = state.provinces[hpid]
                    if _is_legal_prov(hp) and _can_liberate_from(hp.owner_civ_id):
                        target_prov = hp
                        uprising_mode = "ancestral_capital_uprising"
                        break

            # Priority 3: Peripheral non-capital province of an overextended/nemesis/hegemon empire (>=4 provs, fallback >=2)
            if target_prov is None:
                for min_owner_provs in (4, 2):
                    cands: list[tuple[int, int, int, str, Any]] = []
                    for p in state.provinces.values():
                        if not p.owner_civ_id or not _is_legal_prov(p) or not _can_liberate_from(p.owner_civ_id):
                            continue
                        oc_provs = len(state.civ_provinces(p.owner_civ_id))
                        if oc_provs < min_owner_provs:
                            continue
                        # Prefer non-capital, nemesis (extinct_by), hegemon, homeland neighbor, largest empire
                        prio_nemesis = 0 if p.owner_civ_id == civ.extinct_by else (1 if p.owner_civ_id == cur_heg_cid else 2)
                        prio_noncap = 0 if not p.is_capital else 1
                        prio_near = 0 if p.province_id in homeland_nbs else 1
                        cands.append((prio_noncap, prio_nemesis, prio_near, -oc_provs, p))
                    if cands:
                        cands.sort(key=lambda x: (x[0], x[1], x[2], x[3], x[4].province_id))
                        target_prov = cands[0][4]
                        uprising_mode = "empire_frontier_uprising"
                        break

            if target_prov is None:
                # Ultra-rare case: every legal province belongs to a 1-province civ; retry next decade
                continue

            prev_owner = target_prov.owner_civ_id
            prev_owner_name = (
                state.civilizations[prev_owner].name
                if prev_owner and prev_owner in state.civilizations
                else "无主荒原"
            )
            nemesis_name = (
                state.civilizations[civ.extinct_by].name
                if civ.extinct_by and civ.extinct_by in state.civilizations
                else "宿敌列强"
            )
            old_extinct_year = int(civ.extinct_year)
            old_tier = int(s.tier)

            # Transfer liberation province & enforce capital/relic invariants cleanly
            target_prov.owner_civ_id = cid
            target_prov.is_capital = True
            target_prov.scorched = False
            target_prov.population = max(18000, int(target_prov.population))

            # Restore Civilization with balanced underdog comeback stats & earned bloodline_cap preserved!
            living_players = [
                c for c in state.civilizations.values() if c.is_player and c.status != "extinct" and c.civ_id != cid
            ]
            avg_mil = (
                int(sum(int(c.military_power) for c in living_players) / len(living_players))
                if living_players
                else 800
            )
            eff_c = civ.effective_race_ceiling(state.year)
            civ.status = "active"
            civ.overlord = ""
            civ.extinct_year = None
            civ.capital_province = target_prov.province_id
            civ.rebirth_count = int(civ.rebirth_count) + 1
            civ.rebirth_sanctuary_until = int(state.year) + sanctuary_years
            civ.prosperity_state = "revival"
            civ.current_dynasty = f"{civ.race_name}复国残党·第{civ.rebirth_count}涅槃朝"
            civ.mortal_ruler = "护火大统领"
            civ.race_tier = max(1, min(int(civ.bloodline_cap), eff_c, max(1, int(civ.race_tier))))
            if civ.race_tier >= max(2, int(civ.bloodline_cap) - 1):
                civ.bloodline_evolution_progress = max(int(civ.bloodline_evolution_progress), 60)
            civ.military_power = max(550, int(avg_mil * 0.72))
            civ.mana_crystals = max(480, int(civ.mana_crystals))
            civ.faith = max(380, int(civ.faith))

            # Restore Saintess with 120y lifespan, immediate awake status, bounded tier (never free Lv.9/10)
            top_tier = CivLedger.continent_top_tier(state)
            max_s = min(8, min(int(civ.bloodline_cap) + 1, eff_c + 2))
            base_reborn_t = max(2, old_tier - 1, top_tier - 2)
            reborn_tier = min(8, max(int(civ.race_tier), min(max_s, base_reborn_t)))
            s.tier = max(1, reborn_tier)
            s.lifespan_remaining = 120.0
            s.age = 18.0
            s.state = "awake"
            s.last_wake_year = int(state.year)
            s.next_wake_year = int(state.year)
            s.rebirth_count = civ.rebirth_count
            s.append_memory(
                f"[圣历{state.year}年·火种涅槃第{civ.rebirth_count}/{max_rebirths}次] "
                f"昔年（圣历{old_extinct_year}年）亡国于{nemesis_name}，遗民残党携冷烬潜伏五十载，"
                f"今在「{target_prov.name}」揭竿复国、重燃圣焰（享{sanctuary_years}年护火期至圣历{civ.rebirth_sanctuary_until}年）！"
            )

            # Spawn 1 loyal Chinese-named Liberation Hero adhering strictly to Law 7
            existing_names = {h.name for h in state.heroes.values()}
            min_ra, max_ra, min_ma, max_ma = CivLedger.hero_lifespan_bounds(civ)
            h_name, h_title = _REBEL_HERO_NAMES[(civ.rebirth_count + len(state.heroes)) % len(_REBEL_HERO_NAMES)]
            if h_name in existing_names:
                h_name = f"{civ.race_name[:2]}{h_name}"
            h_age = max(min_ra, min(max_ra, int((min_ra + max_ra) / 2)))
            h_max_age = max(h_age + 25, min(max_ma, int((min_ma + max_ma) / 2)))
            hid = f"hero_rebirth_{cid}_y{state.year}"
            while hid in state.heroes:
                hid += "_x"
            h_tier = max(1, min(int(civ.bloodline_cap), int(civ.race_tier)))
            state.heroes[hid] = Hero(
                hero_id=hid,
                civ_id=cid,
                name=h_name,
                title=h_title,
                tier=h_tier,
                age=h_age,
                max_age=h_max_age,
                loyalty=100,
                status="alive",
                born_year=state.year - h_age,
                bio=f"携{civ.name}神性冷烬潜伏五十载，于圣历{state.year}年在{target_prov.name}点燃复国烽火的护火统帅。",
            )

            # Sync populations & enforce capital/relic invariants across both reborn civ and prev_owner
            affected = {cid}
            if prev_owner and prev_owner in state.civilizations:
                affected.add(prev_owner)
            CivLedger.sync_civ_populations(state, affected)
            CivLedger.enforce_capital_invariants(state)

            # Automatically declare liberation war against the occupier of the liberated province (if active)
            if prev_owner and prev_owner in state.civilizations and state.civilizations[prev_owner].status != "extinct":
                CivLedger.apply_diplomacy_ops(
                    state,
                    [
                        {
                            "op": "declare_war",
                            "kind": "war",
                            "parties": [cid, prev_owner],
                            "terms": f"圣历{state.year}年{civ.name}残党于「{target_prov.name}」涅槃复国，向占领者{prev_owner_name}发起光复之战！",
                            "is_public": True,
                        }
                    ],
                    enforce_consent=False,
                )

            rem_left = max(0, max_rebirths - civ.rebirth_count)
            civ.append_evolution_log(
                state.year,
                "rebirth",
                f"五十载残党涅槃复国（第{civ.rebirth_count}/{max_rebirths}次）· 光复「{target_prov.name}」",
                (
                    f"自圣历{old_extinct_year}年亡国潜伏五十载后，圣女{s.name}（Lv.{s.tier}）携120年新寿元于「{target_prov.name}」"
                    f"（原属{prev_owner_name}）重燃火种，获{sanctuary_years}年护火期，剩余涅槃 {rem_left} 次。"
                ),
            )

            hl = (
                f"【火种涅槃·残党复国】圣历 {state.year} 年，亡国五十载的{civ.name}（{s.name}）在「{target_prov.name}」"
                f"掀翻{prev_owner_name}统治重燃神性火种（第 {civ.rebirth_count}/{max_rebirths} 次涅槃，Lv.{s.tier}，享 {sanctuary_years} 年护火期）！"
            )
            rebirths.append(
                {
                    "event": "CIV_REBIRTH",
                    "civ_id": cid,
                    "civ_name": civ.name,
                    "race_name": civ.race_name,
                    "saintess_id": s.saintess_id,
                    "saintess_name": s.name,
                    "province_id": target_prov.province_id,
                    "province_name": target_prov.name,
                    "prev_owner_civ_id": prev_owner,
                    "prev_owner_name": prev_owner_name,
                    "uprising_mode": uprising_mode,
                    "rebirth_count": civ.rebirth_count,
                    "max_rebirths": max_rebirths,
                    "remaining_rebirths": rem_left,
                    "tier_after": s.tier,
                    "sanctuary_until": civ.rebirth_sanctuary_until,
                    "extinct_year_was": old_extinct_year,
                    "nemesis_civ_id": civ.extinct_by,
                    "hero_id": hid,
                    "hero_name": h_name,
                    "year": state.year,
                    "headline": hl,
                }
            )

        return rebirths

    # ------------------------------------------------------------------
    # Era Hegemon Dynamic Tracking & Shift Detection
    # ------------------------------------------------------------------
    @staticmethod
    def compute_hegemony_scores(state: CivWorldState) -> list[dict[str, Any]]:
        """Compute composite continental hegemony score for all living Saintess civilizations."""
        prosperity_mod = {
            "golden_age": 280,
            "revival": 160,
            "rising": 60,
            "stagnant": -90,
            "turmoil": -260,
            "decline": -360,
        }
        rows: list[dict[str, Any]] = []
        for cid, civ in state.civilizations.items():
            if not civ.is_player or civ.status == "extinct":
                continue
            s = state.saintess_by_civ(cid)
            s_tier = int(s.tier) if s and s.is_alive() else 0
            provs = len(state.civ_provinces(cid))
            relics = len(state.civ_relics(cid))
            p_mod = prosperity_mod.get(civ.prosperity_state, 0)
            score = (
                provs * 260
                + int(civ.race_tier) * 320
                + int(civ.bloodline_cap) * 110
                + s_tier * 280
                + relics * 420
                + int(civ.military_power * 0.75)
                + int(civ.population / 220)
                + int(civ.faith * 0.22)
                + p_mod
            )
            rows.append(
                {
                    "civ_id": cid,
                    "civ_name": civ.name,
                    "race_name": civ.race_name,
                    "saintess_id": s.saintess_id if s else "",
                    "saintess_name": s.name if s else "",
                    "saintess_tier": s_tier,
                    "race_tier": int(civ.race_tier),
                    "bloodline_cap": int(civ.bloodline_cap),
                    "era_stage": civ.current_era_stage(),
                    "prosperity_state": civ.prosperity_state,
                    "provinces": provs,
                    "relics": relics,
                    "military_power": int(civ.military_power),
                    "population": int(civ.population),
                    "score": int(score),
                }
            )
        rows.sort(
            key=lambda r: (
                -r["score"],
                -r["provinces"],
                -r["saintess_tier"],
                r["civ_id"],
            )
        )
        return rows

    @staticmethod
    def update_hegemon(state: CivWorldState) -> dict[str, Any] | None:
        """Update continental Hegemon ledger and return a HEGEMON_SHIFT payload when leadership changes."""
        ranked = CivLedger.compute_hegemony_scores(state)
        if not ranked:
            return None
        top = ranked[0]
        prev = state.custom_data.get("_current_hegemon")
        history = state.custom_data.setdefault("_hegemon_history", [])

        prev_cid = str(prev.get("civ_id") or "") if isinstance(prev, dict) else ""
        if prev_cid == top["civ_id"]:
            since_yr = int(prev.get("since_year", state.year))
            cur_info = {
                **top,
                "since_year": since_yr,
                "reign_years": max(0, int(state.year) - since_yr),
                "year": int(state.year),
            }
            state.custom_data["_current_hegemon"] = cur_info
            return None

        # Law 10: 12% Hegemon Defense Hysteresis Band (anti-ping-pong)!
        # Challenger must beat healthy incumbent by >= 12% unless incumbent is in decline/turmoil, extinct, or lost provinces.
        if prev_cid and isinstance(prev, dict):
            inc_row = next((r for r in ranked if r["civ_id"] == prev_cid), None)
            inc_civ = state.civilizations.get(prev_cid)
            if (
                inc_row is not None
                and inc_civ is not None
                and inc_civ.status != "extinct"
                and inc_civ.prosperity_state not in ("decline", "turmoil")
            ):
                prev_provs = int(prev.get("provinces", inc_row["provinces"]))
                lost_provs = int(inc_row["provinces"]) < prev_provs
                margin = float(_get_physics(state).get("hegemon_defense_margin", 1.12))
                if (not lost_provs) and float(top["score"]) < float(inc_row["score"]) * margin:
                    since_yr = int(prev.get("since_year", state.year))
                    cur_info = {
                        **inc_row,
                        "since_year": since_yr,
                        "reign_years": max(0, int(state.year) - since_yr),
                        "year": int(state.year),
                    }
                    state.custom_data["_current_hegemon"] = cur_info
                    return None

        # Hegemon newly crowned or shifted!
        cur_info = {
            **top,
            "since_year": int(state.year),
            "reign_years": 0,
            "year": int(state.year),
        }
        state.custom_data["_current_hegemon"] = cur_info

        # Close previous reign record in history
        if isinstance(history, list) and history and not history[-1].get("end_year"):
            history[-1]["end_year"] = int(state.year)

        rec_entry = {
            "year": int(state.year),
            "end_year": None,
            "civ_id": top["civ_id"],
            "civ_name": top["civ_name"],
            "race_name": top["race_name"],
            "saintess_id": top["saintess_id"],
            "saintess_name": top["saintess_name"],
            "era_stage": top["era_stage"],
            "score": top["score"],
            "from_civ_id": prev_cid,
            "from_civ_name": str(prev.get("civ_name") or "") if isinstance(prev, dict) else "",
        }
        if isinstance(history, list):
            history.append(rec_entry)

        new_civ = state.civilizations.get(top["civ_id"])
        if prev_cid and isinstance(prev, dict):
            old_name = str(prev.get("civ_name") or prev_cid)
            headline = (
                f"【霸主更迭】圣历 {state.year} 年，{top['civ_name']}（{top['saintess_name']}·{top['era_stage']}）"
                f"力压旧霸主{old_name}，登顶艾瑟尔当世大陆霸主（霸权分 {top['score']}）！"
            )
            if new_civ is not None:
                new_civ.append_evolution_log(
                    state.year,
                    "hegemon_crown",
                    f"登顶大陆霸主（取代{old_name}）",
                    f"以 {top['provinces']} 省、族阶 Lv.{top['race_tier']}、圣物 {top['relics']} 件问鼎当世霸权。",
                )
            old_civ = state.civilizations.get(prev_cid)
            if old_civ is not None and old_civ.status != "extinct":
                old_civ.append_evolution_log(
                    state.year,
                    "hegemon_lost",
                    f"霸主易手（让位于{top['civ_name']}）",
                    f"连霸时代告终，大陆霸权转入{top['civ_name']}手中。",
                )
        else:
            headline = (
                f"【初代霸主】圣历 {state.year} 年，{top['civ_name']}（{top['saintess_name']}·{top['era_stage']}）"
                f"先声夺人，加冕艾瑟尔初代大陆霸主（霸权分 {top['score']}）！"
            )
            if new_civ is not None:
                new_civ.append_evolution_log(
                    state.year,
                    "hegemon_crown",
                    "加冕艾瑟尔初代大陆霸主",
                    f"圣历 {state.year} 年率先领跑诸族，成为大陆首个霸权焦点。",
                )

        return {
            "event": "HEGEMON_SHIFT",
            "is_initial": not bool(prev_cid),
            "year": int(state.year),
            "new_hegemon": cur_info,
            "old_hegemon": copy.deepcopy(prev) if isinstance(prev, dict) else None,
            "headline": headline,
        }
