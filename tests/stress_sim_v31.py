#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Offline Adversarial Chaos Fuzzer, 5-Seed Ep1 Matrix, and Full 1,000-Year 5-Episode Relay
Stress Test Suite for 《星骸纪元：九圣女文明史》 (`civ_engine` v3.1).

Strictly ZERO network / ZERO LLM API / ZERO CLI model calls.
All temporary runs execute inside `tempfile.TemporaryDirectory()` and clean up automatically.
"""
from __future__ import annotations

import copy
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from civ_engine.ledger import (
    BILATERAL_TREATY_KINDS,
    MIN_DEVOUR_PROVINCE_POP,
    MIN_OWNED_PROVINCE_POP,
    CivLedger,
)
from civ_engine.models import CivWorldState
from civ_engine.runner import CivRunner
from civ_engine.world_master import WorldMaster
from participants.agent_cli import CREATE_NO_WINDOW
from run_chronicle import OfflineMockSaintessDriver, main as cli_main

WORLD_BIBLE_PATH = ROOT_DIR / "world_bible_aether.yaml"
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def load_world_bible() -> dict[str, Any]:
    return yaml.safe_load(WORLD_BIBLE_PATH.read_text(encoding="utf-8"))


def verify_global_invariants(
    state: CivWorldState,
    *,
    check_roundtrip: bool = False,
    allow_forced_calamities: bool = False,
    check_resonance: bool = True,
) -> list[str]:
    """Verify all 15 global hard invariants on ``state``. Returns list of violation messages (empty == PASS)."""
    violations: list[str] = []

    # INV-14: Static entity ledger counts
    if len(state.provinces) != 44:
        violations.append(f"INV-14: provinces count={len(state.provinces)} != 44")
    if len(state.saintesses) != 9:
        violations.append(f"INV-14: saintesses count={len(state.saintesses)} != 9")
    if len(state.civilizations) != 19:
        violations.append(f"INV-14: civilizations count={len(state.civilizations)} != 19")
    if len(state.relics) < 14:
        violations.append(f"INV-14: relics count={len(state.relics)} < 14")

    # INV-1, INV-2, INV-3, INV-4, INV-5: Civilizations & Provinces
    max_wonders = max(1, int(((state.config or {}).get("physics") or {}).get("max_wonders_per_province", 4)))
    for pid, p in state.provinces.items():
        if int(p.population) < 0:
            violations.append(f"INV-3: province {pid} negative population {p.population}")
        if len(p.wonders) > max_wonders:
            violations.append(f"INV-11: province {pid} wonders={len(p.wonders)} > {max_wonders}")
        if len(p.wonders) != len(set(p.wonders)):
            violations.append(f"INV-11: province {pid} duplicate wonders {p.wonders}")
        if not p.owner_civ_id:
            if p.is_capital:
                violations.append(f"INV-4: unowned province {pid} has ghost is_capital=True")
        else:
            ociv = state.civilizations.get(p.owner_civ_id)
            if ociv is None:
                violations.append(f"INV-2: province {pid} owned by unknown civ {p.owner_civ_id}")
            elif ociv.status == "extinct":
                violations.append(f"INV-2: extinct civ {ociv.civ_id} still owns province {pid}")
                if p.is_capital:
                    violations.append(f"INV-4: extinct civ province {pid} has is_capital=True")
            else:
                if int(p.population) < MIN_DEVOUR_PROVINCE_POP:
                    violations.append(
                        f"INV-2: owned province {pid} ({ociv.civ_id}) pop={p.population} < {MIN_DEVOUR_PROVINCE_POP}"
                    )
                # INV-5: Ecological physiology hard locks
                if p.terrain in ("ocean", "reef") and not CivLedger.has_deep_sea_access(ociv):
                    violations.append(f"INV-5: land civ {ociv.civ_id} occupies sea province {pid}({p.terrain})")
                if p.terrain not in ("ocean", "reef", "coast") and not CivLedger.has_inland_access(ociv):
                    violations.append(
                        f"INV-5: unadapted aquatic civ {ociv.civ_id} occupies inland {pid}({p.terrain})"
                    )

    for cid, civ in state.civilizations.items():
        owned = state.civ_provinces(cid)
        if civ.status == "extinct":
            if int(civ.population) != 0:
                violations.append(f"INV-1: extinct civ {cid} pop={civ.population} != 0")
            if owned:
                violations.append(f"INV-2: extinct civ {cid} owns {len(owned)} provinces")
            if civ.overlord:
                violations.append(f"INV-7: extinct civ {cid} still has overlord={civ.overlord}")
        else:
            if not owned:
                violations.append(f"INV-2: living civ {cid} has 0 owned provinces (missed extinction)")
            expected_pop = sum(int(p.population) for p in owned)
            if int(civ.population) != expected_pop:
                violations.append(f"INV-1: civ {cid} pop={civ.population} != owned_sum={expected_pop}")
            if int(civ.mana_crystals) < 0 or int(civ.faith) < 0 or int(civ.military_power) < 0:
                violations.append(
                    f"INV-3: civ {cid} negative resource mana={civ.mana_crystals} faith={civ.faith} mil={civ.military_power}"
                )
            if not (1 <= int(civ.race_tier) <= 10) or not (1 <= int(civ.bloodline_cap) <= 10):
                violations.append(f"INV-3: civ {cid} out-of-range tier/cap {civ.race_tier}/{civ.bloodline_cap}")
            if int(civ.race_tier) > int(civ.bloodline_cap):
                violations.append(f"INV-3: civ {cid} race_tier={civ.race_tier} > bloodline_cap={civ.bloodline_cap}")
            if (not civ.is_player) and int(civ.race_tier) > 8:
                violations.append(f"INV-6b: neutral civ {cid} race_tier={civ.race_tier} > mortal peak 8")
            if not (0 <= int(civ.bloodline_evolution_progress) <= 100):
                violations.append(f"INV-3: civ {cid} evo_progress={civ.bloodline_evolution_progress}")

            # INV-4: Capital uniqueness & ecological legality
            if owned:
                cap_provs = [p for p in owned if p.is_capital]
                if len(cap_provs) != 1:
                    violations.append(f"INV-4: civ {cid} has {len(cap_provs)} capital provinces (expected 1)")
                elif civ.capital_province != cap_provs[0].province_id:
                    violations.append(
                        f"INV-4: civ {cid} capital_province={civ.capital_province} != is_capital={cap_provs[0].province_id}"
                    )
                else:
                    if not CivLedger.has_deep_sea_access(civ) and cap_provs[0].terrain in ("ocean", "reef"):
                        if any(p.terrain not in ("ocean", "reef") for p in owned):
                            violations.append(f"INV-4: land civ {cid} has capital on sea {cap_provs[0].province_id}")

        # INV-7: Vassal & overlord acyclicity
        if civ.status == "vassal":
            if not civ.overlord or civ.overlord not in state.civilizations:
                violations.append(f"INV-7: vassal {cid} has invalid overlord={civ.overlord!r}")
            elif state.civilizations[civ.overlord].status == "extinct":
                violations.append(f"INV-7: vassal {cid} bound to extinct overlord={civ.overlord}")
        else:
            if civ.overlord:
                violations.append(f"INV-7: non-vassal {cid}({civ.status}) still has overlord={civ.overlord}")
        if civ.overlord:
            seen_chain: set[str] = {cid}
            cur = civ.overlord
            while cur:
                if cur in seen_chain:
                    violations.append(f"INV-7: circular vassalage detected involving {cid}")
                    break
                seen_chain.add(cur)
                oc = state.civilizations.get(cur)
                cur = oc.overlord if oc else ""

    # INV-6: Saintesses
    for sid, s in state.saintesses.items():
        if not (1 <= int(s.tier) <= 10):
            violations.append(f"INV-6: saintess {sid} tier={s.tier}")
        if float(s.lifespan_remaining) < 0.0 or float(s.age) < 0.0:
            violations.append(f"INV-6: saintess {sid} negative lifespan/age {s.lifespan_remaining}/{s.age}")
        if int(s.tier) >= 10 and (s.state != "ascended_god" or float(s.lifespan_remaining) != 99999.0):
            violations.append(f"INV-6: tier 10 saintess {sid} not ascended_god/99999")
        civ = state.civilizations.get(s.civ_id)
        if civ is not None:
            if civ.status == "extinct" and (s.state != "fallen" or float(s.lifespan_remaining) != 0.0):
                violations.append(f"INV-6: extinct civ {civ.civ_id} saintess {sid} not fallen/0")
            if check_resonance and s.is_alive() and civ.status != "extinct" and int(s.tier) < int(civ.race_tier):
                violations.append(f"INV-6: living saintess {sid} tier={s.tier} < race_tier={civ.race_tier}")
            if int(s.tier) >= 9 and int(civ.bloodline_cap) < 8:
                violations.append(f"INV-6b: demigod saintess {sid} (Lv.{s.tier}) has bloodline_cap={civ.bloodline_cap} < 8")
            if int(s.tier) >= 10 and int(civ.bloodline_cap) < 9:
                violations.append(f"INV-6b: true god saintess {sid} (Lv.{s.tier}) has bloodline_cap={civ.bloodline_cap} < 9")
            if int(civ.race_tier) >= 9 and (not s.is_alive() or int(s.tier) < int(civ.race_tier)):
                violations.append(
                    f"INV-6b: player civ {civ.civ_id} race_tier={civ.race_tier} >= 9 without matching divine Saintess Lv.{s.tier}"
                )
            max_rb = max(0, int((state.config.get("physics") or {}).get("max_saintess_rebirths", 2)))
            if int(getattr(civ, "rebirth_count", 0)) > max_rb or int(getattr(s, "rebirth_count", 0)) != int(getattr(civ, "rebirth_count", 0)):
                violations.append(
                    f"INV-6c: rebirth_count invalid for {sid} (civ={getattr(civ, 'rebirth_count', 0)}, s={getattr(s, 'rebirth_count', 0)}, max={max_rb})"
                )

    # INV-8: Treaties (no extinct active party, no war+peace contradiction, no duplicate active treaties)
    active_keys: set[tuple[Any, ...]] = set()
    active_wars: list[set[str]] = []
    active_peaces: list[set[str]] = []
    for tid, tr in state.treaties.items():
        if tr.status != "active":
            continue
        for p_cid in tr.parties:
            if p_cid in state.civilizations and state.civilizations[p_cid].status == "extinct":
                violations.append(f"INV-8: active treaty {tid} involves extinct civ {p_cid}")
        if tr.kind == "vassal" and len(tr.parties) >= 2:
            key: tuple[Any, ...] = ("vassal", tr.parties[0], tr.parties[1])
        else:
            key = (tr.kind, frozenset(tr.parties))
        if key in active_keys:
            violations.append(f"INV-8: duplicate active treaty key {key} ({tid})")
        active_keys.add(key)
        if tr.kind == "war":
            active_wars.append(set(tr.parties))
        elif tr.kind in BILATERAL_TREATY_KINDS:
            active_peaces.append(set(tr.parties))
    for wset in active_wars:
        for pset in active_peaces:
            if wset.issubset(pset):
                violations.append(f"INV-8: simultaneous active war and bilateral peace between {sorted(wset)}")

    # INV-9: Relics
    for rid, r in state.relics.items():
        if r.province_id and r.province_id not in state.provinces:
            violations.append(f"INV-9: relic {rid} sits on unknown province {r.province_id}")
        if r.owner_civ_id:
            oc = state.civilizations.get(r.owner_civ_id)
            if oc is None or oc.status == "extinct":
                violations.append(f"INV-9: relic {rid} owned by unknown/extinct civ {r.owner_civ_id}")
            else:
                owned_pids = {p.province_id for p in state.civ_provinces(r.owner_civ_id)}
                if owned_pids and r.province_id not in owned_pids:
                    violations.append(
                        f"INV-9: relic {rid} owned by {r.owner_civ_id} sits on non-owned prov {r.province_id}"
                    )
            if r.is_divinity_shard and r.sealed:
                violations.append(f"INV-9: sealed divinity shard {rid} has owner {r.owner_civ_id}")

    # INV-10: Heroes
    for hid, h in state.heroes.items():
        if not (1 <= int(h.tier) <= 9):
            violations.append(f"INV-10: hero {hid} tier={h.tier}")
        if not (0 <= int(h.loyalty) <= 100):
            violations.append(f"INV-10: hero {hid} loyalty={h.loyalty}")
        if int(h.age) < 0 or int(h.max_age) < 20:
            violations.append(f"INV-10: hero {hid} invalid age/max_age {h.age}/{h.max_age}")
        if not _CJK_RE.search(str(h.name or "")):
            violations.append(f"INV-10: hero {hid} has bare non-CJK name {h.name!r}")
        if not str(h.bio or "").strip():
            violations.append(f"INV-10: hero {hid} has empty bio")
        if h.status == "alive":
            hc = state.civilizations.get(h.civ_id)
            if hc is None or hc.status == "extinct":
                violations.append(f"INV-10: alive hero {hid} belongs to unknown/extinct civ {h.civ_id}")
            else:
                s_obj = state.saintess_by_civ(hc.civ_id)
                # Torch successor special case allowed +1 if Saintess fell
                allow_plus = 1 if (s_obj is not None and s_obj.state == "fallen") else 0
                cap_max = max(1, min(int(hc.bloodline_cap), int(hc.race_tier) + allow_plus))
                if int(h.tier) > cap_max:
                    violations.append(
                        f"INV-10: alive hero {hid} tier={h.tier} > cap_max={cap_max} (civ {hc.civ_id} rLv.{hc.race_tier}/Cap.{hc.bloodline_cap})"
                    )

    # INV-12: Calamities
    for cal_id, cal in state.calamities.items():
        if int(cal.hp) < 0 or int(cal.hp) > int(cal.max_hp):
            violations.append(f"INV-12: calamity {cal_id} hp={cal.hp} outside [0, {cal.max_hp}]")
        if cal.status == "slain" and int(cal.hp) != 0:
            violations.append(f"INV-12: slain calamity {cal_id} hp={cal.hp} != 0")
        if not allow_forced_calamities:
            if cal.kind in ("world_ender", "apocalypse_god") and int(cal.spawn_year) < 420:
                violations.append(f"INV-12: premature {cal.kind} {cal_id} spawned at year {cal.spawn_year}")
            if cal.kind == "epoch_lord" and int(cal.spawn_year) < 220:
                violations.append(f"INV-12: premature epoch_lord {cal_id} spawned at year {cal.spawn_year}")

    # INV-13: Hegemon validity
    cur_heg = (state.custom_data or {}).get("_current_hegemon")
    if isinstance(cur_heg, dict) and cur_heg.get("civ_id"):
        hcid = str(cur_heg["civ_id"])
        hciv = state.civilizations.get(hcid)
        if hciv is None or not hciv.is_player:
            violations.append(f"INV-13: invalid/non-player hegemon {hcid}")

    # INV-15: Serialization lossless roundtrip
    if check_roundtrip:
        d1 = state.to_dict()
        d2 = CivWorldState.from_dict(d1).to_dict()
        if d1 != d2:
            violations.append("INV-15: CivWorldState.to_dict() <-> from_dict() roundtrip mismatch")

    return violations


def run_chaos_fuzz_rounds(rounds: int = 250, seed: int = 202607) -> dict[str, Any]:
    """Hostile adversarial patch fuzzer injecting extreme/malformed ops and asserting 15 invariants every round."""
    rng = random.Random(seed)
    total_violations: list[str] = []
    ops_executed = 0
    malformed_injected = 0

    with tempfile.TemporaryDirectory() as td:
        cfg = load_world_bible()
        drivers = {sid: OfflineMockSaintessDriver(sid, seed=seed) for sid in cfg["saintesses"]}
        runner = CivRunner(
            config=cfg,
            drivers=drivers,
            run_dir=Path(td) / "chaos_fuzz",
            seed=seed,
            run_id="chaos_fuzz",
            verbose=False,
        )
        state = runner.state
        wm = WorldMaster()
        all_cids = sorted(state.civilizations.keys())
        all_pids = sorted(state.provinces.keys())
        all_sids = sorted(state.saintesses.keys())
        all_rids = sorted(state.relics.keys())

        weird_vals: list[Any] = [None, True, False, "大量", "四阶", "+500", "-999999", "12.0", [], {}, float("nan")]
        en_names = ["Sariel", "Aurelius", "Kaelen", "UnknownKnight", "维克托", "罗兰"]
        wonder_names = ["潮音圣殿", "潮汐圣殿", "潮歌圣殿", "叩天雷坛", "星穹观测台", "远古图书馆", ""]

        for r_idx in range(1, rounds + 1):
            if r_idx % 25 == 0:
                CivLedger.advance_time_physics(state, 10)
                CivLedger.update_hegemon(state)

            # Occasionally feed completely non-dict patches (list / str / int / None)
            if rng.random() < 0.08:
                bad_patch: Any = rng.choice([[1, 2, 3], "bad_json", 42, None])
                malformed_injected += 1
                wm._apply_patch_with_retry(
                    state,
                    bad_patch,
                    gm_client=None,
                    base_prompt="chaos",
                    enforce_consent=rng.choice([True, False]),
                )
            else:
                patch: dict[str, Any] = {
                    "summary": rng.choice(
                        [
                            "Chaos round summary in pure English exceeding twenty ASCII letters without Chinese.",
                            "铁炉锻造王国加冕当世霸主，同时Qwen突破至Lv.9，举国欢庆！",
                            "圣历风云突变，诸国暗流涌动。",
                        ]
                    ),
                    "headlines": [
                        rng.choice(
                            [
                                "Pure English headline leaking out of the model without translation!",
                                "绒光奶龙圣国血脉破限至Cap.9，震动大陆！",
                            ]
                        )
                    ],
                    "province_ops": [],
                    "civ_ops": [],
                    "tier_ops": [],
                    "relic_ops": [],
                    "diplomacy_ops": [],
                    "hero_ops": [],
                    "calamity_ops": [],
                }

                # Hostile province ops
                for _ in range(rng.randint(1, 3)):
                    op_kind = rng.choice(["capture", "colonize", "transfer", "add_wonder", "population_delta", "scorched"])
                    pid = rng.choice(all_pids + ["p99_fake"])
                    cid = rng.choice(all_cids + ["", "civ_fake"])
                    if op_kind == "population_delta":
                        patch["province_ops"].append(
                            {
                                "op": "population_delta",
                                "province_id": pid,
                                "delta": rng.choice([-999999, -50000, 999999, "大量", None, True, "+1200"]),
                            }
                        )
                    elif op_kind == "add_wonder":
                        patch["province_ops"].append(
                            {"op": "add_wonder", "province_id": pid, "wonder": rng.choice(wonder_names)}
                        )
                    else:
                        patch["province_ops"].append(
                            {"op": op_kind, "province_id": pid, "to_civ": cid}
                        )

                # Hostile civ ops
                for _ in range(rng.randint(1, 3)):
                    cid = rng.choice(all_cids)
                    ck = rng.choice(["delta", "spend_mana", "evolve_bloodline", "race_tier_up", "add_trait"])
                    if ck == "delta":
                        patch["civ_ops"].append(
                            {
                                "op": "delta",
                                "civ_id": cid,
                                "population_delta": rng.choice([-999999, -30000, 500000, "大量", None, "-5000"]),
                                "mana_delta": rng.choice([-99999, 500, "很多", None]),
                                "faith_delta": rng.choice([-99999, 500, False, "+300"]),
                                "military_delta": rng.choice([-99999, 300, "极强", None]),
                                "bloodline_progress_delta": rng.choice([25, -99, "进度"]),
                                "race_tier_delta": rng.choice([0, 1, 5, "四阶", None]),
                            }
                        )
                    elif ck == "spend_mana":
                        patch["civ_ops"].append({"op": "spend_mana", "civ_id": cid, "amount": rng.choice([100, 99999, "很多"])})
                    elif ck == "evolve_bloodline":
                        patch["civ_ops"].append({"op": "evolve_bloodline", "civ_id": cid})
                    elif ck == "race_tier_up":
                        patch["civ_ops"].append({"op": "race_tier_up", "civ_id": cid, "delta": rng.choice([1, 3, "两阶"])})
                    else:
                        patch["civ_ops"].append({"op": "add_trait", "civ_id": cid, "trait": "测试混沌特质"})

                # Hostile tier ops
                patch["tier_ops"].append(
                    {
                        "saintess_id": rng.choice(all_sids),
                        "target_tier": rng.choice([2, 5, 10, "九阶", None]),
                        "delta": rng.choice([1, 4, "一阶"]),
                    }
                )

                # Hostile diplomacy ops (circular vassalage, duplicate treaties, war vs alliance, bad parties type)
                p_a, p_b = rng.sample(all_cids, 2)
                if rng.random() < 0.12:
                    patch["diplomacy_ops"].append({"op": "sign", "kind": "alliance", "parties": 12345})
                    malformed_injected += 1
                else:
                    dk = rng.choice(["vassal", "alliance", "war", "non_aggression", "diplomatic_ties"])
                    patch["diplomacy_ops"].append(
                        {
                            "op": "declare_war" if dk == "war" else "sign",
                            "kind": dk,
                            "parties": [p_a, p_b],
                            "duration_years": rng.choice([20, "三十年", None, 10]),
                            "terms": f"混沌条约_{r_idx}",
                        }
                    )
                    # Try immediate circular reverse vassalage
                    if dk == "vassal":
                        patch["diplomacy_ops"].append(
                            {"op": "sign", "kind": "vassal", "parties": [p_b, p_a], "terms": "循环附庸攻击"}
                        )

                # Hostile hero ops (English names, extreme tier/age, turn dead hero / extinct civ)
                h_cid = rng.choice(all_cids)
                patch["hero_ops"].append(
                    {
                        "op": "recruit",
                        "civ_id": h_cid,
                        "name": rng.choice(en_names),
                        "title": "混沌战将",
                        "tier": rng.choice([1, 9, "九阶", None]),
                        "age": rng.choice([25, 9999, "古稀", None]),
                        "max_age": rng.choice([80, 99999, "永生"]),
                        "loyalty": rng.choice([80, -50, 500, "死忠"]),
                    }
                )
                if state.heroes:
                    rand_hid = rng.choice(list(state.heroes.keys()))
                    patch["hero_ops"].append(
                        {
                            "op": rng.choice(["promote", "kill", "turn", "embrace"]),
                            "hero_id": rand_hid,
                            "to_civ": rng.choice(all_cids),
                            "loyalty": rng.choice([70, "满值", None]),
                        }
                    )

                # Hostile relic & calamity ops
                patch["relic_ops"].append(
                    {
                        "op": rng.choice(["transfer", "drop"]),
                        "relic_id": rng.choice(all_rids),
                        "to_civ": rng.choice(all_cids),
                    }
                )
                if not state.active_regional_calamities():
                    patch["calamity_ops"].append(
                        {
                            "op": "spawn_regional",
                            "name": "混沌魔潮",
                            "tier": rng.choice([3, 4, 9, "八阶"]),
                            "max_hp": rng.choice([600, "极高", None]),
                            "provinces": [rng.choice(all_pids)],
                        }
                    )
                else:
                    cal_id = state.active_regional_calamities()[0].calamity_id
                    patch["calamity_ops"].append(
                        {
                            "op": rng.choice(["devour_province", "damage"]),
                            "calamity_id": cal_id,
                            "province_id": rng.choice(all_pids),
                            "civ_id": rng.choice(all_cids),
                            "damage": rng.choice([300, 9999, "巨量", None]),
                        }
                    )

                # Occasional weird value in top-level ops list
                if rng.random() < 0.08:
                    patch["civ_ops"] = rng.choice(weird_vals)  # type: ignore[assignment]
                    malformed_injected += 1

                _, applied, _ = wm._apply_patch_with_retry(
                    state,
                    patch,
                    gm_client=None,
                    base_prompt="chaos",
                    enforce_consent=False,
                    dice={"tribulation_d100": rng.randint(1, 100), "evolution_d100": rng.randint(1, 100)},
                )
                wm._reconcile_narrative_with_receipts(
                    state,
                    str(patch.get("summary") or ""),
                    list(patch.get("headlines") or []),
                    applied,
                )
                ops_executed += 1

            CivLedger.check_extinctions(state)
            CivLedger.sync_saintess_racial_resonance(state)
            CivLedger.update_hegemon(state)

            errs = verify_global_invariants(state, check_roundtrip=(r_idx % 50 == 0))
            if errs:
                total_violations.extend([f"[round {r_idx}] {e}" for e in errs])
                break

    return {
        "rounds": rounds,
        "ops_executed": ops_executed,
        "malformed_injected": malformed_injected,
        "violations": total_violations,
        "passed": len(total_violations) == 0,
    }


def _check_atlas_js_syntax(atlas_html_path: Path, work_dir: Path) -> tuple[bool, str]:
    html = atlas_html_path.read_text(encoding="utf-8")
    html_no_svg = html.replace("http://www.w3.org/2000/svg", "")
    if "http://" in html_no_svg or "https://" in html_no_svg:
        return False, "External URL found in atlas.html"
    if "data:image/webp;base64," not in html:
        return False, "Missing embedded terrain webp map"
    node_bin = shutil.which("node")
    if not node_bin:
        return True, "node not installed (skipped syntax check)"
    scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
    if not scripts:
        return False, "No inline <script> found in atlas.html"
    js_tmp = work_dir / "_verify_atlas.js"
    js_tmp.write_text(scripts[-1], encoding="utf-8")
    proc = subprocess.run(
        [node_bin, "--check", str(js_tmp)],
        capture_output=True,
        text=True,
        creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    if proc.returncode != 0:
        return False, f"node --check failed: {proc.stderr}"
    return True, "node --check exit 0"


def run_ep1_seed_matrix(seeds: list[int] | None = None) -> dict[str, Any]:
    """Run 5-seed x 200-year Ep1 offline simulations in TemporaryDirectory() and audit all 15 invariants."""
    seed_list = seeds or [11, 42, 108, 2026, 7777]
    results: list[dict[str, Any]] = []
    all_violations: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        for seed in seed_list:
            t0 = time.perf_counter()
            run_id = f"matrix_s{seed}"
            rc = cli_main(
                [
                    "--offline-mock",
                    "--years", "200",
                    "--seed", str(seed),
                    "--run-id", run_id,
                    "--runs-dir", str(td_path),
                    "--quiet",
                ]
            )
            run_dir = td_path / run_id
            final_data = json.loads((run_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            health = json.loads((run_dir / "health_check.json").read_text(encoding="utf-8"))
            state = CivWorldState.from_dict(final_data)
            errs = verify_global_invariants(state, check_roundtrip=True)
            if rc != 0:
                errs.append(f"CLI exited with code {rc}")
            if health["fog_audit"]["leaks"] != 0:
                errs.append(f"Fog leaks={health['fog_audit']['leaks']}")
            if health["world_enders_spawned"] != 0:
                errs.append(f"Premature World Enders={health['world_enders_spawned']}")

            # Metrics
            heg_hist = health.get("hegemon_history") or []
            reigns: list[int] = []
            for h in heg_hist:
                start_y = int(h.get("year", 0))
                end_y = int(h["end_year"]) if h.get("end_year") is not None else 200
                reigns.append(max(0, end_y - start_y))
            avg_reign = round(sum(reigns) / len(reigns), 1) if reigns else 0.0
            be_count = sum(
                max(0, int(c.bloodline_cap) - int(c.initial_bloodline_cap))
                for c in state.civilizations.values()
                if c.is_player
            )
            neutrals_alive = sum(
                1 for c in state.civilizations.values() if (not c.is_player) and c.status != "extinct"
            )
            players_alive = sum(
                1 for c in state.civilizations.values() if c.is_player and c.status != "extinct"
            )
            if errs:
                all_violations.extend([f"[seed {seed}] {e}" for e in errs])
            results.append(
                {
                    "seed": seed,
                    "elapsed_s": round(time.perf_counter() - t0, 2),
                    "players_alive": players_alive,
                    "neutrals_alive": neutrals_alive,
                    "neutral_survival_pct": round(neutrals_alive * 100.0 / 10.0, 1),
                    "hegemon_shifts": len(heg_hist),
                    "avg_reign_years": avg_reign,
                    "bloodline_breakthroughs": be_count,
                    "regional_calamities": health.get("regional_calamities_spawned", 0),
                    "world_enders": health.get("world_enders_spawned", 0),
                    "fog_leaks": health["fog_audit"]["leaks"],
                    "violations": errs,
                }
            )

    return {
        "seeds": seed_list,
        "runs": results,
        "total_violations": len(all_violations),
        "violations": all_violations,
        "passed": len(all_violations) == 0,
    }


def run_millennial_1000y_relay(seed: int = 2026) -> dict[str, Any]:
    """Full 1,000-year 5-episode CLI --resume relay (0->200->400->600->800->1000) in TemporaryDirectory()."""
    t0 = time.perf_counter()
    episode_summaries: list[dict[str, Any]] = []
    violations: list[str] = []

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        run_id = f"millennial_1000y_s{seed}"
        run_dir = td_path / run_id

        for ep_idx, target_y in enumerate((200, 400, 600, 800, 1000), start=1):
            if ep_idx == 1:
                argv = [
                    "--offline-mock",
                    "--years", str(target_y),
                    "--seed", str(seed),
                    "--run-id", run_id,
                    "--runs-dir", str(td_path),
                    "--quiet",
                ]
            else:
                argv = [
                    "--offline-mock",
                    "--resume", str(run_dir),
                    "--years", str(target_y),
                    "--quiet",
                ]
            rc = cli_main(argv)
            if rc != 0:
                violations.append(f"[Ep{ep_idx} Y{target_y}] CLI exit code {rc}")
                break

            snap_raw = json.loads((run_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            health = json.loads((run_dir / "health_check.json").read_text(encoding="utf-8"))
            state = CivWorldState.from_dict(snap_raw)
            ep_errs = verify_global_invariants(state, check_roundtrip=True)
            if health["years_completed"] != target_y:
                ep_errs.append(f"years_completed={health['years_completed']} != {target_y}")
            if health["fog_audit"]["leaks"] != 0:
                ep_errs.append(f"fog leaks={health['fog_audit']['leaks']}")
            if ep_errs:
                violations.extend([f"[Ep{ep_idx} Y{target_y}] {e}" for e in ep_errs])

            episode_summaries.append(
                {
                    "episode": ep_idx,
                    "target_year": target_y,
                    "saintesses_alive": health["saintesses_alive_count"],
                    "top_tier": CivLedger.continent_top_tier(state),
                    "demigods": len(health.get("saintesses_demigod") or []),
                    "true_gods": len(health.get("saintesses_god") or []),
                    "regional_spawned": health.get("regional_calamities_spawned", 0),
                    "epoch_lord_spawned": health.get("epoch_lords_spawned", 0),
                    "world_ender_spawned": health.get("world_enders_spawned", 0),
                    "hegemon_shifts": health.get("hegemon_shifts_count", 0),
                    "fog_leaks": health["fog_audit"]["leaks"],
                    "violations_count": len(ep_errs),
                }
            )

        # Final 1000y atlas & 4-tier calamity distribution audit
        atlas_path = run_dir / "atlas.html"
        atlas_ok, atlas_msg = _check_atlas_js_syntax(atlas_path, td_path)
        if not atlas_ok:
            violations.append(f"[1000y atlas] {atlas_msg}")

        atlas_html = atlas_path.read_text(encoding="utf-8")
        m_json = re.search(r'<script id="atlas-data" type="application/json">(.*?)</script>', atlas_html, re.DOTALL)
        ep_count_js = 0
        if m_json:
            emb = json.loads(m_json.group(1).replace("<\\/", "</"))
            ep_years = max(50, int(emb.get("episode_years", 200)))
            max_yr = emb["snapshots"][-1]["year"] if emb.get("snapshots") else 0
            ep_count_js = max(1, (max_yr + ep_years - 1) // ep_years)
            if emb.get("final_year") != 1000 or ep_count_js != 5:
                violations.append(f"[1000y atlas] final_year={emb.get('final_year')}, ep_count={ep_count_js}")
        else:
            violations.append("[1000y atlas] missing embedded atlas-data JSON")

        final_state = CivWorldState.from_dict(
            json.loads((run_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
        )
        cal_dist = {
            "regional": sum(1 for c in final_state.calamities.values() if c.kind == "regional"),
            "epoch_lord": sum(1 for c in final_state.calamities.values() if c.kind == "epoch_lord"),
            "world_ender": sum(1 for c in final_state.calamities.values() if c.kind == "world_ender"),
            "apocalypse_god": sum(1 for c in final_state.calamities.values() if c.kind == "apocalypse_god"),
        }
        be_total = sum(
            max(0, int(c.bloodline_cap) - int(c.initial_bloodline_cap))
            for c in final_state.civilizations.values()
            if c.is_player
        )
        demigods_final = [s.saintess_id for s in final_state.saintesses.values() if s.tier == 9]
        gods_final = [s.saintess_id for s in final_state.saintesses.values() if s.tier >= 10]
        neutrals_alive = sum(
            1 for c in final_state.civilizations.values() if (not c.is_player) and c.status != "extinct"
        )

    return {
        "seed": seed,
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "episodes": episode_summaries,
        "calamity_distribution": cal_dist,
        "bloodline_breakthroughs_total": be_total,
        "demigods": demigods_final,
        "true_gods": gods_final,
        "neutrals_alive": neutrals_alive,
        "atlas_episodes_buttons": ep_count_js,
        "atlas_check": atlas_msg,
        "violations": violations,
        "passed": len(violations) == 0,
    }


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    print("======================================================================")
    print("《星骸纪元：九圣女文明史》v3.1 全离线对抗混沌 + 5种子矩阵 + 千年五期压测")
    print("======================================================================")

    print("\n[1/3] 运行 500 轮随机对抗/混沌模糊测试（Chaos/Fuzz Patch Fuzzer）...")
    fuzz = run_chaos_fuzz_rounds(rounds=500, seed=202607)
    print(
        f"  -> rounds={fuzz['rounds']} | ops_applied={fuzz['ops_executed']} | "
        f"malformed_injected={fuzz['malformed_injected']} | violations={len(fuzz['violations'])} | "
        f"PASS={fuzz['passed']}"
    )
    if fuzz["violations"]:
        for v in fuzz["violations"][:10]:
            print(f"     [FAIL] {v}")

    print("\n[2/3] 运行 5 种子 × 200 年第 1 期离线压测矩阵（seeds=11,42,108,2026,7777）...")
    matrix = run_ep1_seed_matrix([11, 42, 108, 2026, 7777])
    for r in matrix["runs"]:
        print(
            f"  - seed={r['seed']:>4} ({r['elapsed_s']:>5.2f}s) | 圣女存活={r['players_alive']}/9 | "
            f"中立存活={r['neutrals_alive']}/10 ({r['neutral_survival_pct']}%) | 霸主更迭={r['hegemon_shifts']}任"
            f"(均在位{r['avg_reign_years']}年) | 血脉破限={r['bloodline_breakthroughs']}次 | "
            f"区域天灾={r['regional_calamities']} | 世界毁灭者={r['world_enders']} | "
            f"迷雾泄露={r['fog_leaks']} | 违背={len(r['violations'])}"
        )
    print(f"  -> 5-Seed Matrix Total Violations = {matrix['total_violations']} | PASS={matrix['passed']}")

    print("\n[3/3] 运行 1,000 年五期无损 --resume 接力压测（0→200→400→600→800→1000）...")
    relay = run_millennial_1000y_relay(seed=2026)
    for ep in relay["episodes"]:
        print(
            f"  - 第{ep['episode']}期 (Y{ep['target_year']:>4}) | 存活圣女={ep['saintesses_alive']}/9 | "
            f"最高阶=Lv.{ep['top_tier']} | 半神={ep['demigods']} | 真神={ep['true_gods']} | "
            f"霸主更迭={ep['hegemon_shifts']}任 | 区域={ep['regional_spawned']} 领主={ep['epoch_lord_spawned']} 灭世={ep['world_ender_spawned']} | "
            f"迷雾泄露={ep['fog_leaks']} | 违背={ep['violations_count']}"
        )
    print(
        f"  -> 1000y 终局汇总 ({relay['elapsed_s']}s): 四档天灾分布={relay['calamity_distribution']} | "
        f"总破限={relay['bloodline_breakthroughs_total']}次 | 半神={relay['demigods']} | 真神={relay['true_gods']} | "
        f"中立存活={relay['neutrals_alive']}/10 | atlas分期={relay['atlas_episodes_buttons']}期 ({relay['atlas_check']}) | "
        f"违背={len(relay['violations'])} | PASS={relay['passed']}"
    )
    if relay["violations"]:
        for v in relay["violations"][:10]:
            print(f"     [FAIL] {v}")

    total_all_violations = (
        len(fuzz["violations"]) + matrix["total_violations"] + len(relay["violations"])
    )
    print("\n======================================================================")
    print(f"SUMMARY: 15条全局硬不变量总违背次数 = {total_all_violations} | ALL_PASS = {total_all_violations == 0}")
    print("======================================================================")
    return 0 if total_all_violations == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
