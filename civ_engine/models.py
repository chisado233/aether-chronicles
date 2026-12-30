# -*- coding: utf-8 -*-
"""
Structured MVU Data Models for 《星骸纪元：九圣女文明史》 (`civ_engine`).

Maintains 7 strict, lossless JSON-serializable hard ledgers:
1. provinces       (44 connected land/sea provinces)
2. civilizations   (9 Saintess civilizations + 10 neutral native tribes)
3. saintesses      (9 AI Saintesses with tier, lifespan, slumber schedule, inbox, private card)
4. heroes          (Named mortal heroes / demigods with species-bound lifespan & tier)
5. relics          (14 primordial relics + sealed divinity shards + boss drops; unique physical slots)
6. treaties        (Public & secret diplomatic treaties and active wars)
7. calamities      (4-tier dynamic calamities: regional / epoch_lord / world_ender / apocalypse_god)
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

VALID_PROSPERITY_STATES: frozenset[str] = frozenset(
    {"golden_age", "rising", "stagnant", "turmoil", "decline", "revival"}
)

PROSPERITY_LABELS: dict[str, str] = {
    "golden_age": "黄金盛世",
    "rising": "稳步崛起",
    "stagnant": "守成停滞",
    "turmoil": "内乱分裂",
    "decline": "灾变衰退",
    "revival": "浴火重生",
}

DEFAULT_CIVILIZATION_STAGES: tuple[str, ...] = (
    "蒙昧部落",
    "城邦联邦",
    "古国帝国",
    "高阶圣域",
    "登神神国",
)

DEFAULT_PRIVATE_CARD_TEMPLATE = (
    "【圣女密录·族运暗账】\n"
    "- 核心战略：初临艾瑟尔大陆，先稳固疆土、积攒信仰与魔晶，伺机夺取周边圣物。\n"
    "【外交心证】\n"
    "- 尚未与远方诸圣女深入交锋，保持警惕。\n"
    "【后手与秘策】\n"
    "- 合理规划圣眠周期，保住寿元以图九阶半神乃至十阶真神。\n"
)


def _encode_rng_state(rng_state: Any) -> Any:
    """Convert Python random.Random.getstate() nested tuple into JSON-safe lists."""
    if rng_state is None:
        return None
    if isinstance(rng_state, tuple):
        return [_encode_rng_state(item) for item in rng_state]
    if isinstance(rng_state, list):
        return [_encode_rng_state(item) for item in rng_state]
    return rng_state


def _decode_rng_state(raw: Any) -> Any:
    """Restore JSON-loaded RNG state back into the nested tuple expected by random.setstate()."""
    if raw is None:
        return None
    if isinstance(raw, list) and len(raw) == 3 and isinstance(raw[1], list):
        return (int(raw[0]), tuple(int(x) for x in raw[1]), raw[2])
    if isinstance(raw, tuple) and len(raw) == 3:
        return (int(raw[0]), tuple(int(x) for x in raw[1]), raw[2])
    return None


@dataclass
class AstralMessage:
    """Private astral letter exchanged between Saintesses (or system notices)."""

    msg_id: str
    year: int
    sender_id: str
    recipient_id: str
    content: str
    read: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "msg_id": self.msg_id,
            "year": int(self.year),
            "sender_id": self.sender_id,
            "recipient_id": self.recipient_id,
            "content": self.content,
            "read": bool(self.read),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "AstralMessage":
        return cls(
            msg_id=str(data.get("msg_id") or ""),
            year=int(data.get("year", 0)),
            sender_id=str(data.get("sender_id") or ""),
            recipient_id=str(data.get("recipient_id") or ""),
            content=str(data.get("content") or ""),
            read=bool(data.get("read", False)),
        )


@dataclass
class Province:
    """Ledger 1: A connected land or sea province on Aether Continent."""

    province_id: str
    name: str
    x: float
    y: float
    terrain: str
    neighbors: list[str] = field(default_factory=list)
    owner_civ_id: str = ""
    population: int = 0
    mana_density: int = 5
    resource_tag: str = ""
    is_capital: bool = False
    wonders: list[str] = field(default_factory=list)
    scorched: bool = False
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "province_id": self.province_id,
            "name": self.name,
            "x": float(self.x),
            "y": float(self.y),
            "terrain": self.terrain,
            "neighbors": list(self.neighbors),
            "owner_civ_id": self.owner_civ_id,
            "population": int(self.population),
            "mana_density": int(self.mana_density),
            "resource_tag": self.resource_tag,
            "is_capital": bool(self.is_capital),
            "wonders": list(self.wonders),
            "scorched": bool(self.scorched),
            "note": self.note,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Province":
        return cls(
            province_id=str(data.get("province_id") or data.get("id") or ""),
            name=str(data.get("name") or ""),
            x=float(data.get("x", 500.0)),
            y=float(data.get("y", 350.0)),
            terrain=str(data.get("terrain") or "plains"),
            neighbors=[str(x) for x in (data.get("neighbors") or [])],
            owner_civ_id=str(data.get("owner_civ_id", data.get("initial_owner", "")) or ""),
            population=max(0, int(data.get("population", 0))),
            mana_density=max(1, min(10, int(data.get("mana_density", 5)))),
            resource_tag=str(data.get("resource_tag") or ""),
            is_capital=bool(data.get("is_capital", False)),
            wonders=[str(x) for x in (data.get("wonders") or [])],
            scorched=bool(data.get("scorched", False)),
            note=str(data.get("note") or ""),
        )


@dataclass
class Civilization:
    """Ledger 2: A player Saintess civilization or neutral native tribe (v2 evolution model)."""

    civ_id: str
    name: str
    race_name: str
    saintess_id: str = ""
    is_player: bool = False
    color: str = "#64748b"
    capital_province: str = ""
    population: int = 10000
    mana_crystals: int = 300
    faith: int = 200
    military_power: int = 300
    race_tier: int = 1
    initial_bloodline_cap: int = 5
    bloodline_cap: int = 5
    maturation_years: int = 180
    bloodline_evolution_progress: int = 0
    growth_profile: str = ""
    bloodline_path: str = ""
    civilization_stages: list[str] = field(default_factory=list)
    initial_traits: list[str] = field(default_factory=list)
    traits: list[str] = field(default_factory=list)
    prosperity_state: str = "rising"  # golden_age | rising | stagnant | turmoil | decline | revival
    current_dynasty: str = ""
    mortal_ruler: str = ""
    evolution_log: list[dict[str, Any]] = field(default_factory=list)
    status: str = "active"  # active | vassal | extinct
    overlord: str = ""
    stance: str = ""
    extinct_year: int | None = None
    extinct_by: str = ""
    rebirth_count: int = 0
    rebirth_sanctuary_until: int = -1
    meta: dict[str, Any] = field(default_factory=dict)

    def natural_maturation_tier(self, year: int) -> int:
        """Smooth natural maturation curve from Tier 1 up to ``initial_bloodline_cap`` over ``maturation_years``."""
        init_cap = max(1, min(10, int(self.initial_bloodline_cap)))
        mat = max(1, int(self.maturation_years))
        ratio = min(1.0, max(0.0, float(year)) / float(mat))
        unlocked = 1 + int(math.floor((init_cap - 1) * ratio + 1e-9))
        return max(1, min(init_cap, unlocked))

    def effective_race_ceiling(self, year: int) -> int:
        """Effective reachable race tier at ``year`` (post-breakthrough cap bonuses unlock immediately)."""
        cap = max(1, min(10, int(self.bloodline_cap)))
        init_cap = max(1, min(10, int(self.initial_bloodline_cap)))
        nat = self.natural_maturation_tier(year)
        evolved_bonus = max(0, cap - init_cap)
        return max(1, min(cap, nat + evolved_bonus))

    def current_era_stage(self) -> str:
        """Race-specific civilization era stage derived from ``race_tier`` (1-2->0, 3-4->1, 5-6->2, 7-8->3, 9-10->4)."""
        stages = self.civilization_stages if self.civilization_stages else list(DEFAULT_CIVILIZATION_STAGES)
        idx = max(0, min(len(stages) - 1, (max(1, int(self.race_tier)) - 1) // 2))
        return str(stages[idx])

    def append_evolution_log(
        self,
        year: int,
        kind: str,
        title: str,
        detail: str = "",
    ) -> None:
        clean_title = str(title or "").strip()
        if not clean_title:
            return
        self.evolution_log.append(
            {
                "year": int(year),
                "kind": str(kind or "milestone").strip(),
                "title": clean_title[:120],
                "detail": str(detail or "").strip()[:240],
            }
        )
        if len(self.evolution_log) > 80:
            self.evolution_log = self.evolution_log[-80:]

    def to_dict(self) -> dict[str, Any]:
        return {
            "civ_id": self.civ_id,
            "name": self.name,
            "race_name": self.race_name,
            "saintess_id": self.saintess_id,
            "is_player": bool(self.is_player),
            "color": self.color,
            "capital_province": self.capital_province,
            "population": int(self.population),
            "mana_crystals": int(self.mana_crystals),
            "faith": int(self.faith),
            "military_power": int(self.military_power),
            "race_tier": int(self.race_tier),
            "initial_bloodline_cap": int(self.initial_bloodline_cap),
            "bloodline_cap": int(self.bloodline_cap),
            "maturation_years": int(self.maturation_years),
            "bloodline_evolution_progress": int(self.bloodline_evolution_progress),
            "growth_profile": self.growth_profile,
            "bloodline_path": self.bloodline_path,
            "civilization_stages": list(self.civilization_stages),
            "initial_traits": list(self.initial_traits),
            "traits": list(self.traits),
            "prosperity_state": self.prosperity_state,
            "current_dynasty": self.current_dynasty,
            "mortal_ruler": self.mortal_ruler,
            "evolution_log": copy.deepcopy(self.evolution_log),
            "status": self.status,
            "overlord": self.overlord,
            "stance": self.stance,
            "extinct_year": self.extinct_year,
            "extinct_by": self.extinct_by,
            "rebirth_count": int(self.rebirth_count),
            "rebirth_sanctuary_until": int(self.rebirth_sanctuary_until),
            "meta": copy.deepcopy(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Civilization":
        ext_yr = data.get("extinct_year")
        race_tier = max(1, min(10, int(data.get("race_tier", 1))))
        raw_init_cap = data.get("initial_bloodline_cap")
        raw_cap = data.get("bloodline_cap")
        init_cap = max(1, min(10, int(raw_init_cap))) if raw_init_cap is not None else max(5, race_tier)
        cap = max(init_cap, min(10, int(raw_cap))) if raw_cap is not None else max(init_cap, race_tier)
        traits = [str(x) for x in (data.get("traits") or [])]
        raw_init_traits = data.get("initial_traits")
        init_traits = (
            [str(x) for x in raw_init_traits]
            if isinstance(raw_init_traits, list)
            else list(traits[:3])
        )
        prosperity = str(data.get("prosperity_state") or "rising").strip().lower()
        if prosperity not in VALID_PROSPERITY_STATES:
            prosperity = "rising"
        raw_log = data.get("evolution_log") or []
        evo_log: list[dict[str, Any]] = []
        for entry in raw_log:
            if isinstance(entry, dict):
                evo_log.append(
                    {
                        "year": int(entry.get("year", 0)),
                        "kind": str(entry.get("kind") or "milestone"),
                        "title": str(entry.get("title") or ""),
                        "detail": str(entry.get("detail") or ""),
                    }
                )
        return cls(
            civ_id=str(data.get("civ_id") or ""),
            name=str(data.get("name") or ""),
            race_name=str(data.get("race_name") or ""),
            saintess_id=str(data.get("saintess_id") or ""),
            is_player=bool(data.get("is_player", False)),
            color=str(data.get("color") or "#64748b"),
            capital_province=str(data.get("capital_province") or ""),
            population=max(0, int(data.get("population", 0))),
            mana_crystals=max(0, int(data.get("mana_crystals", 0))),
            faith=max(0, int(data.get("faith", 0))),
            military_power=max(0, int(data.get("military_power", 0))),
            race_tier=race_tier,
            initial_bloodline_cap=init_cap,
            bloodline_cap=cap,
            maturation_years=max(10, int(data.get("maturation_years", 180))),
            bloodline_evolution_progress=max(0, min(100, int(data.get("bloodline_evolution_progress", 0)))),
            growth_profile=str(data.get("growth_profile") or ""),
            bloodline_path=str(data.get("bloodline_path") or ""),
            civilization_stages=[str(x) for x in (data.get("civilization_stages") or [])],
            initial_traits=init_traits,
            traits=traits,
            prosperity_state=prosperity,
            current_dynasty=str(data.get("current_dynasty") or ""),
            mortal_ruler=str(data.get("mortal_ruler") or ""),
            evolution_log=evo_log,
            status=str(data.get("status") or "active"),
            overlord=str(data.get("overlord") or ""),
            stance=str(data.get("stance") or ""),
            extinct_year=(int(ext_yr) if ext_yr is not None else None),
            extinct_by=str(data.get("extinct_by") or ""),
            rebirth_count=max(0, int(data.get("rebirth_count", 0))),
            rebirth_sanctuary_until=int(data.get("rebirth_sanctuary_until", -1)),
            meta=copy.deepcopy(data.get("meta") or {}),
        )


@dataclass
class Saintess:
    """Ledger 3: One of the 9 AI Civilization Saintesses."""

    saintess_id: str
    name: str
    nickname: str
    civ_id: str
    persona_card: str = ""
    tier: int = 1  # 1..10 (9=demigod, 10=true god)
    lifespan_remaining: float = 150.0
    age: float = 18.0
    state: str = "awake"  # awake | sleeping | fallen | ascended_god
    next_wake_year: int = 0
    last_wake_year: int = 0
    last_ascension_year: int = -999
    wake_conditions: list[str] = field(default_factory=list)
    sleep_count: int = 0
    emergency_wake_count: int = 0
    rebirth_count: int = 0
    private_card_md: str = DEFAULT_PRIVATE_CARD_TEMPLATE
    inbox: list[AstralMessage] = field(default_factory=list)
    memories: list[str] = field(default_factory=list)
    intel_provinces: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def is_alive(self) -> bool:
        return self.state in ("awake", "sleeping", "ascended_god")

    def add_message(self, msg: AstralMessage) -> None:
        self.inbox.append(msg)
        if len(self.inbox) > 60:
            self.inbox = self.inbox[-60:]

    def append_memory(self, text: str) -> None:
        clean = str(text or "").strip()
        if clean:
            self.memories.append(clean)
            if len(self.memories) > 40:
                self.memories = self.memories[-40:]

    def to_dict(self) -> dict[str, Any]:
        return {
            "saintess_id": self.saintess_id,
            "name": self.name,
            "nickname": self.nickname,
            "civ_id": self.civ_id,
            "persona_card": self.persona_card,
            "tier": int(self.tier),
            "lifespan_remaining": round(float(self.lifespan_remaining), 1),
            "age": round(float(self.age), 1),
            "state": self.state,
            "next_wake_year": int(self.next_wake_year),
            "last_wake_year": int(self.last_wake_year),
            "last_ascension_year": int(self.last_ascension_year),
            "wake_conditions": list(self.wake_conditions),
            "sleep_count": int(self.sleep_count),
            "emergency_wake_count": int(self.emergency_wake_count),
            "rebirth_count": int(self.rebirth_count),
            "private_card_md": self.private_card_md,
            "inbox": [m.to_dict() for m in self.inbox],
            "memories": list(self.memories),
            "intel_provinces": list(self.intel_provinces),
            "meta": copy.deepcopy(self.meta),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Saintess":
        try:
            raw_life = float(data.get("lifespan_remaining", 150.0))
            if math.isnan(raw_life) or math.isinf(raw_life):
                raw_life = 150.0
        except (TypeError, ValueError):
            raw_life = 150.0
        try:
            raw_age = float(data.get("age", 18.0))
            if math.isnan(raw_age) or math.isinf(raw_age):
                raw_age = 18.0
        except (TypeError, ValueError):
            raw_age = 18.0
        return cls(
            saintess_id=str(data.get("saintess_id") or ""),
            name=str(data.get("name") or ""),
            nickname=str(data.get("nickname") or ""),
            civ_id=str(data.get("civ_id") or ""),
            persona_card=str(data.get("persona_card") or ""),
            tier=max(1, min(10, int(data.get("tier", 1)))),
            lifespan_remaining=max(0.0, round(raw_life, 1)),
            age=max(0.0, round(raw_age, 1)),
            state=str(data.get("state") or "awake"),
            next_wake_year=int(data.get("next_wake_year", 0)),
            last_wake_year=int(data.get("last_wake_year", 0)),
            last_ascension_year=int(data.get("last_ascension_year", -999)),
            wake_conditions=[str(x) for x in (data.get("wake_conditions") or [])],
            sleep_count=int(data.get("sleep_count", 0)),
            emergency_wake_count=int(data.get("emergency_wake_count", 0)),
            rebirth_count=max(0, int(data.get("rebirth_count", 0))),
            private_card_md=str(data.get("private_card_md") or DEFAULT_PRIVATE_CARD_TEMPLATE),
            inbox=[
                AstralMessage.from_dict(m)
                for m in (data.get("inbox") or [])
                if isinstance(m, dict)
            ],
            memories=[str(x) for x in (data.get("memories") or [])],
            intel_provinces=[str(x) for x in (data.get("intel_provinces") or [])],
            meta=copy.deepcopy(data.get("meta") or {}),
        )


@dataclass
class Hero:
    """Ledger 4: Named mortal hero or demigod champion serving a civilization."""

    hero_id: str
    civ_id: str
    name: str
    title: str
    tier: int = 3
    age: int = 24
    max_age: int = 85
    loyalty: int = 80
    status: str = "alive"  # alive | dead | rebel | turned
    bio: str = ""
    born_year: int = 0
    death_year: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "hero_id": self.hero_id,
            "civ_id": self.civ_id,
            "name": self.name,
            "title": self.title,
            "tier": int(self.tier),
            "age": int(self.age),
            "max_age": int(self.max_age),
            "loyalty": int(self.loyalty),
            "status": self.status,
            "bio": self.bio,
            "born_year": int(self.born_year),
            "death_year": self.death_year,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Hero":
        dy = data.get("death_year")
        return cls(
            hero_id=str(data.get("hero_id") or ""),
            civ_id=str(data.get("civ_id") or ""),
            name=str(data.get("name") or ""),
            title=str(data.get("title") or ""),
            tier=max(1, min(9, int(data.get("tier", 3)))),
            age=max(0, int(data.get("age", 24))),
            max_age=max(20, int(data.get("max_age", 85))),
            loyalty=max(0, min(100, int(data.get("loyalty", 80)))),
            status=str(data.get("status") or "alive"),
            bio=str(data.get("bio") or ""),
            born_year=int(data.get("born_year", 0)),
            death_year=(int(dy) if dy is not None else None),
        )


@dataclass
class HolyRelic:
    """Ledger 5: Unique primordial relic or divinity shard with single physical location & seal progression."""

    relic_id: str
    name: str
    kind: str = "holy_relic"  # holy_relic | divinity_shard
    tier: int = 7
    province_id: str = ""
    owner_civ_id: str = ""
    power_desc: str = ""
    is_divinity_shard: bool = False
    sealed: bool = False
    history: list[str] = field(default_factory=list)

    def effective_power_tier(self, host_tier: int = 1) -> int:
        """Law 5: Companion relics manifest at min(tier, max(3, host_tier + 2)); sealed shards manifest at 0."""
        if self.is_divinity_shard and self.sealed:
            return 0
        ht = max(1, int(host_tier))
        return max(1, min(int(self.tier), max(3, ht + 2)))

    def is_unlockable(self, year: int, host_tier: int) -> bool:
        """Law 5: Sealed 9-tier divinity shards unlock only at Year >= 200 or host_tier >= 5."""
        if not self.sealed:
            return True
        if self.is_divinity_shard:
            return int(year) >= 200 or int(host_tier) >= 5
        return True

    def to_dict(self) -> dict[str, Any]:
        return {
            "relic_id": self.relic_id,
            "name": self.name,
            "kind": self.kind,
            "tier": int(self.tier),
            "province_id": self.province_id,
            "owner_civ_id": self.owner_civ_id,
            "power_desc": self.power_desc,
            "is_divinity_shard": bool(self.is_divinity_shard),
            "sealed": bool(self.sealed),
            "history": list(self.history),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "HolyRelic":
        return cls(
            relic_id=str(data.get("relic_id") or data.get("id") or ""),
            name=str(data.get("name") or ""),
            kind=str(data.get("kind") or "holy_relic"),
            tier=max(1, min(10, int(data.get("tier", 7)))),
            province_id=str(data.get("province_id") or ""),
            owner_civ_id=str(data.get("owner_civ_id") or ""),
            power_desc=str(data.get("power_desc") or ""),
            is_divinity_shard=bool(data.get("is_divinity_shard", False)),
            sealed=bool(data.get("sealed", False)),
            history=[str(x) for x in (data.get("history") or [])],
        )


@dataclass
class Treaty:
    """Ledger 6: Diplomatic pact, vassalage, trade deal, or formal state of war."""

    treaty_id: str
    kind: str  # diplomatic_ties | alliance | non_aggression | trade_relic_pact | vassal | war
    parties: list[str] = field(default_factory=list)
    terms: str = ""
    signed_year: int = 0
    expires_year: int | None = None
    status: str = "active"  # active | broken | expired | peace
    is_public: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "treaty_id": self.treaty_id,
            "kind": self.kind,
            "parties": list(self.parties),
            "terms": self.terms,
            "signed_year": int(self.signed_year),
            "expires_year": self.expires_year,
            "status": self.status,
            "is_public": bool(self.is_public),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Treaty":
        exp = data.get("expires_year")
        return cls(
            treaty_id=str(data.get("treaty_id") or ""),
            kind=str(data.get("kind") or "diplomatic_ties"),
            parties=[str(x) for x in (data.get("parties") or [])],
            terms=str(data.get("terms") or ""),
            signed_year=int(data.get("signed_year", 0)),
            expires_year=(int(exp) if exp is not None else None),
            status=str(data.get("status") or "active"),
            is_public=bool(data.get("is_public", True)),
        )


@dataclass
class Calamity:
    """Ledger 7: Regional disaster or World Ender boss with HP & divinity shard drop."""

    calamity_id: str
    name: str
    kind: str  # regional | epoch_lord | world_ender | apocalypse_god
    tier: int = 8
    hp: int = 3600
    max_hp: int = 3600
    provinces: list[str] = field(default_factory=list)
    spawn_year: int = 0
    end_year: int | None = None
    status: str = "active"  # active | slain | ended
    desc: str = ""
    reward_relic: dict[str, Any] = field(default_factory=dict)
    contributors: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "calamity_id": self.calamity_id,
            "name": self.name,
            "kind": self.kind,
            "tier": int(self.tier),
            "hp": int(self.hp),
            "max_hp": int(self.max_hp),
            "provinces": list(self.provinces),
            "spawn_year": int(self.spawn_year),
            "end_year": self.end_year,
            "status": self.status,
            "desc": self.desc,
            "reward_relic": copy.deepcopy(self.reward_relic),
            "contributors": {str(k): int(v) for k, v in self.contributors.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Calamity":
        ey = data.get("end_year")
        return cls(
            calamity_id=str(data.get("calamity_id") or ""),
            name=str(data.get("name") or ""),
            kind=str(data.get("kind") or "regional"),
            tier=max(1, min(10, int(data.get("tier", 8)))),
            hp=max(0, int(data.get("hp", 0))),
            max_hp=max(1, int(data.get("max_hp", 1000))),
            provinces=[str(x) for x in (data.get("provinces") or [])],
            spawn_year=int(data.get("spawn_year", 0)),
            end_year=(int(ey) if ey is not None else None),
            status=str(data.get("status") or "active"),
            desc=str(data.get("desc") or ""),
            reward_relic=copy.deepcopy(data.get("reward_relic") or {}),
            contributors={
                str(k): int(v) for k, v in (data.get("contributors") or {}).items()
            },
        )


@dataclass
class ChronicleEvent:
    """Append-only event log entry stored in events.jsonl."""

    seq: int
    year: int
    phase: str
    time_str: str
    type: str
    province_id: str = ""
    civs: list[str] = field(default_factory=list)
    saintesses: list[str] = field(default_factory=list)
    visibility: str = "public"  # public | regional | private
    visible_to: list[str] = field(default_factory=list)
    headline: str = ""
    detail: str = ""
    drama_score: int = 3
    payload: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "seq": int(self.seq),
            "year": int(self.year),
            "phase": self.phase,
            "time_str": self.time_str,
            "type": self.type,
            "province_id": self.province_id,
            "civs": list(self.civs),
            "saintesses": list(self.saintesses),
            "visibility": self.visibility,
            "visible_to": list(self.visible_to),
            "headline": self.headline,
            "detail": self.detail,
            "drama_score": int(self.drama_score),
            "payload": copy.deepcopy(self.payload),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ChronicleEvent":
        return cls(
            seq=int(data.get("seq", 0)),
            year=int(data.get("year", 0)),
            phase=str(data.get("phase") or ""),
            time_str=str(data.get("time_str") or ""),
            type=str(data.get("type") or "INFO"),
            province_id=str(data.get("province_id") or ""),
            civs=[str(x) for x in (data.get("civs") or [])],
            saintesses=[str(x) for x in (data.get("saintesses") or [])],
            visibility=str(data.get("visibility") or "public"),
            visible_to=[str(x) for x in (data.get("visible_to") or [])],
            headline=str(data.get("headline") or ""),
            detail=str(data.get("detail") or ""),
            drama_score=int(data.get("drama_score", 3)),
            payload=copy.deepcopy(data.get("payload") or {}),
        )


@dataclass
class CivWorldState:
    """Master state holding all 7 MVU hard ledgers, atlas snapshots, and PRNG state."""

    world_id: str
    world_name: str
    continent_name: str = "艾瑟尔大陆"
    year: int = 0
    max_years: int = 100
    paused_reason: str = ""
    event_seq: int = 0
    config: dict[str, Any] = field(default_factory=dict)
    public_chronicle_md: str = ""
    public_headlines: list[str] = field(default_factory=list)

    # 7 MVU hard ledgers
    provinces: dict[str, Province] = field(default_factory=dict)
    civilizations: dict[str, Civilization] = field(default_factory=dict)
    saintesses: dict[str, Saintess] = field(default_factory=dict)
    heroes: dict[str, Hero] = field(default_factory=dict)
    relics: dict[str, HolyRelic] = field(default_factory=dict)
    treaties: dict[str, Treaty] = field(default_factory=dict)
    calamities: dict[str, Calamity] = field(default_factory=dict)

    atlas_snapshots: list[dict[str, Any]] = field(default_factory=list)
    custom_data: dict[str, Any] = field(default_factory=dict)
    rng_state: Any = None

    # --- Convenience lookup helpers ---
    def civ_provinces(self, civ_id: str) -> list[Province]:
        return [p for p in self.provinces.values() if p.owner_civ_id == civ_id]

    def civ_relics(self, civ_id: str) -> list[HolyRelic]:
        return [r for r in self.relics.values() if r.owner_civ_id == civ_id]

    def civ_heroes(self, civ_id: str, alive_only: bool = True) -> list[Hero]:
        out = [h for h in self.heroes.values() if h.civ_id == civ_id]
        if alive_only:
            out = [h for h in out if h.status == "alive"]
        return out

    def saintess_by_civ(self, civ_id: str) -> Saintess | None:
        civ = self.civilizations.get(civ_id)
        if civ and civ.saintess_id in self.saintesses:
            return self.saintesses[civ.saintess_id]
        for s in self.saintesses.values():
            if s.civ_id == civ_id:
                return s
        return None

    def resolve_civ_id(self, token: str) -> str | None:
        """Resolve a civ_id, saintess_id, civ name, or race name into canonical civ_id."""
        clean = str(token or "").strip()
        if not clean:
            return None
        if clean in self.civilizations:
            return clean
        low = clean.lower()
        for cid in self.civilizations:
            if cid.lower() == low:
                return cid
        if clean in self.saintesses:
            return self.saintesses[clean].civ_id
        for sid, s in self.saintesses.items():
            if sid.lower() == low or s.name.lower() == low or s.nickname.lower() == low:
                return s.civ_id
        for cid, c in self.civilizations.items():
            if c.name == clean or c.race_name == clean:
                return cid
        return None

    def resolve_saintess_id(self, token: str) -> str | None:
        clean = str(token or "").strip()
        if not clean:
            return None
        if clean in self.saintesses:
            return clean
        low = clean.lower()
        for sid, s in self.saintesses.items():
            if (
                sid.lower() == low
                or s.name.lower() == low
                or s.nickname.lower() == low
                or s.civ_id.lower() == low
            ):
                return sid
        return None

    def active_world_enders(self) -> list[Calamity]:
        return [
            c
            for c in self.calamities.values()
            if c.kind in ("world_ender", "apocalypse_god") and c.status == "active"
        ]

    def active_epoch_lords(self) -> list[Calamity]:
        return [
            c
            for c in self.calamities.values()
            if c.kind == "epoch_lord" and c.status == "active"
        ]

    def active_regional_calamities(self) -> list[Calamity]:
        return [
            c
            for c in self.calamities.values()
            if c.kind == "regional" and c.status == "active"
        ]

    def to_dict(self, *, copy_snapshots: bool = True) -> dict[str, Any]:
        return {
            "world_id": self.world_id,
            "world_name": self.world_name,
            "continent_name": self.continent_name,
            "year": int(self.year),
            "max_years": int(self.max_years),
            "paused_reason": self.paused_reason,
            "event_seq": int(self.event_seq),
            "config": copy.deepcopy(self.config) if copy_snapshots else self.config,
            "public_chronicle_md": self.public_chronicle_md,
            "public_headlines": list(self.public_headlines),
            "provinces": {k: v.to_dict() for k, v in self.provinces.items()},
            "civilizations": {k: v.to_dict() for k, v in self.civilizations.items()},
            "saintesses": {k: v.to_dict() for k, v in self.saintesses.items()},
            "heroes": {k: v.to_dict() for k, v in self.heroes.items()},
            "relics": {k: v.to_dict() for k, v in self.relics.items()},
            "treaties": {k: v.to_dict() for k, v in self.treaties.items()},
            "calamities": {k: v.to_dict() for k, v in self.calamities.items()},
            "atlas_snapshots": copy.deepcopy(self.atlas_snapshots) if copy_snapshots else self.atlas_snapshots,
            "custom_data": copy.deepcopy(self.custom_data) if copy_snapshots else self.custom_data,
            "rng_state": _encode_rng_state(self.rng_state),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CivWorldState":
        return cls(
            world_id=str(data.get("world_id") or "aether_chronicles"),
            world_name=str(data.get("world_name") or "星骸纪元：九圣女文明史"),
            continent_name=str(data.get("continent_name") or "艾瑟尔大陆"),
            year=int(data.get("year", 0)),
            max_years=int(data.get("max_years", 100)),
            paused_reason=str(data.get("paused_reason") or ""),
            event_seq=int(data.get("event_seq", 0)),
            config=copy.deepcopy(data.get("config") or {}),
            public_chronicle_md=str(data.get("public_chronicle_md") or ""),
            public_headlines=[str(x) for x in (data.get("public_headlines") or [])],
            provinces={
                str(k): Province.from_dict(v)
                for k, v in (data.get("provinces") or {}).items()
                if isinstance(v, dict)
            },
            civilizations={
                str(k): Civilization.from_dict(v)
                for k, v in (data.get("civilizations") or {}).items()
                if isinstance(v, dict)
            },
            saintesses={
                str(k): Saintess.from_dict(v)
                for k, v in (data.get("saintesses") or {}).items()
                if isinstance(v, dict)
            },
            heroes={
                str(k): Hero.from_dict(v)
                for k, v in (data.get("heroes") or {}).items()
                if isinstance(v, dict)
            },
            relics={
                str(k): HolyRelic.from_dict(v)
                for k, v in (data.get("relics") or {}).items()
                if isinstance(v, dict)
            },
            treaties={
                str(k): Treaty.from_dict(v)
                for k, v in (data.get("treaties") or {}).items()
                if isinstance(v, dict)
            },
            calamities={
                str(k): Calamity.from_dict(v)
                for k, v in (data.get("calamities") or {}).items()
                if isinstance(v, dict)
            },
            atlas_snapshots=copy.deepcopy(data.get("atlas_snapshots") or []),
            custom_data=copy.deepcopy(data.get("custom_data") or {}),
            rng_state=_decode_rng_state(data.get("rng_state")),
        )
