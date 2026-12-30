# -*- coding: utf-8 -*-
"""
Comprehensive Unit & E2E Test Suite for 《星骸纪元：九圣女文明史》 (`civ_engine` v3.1).

Covers 44 test suites:
 1-33. Core v3.0 9-Saintess + 10-Neutral topology, 12 worldview physical laws, lifespan/slumber,
       Tier 1-10 gates, extinction closure, World Ender coalition slay, dual Fog-of-War,
       bilateral consent, offline CLI E2E + lossless `--resume`, dual profiles, `SeatPausedError`,
       differentiated bloodlines & maturation curves, population sync, relic migration, hero dedup,
       hegemon shift, P1-A/B/C/D & P2-A/B invariants.
34-41. v3.1 22-Bug Comprehensive Regression Suites (Bugs #1-#22):
       Pop floors & zero ghost extinction, proportional pop split & negative resource clamps,
       vassal liberation / circular guard / treaty dedup / peace-ends-war, capital uniqueness,
       mid-decade bell front-insertion / resonance timing / event completeness / mortal end,
       strict hero tier <= race_tier & English localization / wonder suffix dedup / Law 2 siege,
       imperial overstretch 30y grace / free-text hallucination & English guard / malformed JSON,
       and Atlas fallen tombstone offset + JS syntax check.
42.    250-round Hostile Adversarial Chaos / Patch Fuzzer (15 global hard invariants).
43.    5-Seed x 200-Year Ep1 Offline Matrix (seeds 11, 42, 108, 2026, 7777).
44.    Full 1,000-Year 5-Episode Lossless CLI `--resume` Relay (0->200->400->600->800->1000).
"""
from __future__ import annotations

import collections
import copy
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

import yaml

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from civ_engine.fog import audit_fog, build_saintess_briefing, compute_visible_provinces
from civ_engine.ledger import (
    MIN_DEVOUR_PROVINCE_POP,
    MIN_OWNED_PROVINCE_POP,
    CivLedger,
    EpochDiceRoller,
)
from civ_engine.models import AstralMessage, Calamity, CivWorldState, Hero, Saintess, Treaty
from civ_engine.reporter import audit_health, build_leaderboard, export_chronicle_report
from civ_engine.runner import CivRunner
from civ_engine.world_master import (
    NARRATOR_SYSTEM_PROMPT,
    WORLD_MASTER_SYSTEM_PROMPT,
    WorldMaster,
    _format_civ_permission_tags,
)
from tests.stress_sim_v31 import (
    run_chaos_fuzz_rounds,
    run_ep1_seed_matrix,
    run_millennial_1000y_relay,
    verify_global_invariants,
)
from participants.agent_cli import (
    CREATE_NO_WINDOW,
    AgentCLIDriver,
    SandboxManager,
    _is_retryable_cli_error,
    build_cli_command,
    parse_cli_output,
)
from participants.base import EncounterContext, ParticipantReply, SeatPausedError, TurnContext
from participants.doubao_work import DoubaoWorkDriver, parse_doubao_work_output
from participants.factory import build_drivers
from participants.llm_api import LLMAPIDriver
from run_chronicle import OfflineMockSaintessDriver, main as cli_main

WORLD_BIBLE_PATH = ROOT_DIR / "world_bible_aether.yaml"


def _load_world_bible() -> dict[str, Any]:
    return yaml.safe_load(WORLD_BIBLE_PATH.read_text(encoding="utf-8"))


def _build_fresh_runner(tmpdir: Path, *, seed: int = 42, gm_client: Any = None) -> CivRunner:
    cfg = _load_world_bible()
    drivers = {sid: OfflineMockSaintessDriver(sid, seed=seed) for sid in cfg["saintesses"]}
    return CivRunner(
        config=cfg,
        drivers=drivers,
        run_dir=tmpdir,
        gm_client=gm_client,
        narrator_client=None,
        seed=seed,
        run_id="test_run",
        verbose=False,
    )


class _ScriptedGMClient:
    """Fake 9100 GM client tracking calls, prompts, and stats for deterministic testing."""

    def __init__(self, responses: list[dict[str, Any]], model_name: str = "glm-5.4") -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self._model_name = model_name
        self._prompt_chars = 0
        self._response_chars = 0

    def call_json(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        idx = min(len(self.calls) - 1, len(self._responses) - 1)
        resp = copy.deepcopy(self._responses[idx])
        self._prompt_chars += len(str(kwargs.get("user_prompt") or ""))
        self._response_chars += len(json.dumps(resp, ensure_ascii=False))
        return resp

    def get_stats(self) -> dict[str, Any]:
        tot = self._prompt_chars + self._response_chars
        return {
            "by_model": {
                self._model_name: {
                    "calls": len(self.calls),
                    "errors": 0,
                    "prompt_chars": self._prompt_chars,
                    "response_chars": self._response_chars,
                    "total_chars": tot,
                    "total_latency_ms": len(self.calls) * 20,
                    "estimated_tokens": int(round(tot / 1.8)) if tot else 0,
                }
            }
        }


class _CountingMockDriver(OfflineMockSaintessDriver):
    """Offline driver that reports get_stats() and can raise SeatPausedError at a chosen year."""

    def __init__(
        self,
        actor_id: str,
        *,
        seed: int = 42,
        fail_at_year: int | None = None,
        model_label: str = "mock-9100",
    ) -> None:
        super().__init__(actor_id, seed=seed)
        self.model_label = model_label
        self.fail_at_year = fail_at_year
        self._failed_once = False
        self._calls = 0
        self._prompt_chars = 0
        self._resp_chars = 0

    def _maybe_pause(self, time_str: str) -> None:
        if self.fail_at_year is not None and not self._failed_once:
            m = re.search(r"(\d+)", time_str or "")
            if m and int(m.group(1)) == self.fail_at_year:
                self._failed_once = True
                raise SeatPausedError(self.actor_id, f"Simulated quota pause at Year {self.fail_at_year}")

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        self._maybe_pause(ctx.time_str)
        rep = super().decide_turn(ctx)
        self._calls += 1
        self._prompt_chars += len(ctx.briefing_md)
        self._resp_chars += len(rep.raw_text)
        return rep

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        self._maybe_pause(ctx.time_str)
        rep = super().speak_encounter(ctx)
        self._calls += 1
        self._prompt_chars += len(ctx.briefing_md)
        self._resp_chars += len(rep.raw_text)
        return rep

    def get_stats(self) -> dict[str, Any]:
        tot = self._prompt_chars + self._resp_chars
        return {
            "by_model": {
                self.model_label: {
                    "calls": self._calls,
                    "errors": 1 if self._failed_once else 0,
                    "prompt_chars": self._prompt_chars,
                    "response_chars": self._resp_chars,
                    "total_chars": tot,
                    "total_latency_ms": self._calls * 10,
                    "estimated_tokens": int(round(tot / 1.8)) if tot else 0,
                }
            }
        }


class TestAetherCivEngine(unittest.TestCase):
    # ------------------------------------------------------------------
    # 1. World Bible v3.0 Topology & 9-Saintess / 10-Neutral Entity Integrity
    # ------------------------------------------------------------------
    def test_01_world_bible_topology_and_entities(self) -> None:
        cfg = _load_world_bible()
        provs = cfg["provinces"]
        self.assertEqual(len(provs), 44)
        self.assertEqual(len(cfg["saintesses"]), 9)
        self.assertEqual(
            set(cfg["saintesses"].keys()),
            {"doubao", "qwen", "gemini", "deepseek", "glm", "kimi", "grok", "claude", "sol"},
        )
        self.assertEqual(len(cfg["neutral_civilizations"]), 10)
        self.assertEqual(len(cfg["relics"]), 14)
        self.assertEqual(len(cfg["world_enders"]), 4)
        pools = cfg.get("calamity_pools") or {}
        for k in ("regional", "epoch_lord", "world_ender", "apocalypse_god"):
            self.assertIn(k, pools)
            self.assertGreaterEqual(len(pools[k]), 1)

        pmap = {p["id"]: p for p in provs}
        self.assertEqual(len(pmap), 44)

        # Coordinates, mana density, symmetry, no self-loops
        for p in provs:
            pid = p["id"]
            self.assertGreaterEqual(p["x"], 40)
            self.assertLessEqual(p["x"], 960)
            self.assertGreaterEqual(p["y"], 40)
            self.assertLessEqual(p["y"], 660)
            self.assertGreaterEqual(p["mana_density"], 1)
            self.assertLessEqual(p["mana_density"], 10)
            self.assertNotIn(pid, p["neighbors"])
            for nb in p["neighbors"]:
                self.assertIn(nb, pmap)
                self.assertIn(pid, pmap[nb]["neighbors"], f"Asymmetric edge {pid} -> {nb}")

        # Single connected component (BFS)
        visited: set[str] = set()
        queue = collections.deque([provs[0]["id"]])
        while queue:
            cur = queue.popleft()
            if cur in visited:
                continue
            visited.add(cur)
            for nb in pmap[cur]["neighbors"]:
                if nb not in visited:
                    queue.append(nb)
        self.assertEqual(len(visited), 44, "Map graph must be 100% connected with zero isolated islands")

        # Exact v3.0 ownership split: 17 Saintess (8x2 + civ_angel x1) + 14 neutral + 13 unclaimed
        player_civs = {s["civ_id"] for s in cfg["saintesses"].values()}
        neutral_civs = set(cfg["neutral_civilizations"].keys())
        self.assertEqual(sum(1 for p in provs if p["initial_owner"] in player_civs), 17)
        self.assertEqual(sum(1 for p in provs if p["initial_owner"] in neutral_civs), 14)
        self.assertEqual(sum(1 for p in provs if not p["initial_owner"]), 13)
        for cid in player_civs:
            expected_cnt = 1 if cid == "civ_angel" else 2
            self.assertEqual(sum(1 for p in provs if p["initial_owner"] == cid), expected_cnt, cid)

        # Population sync on Y0 genesis (via CivLedger.init_state)
        for s in cfg["saintesses"].values():
            cid = s["civ_id"]
            p_sum = sum(p["population"] for p in provs if p["initial_owner"] == cid)
            self.assertEqual(s["initial_population"], p_sum, f"Y0 population mismatch for {cid}")
        for nid, ncfg in cfg["neutral_civilizations"].items():
            p_sum = sum(p["population"] for p in provs if p["initial_owner"] == nid)
            self.assertEqual(ncfg.get("population", ncfg.get("initial_population")), p_sum, f"Y0 population mismatch for {nid}")

        # All 12 terrains present
        expected_terrains = {
            "ocean", "reef", "coast", "plains", "forest", "mountain",
            "volcano", "desert", "tundra", "rift", "sky_spire", "underdark",
        }
        self.assertEqual({p["terrain"] for p in provs}, expected_terrains)

        # All 14 relics sit on valid provinces; all 3 primordial 9-tier divinity shards start sealed!
        sealed_shards = [r for r in cfg["relics"] if r.get("is_divinity_shard")]
        self.assertEqual(len(sealed_shards), 3)
        for r in cfg["relics"]:
            self.assertIn(r["province_id"], pmap)
        for sh in sealed_shards:
            self.assertTrue(sh.get("sealed", False), f"Divinity shard {sh['id']} must start sealed")

    # ------------------------------------------------------------------
    # 2. Lifespan, Slumber (1:1 vs 15:1), Emergency Wake (-3y), Mortal End & Hero Aging
    # ------------------------------------------------------------------
    def test_02_lifespan_slumber_emergency_and_hero_aging(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # DeepSeek awake, Sol sleeping for 30 years
            state.saintesses["deepseek"].state = "awake"
            state.saintesses["deepseek"].lifespan_remaining = 150.0
            CivLedger.put_saintess_to_sleep(state, "sol", 30)
            state.saintesses["sol"].lifespan_remaining = 150.0

            # Give Qwen (civ_human) a low lifespan + an alive hero to test mortal end + torch inheritance
            state.saintesses["qwen"].state = "awake"
            state.saintesses["qwen"].lifespan_remaining = 8.0
            state.civilizations["civ_human"].bloodline_cap = 6
            state.civilizations["civ_human"].race_tier = 4
            state.civilizations["civ_mermaid"].race_tier = 3
            CivLedger.apply_hero_ops(
                state,
                [
                    {
                        "op": "recruit",
                        "hero_id": "h_qwen_1",
                        "civ_id": "civ_human",
                        "name": "亚瑟",
                        "title": "白银圣骑士",
                        "tier": 5,
                        "age": 30,
                        "max_age": 80,
                    },
                    {
                        "op": "recruit",
                        "hero_id": "h_old_1",
                        "civ_id": "civ_mermaid",
                        "name": "老潮汐法师",
                        "title": "大长老",
                        "tier": 4,
                        "age": 45,
                        "max_age": 120,
                    },
                ],
            )
            # Simulate an already-aged elder approaching natural lifespan end
            state.heroes["h_old_1"].age = 75
            state.heroes["h_old_1"].max_age = 85

            # Advance 15 years
            res = CivLedger.advance_time_physics(state, 15)
            self.assertEqual(state.year, 15)
            # Awake drains 1:1 -> 150 - 15 = 135.0
            self.assertAlmostEqual(state.saintesses["deepseek"].lifespan_remaining, 135.0, places=1)
            # Sleeping drains 15:1 -> 150 - 15/15 = 149.0
            self.assertAlmostEqual(state.saintesses["sol"].lifespan_remaining, 149.0, places=1)
            # Qwen hit 0 lifespan -> SAINTESS_MORTAL_END + hero torch inherited (+1 divine spark up to min(cap, race_tier+1))
            # Note (v3.1 Bug #15): Ordinary recruit clamped h_qwen_1 to race_tier=4; torch inheritance grants +1 -> 5!
            self.assertEqual(state.saintesses["qwen"].state, "fallen")
            self.assertEqual(state.saintesses["qwen"].lifespan_remaining, 0.0)
            self.assertTrue(any(m["saintess_id"] == "qwen" and m["torch_successor"]["hero_id"] == "h_qwen_1" for m in res["mortal_ends"]))
            self.assertEqual(state.heroes["h_qwen_1"].tier, 5)
            # Old hero aged 75 + 15 = 90 >= 85 -> natural death with eulogy
            self.assertEqual(state.heroes["h_old_1"].status, "dead")
            self.assertTrue(any(h["hero_id"] == "h_old_1" for h in res["hero_deaths"]))

            # Emergency wakeup on sleeping Sol -> -3.0 years backlash
            wres = CivLedger.apply_emergency_wakeup(state, "sol", "龙脊圣峰遇袭", apply_penalty=True)
            self.assertTrue(wres["ok"])
            self.assertEqual(wres["penalty_years"], 3.0)
            self.assertAlmostEqual(state.saintesses["sol"].lifespan_remaining, 146.0, places=1)
            self.assertEqual(state.saintesses["sol"].state, "awake")
            self.assertEqual(state.saintesses["sol"].emergency_wake_count, 1)

    # ------------------------------------------------------------------
    # 3. Tier 1-10 Hard Gates & True God Immortality (v3.0 Millennial Calibration)
    # ------------------------------------------------------------------
    def test_03_tier_gates_demigod_true_god_and_immortality(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            s = state.saintesses["sol"]
            civ = state.civilizations[s.civ_id]
            # v3.0 calibrated initial lifespan = 150.0
            self.assertAlmostEqual(s.lifespan_remaining, 150.0, places=1)

            # (a) Reject multi-tier jump (1 -> 3)
            r_jump = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "target_tier": 3}], acting_sid="sol")
            self.assertFalse(r_jump[0]["ok"])
            self.assertEqual(r_jump[0]["status"], "TIER_JUMP_REJECTED")
            self.assertEqual(s.tier, 1)

            # (b) Normal +1 (1 -> 2) adds +30y lifespan (v3.0 table) and sets last_ascension_year
            r_up = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "delta": 1}], acting_sid="sol")
            self.assertTrue(r_up[0]["ok"])
            self.assertEqual(s.tier, 2)
            self.assertAlmostEqual(s.lifespan_remaining, 180.0, places=1)
            self.assertEqual(s.last_ascension_year, 0)

            # (c) Tier 8 -> 9 Demigod gate: requires bloodline_cap>=8, race_tier>=7, >=1 UNSEALED relic, faith>=900, cooldown
            state.year = 600
            s.tier = 8
            s.last_ascension_year = 500
            civ.bloodline_cap = 8
            civ.race_tier = 7
            civ.faith = 300
            civ.mana_crystals = 3000
            # Sealed divinity shard alone does NOT count!
            state.relics["relic_divinity_shard_west"].owner_civ_id = civ.civ_id
            state.relics["relic_divinity_shard_west"].sealed = True
            r_dg_fail = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "delta": 1}], acting_sid="sol")
            self.assertFalse(r_dg_fail[0]["ok"])
            self.assertEqual(r_dg_fail[0]["status"], "DEMIGOD_PREREQ_UNMET")

            # Meets all Demigod prerequisites (1 unsealed relic + faith >= 900) -> succeeds and adds +600y lifespan!
            state.relics["relic_worldtree_branch"].owner_civ_id = civ.civ_id
            state.relics["relic_worldtree_branch"].sealed = False
            civ.faith = 1100
            before_life = s.lifespan_remaining
            r_dg_ok = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "delta": 1}], acting_sid="sol")
            self.assertTrue(r_dg_ok[0]["ok"])
            self.assertEqual(r_dg_ok[0]["status"], "ASCENDED_DEMIGOD")
            self.assertEqual(s.tier, 9)
            self.assertAlmostEqual(s.lifespan_remaining, before_life + 600.0, places=1)

            # (d) Tier 9 -> 10 True God gate: requires >=2 UNSEALED relics, faith>=1500, cooldown>=50
            state.year = 660
            civ.bloodline_cap = 9
            civ.race_tier = 8
            civ.faith = 2000
            civ.mana_crystals = 3000
            # Only 1 unsealed relic (divinity shard still sealed!) -> MUST fail TRUE_GOD_PREREQ_UNMET!
            r_god_fail = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "delta": 1}], acting_sid="sol")
            self.assertFalse(r_god_fail[0]["ok"])
            self.assertEqual(r_god_fail[0]["status"], "TRUE_GOD_PREREQ_UNMET")

            # Unseal the 2nd relic -> succeeds -> ascended_god + 99999.0 immortal!
            state.relics["relic_divinity_shard_west"].sealed = False
            r_god_ok = CivLedger.apply_tier_ops(state, [{"saintess_id": "sol", "delta": 1}], acting_sid="sol")
            self.assertTrue(r_god_ok[0]["ok"])
            self.assertEqual(r_god_ok[0]["status"], "ASCENDED_TRUE_GOD")
            self.assertEqual(s.tier, 10)
            self.assertEqual(s.state, "ascended_god")
            self.assertEqual(s.lifespan_remaining, 99999.0)

            # Advancing 100 years does NOT drain True God's lifespan
            CivLedger.advance_time_physics(state, 100)
            self.assertEqual(s.lifespan_remaining, 99999.0)
            self.assertEqual(s.state, "ascended_god")

    # ------------------------------------------------------------------
    # 4. Civilization Extinction Closure (Law 4 Adjacent Conquest Chain)
    # ------------------------------------------------------------------
    def test_04_extinction_confiscation_and_no_reawakening(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            # Give Gemini a relic first
            state.relics["relic_starmoon_watch"].owner_civ_id = "civ_catfolk"
            state.relics["relic_starmoon_watch"].province_id = "p11_starmoon_oasis"

            # Give GLM border staging province p37_amber_orchard (adjacent to p12_mirage_bazaar -> p11_starmoon_oasis)
            state.provinces["p37_amber_orchard"].owner_civ_id = "civ_fox"
            CivLedger.sync_civ_populations(state)

            # GLM conquers both of Gemini's provinces along adjacent path p37 -> p12 -> p11
            last_conq: dict[str, str] = {}
            recs = CivLedger.apply_province_ops(
                state,
                [
                    {"op": "capture", "province_id": "p12_mirage_bazaar", "to_civ": "civ_fox"},
                    {"op": "capture", "province_id": "p11_starmoon_oasis", "to_civ": "civ_fox"},
                ],
                last_conquerors=last_conq,
            )
            self.assertTrue(all(r["ok"] for r in recs), f"Unexpected capture failure: {recs}")
            exts = CivLedger.check_extinctions(state, last_conquerors=last_conq)
            self.assertEqual(len(exts), 1)
            self.assertEqual(exts[0]["civ_id"], "civ_catfolk")
            self.assertEqual(exts[0]["conqueror_civ_id"], "civ_fox")
            self.assertEqual(state.civilizations["civ_catfolk"].status, "extinct")
            self.assertEqual(state.saintesses["gemini"].state, "fallen")
            self.assertFalse(state.saintesses["gemini"].is_alive())
            # Relic confiscated by conqueror GLM!
            self.assertEqual(state.relics["relic_starmoon_watch"].owner_civ_id, "civ_fox")
            # Emergency wakeup on fallen Saintess is strictly rejected
            w = CivLedger.apply_emergency_wakeup(state, "gemini", "企图诈尸")
            self.assertFalse(w["ok"])
            self.assertEqual(w["status"], "SAINTESS_UNAVAILABLE")

    # ------------------------------------------------------------------
    # 5. World Ender Boss Spawn (Law 1 Unlocked), Forced All-Wake, Coalition Kill & Shard Drop
    # ------------------------------------------------------------------
    def test_05_world_ender_spawn_alarm_slay_and_shard_drop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Advance to High-Tier Era (Year 500, top_tier >= 7) so Law 1 permits World Ender & Law 2 allows kill
            state.year = 500
            state.saintesses["sol"].tier = 8
            state.civilizations["civ_dragon"].race_tier = 8
            state.saintesses["deepseek"].tier = 7
            state.civilizations["civ_mermaid"].race_tier = 7

            # Put all 9 Saintesses into slumber
            for sid in state.saintesses:
                CivLedger.put_saintess_to_sleep(state, sid, 40)
            self.assertTrue(all(s.state == "sleeping" for s in state.saintesses.values()))

            # Spawn a World Ender boss (unlocked at Year 500 + top_tier 8)
            boss = CivLedger.spawn_world_ender(state, random.Random(7))
            self.assertIsNotNone(boss)
            assert boss is not None
            self.assertEqual(boss.kind, "world_ender")
            self.assertEqual(boss.status, "active")

            # Planetary alarm wakes ALL 9 living Saintesses without penalty
            for sid in state.saintesses:
                res = CivLedger.apply_emergency_wakeup(state, sid, "末日警钟", apply_penalty=False)
                self.assertTrue(res["ok"])
                self.assertEqual(res["penalty_years"], 0.0)
                self.assertEqual(state.saintesses[sid].state, "awake")

            # High-tier coalition deals damage until HP reaches 0 -> BOSS_SLAIN + unsealed divinity shard dropped to Sol
            r1 = CivLedger.apply_calamity_ops(
                state,
                [
                    {"op": "damage", "calamity_id": boss.calamity_id, "civ_id": "civ_mermaid", "damage": 1200},
                    {"op": "damage", "calamity_id": boss.calamity_id, "civ_id": "civ_dragon", "damage": boss.max_hp},
                ],
            )
            self.assertEqual(r1[0]["status"], "CALAMITY_DAMAGED")
            self.assertEqual(r1[1]["status"], "BOSS_SLAIN")
            self.assertEqual(boss.status, "slain")
            self.assertEqual(boss.hp, 0)
            self.assertEqual(r1[1]["winner_civ_id"], "civ_dragon")
            reward_rid = r1[1]["reward_relic_id"]
            self.assertTrue(reward_rid in state.relics)
            self.assertEqual(state.relics[reward_rid].owner_civ_id, "civ_dragon")
            self.assertTrue(state.relics[reward_rid].is_divinity_shard)
            self.assertFalse(state.relics[reward_rid].sealed)

    # ------------------------------------------------------------------
    # 6. Dual Fog-of-War Isolation & Runtime Leak Auditor (`twin_message_skips`)
    # ------------------------------------------------------------------
    def test_06_fog_of_war_isolation_and_audit_twin_skips(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Plant secret private card line, secret marker, secret treaty, and private astral letters
            state.saintesses["grok"].private_card_md += "\n- 绝密暗血突袭计划代号猩红月蚀将在圣历三十年奇袭云巅浮岛！"
            state.saintesses["grok"].meta["secret_marker"] = "ULTRA_SECRET_GROK_TOKEN_999"
            secret_msg = "绝密单线联络：咱们趁深海王庭圣眠时联手瓜分人皇万民玉玺与黄金平原！"
            state.saintesses["grok"].add_message(
                AstralMessage("m_secret_1", 10, "glm", "grok", secret_msg, read=False)
            )
            # Secret bilateral treaty between GLM and Grok (is_public=False)
            state.treaties["tr_secret_fox_vamp"] = Treaty(
                treaty_id="tr_secret_fox_vamp",
                kind="alliance",
                parties=["civ_fox", "civ_vampire"],
                terms="狐族与血族暗中瓜分中央黄金平原之秘密同盟协议",
                signed_year=10,
                status="active",
                is_public=False,
            )
            # Twin broadcast: Qwen sends the exact same invitation to both DeepSeek and Sol
            twin_text = "星界群发密邀：本十年星界议会诚邀共商抗击极北亡灵古国大计！"
            state.saintesses["deepseek"].add_message(
                AstralMessage("m_twin_1", 10, "qwen", "deepseek", twin_text, read=False)
            )
            state.saintesses["sol"].add_message(
                AstralMessage("m_twin_2", 10, "qwen", "sol", twin_text, read=False)
            )

            # DeepSeek's briefing must have ZERO leaks AND trigger twin_message_skips >= 1
            brief_ds = build_saintess_briefing(state, "deepseek", runner.events)
            audit_store: dict[str, Any] = {}
            res = audit_fog(state, "deepseek", brief_ds, audit_store=audit_store)
            self.assertTrue(res["ok"], f"Unexpected leaks: {res['leaks']}")
            self.assertEqual(audit_store["leaks"], 0)
            self.assertGreaterEqual(res["twin_message_skips"], 1)
            self.assertNotIn("tr_secret_fox_vamp", brief_ds)
            self.assertNotIn(secret_msg, brief_ds)
            self.assertNotIn("ULTRA_SECRET_GROK_TOKEN_999", brief_ds)

            # Verify geographic fog hides distant province exact details
            owned, border, intel = compute_visible_provinces(state, "deepseek")
            self.assertNotIn("p39_crimson_maple", owned | border | intel)
            self.assertNotIn("p39_crimson_maple", brief_ds)

            # Injecting a leaked secret into a tampered briefing MUST be caught by audit_fog!
            tampered = brief_ds + "\n" + secret_msg + "\ntr_secret_fox_vamp\nULTRA_SECRET_GROK_TOKEN_999"
            bad_res = audit_fog(state, "deepseek", tampered)
            self.assertFalse(bad_res["ok"])
            kinds = {lk["kind"] for lk in bad_res["leaks"]}
            self.assertIn("third_party_inbox_leak", kinds)
            self.assertIn("private_treaty_leak", kinds)
            self.assertIn("secret_marker_leak", kinds)

    # ------------------------------------------------------------------
    # 7. Anti-Unilateral Bilateral Treaty Guard + Atomic Rollback + 1-Round GM Retry
    # ------------------------------------------------------------------
    def test_07_anti_unilateral_treaty_and_atomic_gm_retry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gm = _ScriptedGMClient(
                [
                    {
                        "summary": "试图强签同盟并跨两阶飞升",
                        "civ_ops": [{"op": "delta", "civ_id": "civ_mermaid", "mana_delta": 500}],
                        "tier_ops": [{"saintess_id": "deepseek", "target_tier": 3}],
                        "diplomacy_ops": [
                            {
                                "op": "sign",
                                "kind": "alliance",
                                "parties": ["civ_mermaid", "civ_dragon"],
                                "terms": "单方面强绑龙族同盟",
                            }
                        ],
                        "slumber_ops": {"sleep_years": 20},
                    },
                    {
                        "summary": "已按规纠偏：稳健突破至 2 阶并改发星界密信邀约龙族结盟",
                        "civ_ops": [{"op": "delta", "civ_id": "civ_mermaid", "mana_delta": 120}],
                        "tier_ops": [{"saintess_id": "deepseek", "delta": 1, "reason": "合规晋升2阶"}],
                        "diplomacy_ops": [],
                        "astral_messages": [{"to": "sol", "content": "愿与赤金古龙圣庭商议海陆盟约！"}],
                        "slumber_ops": {"sleep_years": 20},
                    },
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm)
            state = runner.state
            mana_before = state.civilizations["civ_mermaid"].mana_crystals

            wm = WorldMaster()
            res = wm.resolve_saintess_descent(
                state,
                "deepseek",
                "我要和龙族结盟并冲击破境，然后圣眠 20 年。",
                {"action_d100": 80, "war_d100": 60, "tribulation_d100": 85, "relic_d100": 50},
                gm_client=gm,
            )
            self.assertTrue(res["gm_retried"])
            self.assertEqual(len(gm.calls), 2)
            self.assertIn("UNAUTHORIZED_BILATERAL_TREATY", gm.calls[1]["user_prompt"])
            self.assertIn("TIER_JUMP_REJECTED", gm.calls[1]["user_prompt"])
            # Atomic rollback proved: mana gained +120 and spent 80 for Lv.2 ascension -> net +40!
            self.assertEqual(state.civilizations["civ_mermaid"].mana_crystals, mana_before + 120 - 80)
            self.assertEqual(state.saintesses["deepseek"].tier, 2)
            self.assertEqual(len(state.treaties), 0)
            self.assertEqual(len(state.saintesses["sol"].inbox), 1)
            # Law 9 awake drain: 150 + 30 (Lv.2) - 3.0 (normal descent awake drain) = 177.0!
            self.assertAlmostEqual(state.saintesses["deepseek"].lifespan_remaining, 177.0, places=1)

            # Solo unilateral declare_war IS permitted!
            war_rec = CivLedger.apply_diplomacy_ops(
                state,
                [{"op": "declare_war", "parties": ["civ_mermaid", "civ_fox"], "terms": "海陆关税之战"}],
                acting_civ_id="civ_mermaid",
                enforce_consent=True,
            )
            self.assertTrue(war_rec[0]["ok"])
            self.assertEqual(war_rec[0]["status"], "WAR_DECLARED")

    # ------------------------------------------------------------------
    # 8. --offline-mock 100-Year E2E CLI Run + Atlas HTML JSON, Terrain Map & JS Syntax Check
    # ------------------------------------------------------------------
    def test_08_offline_mock_100y_cli_and_atlas_validation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rc = cli_main(
                [
                    "--offline-mock",
                    "--years", "100",
                    "--seed", "42",
                    "--run-id", "e2e_100y_smoke",
                    "--runs-dir", td,
                    "--quiet",
                ]
            )
            self.assertEqual(rc, 0)
            run_dir = Path(td) / "e2e_100y_smoke"
            report_p = run_dir / "chronicle_report.md"
            health_p = run_dir / "health_check.json"
            snaps_p = run_dir / "atlas_snapshots.json"
            atlas_p = run_dir / "atlas.html"

            for p in (report_p, health_p, snaps_p, atlas_p):
                self.assertTrue(p.is_file(), f"Missing output artifact: {p}")

            health = json.loads(health_p.read_text(encoding="utf-8"))
            self.assertEqual(health["status"], "COMPLETED")
            self.assertEqual(health["years_completed"], 100)
            self.assertEqual(health["provinces_total"], 44)
            self.assertTrue(health["fog_audit"]["ok"])
            self.assertEqual(health["fog_audit"]["leaks"], 0)
            self.assertGreaterEqual(health["fog_audit"]["checks"], 18)
            self.assertEqual(health["world_enders_spawned"], 0, "Law 1: zero World Enders in Y0-Y100")
            self.assertIsNotNone(health.get("current_hegemon"))

            snaps = json.loads(snaps_p.read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(snaps), 12)
            self.assertEqual(snaps[0]["year"], 0)
            self.assertEqual(snaps[-1]["year"], 100)

            # Validate atlas.html: zero external links, embedded terrain webp map, valid JSON, valid JS!
            html = atlas_p.read_text(encoding="utf-8")
            html_no_svg_ns = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_no_svg_ns)
            self.assertNotIn("https://", html_no_svg_ns)
            self.assertNotRegex(html, r"<script[^>]+src=")
            self.assertNotRegex(html, r"<link[^>]+href=")
            self.assertIn("data:image/webp;base64,", html, "Hand-painted terrain map must remain embedded offline")
            self.assertIn("九圣女文明史", html)

            m_json = re.search(r'<script id="atlas-data" type="application/json">(.*?)</script>', html, re.DOTALL)
            self.assertIsNotNone(m_json)
            assert m_json is not None
            embedded = json.loads(m_json.group(1).replace("<\\/", "</"))
            self.assertEqual(len(embedded["static_provinces"]), 44)
            self.assertEqual(len(embedded["snapshots"][-1]["saintesses"]), 9)
            self.assertEqual(embedded["final_year"], 100)

            node_bin = shutil.which("node")
            if node_bin:
                scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
                self.assertTrue(len(scripts) >= 1)
                js_tmp = Path(td) / "_check_atlas.js"
                js_tmp.write_text(scripts[-1], encoding="utf-8")
                proc = subprocess.run(
                    [node_bin, "--check", str(js_tmp)],
                    capture_output=True,
                    text=True,
                    creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self.assertEqual(proc.returncode, 0, f"JS syntax error in atlas.html: {proc.stderr}")

    # ------------------------------------------------------------------
    # 9. Year 40 PAUSED_SEALED Interruption + Lossless --resume to Year 100
    # ------------------------------------------------------------------
    def test_09_pause_at_year40_and_lossless_resume_to_100(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            run_dir = Path(td) / "resume_y40_to_y100"
            cfg = _load_world_bible()

            drivers_p1 = {
                sid: _CountingMockDriver(sid, seed=108, fail_at_year=40, model_label="mock-seat")
                for sid in cfg["saintesses"]
            }
            runner1 = CivRunner(
                config=cfg,
                drivers=drivers_p1,
                run_dir=run_dir,
                seed=108,
                run_id="resume_y40_to_y100",
                verbose=False,
            )
            res1 = runner1.run(max_years=100)
            self.assertEqual(res1["status"], "PAUSED_SEALED")
            self.assertEqual(runner1.state.year, 40)
            calls_before_pause = res1["health"]["client_stats"]["total_calls"]
            self.assertGreater(calls_before_pause, 0)
            latest_snap = run_dir / "snapshots" / "latest.json"
            self.assertTrue(latest_snap.is_file())

            drivers_p2 = {
                sid: _CountingMockDriver(sid, seed=108, fail_at_year=None, model_label="mock-seat")
                for sid in cfg["saintesses"]
            }
            runner2 = CivRunner(
                config=cfg,
                drivers=drivers_p2,
                run_dir=run_dir,
                seed=108,
                run_id="resume_y40_to_y100",
                resume_snapshot=latest_snap,
                verbose=False,
            )
            res2 = runner2.run(max_years=100)
            self.assertEqual(res2["status"], "COMPLETED")
            self.assertEqual(res2["years_completed"], 100)
            calls_after_resume = res2["health"]["client_stats"]["total_calls"]
            self.assertGreater(calls_after_resume, calls_before_pause)
            self.assertEqual(res2["health"]["fog_audit"]["leaks"], 0)
            self.assertTrue((run_dir / "atlas.html").is_file())

    # ------------------------------------------------------------------
    # 10. Dual Profiles (`pilot_9100` & `official_cast` 9-Seat) + Static Redline Scan
    # ------------------------------------------------------------------
    def test_10_dual_profiles_build_drivers_and_static_redlines(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # (a) pilot_9100 profile (9 seats)
            cfg_pilot = _load_world_bible()
            cfg_pilot["participants"]["profile"] = "pilot_9100"
            d_pilot, cli_pilot = build_drivers(cfg_pilot, run_dir=Path(td) / "pilot")
            self.assertEqual(len(d_pilot), 9)
            self.assertIsInstance(d_pilot["glm"], LLMAPIDriver)
            self.assertEqual(d_pilot["glm"].model, "glm-5.4")
            for sid in ("deepseek", "sol", "gemini", "claude", "kimi", "grok", "doubao", "qwen"):
                self.assertIsInstance(d_pilot[sid], LLMAPIDriver)
                self.assertEqual(d_pilot[sid].model, "deepseek-flash")
            self.assertIn("127.0.0.1:9100", cli_pilot.endpoint)

            # (b) official_cast profile (9 seats: qwen->doubao_work, sol->codex, gemini->agy, 6x llm_api)
            cfg_off = _load_world_bible()
            cfg_off["participants"]["profile"] = "official_cast"
            d_off, _ = build_drivers(cfg_off, run_dir=Path(td) / "official")
            self.assertEqual(len(d_off), 9)
            # Qwen -> Doubao Work desktop CDP Qwen 4 Max effort 高 (port 19841)
            self.assertIsInstance(d_off["qwen"], DoubaoWorkDriver)
            self.assertEqual(d_off["qwen"].mode, "doubao_work")
            self.assertEqual(d_off["qwen"].model, "Qwen 4 Max")
            self.assertEqual(d_off["qwen"].effort, "高")
            self.assertEqual(d_off["qwen"].port, 19841)
            # Sol -> codex gpt-6.2-sol high (no hardcoded personal proxy in OSS config!)
            self.assertIsInstance(d_off["sol"], AgentCLIDriver)
            self.assertEqual(d_off["sol"].cli_provider, "codex")
            self.assertEqual(d_off["sol"].model, "gpt-6.2-sol")
            self.assertEqual(d_off["sol"].effort, "high")
            # Gemini -> agy gemini-4-neon-high high
            self.assertIsInstance(d_off["gemini"], AgentCLIDriver)
            self.assertEqual(d_off["gemini"].cli_provider, "agy")
            self.assertEqual(d_off["gemini"].model, "gemini-4-neon-high")
            self.assertEqual(d_off["gemini"].effort, "high")
            # Remaining 6 seats -> llm_api with effort="high"
            expected_models = {
                "claude": "claude-opus-5-5",
                "deepseek": "deepseek-v4.1-flash",
                "glm": "glm-5.4",
                "kimi": "k3.1-pro",
                "grok": "grok-4.7",
                "doubao": "doubao-seed-2.1-pro",
            }
            for sid, mdl in expected_models.items():
                self.assertIsInstance(d_off[sid], LLMAPIDriver)
                self.assertEqual(d_off[sid].model, mdl)
                self.assertEqual(d_off[sid].effort, "high")
            self.assertEqual(d_off["kimi"].max_tokens, 4096)

            # (c) Static OSS security & hygiene scan across all source/config files
            forbidden_patterns = [
                ("Hardcoded local Windows drive path", re.compile(r"[A-Za-z]:\\\\agent_workspace|D:\\\\software_inf")),
                ("Legacy 8-Saintess label", re.compile(r"八圣女|8圣女|八大圣女")),
                ("Legacy civ_elf id", re.compile(r"\bciv_elf\b")),
                ("Hardcoded API key", re.compile(r"sk-[A-Za-z0-9]{20,}|ghp_[A-Za-z0-9]{20,}|github_pat_")),
            ]
            scan_paths = [
                WORLD_BIBLE_PATH,
                ROOT_DIR / "run_chronicle.py",
                *(ROOT_DIR / "civ_engine").glob("*.py"),
                *(ROOT_DIR / "participants").glob("*.py"),
                *(ROOT_DIR / "participants").glob("*.mjs"),
            ]
            for sp in scan_paths:
                content = sp.read_text(encoding="utf-8")
                for label, pat in forbidden_patterns:
                    self.assertIsNone(
                        pat.search(content),
                        f"Redline violation [{label}] found in {sp.name}",
                    )
            self.assertEqual(CREATE_NO_WINDOW, 0x08000000)

    # ------------------------------------------------------------------
    # 11. Astral Conclave Consent, pre_agreed_contract & Top-Level JSON Repair
    # ------------------------------------------------------------------
    def test_11_conclave_bilateral_consent_and_gm_json_repair(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gm = _ScriptedGMClient(
                [
                    {},
                    {
                        "summary": "人鱼族与龙族在星界圣殿正式缔结海陆同盟！",
                        "diplomacy_ops": [
                            {
                                "op": "sign",
                                "kind": "alliance",
                                "parties": ["civ_mermaid", "civ_dragon"],
                                "terms": "海陆协同防卫同盟",
                                "is_public": True,
                            }
                        ],
                        "memory_updates": {"deepseek": "与龙族立盟", "sol": "与人鱼立盟"},
                        "drama_score": 8,
                    },
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm)
            state = runner.state
            wm = WorldMaster()

            cres = wm.resolve_astral_conclave(
                state,
                ["deepseek", "sol"],
                [
                    {"speaker_name": "DeepSeek", "text": "联手稳住北方和海洋吧！"},
                    {"speaker_name": "Sol", "text": "契约成立，海陆同盟就此生效！"},
                ],
                {"diplomacy_d100": 88, "drama_d100": 70},
                gm_client=gm,
                topic="海陆防卫结盟",
            )
            self.assertEqual(len(gm.calls), 2)
            self.assertIn("顶层 JSON 结构修复", gm.calls[1]["user_prompt"])
            self.assertEqual(len(state.treaties), 1)
            tr = next(iter(state.treaties.values()))
            self.assertEqual(tr.kind, "alliance")
            self.assertEqual(set(tr.parties), {"civ_mermaid", "civ_dragon"})

            # Solo turn WITH pre_agreed_contract=True succeeds for participating party (civ_moon_elf), still blocks bystander!
            rec_ok = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "trade_relic_pact",
                        "parties": ["civ_moon_elf", "civ_human"],
                        "terms": "既定密约履约",
                        "pre_agreed_contract": True,
                    }
                ],
                acting_civ_id="civ_moon_elf",
                enforce_consent=True,
            )
            self.assertTrue(rec_ok[0]["ok"])

            rec_bystander = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "alliance",
                        "parties": ["civ_moon_elf", "civ_human"],
                        "terms": "旁观者强塞条约",
                        "pre_agreed_contract": True,
                    }
                ],
                acting_civ_id="civ_fox",
                enforce_consent=True,
            )
            self.assertFalse(rec_bystander[0]["ok"])
            self.assertEqual(rec_bystander[0]["status"], "UNAUTHORIZED_BILATERAL_TREATY")

    # ------------------------------------------------------------------
    # 12. WorldMaster SeatPausedError Propagation (Zero Silent Fallback / Zero State Pollution)
    # ------------------------------------------------------------------
    def test_12_world_master_propagates_seat_paused_error(self) -> None:
        class _PausedGMClient:
            def __init__(self, fail_on_call: int = 1, first_response: dict[str, Any] | None = None) -> None:
                self.calls = 0
                self.fail_on_call = fail_on_call
                self.first_response = first_response or {}

            def call_json(self, **kwargs: Any) -> dict[str, Any]:
                self.calls += 1
                if self.calls >= self.fail_on_call:
                    raise SeatPausedError("world_master", "9100 model=glm-5.4 HTTP 529 overloaded")
                return copy.deepcopy(self.first_response)

        for token in (
            "province_ops",
            "civ_ops",
            "tier_ops",
            "relic_ops",
            "diplomacy_ops",
            "hero_ops",
            "calamity_ops",
            "战争迷雾播报红线",
        ):
            self.assertIn(token, WORLD_MASTER_SYSTEM_PROMPT)

        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            wm = WorldMaster()

            gm_evo = _PausedGMClient(fail_on_call=1)
            snap_before = CivLedger.snapshot_state(state)
            with self.assertRaises(SeatPausedError):
                wm.evolve_world_decade(state, 10, {"civ_rolls": {}}, gm_client=gm_evo)
            self.assertEqual(wm.fallback_count, 0)
            self.assertEqual(CivLedger.snapshot_state(state), snap_before)

            gm_desc = _PausedGMClient(fail_on_call=1)
            with self.assertRaises(SeatPausedError):
                wm.resolve_saintess_descent(
                    state,
                    "deepseek",
                    "拓疆破境然后圣眠20年",
                    {"action_d100": 70, "war_d100": 50, "tribulation_d100": 80, "relic_d100": 50},
                    gm_client=gm_desc,
                )
            self.assertEqual(wm.fallback_count, 0)
            self.assertEqual(CivLedger.snapshot_state(state), snap_before)

            gm_conc = _PausedGMClient(fail_on_call=1)
            with self.assertRaises(SeatPausedError):
                wm.resolve_astral_conclave(
                    state,
                    ["deepseek", "sol"],
                    [{"speaker_name": "DeepSeek", "text": "商量下海陆盟约"}],
                    {"diplomacy_d100": 75, "drama_d100": 60},
                    gm_client=gm_conc,
                )
            self.assertEqual(wm.fallback_count, 0)
            self.assertEqual(CivLedger.snapshot_state(state), snap_before)

            mana_start = state.civilizations["civ_mermaid"].mana_crystals
            gm_retry_pause = _PausedGMClient(
                fail_on_call=2,
                first_response={
                    "summary": "试图加魔晶并跨两阶",
                    "civ_ops": [{"op": "delta", "civ_id": "civ_mermaid", "mana_delta": 999}],
                    "tier_ops": [{"saintess_id": "deepseek", "target_tier": 3}],
                    "slumber_ops": {"sleep_years": 20},
                },
            )
            with self.assertRaises(SeatPausedError):
                wm.resolve_saintess_descent(
                    state,
                    "deepseek",
                    "冲阶并囤晶",
                    {"action_d100": 80, "war_d100": 50, "tribulation_d100": 90, "relic_d100": 50},
                    gm_client=gm_retry_pause,
                )
            self.assertEqual(gm_retry_pause.calls, 2)
            self.assertEqual(wm.fallback_count, 0)
            self.assertEqual(state.civilizations["civ_mermaid"].mana_crystals, mana_start)
            self.assertEqual(state.saintesses["deepseek"].tier, 1)
            self.assertEqual(CivLedger.snapshot_state(state), snap_before)

    # ------------------------------------------------------------------
    # 13. v3.0 Differentiated Bloodline Caps (3-8) & Maturation Curves (9 Players + 10 Neutrals)
    # ------------------------------------------------------------------
    def test_13_differentiated_bloodline_caps_and_maturation_curves(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            expected_players = {
                "civ_milky_dragon": (3, 80),
                "civ_human": (4, 90),
                "civ_catfolk": (4, 110),
                "civ_mermaid": (5, 150),
                "civ_fox": (5, 180),
                "civ_vampire": (6, 240),
                "civ_moon_elf": (6, 250),
                "civ_angel": (8, 420),
                "civ_dragon": (8, 450),
            }
            for cid, (exp_cap, exp_mat) in expected_players.items():
                civ = state.civilizations[cid]
                self.assertEqual(civ.initial_bloodline_cap, exp_cap, cid)
                self.assertEqual(civ.bloodline_cap, exp_cap, cid)
                self.assertEqual(civ.maturation_years, exp_mat, cid)
                self.assertEqual(len(civ.civilization_stages), 5, cid)
                self.assertTrue(bool(civ.current_dynasty))
                self.assertTrue(bool(civ.mortal_ruler))

            # Verify 10 neutral civ caps (4-8) AND Law 6 rational early race_tier (1..3!)
            expected_neutrals = {
                "neutral_goblins": (1, 4, 70),
                "neutral_orcs": (2, 4, 80),
                "neutral_dwarves": (2, 5, 180),
                "neutral_drow": (2, 5, 200),
                "neutral_naga": (2, 6, 220),
                "neutral_forest_elves": (2, 6, 260),
                "neutral_golem_spire": (2, 6, 280),
                "neutral_demons": (3, 7, 300),
                "neutral_undead": (3, 7, 320),
                "neutral_titans": (3, 8, 450),
            }
            for nid, (exp_init_rt, exp_cap, exp_mat) in expected_neutrals.items():
                nc = state.civilizations[nid]
                self.assertEqual(nc.race_tier, exp_init_rt, f"Y0 race_tier for {nid}")
                self.assertLessEqual(nc.race_tier, 3, f"Law 6 violated: {nid} starts > Lv.3")
                self.assertEqual(nc.initial_bloodline_cap, exp_cap, nid)
                self.assertEqual(nc.maturation_years, exp_mat, nid)
                self.assertEqual(len(nc.civilization_stages), 5, nid)

            # Dragon (cap=8, mat=450) & Angel (cap=8, mat=420): dual Cap.8 ceilings!
            dragon = state.civilizations["civ_dragon"]
            self.assertEqual(dragon.natural_maturation_tier(0), 1)
            self.assertEqual(dragon.natural_maturation_tier(200), 4)
            self.assertEqual(dragon.natural_maturation_tier(350), 6)
            self.assertEqual(dragon.natural_maturation_tier(450), 8)
            angel = state.civilizations["civ_angel"]
            self.assertEqual(angel.natural_maturation_tier(420), 8)

            # Human (cap=4, mat=90): Y90=4
            human = state.civilizations["civ_human"]
            self.assertEqual(human.natural_maturation_tier(90), 4)

            # Milky Dragon (cap=3, mat=80)
            milky = state.civilizations["civ_milky_dragon"]
            self.assertEqual(milky.natural_maturation_tier(80), 3)
            milky.bloodline_cap = 5
            self.assertEqual(milky.effective_race_ceiling(80), 5)

            # Moon Elf 5-tier stages
            moon_elf = state.civilizations["civ_moon_elf"]
            moon_elf.race_tier = 1
            self.assertEqual(moon_elf.current_era_stage(), "月影林落")
            moon_elf.race_tier = 5
            self.assertEqual(moon_elf.current_era_stage(), "银月秘林王庭")
            moon_elf.race_tier = 10
            self.assertEqual(moon_elf.current_era_stage(), "永月星辉神境")

    # ------------------------------------------------------------------
    # 14. Bloodline Evolution Breakthrough (P1-D Smooth Curve), Failure Half-Cost & Backlash
    # ------------------------------------------------------------------
    def test_14_bloodline_evolution_breakthrough_and_backlash(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            dragon = state.civilizations["civ_dragon"]
            milky = state.civilizations["civ_milky_dragon"]

            # Dragon at Year 0 cannot raise race_tier above maturation ceiling (1)
            r_lock = CivLedger.apply_civ_ops(state, [{"op": "race_tier_up", "civ_id": "civ_dragon", "delta": 1}])
            self.assertFalse(r_lock[0]["ok"])
            self.assertEqual(r_lock[0]["status"], "MATURATION_LOCKED")

            # Dragon at rLv.1 (far below Cap.8) CANNOT prematurely break bloodline cap 8 -> 9!
            dragon.bloodline_evolution_progress = 100
            dragon.mana_crystals = 5000
            dragon.faith = 5000
            r_early_be = CivLedger.apply_civ_ops(
                state, [{"op": "evolve_bloodline", "civ_id": "civ_dragon"}], dice={"evolution_d100": 95}
            )
            self.assertFalse(r_early_be[0]["ok"])
            self.assertEqual(r_early_be[0]["status"], "BLOODLINE_NOT_AT_CAP")
            self.assertEqual(dragon.bloodline_cap, 8)

            # Milky Dragon at Year 80 reaches Cap 3 and hits BLOODLINE_CAP_REACHED on attempting Lv.4
            state.year = 80
            milky.race_tier = 3
            r_cap = CivLedger.apply_civ_ops(state, [{"op": "race_tier_up", "civ_id": "civ_milky_dragon", "delta": 1}])
            self.assertFalse(r_cap[0]["ok"])
            self.assertEqual(r_cap[0]["status"], "BLOODLINE_CAP_REACHED")

            # P1-D smooth cost for Cap.3->4 is mana=400, faith=300, d100>=46; failure loses half resources & -20% progress!
            milky.mana_crystals = 1000
            milky.faith = 1000
            milky.bloodline_evolution_progress = 85

            # Low roll (d100=12 <= 18) fails breakthrough, deducts half cost (-200 mana, -150 faith), -20% progress, backlash!
            r_fail = CivLedger.apply_civ_ops(
                state,
                [{"op": "evolve_bloodline", "civ_id": "civ_milky_dragon"}],
                dice={"evolution_d100": 12},
            )
            self.assertTrue(r_fail[0]["ok"])
            self.assertEqual(r_fail[0]["status"], "BLOODLINE_EVOLUTION_FAILED")
            self.assertTrue(r_fail[0]["backlash"])
            self.assertEqual(milky.bloodline_cap, 3)
            self.assertEqual(milky.mana_crystals, 800)
            self.assertEqual(milky.faith, 850)
            self.assertEqual(milky.bloodline_evolution_progress, 65)
            self.assertIn(milky.prosperity_state, ("turmoil", "decline"))

            # Passing roll (d100=48 >= 46) with smooth cost (mana>=400, faith>=300) breaks cap 3 -> 4!
            milky.bloodline_evolution_progress = 85
            r_ok = CivLedger.apply_civ_ops(
                state,
                [{"op": "evolve_bloodline", "civ_id": "civ_milky_dragon", "new_trait": "暴食古龙鳞"}],
                dice={"evolution_d100": 48},
            )
            self.assertTrue(r_ok[0]["ok"])
            self.assertEqual(r_ok[0]["status"], "BLOODLINE_EVOLVED")
            self.assertEqual(milky.bloodline_cap, 4)
            self.assertEqual(milky.bloodline_evolution_progress, 0)
            self.assertIn("暴食古龙鳞", milky.traits)
            self.assertEqual(milky.prosperity_state, "revival")
            self.assertTrue(any(e["kind"] == "bloodline_breakthrough" for e in milky.evolution_log))

    # ------------------------------------------------------------------
    # 15. Ascension Gates: Bloodline Ceiling, Cooldown, Cost & Low Tribulation Dice
    # ------------------------------------------------------------------
    def test_15_v2_ascension_binding_cooldown_cost_and_tribulation_dice(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            s = state.saintesses["qwen"]
            civ = state.civilizations["civ_human"]
            civ.faith = 2000
            civ.mana_crystals = 2000

            # (a) Low tribulation_d100=5 MUST be rejected
            r_low = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 5})
            self.assertFalse(r_low["ok"])
            self.assertEqual(r_low["status"], "TRIBULATION_FAILED")
            self.assertEqual(s.tier, 1)

            # (b) Passing roll -> Lv.2 succeeds, sets last_ascension_year=0
            r_ok = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 60})
            self.assertTrue(r_ok["ok"])
            self.assertEqual(s.tier, 2)
            self.assertEqual(s.last_ascension_year, 0)

            # (c) Immediate next attempt at Year 10 blocked by 20y cooldown!
            state.year = 10
            r_cd = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 95})
            self.assertFalse(r_cd["ok"])
            self.assertEqual(r_cd["status"], "ASCENSION_COOLDOWN")

            # (d) Bloodline ceiling lock: Human Cap=4 cannot jump to Lv.6!
            state.year = 200
            s.tier = 5
            s.last_ascension_year = 100
            r_ceil = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 99})
            self.assertFalse(r_ceil["ok"])
            self.assertEqual(r_ceil["status"], "BLOODLINE_CEILING_LOCKED")

            # (e) Insufficient faith/mana blocked by ASCENSION_COST_UNMET
            civ.bloodline_cap = 6
            civ.faith = 10
            r_cost = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 99})
            self.assertFalse(r_cost["ok"])
            self.assertEqual(r_cost["status"], "ASCENSION_COST_UNMET")

    # ------------------------------------------------------------------
    # 16. P0-1: Conclave Unauthorized Party Guard + Explicit civ_id Mapping + GM Retry
    # ------------------------------------------------------------------
    def test_16_p0_1_conclave_unauthorized_party_rejection_and_retry(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            gm = _ScriptedGMClient(
                [
                    {
                        "summary": "错把龙族写进猫人与人族议会条约",
                        "diplomacy_ops": [
                            {
                                "op": "sign",
                                "kind": "alliance",
                                "parties": ["civ_catfolk", "civ_dragon"],
                                "terms": "错配同盟",
                            }
                        ],
                    },
                    {
                        "summary": "猫族与人族当面结成反霸同盟！",
                        "diplomacy_ops": [
                            {
                                "op": "sign",
                                "kind": "alliance",
                                "parties": ["civ_catfolk", "civ_human"],
                                "terms": "西南中央反霸同盟",
                            }
                        ],
                    },
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm)
            state = runner.state
            wm = WorldMaster()
            cres = wm.resolve_astral_conclave(
                state,
                ["gemini", "qwen"],
                [
                    {"speaker_name": "Gemini", "text": "联手制衡北方强邻！"},
                    {"speaker_name": "Qwen", "text": "同意结成反霸同盟！"},
                ],
                {"diplomacy_d100": 80, "drama_d100": 70},
                gm_client=gm,
                topic="反霸结盟",
            )
            self.assertTrue(cres["gm_retried"])
            self.assertEqual(len(gm.calls), 2)
            self.assertIn("civ_id=`civ_catfolk`", gm.calls[0]["user_prompt"])
            self.assertIn("civ_id=`civ_human`", gm.calls[0]["user_prompt"])
            self.assertIn("UNAUTHORIZED_CONCLAVE_PARTY", gm.calls[1]["user_prompt"])
            self.assertEqual(len(state.treaties), 1)
            tr = next(iter(state.treaties.values()))
            self.assertEqual(set(tr.parties), {"civ_catfolk", "civ_human"})

    # ------------------------------------------------------------------
    # 17. P1-1: fog_audit Live Reference Across restore_state + P1-6 Hidden Province IDs
    # ------------------------------------------------------------------
    def test_17_p1_1_fog_audit_survives_restore_state_and_p1_6_hides_province_ids(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            snap = CivLedger.snapshot_state(state)
            CivLedger.restore_state(state, snap)

            brief = build_saintess_briefing(state, "deepseek", runner.events)
            audit_fog(state, "deepseek", brief, audit_store=runner._fog_audit())
            self.assertEqual(runner._fog_audit()["checks"], 1)
            self.assertEqual(state.custom_data["_fog_audit"]["checks"], 1)

            self.assertNotRegex(brief, r"\bp\d{2}_[a-z_]+\b")
            self.assertIn("珊瑚主岛", brief)
            self.assertIn("本族演化与兴衰面板", brief)
            self.assertIn("血脉与发育双轨", brief)
            self.assertIn("本族生态物理限制", brief)

    # ------------------------------------------------------------------
    # 18. P1-2 Population Sync + P2-2 Relic Coordinate Migration + P2-3 Caps
    # ------------------------------------------------------------------
    def test_18_p1_2_population_sync_p2_2_relic_migration_and_p2_3_caps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # P1-2: Capturing adjacent province p09_misty_cliff_port syncs BOTH neutral_goblins & civ_human
            rec_cap0 = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p09_misty_cliff_port", "to_civ": "civ_human"}],
            )
            self.assertTrue(rec_cap0[0]["ok"], f"Adjacent capture failed: {rec_cap0}")
            for cid in ("neutral_goblins", "civ_human"):
                expected_pop = sum(p.population for p in state.civ_provinces(cid))
                self.assertEqual(state.civilizations[cid].population, expected_pop)

            # P2-3a: Solo expansion cap max_captures=1 blocks 2nd adjacent colonize in same turn
            rec_cap = CivLedger.apply_province_ops(
                state,
                [
                    {"op": "colonize", "province_id": "p29_sunlit_crossroads", "to_civ": "civ_human"},
                    {"op": "colonize", "province_id": "p34_ancient_monolith", "to_civ": "civ_human"},
                ],
                max_captures=1,
            )
            self.assertTrue(rec_cap[0]["ok"])
            self.assertFalse(rec_cap[1]["ok"])
            self.assertEqual(rec_cap[1]["status"], "EXPANSION_CAP_EXCEEDED")

            # P2-3b: Wonder dedup & max 4 wonders per province
            w_ops = [{"op": "add_wonder", "province_id": "p27_golden_capital", "wonder": f"奇观{i}"} for i in range(1, 6)]
            w_recs = CivLedger.apply_province_ops(state, w_ops)
            self.assertEqual(sum(1 for r in w_recs[:4] if r["ok"]), 4)
            self.assertFalse(w_recs[4]["ok"])
            self.assertEqual(w_recs[4]["status"], "WONDER_LIMIT_REACHED")
            self.assertEqual(len(state.provinces["p27_golden_capital"].wonders), 4)

            # P2-2: Transferring relic with stale enemy province_id migrates it to new holder's capital!
            r_mig = CivLedger.apply_relic_ops(
                state,
                [
                    {
                        "op": "transfer",
                        "relic_id": "relic_tidal_crown",
                        "to_civ": "civ_dragon",
                        "province_id": "p04_sunken_shoal",
                    }
                ],
            )
            self.assertTrue(r_mig[0]["ok"])
            self.assertEqual(state.relics["relic_tidal_crown"].owner_civ_id, "civ_dragon")
            self.assertEqual(state.relics["relic_tidal_crown"].province_id, "p21_dragonspine_peak")

    # ------------------------------------------------------------------
    # 19. P1-3 Coalition Split + P1-4 Hero Dedup + P1-5 Narrator & World Ender Gate
    # ------------------------------------------------------------------
    def test_19_p1_3_calamity_split_p1_4_hero_dedup_p1_5_narrator_and_we_min_year(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Law 1: World Ender probability is strictly 0.0 before Year 420 / low tier
            state.year = 170
            d_early = EpochDiceRoller.roll_decade_dice(random.Random(7), state, silent_decades=20)
            self.assertEqual(d_early["world_ender_prob"], 0.0)
            self.assertFalse(d_early["trigger_world_ender"])

            # Narrator system prompt forbids modern AI/system slip-ups and injects 9-Saintess waking roster
            self.assertNotIn("保留原声「AI」", NARRATOR_SYSTEM_PROMPT)
            captured_prompts: list[str] = []

            class _FakeNarrator:
                def call_text(self, **kwargs: Any) -> str:
                    captured_prompts.append(str(kwargs.get("user_prompt") or ""))
                    return "圣历百年风云激荡，艾瑟尔大陆九圣女争锋不息！"

            wm = WorldMaster()
            wm.narrate_decade_chronicle(
                state, "十年大事件", narrator_client=_FakeNarrator(), woke_saintesses=["qwen", "kimi", "sol"]
            )
            self.assertEqual(len(captured_prompts), 1)
            self.assertIn("本十年实际苏醒圣女名单", captured_prompts[0])
            self.assertIn("Qwen（人族）", captured_prompts[0])
            self.assertIn("Kimi（月精灵）", captured_prompts[0])
            self.assertIn("Sol（龙族）", captured_prompts[0])

            # P1-4 + Law 7 (v3.1 Bug #15): Hero dedup -> promotes/updates title, strictly capped at min(cap, race_tier)
            state.civilizations["civ_human"].race_tier = 3
            r_h1 = CivLedger.apply_hero_ops(
                state,
                [{"op": "recruit", "civ_id": "civ_human", "name": "维克托·铁卫", "title": "先驱", "tier": 2}],
            )
            r_h2 = CivLedger.apply_hero_ops(
                state,
                [{"op": "recruit", "civ_id": "civ_human", "name": "维克托·圣剑", "title": "帝国大元帅", "tier": 7}],
            )
            self.assertEqual(r_h1[0]["status"], "HERO_RECRUITED")
            self.assertEqual(r_h2[0]["status"], "HERO_PROMOTED_DEDUP")
            self.assertEqual(len(state.civ_heroes("civ_human", alive_only=True)), 1)
            only_h = state.civ_heroes("civ_human", alive_only=True)[0]
            self.assertEqual(only_h.title, "帝国大元帅")
            self.assertEqual(only_h.tier, 3)  # v3.1 strict Law 7: <= min(bloodline_cap=4, race_tier=3)

            # P1-3: Solo turn forbidden to settle damage for non-participating allies; conclave split kills boss
            state.year = 500
            state.saintesses["qwen"].tier = 7
            state.civilizations["civ_human"].race_tier = 7
            state.saintesses["sol"].tier = 8
            state.civilizations["civ_dragon"].race_tier = 8
            boss = CivLedger.spawn_world_ender(state, random.Random(3))
            assert boss is not None
            r_bad_solo = CivLedger.apply_calamity_ops(
                state,
                [{"op": "damage", "calamity_id": boss.calamity_id, "contributors_split": {"civ_human": 500, "civ_dragon": 900}}],
                acting_civ_id="civ_human",
                consented_civs={"civ_human"},
            )
            self.assertFalse(r_bad_solo[0]["ok"])
            self.assertEqual(r_bad_solo[0]["status"], "UNAUTHORIZED_COALITION_DAMAGE")

            r_split = CivLedger.apply_calamity_ops(
                state,
                [
                    {
                        "op": "damage",
                        "calamity_id": boss.calamity_id,
                        "contributors_split": {"civ_human": 1500, "civ_dragon": boss.max_hp},
                    }
                ],
                consented_civs={"civ_human", "civ_dragon"},
            )
            self.assertTrue(r_split[0]["ok"])
            self.assertEqual(r_split[0]["status"], "BOSS_SLAIN")
            self.assertEqual(r_split[0]["winner_civ_id"], "civ_dragon")
            self.assertEqual(set(r_split[0]["participants"]), {"civ_human", "civ_dragon"})

    # ------------------------------------------------------------------
    # 20. Era Hegemon Shift, Hegemon History & Organic Continent Geometry + Atlas UI
    # ------------------------------------------------------------------
    def test_20_era_hegemon_shift_and_atlas_geometry_and_hegemon_badge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            s1 = runner._check_and_emit_hegemon_shift()
            self.assertIsNotNone(s1)
            assert s1 is not None
            first_cid = s1["new_hegemon"]["civ_id"]
            self.assertEqual(len(state.custom_data["_hegemon_history"]), 1)

            challenger = "civ_milky_dragon" if first_cid != "civ_milky_dragon" else "civ_human"
            state.year = 60
            state.civilizations[challenger].bloodline_cap = 7
            state.civilizations[challenger].race_tier = 7
            state.civilizations[challenger].military_power = 4000
            state.civilizations[challenger].prosperity_state = "golden_age"
            s2 = runner._check_and_emit_hegemon_shift()
            self.assertIsNotNone(s2)
            assert s2 is not None
            self.assertEqual(s2["new_hegemon"]["civ_id"], challenger)
            self.assertEqual(len(state.custom_data["_hegemon_history"]), 2)
            self.assertTrue(any(e.type == "HEGEMON_SHIFT" for e in runner.events))

            from civ_engine.atlas_exporter import export_atlas_html

            runner._record_atlas_snapshot(phase="decade_close", note="霸主更迭校验")
            atlas_p = export_atlas_html(state, runner.events, Path(td) / "atlas.html")
            html = atlas_p.read_text(encoding="utf-8")
            self.assertIn("文明演化志", html)
            self.assertIn("hdr-hegemon", html)
            self.assertIn("当世大陆霸主与更迭志", html)
            self.assertIn("九圣女榜", html)
            self.assertIn("data:image/webp;base64,", html)

            m_pts = re.search(r"const MAINLAND_POINTS = \[(.*?)\];", html, re.DOTALL)
            self.assertIsNotNone(m_pts)
            assert m_pts is not None
            poly = json.loads("[" + m_pts.group(1) + "]")

            def _point_in_poly(x: float, y: float, polygon: list[list[float]]) -> bool:
                inside = False
                n = len(polygon)
                j = n - 1
                for i in range(n):
                    xi, yi = polygon[i]
                    xj, yj = polygon[j]
                    if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
                        inside = not inside
                    j = i
                return inside

            for prov in state.provinces.values():
                if prov.terrain in ("ocean", "reef"):
                    continue
                self.assertTrue(
                    _point_in_poly(prov.x, prov.y, poly),
                    f"Mainland province {prov.province_id} ({prov.name}) at ({prov.x},{prov.y}) fell outside organic coastline!",
                )

    # ------------------------------------------------------------------
    # 21. Millennial Episode Relay: Ep1 (0->200y) + --resume to Ep2 (200->400y)
    # ------------------------------------------------------------------
    def test_21_ep1_200y_resume_to_ep2_400y_relay(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rc1 = cli_main(
                [
                    "--offline-mock",
                    "--years", "200",
                    "--seed", "2026",
                    "--run-id", "relay_ep1_ep2",
                    "--runs-dir", td,
                    "--quiet",
                ]
            )
            self.assertEqual(rc1, 0)
            run_dir = Path(td) / "relay_ep1_ep2"
            h1 = json.loads((run_dir / "health_check.json").read_text(encoding="utf-8"))
            self.assertEqual(h1["years_completed"], 200)
            self.assertEqual(h1["fog_audit"]["leaks"], 0)
            self.assertGreaterEqual(h1["hegemon_shifts_count"], 1)
            self.assertEqual(h1["world_enders_spawned"], 0)

            rc2 = cli_main(
                [
                    "--offline-mock",
                    "--resume", str(run_dir),
                    "--years", "400",
                    "--quiet",
                ]
            )
            self.assertEqual(rc2, 0)
            h2 = json.loads((run_dir / "health_check.json").read_text(encoding="utf-8"))
            self.assertEqual(h2["status"], "COMPLETED")
            self.assertEqual(h2["years_completed"], 400)
            self.assertEqual(h2["fog_audit"]["leaks"], 0)
            self.assertGreaterEqual(h2["hegemon_shifts_count"], 2)
            self.assertGreaterEqual(h2["atlas_snapshots_count"], 80)

            final_snap = json.loads((run_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            provs = final_snap["provinces"]
            for cid, civ in final_snap["civilizations"].items():
                if civ["status"] == "extinct":
                    self.assertEqual(civ["population"], 0)
                else:
                    p_sum = sum(p["population"] for p in provs.values() if p["owner_civ_id"] == cid)
                    self.assertEqual(civ["population"], p_sum, f"Population desync for {cid}")

            html = (run_dir / "atlas.html").read_text(encoding="utf-8")
            html_no_svg = html.replace("http://www.w3.org/2000/svg", "")
            self.assertNotIn("http://", html_no_svg)
            self.assertNotIn("https://", html_no_svg)
            node_bin = shutil.which("node")
            if node_bin:
                scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
                js_tmp = Path(td) / "_check_atlas_400.js"
                js_tmp.write_text(scripts[-1], encoding="utf-8")
                proc = subprocess.run(
                    [node_bin, "--check", str(js_tmp)],
                    capture_output=True,
                    text=True,
                    creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self.assertEqual(proc.returncode, 0, f"JS syntax error: {proc.stderr}")

    # ------------------------------------------------------------------
    # 22. `qodercn` Native Driver: Command Builder, Direct No-Proxy Env & `is_error` Pause
    # ------------------------------------------------------------------
    def test_22_qodercn_driver_cmd_direct_no_proxy_and_error_pause(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sb = Path(td) / "sb_qwen"
            sb.mkdir(parents=True, exist_ok=True)
            cmd = build_cli_command(
                "qodercn",
                "Qwen4-Max",
                sb,
                "圣女降临请示谕旨",
                sb / "prompt.txt",
                sb / "out.txt",
                effort="high",
            )
            self.assertEqual(cmd[0], "qodercn")
            self.assertIn("--cwd", cmd)
            self.assertIn("-m", cmd)
            self.assertEqual(cmd[cmd.index("-m") + 1], "Qwen4-Max")
            self.assertIn("--reasoning-effort", cmd)
            self.assertEqual(cmd[cmd.index("--reasoning-effort") + 1], "high")
            self.assertIn("--permission-mode", cmd)
            self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "dont_ask")
            self.assertIn("--no-session-persistence", cmd)
            self.assertIn("--output-format", cmd)
            self.assertEqual(cmd[cmd.index("--output-format") + 1], "json")
            self.assertIn("-p", cmd)

            # Direct no-proxy env stripping even when parent process has proxy vars set!
            old_http = os.environ.get("HTTP_PROXY")
            old_https = os.environ.get("HTTPS_PROXY")
            try:
                os.environ["HTTP_PROXY"] = "http://127.0.0.1:7890"
                os.environ["HTTPS_PROXY"] = "http://127.0.0.1:7890"
                drv = AgentCLIDriver(
                    actor_id="qwen",
                    cli_provider="qodercn",
                    model="Qwen4-Max",
                    sandbox_dir=sb,
                    effort="high",
                )
                env = drv._build_subprocess_env()
                for pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
                    self.assertNotIn(pk, env, f"qodercn must strip proxy var {pk}")
            finally:
                if old_http is None:
                    os.environ.pop("HTTP_PROXY", None)
                else:
                    os.environ["HTTP_PROXY"] = old_http
                if old_https is None:
                    os.environ.pop("HTTPS_PROXY", None)
                else:
                    os.environ["HTTPS_PROXY"] = old_https

            # Valid JSON output parses cleanly
            parsed = parse_cli_output(
                "qodercn",
                json.dumps({"is_error": False, "result": "朕颁布白银法典，随后圣眠 30 年。"}),
                "",
                0,
            )
            self.assertIn("白银法典", parsed)

            # is_error=true raises RuntimeError and non-retryable auth/quota tokens skip retries -> SeatPausedError
            with self.assertRaises(RuntimeError):
                parse_cli_output(
                    "qodercn",
                    json.dumps({"is_error": True, "result": "Not logged in / rate limit exceeded"}),
                    "",
                    1,
                )
            self.assertFalse(_is_retryable_cli_error("Not logged in to qodercn"))
            self.assertFalse(_is_retryable_cli_error("HTTP 429 quota exceeded"))

    # ------------------------------------------------------------------
    # 23. Law 1: Calamity / Boss Tier Dynamic Anchoring to Continent Top Tier
    # ------------------------------------------------------------------
    def test_23_law1_calamity_tier_dynamic_anchoring(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Early era: Year 180, continent top tier <= 4 -> ZERO Lv.6-10 bosses permitted!
            state.year = 180
            state.saintesses["sol"].tier = 4
            state.civilizations["civ_dragon"].race_tier = 4
            self.assertEqual(CivLedger.continent_top_tier(state), 4)
            self.assertIsNone(CivLedger.spawn_epoch_lord(state, random.Random(1)))
            self.assertIsNone(CivLedger.spawn_world_ender(state, random.Random(1)))

            dice_early = EpochDiceRoller.roll_decade_dice(random.Random(1), state, silent_decades=15)
            self.assertEqual(dice_early["epoch_lord_prob"], 0.0)
            self.assertEqual(dice_early["world_ender_prob"], 0.0)
            self.assertFalse(dice_early["trigger_epoch_lord"])
            self.assertFalse(dice_early["trigger_world_ender"])

            # Direct GM op attempting to spawn a Lv.6+ regional boss while top_tier<=4 is HARD-REJECTED!
            r_bad_cal = CivLedger.apply_calamity_ops(
                state,
                [{"op": "spawn_regional", "name": "越级魔神", "tier": 8, "province_id": "p29_sunlit_crossroads"}],
            )
            self.assertFalse(r_bad_cal[0]["ok"])
            self.assertEqual(r_bad_cal[0]["status"], "CALAMITY_TIER_LOCKED")

            # Lv.3-5 regional calamity IS permitted in Y0-Y200!
            reg = CivLedger.spawn_regional_calamity(state, random.Random(2))
            self.assertIsNotNone(reg)
            assert reg is not None
            self.assertEqual(reg.kind, "regional")
            self.assertGreaterEqual(reg.tier, 3)
            self.assertLessEqual(reg.tier, 5)

            # Mid era: Year 240, top_tier = 5 -> Epoch Lord (Lv.6-7) unlocks, World Ender (Lv.8-9) STILL locked!
            state.year = 240
            state.saintesses["sol"].tier = 5
            state.civilizations["civ_dragon"].race_tier = 5
            el = CivLedger.spawn_epoch_lord(state, random.Random(3))
            self.assertIsNotNone(el)
            assert el is not None
            self.assertEqual(el.kind, "epoch_lord")
            self.assertIn(el.tier, (6, 7))
            self.assertIsNone(CivLedger.spawn_world_ender(state, random.Random(3)))

            # High era: Year 450, top_tier = 7 -> World Ender (Lv.8-9) unlocks!
            state.year = 450
            state.saintesses["sol"].tier = 7
            state.civilizations["civ_dragon"].race_tier = 7
            we = CivLedger.spawn_world_ender(state, random.Random(4))
            self.assertIsNotNone(we)
            assert we is not None
            self.assertEqual(we.kind, "world_ender")
            self.assertIn(we.tier, (8, 9))

    # ------------------------------------------------------------------
    # 24. Law 2: Cross-Tier Combat Physical Suppression & Capital Siege Block
    # ------------------------------------------------------------------
    def test_24_law2_cross_tier_combat_suppression_and_capital_siege_block(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Plant an active Lv.6 boss (max_hp=3000)
            boss = Calamity(
                calamity_id="cal_test_lv6",
                name="六阶血月骨龙",
                kind="epoch_lord",
                tier=6,
                hp=3000,
                max_hp=3000,
                provinces=["p29_sunlit_crossroads"],
                spawn_year=220,
            )
            state.calamities[boss.calamity_id] = boss

            # Attacker tier 2 vs Boss tier 6 (gap=4 >= 3): capped to <= max(40, int(3000*0.04)) = 120 + military backlash!
            state.saintesses["qwen"].tier = 2
            state.civilizations["civ_human"].race_tier = 2
            mil_before = state.civilizations["civ_human"].military_power
            r_gap3 = CivLedger.apply_calamity_ops(
                state,
                [{"op": "damage", "calamity_id": boss.calamity_id, "civ_id": "civ_human", "damage": 2500}],
            )
            self.assertTrue(r_gap3[0]["ok"])
            self.assertTrue(r_gap3[0]["tier_gap_suppressed"])
            self.assertLessEqual(r_gap3[0]["damage"], 120)
            self.assertLess(state.civilizations["civ_human"].military_power, mil_before)

            # Attacker tier 4 vs Boss tier 6 (gap=2): capped to <= max(80, int(3000*0.14)) = 420
            state.saintesses["sol"].tier = 4
            state.civilizations["civ_dragon"].race_tier = 4
            r_gap2 = CivLedger.apply_calamity_ops(
                state,
                [{"op": "damage", "calamity_id": boss.calamity_id, "civ_id": "civ_dragon", "damage": 2500}],
            )
            self.assertTrue(r_gap2[0]["ok"])
            self.assertTrue(r_gap2[0]["tier_gap_suppressed"])
            self.assertLessEqual(r_gap2[0]["damage"], 420)

            # Law 2 capital siege block: Lv.1 civ_fox trying to capture adjacent healthy Lv.3 neutral_demons capital p41_sulfur_abyss
            self.assertEqual(state.civilizations["civ_fox"].race_tier, 1)
            self.assertEqual(state.civilizations["neutral_demons"].race_tier, 3)
            self.assertTrue(state.provinces["p41_sulfur_abyss"].is_capital)
            r_siege_blk = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p41_sulfur_abyss", "to_civ": "civ_fox"}],
            )
            self.assertFalse(r_siege_blk[0]["ok"])
            self.assertEqual(r_siege_blk[0]["status"], "TIER_GAP_SIEGE_BLOCKED")

            # v3.1 Bug #19 hardened Law 2: Even when defender enters turmoil, attacker still needs >= 0.85x defender military!
            state.civilizations["neutral_demons"].prosperity_state = "turmoil"
            r_siege_weak = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p41_sulfur_abyss", "to_civ": "civ_fox"}],
            )
            self.assertFalse(r_siege_weak[0]["ok"])
            self.assertEqual(r_siege_weak[0]["status"], "TIER_GAP_SIEGE_BLOCKED")

            # Once attacker builds siege military >= 0.85x defender while defender is in turmoil, siege succeeds!
            state.civilizations["civ_fox"].military_power = int(state.civilizations["neutral_demons"].military_power * 0.90)
            r_siege_ok = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p41_sulfur_abyss", "to_civ": "civ_fox"}],
            )
            self.assertTrue(r_siege_ok[0]["ok"])

    # ------------------------------------------------------------------
    # 25. Law 3: Three Ecological Terrain Physiology Hard Locks
    # ------------------------------------------------------------------
    def test_25_law3_ecological_terrain_physiology_hard_locks(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # (a) Ocean/Reef lock: Moon Elf (land civ) adjacent to p02_abyssal_trench (ocean) is HARD BLOCKED!
            r_sea = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p02_abyssal_trench", "to_civ": "civ_moon_elf"}],
            )
            self.assertFalse(r_sea[0]["ok"])
            self.assertEqual(r_sea[0]["status"], "TERRAIN_PHYSIOLOGY_BLOCKED")

            # (b) Aquatic inland lock: Mermaid (ocean civ) adjacent to p05_tidal_strait (coast) SUCCEEDS,
            #     but adjacent inland p06_emerald_tree (forest) is HARD BLOCKED until amphibious trait!
            r_coast = CivLedger.apply_province_ops(
                state,
                [{"op": "colonize", "province_id": "p05_tidal_strait", "to_civ": "civ_mermaid"}],
            )
            self.assertTrue(r_coast[0]["ok"])

            r_inland_blk = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p06_emerald_tree", "to_civ": "civ_mermaid"}],
            )
            self.assertFalse(r_inland_blk[0]["ok"])
            self.assertEqual(r_inland_blk[0]["status"], "AQUATIC_INLAND_BLOCKED")

            # Grant amphibious trait -> inland capture now SUCCEEDS!
            state.civilizations["civ_mermaid"].traits.append("两栖化形")
            r_inland_ok = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p06_emerald_tree", "to_civ": "civ_mermaid"}],
            )
            self.assertTrue(r_inland_ok[0]["ok"])

            # (c) Sky Spire lock: Lv.1 Vampire (adjacent p15 -> p20_cloud_sanctum sky_spire) HARD BLOCKED!
            r_sky_blk = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p20_cloud_sanctum", "to_civ": "civ_vampire"}],
            )
            self.assertFalse(r_sky_blk[0]["ok"])
            self.assertEqual(r_sky_blk[0]["status"], "SKY_ACCESS_BLOCKED")

            # Raising Vampire to Lv.4 (or granting flight trait) unlocks sky_spire assault!
            state.saintesses["grok"].tier = 4
            r_sky_ok = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p20_cloud_sanctum", "to_civ": "civ_vampire"}],
            )
            self.assertTrue(r_sky_ok[0]["ok"])

    # ------------------------------------------------------------------
    # 26. Law 4: Territorial Topology Adjacency, Maritime Landing & 2-Hop Flight
    # ------------------------------------------------------------------
    def test_26_law4_territorial_topology_adjacency_and_maritime_flight_reachability(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # (a) Teleport enclave blocked for landlocked civ_human -> distant p39_crimson_maple
            r_tele = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p39_crimson_maple", "to_civ": "civ_human"}],
            )
            self.assertFalse(r_tele[0]["ok"])
            self.assertEqual(r_tele[0]["status"], "UNREACHABLE_PROVINCE")

            # (b) Direct neighbor succeeds
            r_adj = CivLedger.apply_province_ops(
                state,
                [{"op": "colonize", "province_id": "p29_sunlit_crossroads", "to_civ": "civ_human"}],
            )
            self.assertTrue(r_adj[0]["ok"])

            # (c) Maritime landing: coastal/ocean civ_mermaid colonizes distant p24_wyrm_coast (coast) across sea!
            r_sea_land = CivLedger.apply_province_ops(
                state,
                [{"op": "colonize", "province_id": "p24_wyrm_coast", "to_civ": "civ_mermaid"}],
            )
            self.assertTrue(r_sea_land[0]["ok"])

            # (d) Native flyer 2-hop: civ_angel at p20 -> p23 (1 hop) -> p26_mithril_vein/p24_wyrm_coast (2 hops) allowed,
            #     while > 2 hops (p11_starmoon_oasis) blocked!
            r_fly_far = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": "p11_starmoon_oasis", "to_civ": "civ_angel"}],
            )
            self.assertFalse(r_fly_far[0]["ok"])
            self.assertEqual(r_fly_far[0]["status"], "UNREACHABLE_PROVINCE")

            r_fly_2hop = CivLedger.apply_province_ops(
                state,
                [{"op": "colonize", "province_id": "p31_shadow_caverns", "to_civ": "civ_angel"}],
            )
            # p20_cloud_sanctum -> p30_underdark_web -> p31_shadow_caverns is exactly 2 hops!
            self.assertTrue(r_fly_2hop[0]["ok"])

    # ------------------------------------------------------------------
    # 27. Law 5: Companion Relic Scaling & 9-Tier Divinity Shard Seal Gate
    # ------------------------------------------------------------------
    def test_27_law5_relic_scaling_and_divinity_shard_seal_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Companion relic scaling: 8-tier lance manifests at min(8, max(3, host_tier+2))
            lance = state.relics["relic_seraph_lance"]
            self.assertFalse(lance.sealed)
            self.assertEqual(lance.effective_power_tier(1), 3)
            self.assertEqual(lance.effective_power_tier(3), 5)
            self.assertEqual(lance.effective_power_tier(6), 8)

            # Sealed 9-tier divinity shard: effective tier 0 while sealed; low-tier seize at Year 50 BLOCKED!
            shard = state.relics["relic_divinity_shard_north"]
            self.assertTrue(shard.sealed)
            self.assertEqual(shard.effective_power_tier(2), 0)
            state.year = 50
            r_seal_blk = CivLedger.apply_relic_ops(
                state,
                [{"op": "discover", "relic_id": "relic_divinity_shard_north", "to_civ": "civ_human"}],
            )
            self.assertFalse(r_seal_blk[0]["ok"])
            self.assertEqual(r_seal_blk[0]["status"], "DIVINITY_SHARD_SEALED")
            self.assertEqual(shard.owner_civ_id, "")
            self.assertTrue(shard.sealed)

            # Unlocks cleanly at Year >= 200 (or host_tier >= 5)!
            state.year = 200
            r_seal_ok = CivLedger.apply_relic_ops(
                state,
                [{"op": "discover", "relic_id": "relic_divinity_shard_north", "to_civ": "civ_human"}],
            )
            self.assertTrue(r_seal_ok[0]["ok"])
            self.assertEqual(shard.owner_civ_id, "civ_human")
            self.assertFalse(shard.sealed)

    # ------------------------------------------------------------------
    # 28. Law 6 + Law 7 + P2-B: Neutral Evolution, Hero Species Bounds & Wonder Dedup
    # ------------------------------------------------------------------
    def test_28_law6_and_law7_neutral_evolution_hero_bounds_and_p2b_wonder_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Law 6: Neutral forest elves start Lv.2 and evolve synchronously at Year 120!
            fe = state.civilizations["neutral_forest_elves"]
            self.assertEqual(fe.race_tier, 2)
            state.year = 120
            r_fe = CivLedger.apply_civ_ops(
                state,
                [{"op": "race_tier_up", "civ_id": "neutral_forest_elves", "delta": 1, "reason": "圣林自然演化"}],
            )
            self.assertTrue(r_fe[0]["ok"])
            self.assertEqual(fe.race_tier, 3)

            # Law 7 (v3.1 Bug #15): Hero tier hard-clamped to min(cap, race_tier), absurd age=2590 clamped, empty bio auto-filled!
            state.civilizations["civ_human"].race_tier = 2
            r_h = CivLedger.apply_hero_ops(
                state,
                [
                    {
                        "op": "recruit",
                        "hero_id": "h_clamped",
                        "civ_id": "civ_human",
                        "name": "罗兰",
                        "title": "白银剑圣",
                        "tier": 9,
                        "age": 2590,
                        "max_age": 9999,
                        "bio": "",
                    }
                ],
            )
            self.assertTrue(r_h[0]["ok"])
            h = state.heroes["h_clamped"]
            self.assertEqual(h.tier, 2)  # v3.1 strict Law 7: min(bloodline_cap=4, race_tier=2)
            self.assertLessEqual(h.age, 35)  # short-lived human recruit age <= 35
            self.assertLessEqual(h.max_age, 95)  # human natural lifespan <= 95
            self.assertTrue(len(h.bio.strip()) >= 8, f"Empty bio was not auto-filled: {h.bio!r}")

            # P2-B: Synonym reskinned wonders deduplicated (`WONDER_SYNONYM_SKIPPED`)
            w_recs = CivLedger.apply_province_ops(
                state,
                [
                    {"op": "add_wonder", "province_id": "p27_golden_capital", "wonder": "叩天雷坛"},
                    {"op": "add_wonder", "province_id": "p27_golden_capital", "wonder": "焚天叩雷坛"},
                    {"op": "add_wonder", "province_id": "p27_golden_capital", "wonder": "四阶天雷祭坛"},
                ],
            )
            self.assertTrue(w_recs[0]["ok"])
            self.assertTrue(w_recs[1]["ok"])
            self.assertEqual(w_recs[1]["status"], "WONDER_SYNONYM_SKIPPED")
            self.assertEqual(w_recs[2]["status"], "WONDER_SYNONYM_SKIPPED")
            self.assertEqual(state.provinces["p27_golden_capital"].wonders, ["叩天雷坛"])

    # ------------------------------------------------------------------
    # 29. Law 8 + Law 9: Racial Bloodline Resonance & Real Awake Descent Lifespan Drain
    # ------------------------------------------------------------------
    def test_29_law8_and_law9_racial_resonance_and_descent_awake_drain(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Law 8: If civ.race_tier rises above living Saintess tier (e.g. race_tier=4, s.tier=2),
            # sync_saintess_racial_resonance automatically pulls Saintess up to Lv.4 with lifespan bonus!
            s = state.saintesses["qwen"]
            civ = state.civilizations["civ_human"]
            s.tier = 2
            s.lifespan_remaining = 160.0
            civ.race_tier = 4
            res_events = runner._sync_and_emit_racial_resonance()
            self.assertEqual(len(res_events), 1)
            self.assertEqual(s.tier, 4)
            # Lv.3 (+45) + Lv.4 (+65) = +110 -> 270.0
            self.assertAlmostEqual(s.lifespan_remaining, 270.0, places=1)
            self.assertTrue(
                any(
                    e.type == "TIER_ASCENSION" and e.payload.get("status") == "RACIAL_RESONANCE_ASCENSION"
                    for e in runner.events
                )
            )

            # Law 9: Normal descent drains -3.0y; crisis descent (active boss) drains -5.0y!
            wm = WorldMaster()
            life_before_norm = state.saintesses["sol"].lifespan_remaining
            d_norm = wm.resolve_saintess_descent(
                state,
                "sol",
                "本圣女视察龙脊圣峰后圣眠 30 年。",
                {"action_d100": 60, "war_d100": 50, "tribulation_d100": 20, "relic_d100": 20},
                gm_client=None,
            )
            self.assertEqual(d_norm["awake_drain_receipt"]["drain_years"], 3.0)
            self.assertAlmostEqual(
                state.saintesses["sol"].lifespan_remaining,
                life_before_norm - 3.0,
                places=1,
            )

            # Add an active Epoch Lord crisis -> crisis descent drains -5.0y!
            state.calamities["cal_crisis"] = Calamity(
                calamity_id="cal_crisis",
                name="测试纪元灾厄领主",
                kind="epoch_lord",
                tier=6,
                hp=2600,
                max_hp=2600,
                provinces=["p21_dragonspine_peak"],
                spawn_year=240,
            )
            life_before_crisis = state.saintesses["claude"].lifespan_remaining
            d_crisis = wm.resolve_saintess_descent(
                state,
                "claude",
                "本圣女出征抗击灾厄后圣眠 20 年。",
                {"action_d100": 60, "war_d100": 50, "tribulation_d100": 20, "relic_d100": 20},
                gm_client=None,
            )
            self.assertEqual(d_crisis["awake_drain_receipt"]["drain_years"], 5.0)
            self.assertTrue(d_crisis["awake_drain_receipt"]["is_crisis"])
            self.assertAlmostEqual(
                state.saintesses["claude"].lifespan_remaining,
                life_before_crisis - 5.0,
                places=1,
            )

    # ------------------------------------------------------------------
    # 30. Law 10 + Law 11: Hegemon 12% Defense Hysteresis & Species Pop Growth Cap
    # ------------------------------------------------------------------
    def test_30_law10_and_law11_hegemon_hysteresis_and_species_pop_growth_cap(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Law 10: Set initial hegemon cleanly
            h0 = CivLedger.update_hegemon(state)
            self.assertIsNotNone(h0)
            inc_cid = state.custom_data["_current_hegemon"]["civ_id"]
            inc_score = float(state.custom_data["_current_hegemon"]["score"])
            challenger = "civ_human" if inc_cid != "civ_human" else "civ_fox"

            # Make challenger score slightly higher (~1.05x) while incumbent is healthy & lost no provinces -> NO FLIP!
            def _score_of(cid: str) -> float:
                return float(next(r["score"] for r in CivLedger.compute_hegemony_scores(state) if r["civ_id"] == cid))

            c_civ = state.civilizations[challenger]
            cur_c_score = _score_of(challenger)
            # military_power contributes 0.75 per point
            target_score = inc_score * 1.05
            c_civ.military_power = max(100, int(c_civ.military_power + (target_score - cur_c_score) / 0.75))
            new_c_score = _score_of(challenger)
            self.assertGreater(new_c_score, inc_score)
            self.assertLess(new_c_score, inc_score * 1.12)

            shift_blocked = CivLedger.update_hegemon(state)
            self.assertIsNone(shift_blocked, "Law 10: <12% challenger margin must NOT dethrone healthy incumbent")
            self.assertEqual(state.custom_data["_current_hegemon"]["civ_id"], inc_cid)

            # Once challenger exceeds >= 1.12x incumbent score -> FLIPS cleanly!
            c_civ.military_power += int((inc_score * 0.20) / 0.75)
            shift_ok = CivLedger.update_hegemon(state)
            self.assertIsNotNone(shift_ok)
            assert shift_ok is not None
            self.assertEqual(shift_ok["new_hegemon"]["civ_id"], challenger)

            # Law 11: Species natural population growth cap (Dragon <= +6%, Human <= +22%)
            dragon = state.civilizations["civ_dragon"]
            dragon_pop_before = dragon.population
            CivLedger.apply_civ_ops(
                state,
                [{"op": "delta", "civ_id": "civ_dragon", "population_delta": 50000}],
            )
            max_dragon_gain = max(500, int(dragon_pop_before * 0.06))
            self.assertLessEqual(dragon.population - dragon_pop_before, max_dragon_gain + 2)

            p27 = state.provinces["p27_golden_capital"]
            p27_before = p27.population
            CivLedger.apply_province_ops(
                state,
                [{"op": "population_delta", "province_id": "p27_golden_capital", "delta": 99999}],
            )
            max_human_gain = max(500, int(p27_before * 0.22))
            self.assertLessEqual(p27.population - p27_before, max_human_gain)

    # ------------------------------------------------------------------
    # 31. Law 12: Mandatory Protective Emergency Bell Auto-Trigger
    # ------------------------------------------------------------------
    def test_31_law12_mandatory_emergency_bell_auto_trigger(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Put ALL 9 Saintesses to sleep (including 1-province Claude and 2-province Qwen)
            for sid in state.saintesses:
                CivLedger.put_saintess_to_sleep(state, sid, 40)

            pre_caps, pre_cnts = runner._snapshot_player_territories()

            # When nobody is attacked, 1-province Claude MUST NOT falsely trigger!
            bells_none = CivLedger.detect_mandatory_emergency_bells(state, pre_caps, pre_cnts)
            self.assertEqual(bells_none, [])

            # Capture Qwen's capital p27_golden_capital (Qwen drops 2->1 AND loses capital!)
            state.provinces["p27_golden_capital"].owner_civ_id = "neutral_orcs"
            CivLedger.sync_civ_populations(state)

            bells = CivLedger.detect_mandatory_emergency_bells(state, pre_caps, pre_cnts)
            self.assertEqual([b["saintess_id"] for b in bells], ["qwen"])
            self.assertIn("护国圣钟自鸣", bells[0]["reason"])
            w_res = CivLedger.apply_emergency_wakeup(state, "qwen", bells[0]["reason"], apply_penalty=True)
            self.assertTrue(w_res["ok"])
            self.assertEqual(w_res["penalty_years"], 3.0)
            self.assertEqual(state.saintesses["qwen"].state, "awake")
            self.assertEqual(state.saintesses["qwen"].emergency_wake_count, 1)
            # Claude stays sleeping undisturbed
            self.assertEqual(state.saintesses["claude"].state, "sleeping")

    # ------------------------------------------------------------------
    # 32. P1-A (Live Post-Rollback Reference) + P1-B (Narrative-Receipt Reconciliation)
    # ------------------------------------------------------------------
    def test_32_p1_a_stale_ref_fix_and_p1_b_narrative_receipt_reconciliation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # P1-A: Round 1 fails (triggers restore_state rollback), Round 2 ascends deepseek 1->2!
            gm = _ScriptedGMClient(
                [
                    {
                        "summary": "首轮试图跨两阶导致回滚",
                        "tier_ops": [{"saintess_id": "deepseek", "target_tier": 3}],
                        "slumber_ops": {"sleep_years": 20},
                    },
                    {
                        "summary": "纠偏后稳步晋升至 2 阶并进入圣眠。",
                        "tier_ops": [{"saintess_id": "deepseek", "delta": 1, "reason": "合规晋升2阶"}],
                        "slumber_ops": {"sleep_years": 20},
                    },
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm)
            state = runner.state
            from unittest.mock import patch

            with patch.object(
                EpochDiceRoller,
                "roll_descent_dice",
                return_value={"action_d100": 80, "war_d100": 60, "tribulation_d100": 85, "relic_d100": 50},
            ):
                runner._run_saintess_descent("deepseek", "P1-A回滚后活对象核验")

            desc_events = [
                e for e in runner.events if e.type == "SAINTESS_DESCENT" and e.payload.get("saintess_id") == "deepseek"
            ]
            self.assertEqual(len(desc_events), 1)
            ev = desc_events[0]
            # Must match live post-rollback state.saintesses["deepseek"] (tier=2, lifespan=177.0), NOT stale tier=1!
            self.assertEqual(ev.payload["tier_after"], 2)
            self.assertEqual(ev.payload["tier_after"], state.saintesses["deepseek"].tier)
            self.assertAlmostEqual(
                ev.payload["lifespan_after"],
                state.saintesses["deepseek"].lifespan_remaining,
                places=1,
            )

            # P1-B: Narrative-receipt reconciliation strips false victory celebration when ledger records failure!
            clean_sum, clean_hls, corrections = WorldMaster._reconcile_narrative_with_receipts(
                state,
                "绒光奶龙圣国血脉破限成功突破至四阶，举国欢庆！",
                ["奶龙族成功破限晋升四阶"],
                {
                    "civ_receipts": [
                        {
                            "ok": True,
                            "status": "BLOODLINE_EVOLUTION_FAILED",
                            "civ_id": "civ_milky_dragon",
                            "cap": 3,
                            "roll": 12,
                            "threshold": 46,
                            "progress_remaining": 65,
                            "backlash": True,
                        }
                    ],
                    "tier_receipts": [],
                },
            )
            self.assertGreaterEqual(len(corrections), 1)
            self.assertIn("台账实核", clean_sum)
            self.assertIn("血脉破限未成", clean_sum)
            self.assertNotIn("成功突破", clean_sum)
            self.assertNotIn("成功破限", clean_hls[0])

    # ------------------------------------------------------------------
    # 33. P1-C (Decade BOSS_SLAIN Event & Kind Naming) + P1-D (Permission Tags) + P2-A (Report)
    # ------------------------------------------------------------------
    def test_33_p1_c_decade_boss_slain_event_and_p1_d_prompt_tags_and_p2_a_report(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # P1-C: Regional calamity slain during DECADE_EVOLUTION emits BOSS_SLAIN titled 【区域天灾平定】!
            gm_evo = _ScriptedGMClient(
                [
                    {
                        "summary": "白银诸王联邦集结军团平定了边境灰雾兽潮！",
                        "calamity_ops": [
                            {
                                "op": "damage",
                                "calamity_id": "cal_reg_test",
                                "civ_id": "civ_human",
                                "damage": 900,
                            }
                        ],
                    }
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm_evo)
            state = runner.state
            state.civilizations["civ_human"].race_tier = 3
            state.saintesses["qwen"].tier = 3
            # Put all 9 Saintesses to sleep beyond Year 10 so Year 10 runs DECADE_EVOLUTION cleanly!
            for sid in state.saintesses:
                CivLedger.put_saintess_to_sleep(state, sid, 30)
            state.calamities["cal_reg_test"] = Calamity(
                calamity_id="cal_reg_test",
                name="灰雾边境兽潮",
                kind="regional",
                tier=3,
                hp=800,
                max_hp=800,
                provinces=["p29_sunlit_crossroads"],
                spawn_year=0,
            )
            # Enter decade_tick directly so Year 10 runs DECADE_EVOLUTION cleanly with gm_evo!
            runner._progress()["phase"] = "decade_tick"
            runner.run(max_years=10)

            slain_evs = [e for e in runner.events if e.type == "BOSS_SLAIN"]
            self.assertEqual(len(slain_evs), 1)
            self.assertIn("【区域天灾平定】", slain_evs[0].headline)
            self.assertNotIn("【联军弑神】", slain_evs[0].headline)

            # Verify epoch_lord & world_ender naming as well!
            runner._emit_boss_slain_event(
                {
                    "calamity_id": "cal_el",
                    "calamity_kind": "epoch_lord",
                    "name": "血月骨龙",
                    "winner_civ_id": "civ_human",
                    "participants": ["civ_human"],
                },
                fallback_civs=["civ_human"],
                fallback_sids=["qwen"],
            )
            self.assertIn("【纪元大劫斩首】", runner.events[-1].headline)

            # P1-D: GM prompt permission tags clearly show [可破限:是...] and [生态限制:...]
            state.year = 80
            milky = state.civilizations["civ_milky_dragon"]
            milky.race_tier = 3
            milky.bloodline_evolution_progress = 85
            milky.mana_crystals = 600
            milky.faith = 500
            tags_milky = _format_civ_permission_tags(state, milky)
            self.assertIn("可破限:是(→Cap.4", tags_milky)
            tags_mermaid = _format_civ_permission_tags(state, state.civilizations["civ_mermaid"])
            self.assertIn("生态限制:", tags_mermaid)
            self.assertIn("仅控海域海岸/禁内陆", tags_mermaid)

            # P2-A: Chronicle report renders Chinese civ names for contributors (zero raw dict) & clean truncation!
            state.calamities["cal_reg_test"].contributors = {"civ_human": 800, "civ_dragon": 250}
            runner._emit_event(
                "SAINTESS_DESCENT",
                civs=["civ_human"],
                saintesses=["qwen"],
                headline="【圣女降临】Qwen 降临白银诸王联邦",
                detail="颁布法典",
                payload={
                    "saintess_id": "qwen",
                    "civ_id": "civ_human",
                    "speech": (
                        "朕今日颁布白银万民法典，统一商路度量衡，稳固中央平原之根基。"
                        "此后二十年间，诸侯各司其职，勿生兵戈，待国力积蓄充盈再图远略。"
                        "凡我白银联邦子民，皆须谨守契约与法度，筑高城深池以御魔潮，广兴学院以启魔导新纪元，切不可妄动刀兵自耗国本。"
                        "待二十年圣眠期满之日，朕必亲临黄金王都检阅万邦典籍与星轨大阵，再定大陆霸业新章，此段超长附言将在句末被优雅截断绝不生切半词。"
                    ),
                },
            )
            rep_health = audit_health(state, runner.events)
            rep_path = export_chronicle_report(state, runner.events, rep_health, Path(td) / "chronicle_report.md")
            rep_txt = rep_path.read_text(encoding="utf-8")
            self.assertIn("白银诸王联邦 800", rep_txt)
            self.assertIn("赤金古龙圣庭 250", rep_txt)
            self.assertNotIn("{'civ_human'", rep_txt)
            self.assertIn("九圣女文明", rep_txt)
            self.assertIn("九大文明圣女", rep_txt)
            self.assertIn("切不可妄动刀兵自耗国本。」", rep_txt)
            self.assertNotIn("超长附言", rep_txt)

    # ------------------------------------------------------------------
    # 34. v3.1 Bugs #1/#2/#3/#4: Extreme Negative Pop Floors & Zero Ghost Extinction
    # ------------------------------------------------------------------
    def test_34_v31_bugs_1_2_3_4_pop_zero_floors_and_no_ghost_extinction(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Bug #1: civ_ops extreme negative population_delta (-999999) capped at -35% and >= MIN_OWNED_PROVINCE_POP
            hum = state.civilizations["civ_human"]
            pop_before = hum.population
            CivLedger.apply_civ_ops(
                state, [{"op": "delta", "civ_id": "civ_human", "population_delta": -999999}]
            )
            self.assertGreaterEqual(hum.population, int(pop_before * 0.65) - 5)
            for p in state.civ_provinces("civ_human"):
                self.assertGreaterEqual(p.population, MIN_OWNED_PROVINCE_POP)

            # Repeated extreme negative deltas NEVER drop owned provinces below MIN_OWNED_PROVINCE_POP (800)
            for _ in range(15):
                CivLedger.apply_civ_ops(
                    state, [{"op": "delta", "civ_id": "civ_human", "population_delta": -999999}]
                )
            for p in state.civ_provinces("civ_human"):
                self.assertGreaterEqual(p.population, MIN_OWNED_PROVINCE_POP)
            self.assertEqual(CivLedger.check_extinctions(state), [])
            self.assertEqual(hum.status, "active")

            # Bug #2: province_ops population_delta (-999999) on owned province max -45% & >= 800; wild province MAY drop to 0
            p27 = state.provinces["p27_golden_capital"]
            p27.population = 10000
            CivLedger.apply_province_ops(
                state, [{"op": "population_delta", "province_id": "p27_golden_capital", "delta": -999999}]
            )
            self.assertGreaterEqual(p27.population, 5500)
            p27.population = 1000
            CivLedger.apply_province_ops(
                state, [{"op": "population_delta", "province_id": "p27_golden_capital", "delta": -999999}]
            )
            self.assertEqual(p27.population, MIN_OWNED_PROVINCE_POP)

            wild_p = state.provinces["p05_tidal_strait"]
            self.assertEqual(wild_p.owner_civ_id, "")
            CivLedger.apply_province_ops(
                state, [{"op": "population_delta", "province_id": "p05_tidal_strait", "delta": -999999}]
            )
            self.assertEqual(wild_p.population, 0)

            # Bug #3: calamity devour_province on small owned province (<2000) keeps pop >= 500 & spelling PROVINCE_DEVOURED
            cal = Calamity(
                calamity_id="cal_devour_test",
                name="测试吞噬魔潮",
                kind="regional",
                tier=4,
                hp=800,
                max_hp=800,
                provinces=["p21_dragonspine_peak"],
                spawn_year=30,
            )
            state.calamities[cal.calamity_id] = cal
            p21 = state.provinces["p21_dragonspine_peak"]
            p21.population = 1100
            r_dev = CivLedger.apply_calamity_ops(
                state, [{"op": "devour_province", "calamity_id": cal.calamity_id, "province_id": "p21_dragonspine_peak"}]
            )
            self.assertTrue(r_dev[0]["ok"])
            self.assertEqual(r_dev[0]["status"], "PROVINCE_DEVOURED")
            self.assertGreaterEqual(p21.population, MIN_DEVOUR_PROVINCE_POP)
            p21.population = 650
            CivLedger.apply_calamity_ops(
                state, [{"op": "devour_province", "calamity_id": cal.calamity_id, "province_id": "p21_dragonspine_peak"}]
            )
            self.assertEqual(p21.population, MIN_DEVOUR_PROVINCE_POP)

            # Bug #4: check_extinctions NEVER marks a civ with >=1 province extinct; self-heals corrupted pop=0!
            p21.population = 0
            state.provinces["p22_cinder_caldera"].population = 0
            state.civilizations["civ_dragon"].population = 0
            exts = CivLedger.check_extinctions(state)
            self.assertEqual(exts, [])
            self.assertEqual(state.civilizations["civ_dragon"].status, "active")
            self.assertEqual(state.provinces["p21_dragonspine_peak"].population, MIN_OWNED_PROVINCE_POP)
            self.assertEqual(state.provinces["p22_cinder_caldera"].population, MIN_OWNED_PROVINCE_POP)
            self.assertEqual(state.civilizations["civ_dragon"].population, MIN_OWNED_PROVINCE_POP * 2)

    # ------------------------------------------------------------------
    # 35. v3.1 Bugs #5/#6: Proportional Pop Split & Negative Resource Clamps
    # ------------------------------------------------------------------
    def test_35_v31_bugs_5_6_proportional_pop_split_and_negative_resource_clamps(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Setup small capital (1000) + huge secondary province (50000) for civ_dragon (Law 11 max +6%)
            p_cap = state.provinces["p21_dragonspine_peak"]
            p_big = state.provinces["p22_cinder_caldera"]
            p_cap.population = 1000
            p_big.population = 50000
            CivLedger.sync_civ_populations(state, {"civ_dragon"})

            # Bug #5a: Negative delta -10000 is split proportionally, NEVER emptying the small capital!
            CivLedger.apply_civ_ops(
                state, [{"op": "delta", "civ_id": "civ_dragon", "population_delta": -10000}]
            )
            self.assertGreaterEqual(p_cap.population, MIN_OWNED_PROVINCE_POP)
            self.assertAlmostEqual(p_cap.population, 804, delta=10)
            self.assertAlmostEqual(p_big.population, 40196, delta=50)

            # Bug #5b: Positive delta +50000 respects Law 11 (+6%) on EVERY individual province!
            p_cap.population = 1000
            p_big.population = 50000
            CivLedger.sync_civ_populations(state, {"civ_dragon"})
            CivLedger.apply_civ_ops(
                state, [{"op": "delta", "civ_id": "civ_dragon", "population_delta": 50000}]
            )
            self.assertLessEqual(p_cap.population - 1000, int(1000 * 0.06))
            self.assertLessEqual(p_big.population - 50000, int(50000 * 0.06))

            # Bug #6: Negative military_delta (-50% cap + garrison floor 60*len(owned)) & mana/faith (-60% cap)
            d_civ = state.civilizations["civ_dragon"]
            d_civ.military_power = 600
            d_civ.mana_crystals = 1000
            d_civ.faith = 500
            CivLedger.apply_civ_ops(
                state,
                [
                    {
                        "op": "delta",
                        "civ_id": "civ_dragon",
                        "military_delta": -99999,
                        "mana_delta": -99999,
                        "faith_delta": -99999,
                    }
                ],
            )
            self.assertEqual(d_civ.military_power, 300)  # -50% cap
            self.assertEqual(d_civ.mana_crystals, 400)  # -60% cap
            self.assertEqual(d_civ.faith, 200)  # -60% cap

            # Repeated negative military_delta still preserves garrison floor 60 * 2 = 120
            for _ in range(5):
                CivLedger.apply_civ_ops(
                    state, [{"op": "delta", "civ_id": "civ_dragon", "military_delta": -99999}]
                )
            self.assertEqual(d_civ.military_power, 120)

            # spend_mana is NOT restricted by delta's -60% cap (normal explicit payment works!)
            d_civ.mana_crystals = 500
            r_sp = CivLedger.apply_civ_ops(state, [{"op": "spend_mana", "civ_id": "civ_dragon", "amount": 450}])
            self.assertTrue(r_sp[0]["ok"])
            self.assertEqual(d_civ.mana_crystals, 50)

    # ------------------------------------------------------------------
    # 36. v3.1 Bugs #7/#8/#9: Vassal Liberation, Circular Guard, Dedup & Peace-Ends-War
    # ------------------------------------------------------------------
    def test_36_v31_bugs_7_8_9_vassal_liberation_circular_guard_and_treaty_dedup(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Sign vassal treaty: civ_dragon (overlord) -> civ_catfolk (vassal), expires at Year 30
            r_v1 = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "vassal",
                        "parties": ["civ_dragon", "civ_catfolk"],
                        "duration_years": 30,
                        "terms": "龙契护持附庸",
                    }
                ],
            )
            self.assertTrue(r_v1[0]["ok"])
            self.assertEqual(state.civilizations["civ_catfolk"].status, "vassal")
            self.assertEqual(state.civilizations["civ_catfolk"].overlord, "civ_dragon")

            # Bug #9a: Circular vassalage (2-cycle B->A AND 3-cycle A->B->C->A) blocked!
            r_cyc2 = CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "vassal", "parties": ["civ_catfolk", "civ_dragon"]}]
            )
            self.assertFalse(r_cyc2[0]["ok"])
            self.assertEqual(r_cyc2[0]["status"], "CIRCULAR_VASSALAGE")

            r_chain = CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "vassal", "parties": ["civ_catfolk", "civ_fox"]}]
            )
            self.assertTrue(r_chain[0]["ok"])
            r_cyc3 = CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "vassal", "parties": ["civ_fox", "civ_dragon"]}]
            )
            self.assertFalse(r_cyc3[0]["ok"])
            self.assertEqual(r_cyc3[0]["status"], "CIRCULAR_VASSALAGE")

            # Bug #9b: Duplicate active treaty refreshes in place (TREATY_REFRESHED) instead of stacking
            tr_count_before = len(state.treaties)
            r_dup = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "vassal",
                        "parties": ["civ_dragon", "civ_catfolk"],
                        "duration_years": 20,
                        "terms": "续签龙契",
                    }
                ],
            )
            self.assertTrue(r_dup[0]["ok"])
            self.assertEqual(r_dup[0]["status"], "TREATY_REFRESHED")
            self.assertEqual(len(state.treaties), tr_count_before)

            # Bug #8a: Vassal treaty expiration in advance_time_physics liberates vassal!
            CivLedger.advance_time_physics(state, 25)
            self.assertEqual(state.civilizations["civ_catfolk"].status, "active")
            self.assertEqual(state.civilizations["civ_catfolk"].overlord, "")

            # Bug #8b: declare_war automatically breaks vassal treaty AND liberates vassal!
            CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "vassal", "parties": ["civ_dragon", "civ_catfolk"]}]
            )
            self.assertEqual(state.civilizations["civ_catfolk"].status, "vassal")
            CivLedger.apply_diplomacy_ops(
                state, [{"op": "declare_war", "parties": ["civ_catfolk", "civ_dragon"], "terms": "附庸起义反叛"}]
            )
            self.assertEqual(state.civilizations["civ_catfolk"].status, "active")
            self.assertEqual(state.civilizations["civ_catfolk"].overlord, "")

            # Bug #9c: Signing peaceful alliance auto-ends active war to status="peace"!
            r_ally = CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "alliance", "parties": ["civ_catfolk", "civ_dragon"], "terms": "化干戈为玉帛"}]
            )
            self.assertTrue(r_ally[0]["ok"])
            wars_active = [
                t for t in state.treaties.values()
                if t.status == "active" and t.kind == "war" and set(t.parties) == {"civ_catfolk", "civ_dragon"}
            ]
            self.assertEqual(wars_active, [])
            wars_peace = [
                t for t in state.treaties.values()
                if t.status == "peace" and t.kind == "war" and set(t.parties) == {"civ_catfolk", "civ_dragon"}
            ]
            self.assertEqual(len(wars_peace), 1)

            # Bug #7: Overlord extinction liberates surviving vassals & appends evolution_log!
            CivLedger.apply_diplomacy_ops(
                state, [{"op": "sign", "kind": "vassal", "parties": ["civ_angel", "civ_human"]}]
            )
            self.assertEqual(state.civilizations["civ_human"].status, "vassal")
            self.assertEqual(state.civilizations["civ_human"].overlord, "civ_angel")
            # Remove civ_angel's only province -> extinction
            state.provinces["p20_cloud_sanctum"].owner_civ_id = ""
            exts = CivLedger.check_extinctions(state)
            self.assertEqual([e["civ_id"] for e in exts], ["civ_angel"])
            self.assertEqual(state.civilizations["civ_human"].status, "active")
            self.assertEqual(state.civilizations["civ_human"].overlord, "")
            self.assertTrue(
                any("宗主覆灭，重获独立" in e.get("title", "") for e in state.civilizations["civ_human"].evolution_log)
            )
            self.assertEqual(verify_global_invariants(state), [])

    # ------------------------------------------------------------------
    # 37. v3.1 Bug #10: Capital Relocation & Global Capital Uniqueness Invariants
    # ------------------------------------------------------------------
    def test_37_v31_bug_10_capital_relocation_and_global_uniqueness_invariants(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Give civ_human 3 provinces with distinct pops + corrupt an unowned ghost capital
            state.provinces["p29_sunlit_crossroads"].owner_civ_id = "civ_human"
            state.provinces["p29_sunlit_crossroads"].population = 35000
            state.provinces["p28_silver_breadbasket"].population = 12000
            state.provinces["p05_tidal_strait"].is_capital = True  # ghost unowned capital!

            # Abandoning capital p27_golden_capital (transfer -> "") relocates to highest-pop habitable province (p29)!
            r_ab = CivLedger.apply_province_ops(
                state, [{"op": "transfer", "province_id": "p27_golden_capital", "to_civ": ""}]
            )
            self.assertTrue(r_ab[0]["ok"])
            self.assertFalse(state.provinces["p27_golden_capital"].is_capital)
            self.assertFalse(state.provinces["p05_tidal_strait"].is_capital)
            self.assertEqual(state.civilizations["civ_human"].capital_province, "p29_sunlit_crossroads")
            self.assertTrue(state.provinces["p29_sunlit_crossroads"].is_capital)
            self.assertFalse(state.provinces["p28_silver_breadbasket"].is_capital)

            # Land civ erroneously assigned ocean capital gets auto-relocated back to land province!
            state.provinces["p02_abyssal_trench"].owner_civ_id = "civ_moon_elf"
            state.provinces["p02_abyssal_trench"].population = 99999
            state.civilizations["civ_moon_elf"].capital_province = "p02_abyssal_trench"
            state.provinces["p02_abyssal_trench"].is_capital = True
            state.provinces["p06_emerald_tree"].is_capital = False
            CivLedger.enforce_capital_invariants(state)
            self.assertNotIn(
                state.provinces[state.civilizations["civ_moon_elf"].capital_province].terrain,
                ("ocean", "reef"),
            )
            self.assertEqual(state.civilizations["civ_moon_elf"].capital_province, "p06_emerald_tree")
            self.assertFalse(state.provinces["p02_abyssal_trench"].is_capital)

    # ------------------------------------------------------------------
    # 38. v3.1 Bugs #11/#12/#13/#14: Mid-Bell Queue Priority, Resonance Timing, Events & Mortal End
    # ------------------------------------------------------------------
    def test_38_v31_bugs_11_12_13_14_mid_bell_priority_resonance_timing_and_events(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # (a) Bug #13: SAINTESS_DESCENT.tier_after matches post-resonance tier when race_tier jumps above s.tier!
            gm_res = _ScriptedGMClient(
                [
                    {
                        "summary": "白银诸王联邦族阶突破至 Lv.2 并稳固国本。",
                        "civ_ops": [{"op": "race_tier_up", "civ_id": "civ_human", "delta": 1}],
                        "slumber_ops": {"sleep_years": 20},
                    }
                ]
            )
            runner = _build_fresh_runner(Path(td), gm_client=gm_res)
            state = runner.state
            state.year = 60  # effective_race_ceiling >= 2 for civ_human
            state.saintesses["qwen"].tier = 1
            state.civilizations["civ_human"].race_tier = 1
            runner._run_saintess_descent("qwen", "Bug13共鸣验证")
            desc_ev = [e for e in runner.events if e.type == "SAINTESS_DESCENT"][-1]
            self.assertEqual(state.saintesses["qwen"].tier, 2)
            self.assertEqual(desc_ev.payload["tier_after"], 2)
            self.assertAlmostEqual(
                desc_ev.payload["lifespan_after"],
                state.saintesses["qwen"].lifespan_remaining,
                places=1,
            )

            # (b) Bug #14: DECADE_EVOLUTION emits TIER_ASCENSION & REGIONAL_CALAMITY_SPAWN;
            #     Bug #11: emergency bell killing low-lifespan Saintess emits SAINTESS_MORTAL_END + public_headlines!
            gm_evo = _ScriptedGMClient(
                [
                    {
                        "summary": "十年演化爆发边境灾厄并触发紧急唤醒。",
                        "tier_ops": [{"saintess_id": "sol", "delta": 1, "reason": "古龙破境"}],
                        "calamity_ops": [
                            {
                                "op": "spawn_regional",
                                "name": "焦炎异潮",
                                "tier": 4,
                                "max_hp": 700,
                                "provinces": ["p23_obsidian_pass"],
                            }
                        ],
                        "emergency_wakeups": [{"saintess_id": "grok", "reason": "永夜古堡警钟急鸣"}],
                    }
                ]
            )
            runner2 = _build_fresh_runner(Path(td) / "r2", gm_client=gm_evo)
            st2 = runner2.state
            for sid in st2.saintesses:
                CivLedger.put_saintess_to_sleep(st2, sid, 40)
            st2.saintesses["grok"].lifespan_remaining = 2.0  # <= 3.0 -> emergency wake kills her!
            st2.civilizations["civ_dragon"].faith = 1000
            st2.civilizations["civ_dragon"].mana_crystals = 1000
            runner2._progress()["phase"] = "decade_tick"
            runner2.run(max_years=10)
            ev_types = [e.type for e in runner2.events]
            self.assertIn("TIER_ASCENSION", ev_types)
            self.assertIn("REGIONAL_CALAMITY_SPAWN", ev_types)
            self.assertIn("SAINTESS_MORTAL_END", ev_types)
            self.assertTrue(any("寿尽坐化" in h for h in st2.public_headlines))

            # Bug #11b: _run_conclave filters out Saintess whose civ is extinct
            st2.civilizations["civ_catfolk"].status = "extinct"
            conclave_res = runner2._run_conclave({"participants": ["gemini", "sol"], "topic": "灭族过滤测试"})
            self.assertIn("不足", conclave_res["summary"])

            # (c) Bug #12: Mid-decade mid_bells inserts victim Saintess at FRONT of unacted wake_queue!
            action_order: list[str] = []

            class _OrderMockDriver(OfflineMockSaintessDriver):
                def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
                    action_order.append(self.actor_id)
                    return super().decide_turn(ctx)

            # GM patch for first actor ("glm"): captures sleeping "gemini"'s capital p11_starmoon_oasis!
            gm_bell = _ScriptedGMClient(
                [
                    {
                        "summary": "狐族奇袭攻占星月绿洲！",
                        "province_ops": [
                            {"op": "capture", "province_id": "p11_starmoon_oasis", "to_civ": "civ_fox"}
                        ],
                        "slumber_ops": {"sleep_years": 20},
                    },
                    {"summary": "紧急出关反击护国！", "slumber_ops": {"sleep_years": 20}},
                    {"summary": "按序降临理政。", "slumber_ops": {"sleep_years": 20}},
                ]
            )
            cfg = _load_world_bible()
            drv_map = {sid: _OrderMockDriver(sid, seed=7) for sid in cfg["saintesses"]}
            runner3 = CivRunner(
                config=cfg, drivers=drv_map, run_dir=Path(td) / "r3", gm_client=gm_bell, seed=7, verbose=False
            )
            st3 = runner3.state
            # Give civ_fox adjacent province p12_mirage_bazaar so capture of p11 is adjacent & legal
            st3.provinces["p12_mirage_bazaar"].owner_civ_id = "civ_fox"
            CivLedger.sync_civ_populations(st3)
            # Put gemini to sleep with 2 provinces (give her p13_glass_dunes too so losing p11 leaves her alive at 1 prov!)
            st3.provinces["p13_glass_dunes"].owner_civ_id = "civ_catfolk"
            CivLedger.sync_civ_populations(st3)
            CivLedger.put_saintess_to_sleep(st3, "gemini", 40)
            st3.year = 20
            prog3 = runner3._progress()
            prog3["phase"] = "descents"
            prog3["wake_queue"] = ["glm", "qwen"]
            prog3["wake_reasons"] = {"glm": "如期苏醒", "qwen": "如期苏醒"}
            prog3["acted_in_decade"] = []
            runner3.run(max_years=20)
            # gemini MUST act immediately after glm and BEFORE qwen!
            self.assertEqual(action_order[:3], ["glm", "gemini", "qwen"])

    # ------------------------------------------------------------------
    # 39. v3.1 Bugs #15/#16/#19: Strict Hero Bounds & Localization, Wonder Suffix Dedup, Law 2 Siege
    # ------------------------------------------------------------------
    def test_39_v31_bugs_15_16_19_strict_hero_bounds_localization_wonder_suffix_and_law2(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # Bug #15a: Recruit & promote strictly <= min(bloodline_cap, race_tier); English names localized!
            state.civilizations["civ_human"].race_tier = 2
            r_rec = CivLedger.apply_hero_ops(
                state,
                [
                    {"op": "recruit", "hero_id": "h_en1", "civ_id": "civ_human", "name": "Sariel", "tier": 8},
                    {"op": "recruit", "hero_id": "h_en2", "civ_id": "civ_human", "name": "Aurelius", "tier": 5},
                    {"op": "recruit", "hero_id": "h_en3", "civ_id": "civ_human", "name": "Xylarion", "tier": 2},
                ],
            )
            self.assertEqual(state.heroes["h_en1"].name, "萨列尔")
            self.assertEqual(state.heroes["h_en2"].name, "奥勒留")
            self.assertRegex(state.heroes["h_en3"].name, r"[\u4e00-\u9fff]")
            self.assertEqual(state.heroes["h_en1"].tier, 2)
            r_pro = CivLedger.apply_hero_ops(state, [{"op": "promote", "hero_id": "h_en1"}])
            self.assertEqual(state.heroes["h_en1"].tier, 2)
            self.assertTrue(r_pro[0]["capped_by_bloodline"])

            # Bug #15b: Dead hero cannot be turned/promoted; cannot turn to extinct civ; turn clamps tier to target civ!
            CivLedger.apply_hero_ops(state, [{"op": "kill", "hero_id": "h_en2"}])
            r_dead_turn = CivLedger.apply_hero_ops(
                state, [{"op": "turn", "hero_id": "h_en2", "to_civ": "civ_dragon"}]
            )
            self.assertFalse(r_dead_turn[0]["ok"])
            self.assertEqual(r_dead_turn[0]["status"], "HERO_ALREADY_DEAD")

            state.civilizations["civ_catfolk"].status = "extinct"
            r_ext_turn = CivLedger.apply_hero_ops(
                state, [{"op": "turn", "hero_id": "h_en1", "to_civ": "civ_catfolk"}]
            )
            self.assertFalse(r_ext_turn[0]["ok"])
            self.assertEqual(r_ext_turn[0]["status"], "EXTINCT_CIV")

            state.civilizations["civ_dragon"].race_tier = 1
            r_ok_turn = CivLedger.apply_hero_ops(
                state, [{"op": "turn", "hero_id": "h_en1", "to_civ": "civ_dragon"}]
            )
            self.assertTrue(r_ok_turn[0]["ok"])
            self.assertEqual(state.heroes["h_en1"].tier, 1)  # clamped from 2 -> 1!

            # Bug #16: Wonder suffix + >=1 core char synonym dedup (潮音圣殿 / 潮汐圣殿 / 潮歌圣殿)
            w_recs = CivLedger.apply_province_ops(
                state,
                [
                    {"op": "add_wonder", "province_id": "p01_coral_isle", "wonder": "潮音圣殿"},
                    {"op": "add_wonder", "province_id": "p01_coral_isle", "wonder": "潮汐圣殿"},
                    {"op": "add_wonder", "province_id": "p01_coral_isle", "wonder": "潮歌圣殿"},
                    {"op": "add_wonder", "province_id": "p01_coral_isle", "wonder": "星月圣殿"},
                ],
            )
            self.assertEqual(w_recs[0]["status"], "WONDER_BUILT")
            self.assertEqual(w_recs[1]["status"], "WONDER_SYNONYM_SKIPPED")
            self.assertEqual(w_recs[2]["status"], "WONDER_SYNONYM_SKIPPED")
            self.assertEqual(w_recs[3]["status"], "WONDER_BUILT")
            self.assertEqual(state.provinces["p01_coral_isle"].wonders, ["潮音圣殿", "星月圣殿"])

            # Bug #19: Verify neutral initial military boosts in world_bible_aether.yaml (population untouched!)
            cfg = _load_world_bible()
            nc = cfg["neutral_civilizations"]
            self.assertEqual(nc["neutral_dwarves"]["military_power"], 630)
            self.assertEqual(nc["neutral_forest_elves"]["military_power"], 570)
            self.assertEqual(nc["neutral_goblins"]["military_power"], 400)
            self.assertEqual(nc["neutral_orcs"]["military_power"], 570)
            self.assertEqual(nc["neutral_drow"]["military_power"], 570)
            self.assertEqual(nc["neutral_naga"]["military_power"], 570)
            self.assertEqual(nc["neutral_golem_spire"]["military_power"], 580)

    # ------------------------------------------------------------------
    # 40. v3.1 Bugs #17/#20/#21: Overstretch Grace, Narrative Hallucination/English Guard & Malformed JSON
    # ------------------------------------------------------------------
    def test_40_v31_bugs_17_20_21_overstretch_grace_narrative_hallucination_and_malformed_json(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            wm = WorldMaster()

            # Bug #17: 6-province hegemon with reign_y=10 (<30) enjoys grace period (NO overstretch warning!)
            for pid in ("p29_sunlit_crossroads", "p34_ancient_monolith", "p32_blood_steppe", "p33_warlord_barrens"):
                state.provinces[pid].owner_civ_id = "civ_human"
            CivLedger.sync_civ_populations(state)
            state.year = 50
            state.custom_data["_current_hegemon"] = {
                "civ_id": "civ_human",
                "civ_name": "白银诸王联邦",
                "since_year": 40,
            }
            brief_grace = build_saintess_briefing(state, "qwen", runner.events)
            self.assertNotIn("帝国过载警告", brief_grace)
            # After 30 years reign (year=70, since_year=40) -> overstretch warning triggers!
            state.year = 70
            brief_over = build_saintess_briefing(state, "qwen", runner.events)
            self.assertIn("帝国过载警告", brief_over)

            # Bug #20: Free-text tier hallucination, cap hallucination, false hegemon, extinct revival & pure-English guard
            state.saintesses["qwen"].tier = 2
            state.civilizations["civ_human"].race_tier = 2
            state.civilizations["civ_milky_dragon"].bloodline_cap = 3
            state.civilizations["civ_catfolk"].status = "extinct"
            state.civilizations["civ_catfolk"].extinct_year = 40

            s_out, h_out, corr = WorldMaster._reconcile_narrative_with_receipts(
                state,
                "Qwen突破至Lv.5！绒光奶龙圣国血脉破限至Cap.6！铁炉锻造王国加冕当世霸主！星月灵猫邦联再度崛起扩张！",
                [
                    "The Silver Kings Federation conquered the central plains in a glorious victory over all rivals.",
                    "矮人族成为大陆霸主！",
                ],
                {"civ_receipts": [], "tier_receipts": []},
            )
            self.assertGreaterEqual(len(corr), 4)
            self.assertIn("当前实际为Lv.2", s_out)
            self.assertIn("血脉上限实际为Cap.3", s_out)
            self.assertIn("当世大陆霸主为白银诸王联邦", s_out)
            self.assertIn("已于圣历40年灭族", s_out)
            self.assertRegex(h_out[0], r"[\u4e00-\u9fff]{6,}")  # pure English headline replaced with Chinese!
            self.assertIn("当世大陆霸主为白银诸王联邦", h_out[1])

            s_en, _, corr_en = WorldMaster._reconcile_narrative_with_receipts(
                state,
                "This entire summary leaked out in plain English without any Chinese narration at all.",
                [],
                {},
            )
            self.assertRegex(s_en, r"[\u4e00-\u9fff]{10,}")
            self.assertTrue(any("语言守卫" in c for c in corr_en))

            # Bug #21: Malformed LLM JSON fields & non-dict patch [1,2,3] -> ZERO crashes!
            class _BrokenGM:
                def call_json(self, **kwargs: Any) -> Any:
                    return [1, 2, 3]

            evo_safe = wm.evolve_world_decade(state, 10, {"civ_rolls": {}}, gm_client=_BrokenGM())
            self.assertIsInstance(evo_safe, dict)

            malformed_patch: dict[str, Any] = {
                "summary": "畸形字段压测",
                "drama_score": "极高",
                "civ_ops": [
                    {
                        "op": "delta",
                        "civ_id": "civ_human",
                        "population_delta": "大量",
                        "mana_delta": "+500",
                        "faith_delta": "12.0",
                        "military_delta": None,
                        "bloodline_progress_delta": True,
                        "race_tier_delta": "四阶",
                    }
                ],
                "province_ops": [{"op": "population_delta", "province_id": "p27_golden_capital", "delta": "很多"}],
                "tier_ops": [{"saintess_id": "qwen", "target_tier": "九阶"}],
                "hero_ops": [{"op": "recruit", "civ_id": "civ_human", "name": "罗兰", "tier": "五阶", "age": "中年", "loyalty": None}],
                "diplomacy_ops": [{"op": "sign", "kind": "alliance", "parties": 99999}],
                "calamity_ops": [{"op": "spawn_regional", "name": "异象", "tier": "四阶", "max_hp": "很多"}],
                "slumber_ops": {"sleep_years": "二十年"},
            }
            _, app_mal, _ = wm._apply_patch_with_retry(
                state, malformed_patch, gm_client=None, base_prompt="malformed"
            )
            self.assertIsInstance(app_mal, dict)

            # Bug #21: Saintess.from_dict clamps negative lifespan & age to >= 0.0
            s_clamped = Saintess.from_dict({"saintess_id": "t", "name": "T", "nickname": "T", "civ_id": "c", "lifespan_remaining": -25.5, "age": -10.0})
            self.assertEqual(s_clamped.lifespan_remaining, 0.0)
            self.assertEqual(s_clamped.age, 0.0)

    # ------------------------------------------------------------------
    # 41. v3.1 Bug #22: Atlas Fallen Saintess Tombstone Offset & Zero Overlap + JS Check
    # ------------------------------------------------------------------
    def test_41_v31_bug_22_atlas_fallen_saintess_offset_and_js_syntax(self) -> None:
        from civ_engine.atlas_exporter import export_atlas_html

        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            # Put fallen Gemini and living Qwen on the same province p27_golden_capital
            state.saintesses["gemini"].state = "fallen"
            state.civilizations["civ_catfolk"].status = "extinct"
            state.civilizations["civ_catfolk"].capital_province = "p27_golden_capital"
            runner._record_atlas_snapshot(phase="decade_close", note="Bug22重影验证")
            atlas_p = export_atlas_html(state, runner.events, Path(td) / "atlas.html")
            html = atlas_p.read_text(encoding="utf-8")

            # Verify two-pass layering, compact tombstone offset (-16, -16, r=5.2, opacity=0.62, †), and ±11px spread
            self.assertIn("saintess-tombstone", html)
            self.assertIn("saintess-living", html)
            self.assertIn('r: "5.2"', html)
            self.assertIn('opacity: "0.62"', html)
            self.assertIn("p.x - 16", html)
            self.assertIn("p.y - 16", html)
            self.assertIn("†", html)
            self.assertLess(html.index("Pass 1 (bottom layer)"), html.index("Pass 2 (top layer)"))

            node_bin = shutil.which("node")
            if node_bin:
                scripts = re.findall(r"<script>(.*?)</script>", html, re.DOTALL)
                js_tmp = Path(td) / "_check_atlas_bug22.js"
                js_tmp.write_text(scripts[-1], encoding="utf-8")
                proc = subprocess.run(
                    [node_bin, "--check", str(js_tmp)],
                    capture_output=True,
                    text=True,
                    creationflags=CREATE_NO_WINDOW if os.name == "nt" else 0,
                )
                self.assertEqual(proc.returncode, 0, f"JS syntax error: {proc.stderr}")

    # ------------------------------------------------------------------
    # 42. v3.1 Chaos / Adversarial Patch Fuzzer (250 Rounds x 15 Hard Invariants)
    # ------------------------------------------------------------------
    def test_42_v31_chaos_fuzz_250_rounds_zero_invariant_violations(self) -> None:
        res = run_chaos_fuzz_rounds(rounds=250, seed=314159)
        self.assertTrue(res["passed"], f"Chaos fuzzing invariant violations: {res['violations'][:5]}")
        self.assertEqual(res["violations"], [])
        self.assertGreater(res["ops_executed"], 200)

    # ------------------------------------------------------------------
    # 43. v3.1 5-Seed x 200-Year Ep1 Offline Stress Matrix
    # ------------------------------------------------------------------
    def test_43_v31_five_seed_200y_ep1_offline_matrix(self) -> None:
        matrix = run_ep1_seed_matrix([11, 42, 108, 2026, 7777])
        self.assertTrue(matrix["passed"], f"5-seed matrix violations: {matrix['violations'][:5]}")
        self.assertEqual(matrix["total_violations"], 0)
        self.assertEqual(len(matrix["runs"]), 5)
        for r in matrix["runs"]:
            self.assertEqual(r["fog_leaks"], 0, f"Seed {r['seed']} fog leak")
            self.assertEqual(r["world_enders"], 0, f"Seed {r['seed']} premature world ender")
            self.assertGreaterEqual(r["bloodline_breakthroughs"], 1, f"Seed {r['seed']} expected bloodline breakthrough")
            self.assertGreaterEqual(r["neutrals_alive"], 6, f"Seed {r['seed']} neutral survival too low: {r['neutrals_alive']}/10")

    # ------------------------------------------------------------------
    # 44. v3.1 Full 1,000-Year 5-Episode Lossless CLI --resume Relay (0->200->400->600->800->1000)
    # ------------------------------------------------------------------
    def test_44_v31_full_1000y_five_episode_lossless_resume_relay(self) -> None:
        relay = run_millennial_1000y_relay(seed=2026)
        self.assertTrue(relay["passed"], f"1000y relay violations: {relay['violations'][:5]}")
        self.assertEqual(len(relay["episodes"]), 5)
        self.assertEqual(relay["episodes"][-1]["target_year"], 1000)
        self.assertEqual(relay["atlas_episodes_buttons"], 5)
        self.assertEqual(sum(ep["fog_leaks"] for ep in relay["episodes"]), 0)
        cal_dist = relay["calamity_distribution"]
        self.assertGreaterEqual(cal_dist["regional"], 1, f"Expected regional calamities in 1000y: {cal_dist}")
        self.assertGreaterEqual(cal_dist["epoch_lord"] + cal_dist["world_ender"] + cal_dist["apocalypse_god"], 1, f"Expected mid/late-era calamities in 1000y: {cal_dist}")
        self.assertGreaterEqual(relay["bloodline_breakthroughs_total"], 3)

    # ------------------------------------------------------------------
    # 45. Bug #23: Anti-Free-Godhood Guard (No Lv.9/10 Bypass via race_tier_up or Resonance)
    # ------------------------------------------------------------------
    def test_45_bug23_anti_free_godhood_resonance_and_divine_race_tier_gate(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            state.year = 600

            # Setup Qwen with Cap.10 and race_tier=8, Saintess still Lv.8, ZERO relics!
            civ = state.civilizations["civ_human"]
            s = state.saintesses["qwen"]
            civ.bloodline_cap = 10
            civ.race_tier = 8
            s.tier = 8
            s.last_ascension_year = 500
            for r in state.relics.values():
                if r.owner_civ_id == "civ_human":
                    r.owner_civ_id = ""

            # (a) race_tier_up 8 -> 9 MUST be blocked while Saintess is still Lv.8!
            r_rt9_blk = CivLedger.apply_civ_ops(
                state, [{"op": "race_tier_up", "civ_id": "civ_human", "delta": 1}]
            )
            self.assertFalse(r_rt9_blk[0]["ok"])
            self.assertEqual(r_rt9_blk[0]["status"], "DIVINE_ASCENSION_REQUIRED")
            self.assertEqual(civ.race_tier, 8)
            tags = _format_civ_permission_tags(state, civ)
            self.assertIn("可升族阶:否(须圣女先登Lv.9)", tags)

            # (b) Even if race_tier were forced to 10 in corrupted state, sync_saintess_racial_resonance
            #     MUST cap free catch-up at Lv.8 and NEVER grant free Demigod/True God!
            s.tier = 6
            civ.race_tier = 10
            res_ev = CivLedger.sync_saintess_racial_resonance(state)
            self.assertEqual(len(res_ev), 1)
            self.assertEqual(s.tier, 8)
            self.assertNotEqual(s.state, "ascended_god")
            self.assertLess(s.lifespan_remaining, 90000.0)
            civ.race_tier = 8

            # (c) Neutral civ cannot raise race_tier above mortal peak Lv.8!
            titans = state.civilizations["neutral_titans"]
            titans.bloodline_cap = 10
            titans.race_tier = 8
            r_neut = CivLedger.apply_civ_ops(
                state, [{"op": "race_tier_up", "civ_id": "neutral_titans", "delta": 1}]
            )
            self.assertFalse(r_neut[0]["ok"])
            self.assertEqual(r_neut[0]["status"], "MORTAL_RACE_TIER_CAP")
            self.assertEqual(titans.race_tier, 8)

            # (d) Once Saintess legitimately ascends Lv.8 -> Lv.9 (with unsealed relic + faith + tribulation),
            #     race_tier_up 8 -> 9 immediately unlocks; and Lv.10 unlocks race_tier_up 9 -> 10!
            s.last_ascension_year = 500
            civ.faith = 2500
            civ.mana_crystals = 3000
            rel_list = [r for r in state.relics.values() if not r.is_divinity_shard][:2]
            rel_list[0].owner_civ_id = "civ_human"
            rel_list[0].province_id = civ.capital_province
            r_t9 = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 90})
            self.assertTrue(r_t9["ok"])
            self.assertEqual(s.tier, 9)

            r_rt9_ok = CivLedger.apply_civ_ops(
                state, [{"op": "race_tier_up", "civ_id": "civ_human", "delta": 1}]
            )
            self.assertTrue(r_rt9_ok[0]["ok"])
            self.assertEqual(civ.race_tier, 9)

            # Attempting race_tier 9 -> 10 before Saintess hits Lv.10 still blocked!
            r_rt10_blk = CivLedger.apply_civ_ops(
                state, [{"op": "race_tier_up", "civ_id": "civ_human", "delta": 1}]
            )
            self.assertFalse(r_rt10_blk[0]["ok"])
            self.assertEqual(r_rt10_blk[0]["status"], "DIVINE_ASCENSION_REQUIRED")

            # Legitimate Lv.10 ascension with 2 unsealed relics + cooldown unlocks race_tier 10!
            state.year = 660
            rel_list[1].owner_civ_id = "civ_human"
            rel_list[1].province_id = civ.capital_province
            r_t10 = CivLedger.attempt_ascension(state, "qwen", dice={"tribulation_d100": 95})
            self.assertTrue(r_t10["ok"])
            self.assertEqual(s.tier, 10)
            self.assertEqual(s.state, "ascended_god")
            r_rt10_ok = CivLedger.apply_civ_ops(
                state, [{"op": "race_tier_up", "civ_id": "civ_human", "delta": 1}]
            )
            self.assertTrue(r_rt10_ok[0]["ok"])
            self.assertEqual(civ.race_tier, 10)

    # ------------------------------------------------------------------
    # 46. v3.2 Time-Travel In-Place Rollback, Auto-Backup, Event Truncation & Legacy Phase Fix
    # ------------------------------------------------------------------
    def test_46_time_travel_rollback_in_place_backup_truncation_and_legacy_phase_fix(self) -> None:
        from tests.stress_sim_v31 import verify_global_invariants
        from civ_engine.models import CivWorldState
        from civ_engine.reporter import load_events

        with tempfile.TemporaryDirectory() as td:
            rc0 = cli_main(
                [
                    "--offline-mock",
                    "--years", "80",
                    "--seed", "42",
                    "--run-id", "rb_orig",
                    "--runs-dir", td,
                    "--quiet",
                ]
            )
            self.assertEqual(rc0, 0)
            run_dir = Path(td) / "rb_orig"

            # Verify new year_XXX.json snapshots save cleanly with phase == "decade_tick"
            for y in (0, 40, 80):
                y_raw = json.loads((run_dir / "snapshots" / f"year_{y:03d}.json").read_text(encoding="utf-8"))
                self.assertEqual(y_raw["custom_data"]["_progress"]["phase"], "decade_tick", f"year_{y:03d}")

            # --list-snapshots works and lists all checkpoints
            pts = CivRunner.list_rollback_points(run_dir)
            tags = {p["tag"] for p in pts}
            self.assertIn("init", tags)
            self.assertIn("year_000", tags)
            self.assertIn("year_040", tags)
            self.assertIn("year_080", tags)
            self.assertEqual(cli_main(["--list-snapshots", str(run_dir)]), 0)

            # Simulate a legacy v3.0 snapshot where year_040.json was saved at phase == "decade_close"
            y40_path = run_dir / "snapshots" / "year_040.json"
            y40_data = json.loads(y40_path.read_text(encoding="utf-8"))
            y40_data["custom_data"]["_progress"]["phase"] = "decade_close"
            y40_path.write_text(json.dumps(y40_data, ensure_ascii=False), encoding="utf-8")

            # In-place --rollback-year 40 --rollback-only (zero year advance, re-exports artifacts at Y40!)
            rc_rb = cli_main(
                [
                    "--resume", str(run_dir),
                    "--rollback-year", "40",
                    "--rollback-only",
                    "--quiet",
                ]
            )
            self.assertEqual(rc_rb, 0)

            h40 = json.loads((run_dir / "health_check.json").read_text(encoding="utf-8"))
            self.assertEqual(h40["years_completed"], 40)
            self.assertEqual(h40["fog_audit"]["leaks"], 0)
            evs_after_rb = load_events(run_dir / "events.jsonl")
            self.assertTrue(all(ev.year <= 40 for ev in evs_after_rb), "Future events leaked after rollback!")
            self.assertTrue(any(ev.type == "SIM_ROLLBACK" for ev in evs_after_rb))
            self.assertFalse((run_dir / "snapshots" / "year_050.json").exists())
            self.assertFalse((run_dir / "snapshots" / "year_080.json").exists())
            self.assertFalse((run_dir / "snapshots" / "final.json").exists())
            # Automatic tail backup MUST exist!
            backups = list((run_dir / "rollback_backups").glob("before_y040_*"))
            self.assertEqual(len(backups), 1)
            self.assertTrue((backups[0] / "events.jsonl").is_file())
            self.assertTrue((backups[0] / "snapshots" / "year_080.json").is_file())

            # Resume from rolled-back Y40 -> Y80: MUST NOT duplicate Year 40 DECADE_CHRONICLE!
            rc_cont = cli_main(
                [
                    "--offline-mock",
                    "--resume", str(run_dir),
                    "--years", "80",
                    "--quiet",
                ]
            )
            self.assertEqual(rc_cont, 0)
            evs_final = load_events(run_dir / "events.jsonl")
            y40_chrons = [e for e in evs_final if e.year == 40 and e.type == "DECADE_CHRONICLE"]
            self.assertEqual(len(y40_chrons), 1, f"Legacy phase fix failed; Year 40 narrated {len(y40_chrons)} times!")
            final_state = CivWorldState.from_dict(
                json.loads((run_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            )
            self.assertEqual(final_state.year, 80)
            self.assertEqual(verify_global_invariants(final_state, check_roundtrip=True), [])

    # ------------------------------------------------------------------
    # 47. v3.2 Parallel-Timeline Fork (--fork-to), Reseed Divergence & Direct Snapshot Rollback
    # ------------------------------------------------------------------
    def test_47_parallel_timeline_fork_reseed_divergence_and_direct_snapshot_rollback(self) -> None:
        from tests.stress_sim_v31 import verify_global_invariants
        from civ_engine.models import CivWorldState
        from civ_engine.reporter import load_events

        with tempfile.TemporaryDirectory() as td:
            rc0 = cli_main(
                [
                    "--offline-mock",
                    "--years", "80",
                    "--seed", "42",
                    "--run-id", "prime_line",
                    "--runs-dir", td,
                    "--quiet",
                ]
            )
            self.assertEqual(rc0, 0)
            prime_dir = Path(td) / "prime_line"
            prime_events_raw = (prime_dir / "events.jsonl").read_text(encoding="utf-8")
            prime_final_raw = (prime_dir / "snapshots" / "final.json").read_text(encoding="utf-8")

            # (a) Fork at Year 40 with a DIFFERENT seed=9999 -> prime_line 100% untouched & branch diverges!
            rc_fork = cli_main(
                [
                    "--offline-mock",
                    "--resume", str(prime_dir),
                    "--rollback-year", "40",
                    "--fork-to", "alt_branch_9999",
                    "--seed", "9999",
                    "--years", "80",
                    "--quiet",
                ]
            )
            self.assertEqual(rc_fork, 0)
            alt_dir = Path(td) / "alt_branch_9999"
            self.assertTrue(alt_dir.is_dir())
            # Source timeline MUST remain bit-for-bit untouched!
            self.assertEqual((prime_dir / "events.jsonl").read_text(encoding="utf-8"), prime_events_raw)
            self.assertEqual((prime_dir / "snapshots" / "final.json").read_text(encoding="utf-8"), prime_final_raw)

            alt_evs = load_events(alt_dir / "events.jsonl")
            rb_ev = [e for e in alt_evs if e.type == "SIM_ROLLBACK"]
            self.assertEqual(len(rb_ev), 1)
            self.assertEqual(rb_ev[0].payload.get("mode"), "fork")
            self.assertEqual(rb_ev[0].payload.get("reseed"), 9999)

            alt_state = CivWorldState.from_dict(
                json.loads((alt_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            )
            prime_state = CivWorldState.from_dict(json.loads(prime_final_raw))
            self.assertEqual(alt_state.year, 80)
            self.assertEqual(verify_global_invariants(alt_state, check_roundtrip=True), [])
            # Divergent seed MUST alter post-Y40 history!
            self.assertNotEqual(
                {cid: (c.population, c.mana_crystals, c.faith, c.military_power) for cid, c in alt_state.civilizations.items()},
                {cid: (c.population, c.mana_crystals, c.faith, c.military_power) for cid, c in prime_state.civilizations.items()},
            )

            # (b) Forking into an already-existing non-empty target directory MUST be rejected!
            with self.assertRaises(FileExistsError):
                CivRunner.prepare_rollback_or_fork(
                    prime_dir,
                    prime_dir / "snapshots" / "year_040.json",
                    fork_run_dir=alt_dir,
                )

            # (c) Direct `--resume "<dir>/snapshots/year_030.json" --years 60` auto-detects rollback cleanly!
            rc_direct = cli_main(
                [
                    "--offline-mock",
                    "--resume", str(alt_dir / "snapshots" / "year_030.json"),
                    "--years", "60",
                    "--quiet",
                ]
            )
            self.assertEqual(rc_direct, 0)
            dir_evs = load_events(alt_dir / "events.jsonl")
            self.assertTrue(all(ev.year <= 60 for ev in dir_evs))
            self.assertFalse((alt_dir / "snapshots" / "year_070.json").exists())
            self.assertTrue(list((alt_dir / "rollback_backups").glob("before_y030_*")))
            dir_state = CivWorldState.from_dict(
                json.loads((alt_dir / "snapshots" / "final.json").read_text(encoding="utf-8"))
            )
            self.assertEqual(dir_state.year, 60)
            self.assertEqual(verify_global_invariants(dir_state, check_roundtrip=True), [])

    # ------------------------------------------------------------------
    # 48. DoubaoWorkDriver & v3.2 Polish Invariants (Cumulative Law 11, Regional Dedup, Leaderboard, Narrator/Milestone Guard)
    # ------------------------------------------------------------------
    def test_48_doubao_work_driver_and_v32_polish_invariants(self) -> None:
        # (a) DoubaoWorkDriver output parser & zero-fallback SeatPausedError
        ok_parsed = parse_doubao_work_output(
            '{"ok": true, "model": "Qwen 4 Max 高", "text": "白银诸王，听吾敕令。", "thinking_len": 42, "elapsed_ms": 12000}',
            "",
            0,
            actor_id="qwen",
        )
        self.assertEqual(ok_parsed["text"], "白银诸王，听吾敕令。")
        with self.assertRaises(SeatPausedError):
            parse_doubao_work_output("", '{"ok": false, "error": "ECONNREFUSED"}', 1, actor_id="qwen")
        with self.assertRaises(SeatPausedError):
            parse_doubao_work_output('{"ok": true, "text": "   "}', "", 0, actor_id="qwen")
        with self.assertRaises(SeatPausedError):
            parse_doubao_work_output('{"ok": false, "error": "额度上限"}', "", 0, actor_id="qwen")

        with tempfile.TemporaryDirectory() as td:
            drv = DoubaoWorkDriver(
                "qwen",
                model="Qwen 4 Max",
                effort="高",
                port=19841,
                sandbox_manager=SandboxManager(Path(td) / "sb_root"),
                bridge_script=Path(td) / "nonexistent_bridge.mjs",
                retries=0,
            )
            self.assertTrue(drv._resolve_sandbox("", "qwen").is_dir())
            drv.extra_system_prompt = "你是白银圣女。"
            tctx = TurnContext(
                actor_id="qwen",
                actor_name="白银圣女·千问",
                nickname="白银圣女",
                time_str="星骸历 10 年",
                location="白银王庭",
                world_rules_md="法则一",
                briefing_md="领地简报",
                inbox_md="收件箱内容",
                prompt="下达神谕",
            )
            prompt_str = drv._build_turn_prompt(tctx)
            self.assertIn("白银圣女", prompt_str)
            self.assertIn("严禁调用任何本地工具", prompt_str)
            with self.assertRaises(SeatPausedError):
                drv.decide_turn(tctx)
            self.assertIn("doubao_work/Qwen 4 Max", drv.get_stats()["by_model"])

            # (b) Law 11 cumulative per-decade population growth cap (prevents multi-op compounding!)
            runner = _build_fresh_runner(Path(td) / "sim")
            state = runner.state
            CivLedger.advance_time_physics(state, 10)
            civ_h = state.civilizations["civ_human"]
            cap_pid = civ_h.capital_province
            base_pop = state.provinces[cap_pid].population
            max_pct = CivLedger.species_max_pop_growth_pct(civ_h)
            decade_ceiling = base_pop + int(max(1000, base_pop) * max_pct)
            # Fire 3 huge positive population ops in the SAME decade (province_ops + 2x civ_ops)
            CivLedger.apply_province_ops(state, [{"op": "population_delta", "province_id": cap_pid, "delta": 999999}])
            CivLedger.apply_civ_ops(state, [{"op": "delta", "civ_id": "civ_human", "population_delta": 999999}])
            CivLedger.apply_province_ops(state, [{"op": "population_delta", "province_id": cap_pid, "delta": 999999}])
            self.assertLessEqual(state.provinces[cap_pid].population, decade_ceiling)
            self.assertEqual(state.provinces[cap_pid].population, decade_ceiling)

            # (c) Same-province active regional calamity dedup
            r_c1 = CivLedger.apply_calamity_ops(
                state,
                [{"op": "spawn_regional", "name": "黑雾兽潮", "tier": 3, "provinces": [cap_pid], "max_hp": 500}],
            )
            self.assertTrue(r_c1[0]["ok"])
            r_c2 = CivLedger.apply_calamity_ops(
                state,
                [{"op": "spawn_regional", "name": "血雾兽潮换皮", "tier": 3, "provinces": [cap_pid], "max_hp": 500}],
            )
            self.assertFalse(r_c2[0]["ok"])
            self.assertEqual(r_c2[0]["status"], "REGIONAL_CALAMITY_ALREADY_ACTIVE")

            # (d) Leaderboard living-before-extinct sort
            state.saintesses["qwen"].tier = 6
            state.civilizations["civ_human"].status = "extinct"
            state.saintesses["sol"].tier = 2
            state.civilizations["civ_dragon"].status = "active"
            lb = build_leaderboard(state)
            idx_qwen = next(i for i, r in enumerate(lb) if r["saintess_id"] == "qwen")
            idx_sol = next(i for i, r in enumerate(lb) if r["saintess_id"] == "sol")
            self.assertLess(idx_sol, idx_qwen, "Living Lv.2 civ must rank ahead of extinct Lv.6 civ!")
            # Restore civ_human for milestone & narrator guard check
            state.civilizations["civ_human"].status = "active"
            state.saintesses["qwen"].tier = 2
            state.civilizations["civ_human"].race_tier = 2
            state.civilizations["civ_human"].bloodline_cap = 4

            # (e) evolution_milestone & narrator hallucination guard
            CivLedger.apply_civ_ops(
                state,
                [
                    {
                        "op": "add_milestone",
                        "civ_id": "civ_human",
                        "evolution_milestone": {
                            "title": "白银诸王联邦破境登临 5 阶并破限至 Cap.6！",
                            "detail": "史诗大捷",
                        },
                    }
                ],
            )
            last_ms = state.civilizations["civ_human"].evolution_log[-1]
            self.assertIn("台账实核", last_ms["detail"])

            class _HallucinatingNarrator:
                def call_text(self, **kwargs: Any) -> str:
                    return "圣历10年，白银诸王联邦的千问圣女一举破境登临5阶半圣，惊动四海诸族！"

            wm = WorldMaster()
            nar = wm.narrate_decade_chronicle(state, "十年平缓演化", _HallucinatingNarrator())
            self.assertIn("台账实核", nar)

    # ------------------------------------------------------------------
    # 49. Vassal Direction Normalization & Short-Alias / Plural-Group Hallucination Guards
    # ------------------------------------------------------------------
    def test_49_vassal_direction_auto_fix_and_alias_plural_narrative_guard(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state

            # (a) Reversed Chinese "A向B称藩" parties MUST auto-swap so B is overlord and A is vassal!
            rec = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "vassal",
                        "parties": ["civ_catfolk", "civ_milky_dragon"],
                        "terms": "星月灵猫邦联向绒光奶龙圣国称藩三十年",
                        "duration_years": 30,
                    }
                ],
                enforce_consent=False,
            )
            self.assertTrue(rec[0]["ok"])
            self.assertEqual(rec[0]["parties"], ["civ_milky_dragon", "civ_catfolk"])
            self.assertEqual(state.civilizations["civ_catfolk"].status, "vassal")
            self.assertEqual(state.civilizations["civ_catfolk"].overlord, "civ_milky_dragon")
            self.assertEqual(state.civilizations["civ_milky_dragon"].status, "active")
            self.assertEqual(state.civilizations["civ_milky_dragon"].overlord, "")

            # (b) Explicit overlord/vassal fields + 奶龙 vs 古龙 no collision!
            rec2 = CivLedger.apply_diplomacy_ops(
                state,
                [
                    {
                        "op": "sign",
                        "kind": "vassal",
                        "parties": ["civ_milky_dragon", "civ_dragon"],
                        "terms": "绒光奶龙族向赤金古龙圣庭称藩二十年",
                        "duration_years": 20,
                    }
                ],
                enforce_consent=False,
            )
            self.assertTrue(rec2[0]["ok"])
            self.assertEqual(rec2[0]["parties"], ["civ_dragon", "civ_milky_dragon"])
            self.assertEqual(state.civilizations["civ_milky_dragon"].overlord, "civ_dragon")

            # (c) Short-alias & plural-group tier hallucination + false hegemon guard
            for sid, s in state.saintesses.items():
                s.tier = 3 if sid in ("qwen", "claude", "sol", "glm") else 2
            state.custom_data["_current_hegemon"] = {
                "civ_id": "civ_human",
                "civ_name": state.civilizations["civ_human"].name,
                "saintess_id": "qwen",
                "saintess_name": state.saintesses["qwen"].name,
                "score": 5643,
                "since_year": 30,
            }
            bad_sum = (
                "龙庭挟胜加冕大陆新霸。豆包、双月、潮汐、猩红、星月五大圣女同代破境三阶，"
                "奶龙圣女无劫破境三阶！"
            )
            fixed_sum, _, corrs = WorldMaster._reconcile_narrative_with_receipts(
                state, bad_sum, [], {}
            )
            self.assertIn("当前实际达Lv.3圣女共4位", fixed_sum)
            self.assertIn("当世大陆霸主为白银诸王联邦", fixed_sum)
            self.assertTrue(any("当前实际为Lv.2" in c for c in corrs))

    # ------------------------------------------------------------------
    # 50. Law 13: Last-Province Bastion, 50y Remnant Rebirth (Max 2) & 20y Sanctuary
    # ------------------------------------------------------------------
    def test_50_remnant_rebirth_max_two_sanctuary_and_last_province_bastion(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            runner = _build_fresh_runner(Path(td))
            state = runner.state
            rng = random.Random(2026)

            # Give civ_human a neighbor province next to civ_catfolk's 1-province capital
            cat_cap = state.civilizations["civ_catfolk"].capital_province
            cat_nb = state.provinces[cat_cap].neighbors[0]
            state.provinces[cat_nb].owner_civ_id = "civ_human"
            state.provinces[cat_nb].is_capital = False
            CivLedger.sync_civ_populations(state)

            # (a) Last-Province Final Bastion blocks weak army + low war roll (<1.25x mil AND war_d100 < 60)
            state.civilizations["civ_catfolk"].military_power = 600
            state.civilizations["civ_human"].military_power = 650  # < 750 (1.25 * 600)
            r_blk = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": cat_cap, "to_civ": "civ_human"}],
                dice={"war_d100": 45},
            )
            self.assertFalse(r_blk[0]["ok"])
            self.assertEqual(r_blk[0]["status"], "LAST_PROVINCE_BASTION_HELD")
            self.assertEqual(state.provinces[cat_cap].owner_civ_id, "civ_catfolk")

            # (b) High war_d100 >= 60 (or >=1.25x mil) breaks bastion and extinguishes civ_catfolk at Year 100
            state.year = 100
            state.civilizations["civ_human"].race_tier = 4
            state.saintesses["qwen"].tier = 4
            state.civilizations["civ_catfolk"].bloodline_cap = 5  # Earned breakthrough MUST survive rebirth!
            state.civilizations["civ_catfolk"].race_tier = 4
            state.saintesses["gemini"].tier = 4
            last_conq: dict[str, str] = {}
            r_ok = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": cat_cap, "to_civ": "civ_human"}],
                last_conquerors=last_conq,
                dice={"war_d100": 72},
            )
            self.assertTrue(r_ok[0]["ok"])
            exts = CivLedger.check_extinctions(state, last_conquerors=last_conq)
            self.assertEqual(len(exts), 1)
            self.assertEqual(exts[0]["remaining_rebirths"], 2)
            self.assertFalse(exts[0]["permanent_elimination"])
            self.assertEqual(state.civilizations["civ_catfolk"].status, "extinct")
            self.assertEqual(state.saintesses["gemini"].state, "fallen")

            # (c) Before 50y (Year 140), MUST stay dormant!
            state.year = 140
            self.assertEqual(CivLedger.process_remnant_rebirths(state, rng), [])
            self.assertEqual(state.civilizations["civ_catfolk"].status, "extinct")

            # (d) At Year 150 (50y later), 1st Remnant Rebirth fires cleanly!
            state.year = 150
            rbs1 = CivLedger.process_remnant_rebirths(state, rng)
            self.assertEqual(len(rbs1), 1)
            rb1 = rbs1[0]
            self.assertEqual(rb1["civ_id"], "civ_catfolk")
            self.assertEqual(rb1["rebirth_count"], 1)
            self.assertEqual(rb1["remaining_rebirths"], 1)
            self.assertEqual(rb1["sanctuary_until"], 170)
            cat_c = state.civilizations["civ_catfolk"]
            gem_s = state.saintesses["gemini"]
            self.assertEqual(cat_c.status, "active")
            self.assertEqual(cat_c.bloodline_cap, 5)
            self.assertEqual(cat_c.rebirth_count, 1)
            self.assertEqual(gem_s.rebirth_count, 1)
            self.assertEqual(gem_s.state, "awake")
            self.assertAlmostEqual(gem_s.lifespan_remaining, 120.0, places=1)
            self.assertEqual(verify_global_invariants(state, check_roundtrip=True), [])

            # (e) 20-year Rebirth Sanctuary blocks even overwhelming conquest at Year 160!
            state.year = 160
            state.civilizations["civ_human"].military_power = 9999
            reborn_pid = cat_c.capital_province
            r_sanc = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": reborn_pid, "to_civ": "civ_human"}],
                dice={"war_d100": 99},
            )
            self.assertFalse(r_sanc[0]["ok"])
            self.assertEqual(r_sanc[0]["status"], "REBIRTH_SANCTUARY_PROTECTED")

            # (f) After sanctuary expires (Year 180), 2nd fall -> 2nd rebirth at Year 230 -> 3rd fall at Year 260 is PERMANENT!
            state.year = 180
            r_fall2 = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": reborn_pid, "to_civ": "civ_human"}],
                last_conquerors=last_conq,
                dice={"war_d100": 90},
            )
            self.assertTrue(r_fall2[0]["ok"])
            exts2 = CivLedger.check_extinctions(state, last_conquerors=last_conq)
            self.assertEqual(exts2[0]["remaining_rebirths"], 1)

            state.year = 230
            rbs2 = CivLedger.process_remnant_rebirths(state, rng)
            self.assertEqual(len(rbs2), 1)
            self.assertEqual(rbs2[0]["rebirth_count"], 2)
            self.assertEqual(rbs2[0]["remaining_rebirths"], 0)
            self.assertEqual(verify_global_invariants(state, check_roundtrip=True), [])

            # 3rd fall at Year 260 -> PERMANENT ELIMINATION (no 3rd rebirth even at Year 400!)
            state.year = 260
            reborn_pid2 = state.civilizations["civ_catfolk"].capital_province
            r_fall3 = CivLedger.apply_province_ops(
                state,
                [{"op": "capture", "province_id": reborn_pid2, "to_civ": "civ_human"}],
                last_conquerors=last_conq,
                dice={"war_d100": 95},
            )
            self.assertTrue(r_fall3[0]["ok"])
            exts3 = CivLedger.check_extinctions(state, last_conquerors=last_conq)
            self.assertTrue(exts3[0]["permanent_elimination"])
            self.assertEqual(exts3[0]["remaining_rebirths"], 0)

            state.year = 400
            self.assertEqual(CivLedger.process_remnant_rebirths(state, rng), [])
            self.assertEqual(state.civilizations["civ_catfolk"].status, "extinct")

    # ------------------------------------------------------------------
    # 51. Universal OpenAI & Anthropic API Support, Auto-Format Detection & Profile Routing
    # ------------------------------------------------------------------
    def test_51_oss_openai_and_anthropic_api_formats_and_profiles(self) -> None:
        from participants.llm_api import LLMClient, _detect_api_format, _is_loopback_url

        self.assertTrue(_is_loopback_url("http://127.0.0.1:9100/v1/messages"))
        self.assertTrue(_is_loopback_url("http://localhost:11434/v1/chat/completions"))
        self.assertFalse(_is_loopback_url("https://api.openai.com/v1/chat/completions"))
        self.assertFalse(_is_loopback_url("https://api.anthropic.com/v1/messages"))

        self.assertEqual(_detect_api_format("https://api.openai.com/v1/chat/completions"), "openai")
        self.assertEqual(_detect_api_format("https://api.anthropic.com/v1/messages"), "anthropic")
        self.assertEqual(_detect_api_format("https://custom.example/v1/run", "openai"), "openai")

        # OpenAI JSON & SSE stream parsing
        oa_json = json.dumps({"choices": [{"message": {"role": "assistant", "content": "人皇法典即刻颁行！"}}]})
        self.assertEqual(LLMClient._parse_openai_json(oa_json), "人皇法典即刻颁行！")
        oa_sse = [
            b'data: {"choices":[{"delta":{"content":"\xe7\x99\xbd\xe9\x93\xb6"}}]}\n',
            b'data: {"choices":[{"delta":{"content":"\xe8\xaf\xb8\xe7\x8e\x8b"}}]}\n',
            b"data: [DONE]\n",
        ]
        self.assertEqual(LLMClient._parse_openai_sse_stream(oa_sse), "白银诸王")

        # Built-in openai_compatible & anthropic_compatible profiles load cleanly
        with tempfile.TemporaryDirectory() as td:
            cfg_oa = _load_world_bible()
            cfg_oa["participants"]["profile"] = "openai_compatible"
            d_oa, cli_oa = build_drivers(cfg_oa, run_dir=Path(td) / "oa")
            self.assertEqual(len(d_oa), 9)
            self.assertEqual(cli_oa.api_format, "openai")
            self.assertIn("/chat/completions", cli_oa.endpoint)

            cfg_ant = _load_world_bible()
            cfg_ant["participants"]["profile"] = "anthropic_compatible"
            d_ant, cli_ant = build_drivers(cfg_ant, run_dir=Path(td) / "ant")
            self.assertEqual(len(d_ant), 9)
            self.assertEqual(cli_ant.api_format, "anthropic")
            self.assertIn("/v1/messages", cli_ant.endpoint)


if __name__ == "__main__":
    unittest.main()
