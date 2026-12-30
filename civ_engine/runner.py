# -*- coding: utf-8 -*-
"""
Asynchronous Saintess Slumber Timeline Runner (`CivRunner`) for
《星骸纪元：九圣女文明史》.

Orchestrates:
- Year 0 Genesis Descent (all 9 Saintesses deliver founding oracles & enter slumber)
- Decade steps (every 10 years up to `max_years`, default 200y/episode, 1000y full epic):
  1. Lifespan & hero aging physics (`advance_time_physics`)
  2. 4-tier dynamic calamity/boss check anchored to `continent_top_tier` (regional / epoch_lord / world_ender / apocalypse_god)
  3. Decade world evolution (`WorldMaster.evolve_world_decade`, 1 GM call/decade) + Law 8 racial resonance + Law 12 auto emergency bell
  4. Awakening Saintess descents (fog-filtered briefings + runtime `audit_fog` + oracle -> MVU ops + Law 9 awake drain)
  5. Astral Conclaves (up to 1-2 per decade; guaranteed coalition summit during World Ender / Epoch Lord crisis)
  6. Chronicle narrator + decade close `atlas_snapshot` + atomic snapshot persistence
- Full `SeatPausedError -> PAUSED_SEALED` atomic sealing & lossless `--resume` with cumulative `client_stats`
"""
from __future__ import annotations

import copy
import datetime
import json
import os
import random
import re
import shutil
from pathlib import Path
from typing import Any

from participants.base import EncounterContext, SeatPausedError, TurnContext

from .atlas_exporter import build_atlas_snapshot, export_atlas_html, export_atlas_snapshots
from .fog import audit_fog, build_inbox_md, build_saintess_briefing
from .ledger import CivLedger, EpochDiceRoller
from .models import (
    DEFAULT_PRIVATE_CARD_TEMPLATE,
    ChronicleEvent,
    Civilization,
    CivWorldState,
    HolyRelic,
    Province,
    Saintess,
)
from .reporter import (
    audit_health,
    export_chronicle_report,
    export_health_check,
    load_events,
)
from .world_master import WorldMaster

_DESCENT_PROMPT_TEMPLATE = (
    "现在是圣历 {year} 年（{wake_banner}），你作为【{civ_name}（{race_name} · 时代「{era_stage}」）】的 Lv.{tier} 圣女降临圣殿（剩余寿元 {life_str}）。"
    "请以第一人称纯口语降下本纪元的宏大霸主神谕与文明抉择（150–320 字，极具野心、竞争锋芒与你的人物魅力；"
    "严禁括号动作描写、严禁 JSON、严禁“账师同验/双印齐封/虚报三倍赔付/预付两成”等小商贩会计套话，更严禁佛系和平种田客套！"
    "请直白说清：本族血脉演化与破限路线、向哪块行省扩张或向宿敌/当世霸主亮剑宣战、争夺哪件圣物、如何合纵反霸或威慑四邻、"
    "是否冲击下一阶位，以及本次降临后打算圣眠几年、在何种危急条件下允许祭司敲响圣钟把你强行唤醒）。"
)

_CONCLAVE_PROMPT_TEMPLATE = (
    "现在是圣历 {year} 年，你正身处【星界圣殿议会】，与 {others} 面对面展开霸权博弈（议题：{topic}，第 {round_idx}/{max_rounds} 轮）。"
    "请以第一人称纯口语直接开口交锋（100–240 字，强竞争欲、带出性格锋芒与文明野望；严禁括号动作描写、严禁 JSON、"
    "严禁“账师同验/双印齐封/抄录赔三百魔晶”等小商贩会计套话！"
    "围绕合纵围殴当世霸主、圣物与神格碎片归属、疆土划界、背刺威慑、讨伐世界毁灭者联军或当场掀桌宣战，直接把条件砸在台面上！）。"
)


class CivRunner:
    """Orchestrates the Aether Chronicles AI-native civilization evolution simulation."""

    def __init__(
        self,
        config: dict[str, Any],
        drivers: dict[str, Any],
        run_dir: Path | str,
        *,
        gm_client: Any = None,
        narrator_client: Any = None,
        seed: int = 42,
        run_id: str | None = None,
        resume_snapshot: Path | str | None = None,
        reseed: int | None = None,
        rollback_meta: dict[str, Any] | None = None,
        verbose: bool = True,
    ) -> None:
        self.run_dir: Path = Path(run_dir).resolve()
        self.snapshots_dir: Path = self.run_dir / "snapshots"
        self.events_path: Path = self.run_dir / "events.jsonl"
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)

        self.drivers: dict[str, Any] = dict(drivers)
        self.gm_client: Any = gm_client
        self.narrator_client: Any = narrator_client if narrator_client is not None else gm_client
        self.verbose: bool = bool(verbose)
        self.events: list[ChronicleEvent] = []
        self._flushed_client_stats: dict[str, dict[str, int]] = {}

        if resume_snapshot is not None:
            self._init_from_resume(
                Path(resume_snapshot),
                config_override=config,
                reseed=reseed,
                rollback_meta=rollback_meta,
            )
        else:
            self._init_fresh(config, seed=int(seed), run_id=run_id)

        self._configure_world_master()
        self._inject_driver_personas()

    # ------------------------------------------------------------------
    # Time-Travel Rollback & Parallel-Timeline Fork Primitives (v3.2)
    # ------------------------------------------------------------------
    @staticmethod
    def _normalize_completed_progress(state: CivWorldState) -> bool:
        """Normalize legacy/year-end snapshots saved at `decade_close` or completed `genesis_end`
        so resuming/rolling back advances cleanly into the next decade without re-narrating."""
        prog = state.custom_data.setdefault(
            "_progress",
            {
                "phase": "decade_tick",
                "wake_queue": [],
                "wake_reasons": {},
                "acted_in_decade": [],
                "pending_invites": [],
                "conclave_queue": [],
                "conclave_idx": 0,
                "pending_conclave": None,
                "decade_highlights": [],
            },
        )
        phase = str(prog.get("phase") or "")
        genesis_done = (
            phase == "genesis"
            and int(state.year) == 0
            and any(
                int(a.get("year", -1)) == 0 and a.get("phase") == "genesis_end"
                for a in (state.atlas_snapshots or [])
                if isinstance(a, dict)
            )
        )
        if phase == "decade_close" or genesis_done:
            prog["phase"] = "decade_tick"
            prog["wake_queue"] = []
            prog["wake_reasons"] = {}
            prog["acted_in_decade"] = []
            prog["pending_invites"] = []
            prog["conclave_queue"] = []
            prog["conclave_idx"] = 0
            prog["decade_highlights"] = []
            return True
        return False

    @staticmethod
    def _write_events_atomic(events_path: Path, events: list[ChronicleEvent]) -> None:
        events_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = events_path.with_suffix(".jsonl.tmp")
        lines = [json.dumps(ev.to_dict(), ensure_ascii=False) for ev in events]
        tmp.write_text(("\n".join(lines) + "\n") if lines else "", encoding="utf-8")
        os.replace(tmp, events_path)

    @staticmethod
    def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, path)

    @staticmethod
    def list_rollback_points(run_dir: Path | str) -> list[dict[str, Any]]:
        """List all rollback/resume snapshots available under ``<run_dir>/snapshots``."""
        snap_dir = Path(run_dir).resolve() / "snapshots"
        if not snap_dir.is_dir():
            return []
        rows: list[dict[str, Any]] = []
        for p in sorted(snap_dir.glob("*.json")):
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                continue
            if not isinstance(raw, dict):
                continue
            cd = raw.get("custom_data") or {}
            prog = cd.get("_progress") or {}
            heg = cd.get("_current_hegemon") or {}
            rows.append(
                {
                    "tag": p.stem,
                    "path": str(p),
                    "year": int(raw.get("year", 0)),
                    "event_seq": int(raw.get("event_seq", 0)),
                    "phase": str(prog.get("phase") or ""),
                    "hegemon": str(heg.get("civ_name") or "") if isinstance(heg, dict) else "",
                    "paused_reason": str(raw.get("paused_reason") or ""),
                }
            )
        rows.sort(key=lambda r: (r["year"], r["event_seq"], r["tag"]))
        return rows

    @staticmethod
    def resolve_snapshot_for_year(run_dir: Path | str, year: int) -> Path:
        """Resolve ``snapshots/year_XXX.json`` (or ``year_XXXX.json``) for an exact rollback year."""
        snap_dir = Path(run_dir).resolve() / "snapshots"
        y = int(year)
        candidates = [
            snap_dir / f"year_{y:03d}.json",
            snap_dir / f"year_{y}.json",
        ]
        for cand in candidates:
            if cand.is_file():
                return cand
        avail = sorted(
            int(m.group(1))
            for p in snap_dir.glob("year_*.json")
            if (m := re.fullmatch(r"year_(\d+)", p.stem)) is not None
        ) if snap_dir.is_dir() else []
        raise FileNotFoundError(
            f"在 {snap_dir} 下未找到圣历 {y} 年快照（可用年份快照：{avail or '无'}）"
        )

    @staticmethod
    def prepare_rollback_or_fork(
        source_run_dir: Path | str,
        target_snapshot: Path | str,
        *,
        fork_run_dir: Path | str | None = None,
        reseed: int | None = None,
    ) -> dict[str, Any]:
        """Atomically roll back in place (with automatic tail backup) OR fork a clean parallel timeline.

        Guarantees:
        1. `events.jsonl` is strictly truncated to `seq <= snapshot.event_seq` & `year <= snapshot.year`.
        2. Legacy `year_XXX.json` saved at `decade_close` or completed `genesis_end` is normalized to `decade_tick`.
        3. `atlas_snapshots` are pruned to `year <= snapshot.year`.
        4. Fork mode leaves `source_run_dir` 100% untouched; in-place mode backs up all discarded tail artifacts
           into `<source_run_dir>/rollback_backups/before_yXXX_<ts>/` before truncating.
        """
        src_dir = Path(source_run_dir).resolve()
        snap_path = Path(target_snapshot).resolve()
        if not snap_path.is_file():
            raise FileNotFoundError(f"回滚目标快照不存在：{snap_path}")

        raw = json.loads(snap_path.read_text(encoding="utf-8"))
        state = CivWorldState.from_dict(raw)
        snap_year = int(state.year)
        snap_seq = int(state.event_seq)
        state.paused_reason = ""
        normalized_phase = CivRunner._normalize_completed_progress(state)
        state.atlas_snapshots = [
            a for a in (state.atlas_snapshots or [])
            if isinstance(a, dict) and int(a.get("year", 0)) <= snap_year
        ]
        if reseed is not None:
            r_new = random.Random(int(reseed))
            state.rng_state = r_new.getstate()
            state.custom_data["_seed"] = int(reseed)

        src_events_path = src_dir / "events.jsonl"
        all_events = load_events(src_events_path)
        kept_events = [
            ev
            for ev in all_events
            if int(ev.seq) <= snap_seq and int(ev.year) <= snap_year
        ]
        truncated_count = max(0, len(all_events) - len(kept_events))

        src_snaps_dir = src_dir / "snapshots"
        year_pat = re.compile(r"^year_(\d+)$")
        paused_pat = re.compile(r"^paused_y(\d+)$")

        if fork_run_dir is not None:
            dst_dir = Path(fork_run_dir).resolve()
            if dst_dir == src_dir:
                raise ValueError("平行分叉目标目录不可与源运行目录相同，原地回滚请省略 --fork-to")
            if dst_dir.exists() and any(dst_dir.iterdir()):
                raise FileExistsError(f"分叉目标目录已存在且非空：{dst_dir}（为防止覆盖请换一个 --fork-to 名称）")

            dst_snaps_dir = dst_dir / "snapshots"
            dst_snaps_dir.mkdir(parents=True, exist_ok=True)
            if src_snaps_dir.is_dir():
                for sp in src_snaps_dir.glob("*.json"):
                    if sp.stem == "init":
                        shutil.copy2(sp, dst_snaps_dir / sp.name)
                    else:
                        m_y = year_pat.match(sp.stem)
                        if m_y and int(m_y.group(1)) <= snap_year:
                            shutil.copy2(sp, dst_snaps_dir / sp.name)

            state.world_id = dst_dir.name
            out_dict = state.to_dict(copy_snapshots=False)
            latest_out = dst_snaps_dir / "latest.json"
            CivRunner._write_json_atomic(latest_out, out_dict)
            if year_pat.match(snap_path.stem):
                CivRunner._write_json_atomic(dst_snaps_dir / snap_path.name, out_dict)
            CivRunner._write_events_atomic(dst_dir / "events.jsonl", kept_events)

            return {
                "mode": "fork",
                "source_run_dir": str(src_dir),
                "run_dir": str(dst_dir),
                "source_snapshot": str(snap_path),
                "snapshot_path": str(latest_out),
                "target_year": snap_year,
                "target_event_seq": snap_seq,
                "kept_events": len(kept_events),
                "truncated_events": truncated_count,
                "normalized_phase": normalized_phase,
                "reseeded": reseed,
                "backup_dir": None,
            }

        # In-place rollback with mandatory automatic backup of discarded tail
        ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        backup_dir = src_dir / "rollback_backups" / f"before_y{snap_year:03d}_{ts}"
        backup_snaps = backup_dir / "snapshots"
        backup_snaps.mkdir(parents=True, exist_ok=True)

        for fname in (
            "events.jsonl",
            "health_check.json",
            "chronicle_report.md",
            "atlas.html",
            "atlas_snapshots.json",
        ):
            fp = src_dir / fname
            if fp.is_file():
                shutil.copy2(fp, backup_dir / fname)

        removed_snaps: list[str] = []
        if src_snaps_dir.is_dir():
            for sp in list(src_snaps_dir.glob("*.json")):
                stem = sp.stem
                if stem in ("latest", "final"):
                    shutil.copy2(sp, backup_snaps / sp.name)
                    if stem == "final" and sp.resolve() != snap_path:
                        sp.unlink(missing_ok=True)
                        removed_snaps.append(sp.name)
                    continue
                m_y = year_pat.match(stem)
                if m_y and int(m_y.group(1)) > snap_year:
                    shutil.copy2(sp, backup_snaps / sp.name)
                    sp.unlink(missing_ok=True)
                    removed_snaps.append(sp.name)
                    continue
                m_p = paused_pat.match(stem)
                if m_p and int(m_p.group(1)) > snap_year:
                    shutil.copy2(sp, backup_snaps / sp.name)
                    sp.unlink(missing_ok=True)
                    removed_snaps.append(sp.name)

        CivRunner._write_events_atomic(src_events_path, kept_events)
        out_dict = state.to_dict(copy_snapshots=False)
        latest_out = src_snaps_dir / "latest.json"
        CivRunner._write_json_atomic(latest_out, out_dict)
        if year_pat.match(snap_path.stem):
            CivRunner._write_json_atomic(snap_path, out_dict)

        return {
            "mode": "in_place",
            "source_run_dir": str(src_dir),
            "run_dir": str(src_dir),
            "source_snapshot": str(snap_path),
            "snapshot_path": str(latest_out),
            "target_year": snap_year,
            "target_event_seq": snap_seq,
            "kept_events": len(kept_events),
            "truncated_events": truncated_count,
            "removed_future_snapshots": removed_snaps,
            "normalized_phase": normalized_phase,
            "reseeded": reseed,
            "backup_dir": str(backup_dir),
        }

    # ------------------------------------------------------------------
    # Initialization & Resume
    # ------------------------------------------------------------------
    def _configure_world_master(self) -> None:
        part_cfg = self.state.config.get("participants") or {}
        wm_cfg = self.state.config.get("world_master") or {}
        profile = str(
            part_cfg.get("profile") or self.state.config.get("profile") or "pilot_9100"
        ).strip()

        if profile == "pilot_9100":
            gm_model = str(wm_cfg.get("pilot_model") or part_cfg.get("arbiter_model") or "glm-5.4").strip()
            narrator_model = str(part_cfg.get("narrator_model") or "deepseek-flash").strip()
            gm_effort = str(wm_cfg.get("pilot_effort") or "").strip()
            narrator_effort = str(part_cfg.get("narrator_effort") or "").strip()
        else:
            gm_model = str(wm_cfg.get("official_model") or part_cfg.get("arbiter_model") or "glm-5.4").strip()
            narrator_model = str(
                part_cfg.get("narrator_model_official")
                or part_cfg.get("narrator_model")
                or "deepseek-v4.1-flash"
            ).strip()
            gm_effort = str(
                wm_cfg.get("official_effort")
                or part_cfg.get("arbiter_effort_official")
                or ("high" if profile == "official_cast" else "")
            ).strip()
            narrator_effort = str(
                part_cfg.get("narrator_effort_official")
                or ("high" if profile == "official_cast" else "")
            ).strip()

        self.world_master = WorldMaster(
            gm_model=gm_model,
            narrator_model=narrator_model,
            gm_effort=gm_effort,
            narrator_effort=narrator_effort,
        )
        saved_wm = self.state.custom_data.get("_world_master_stats")
        if isinstance(saved_wm, dict):
            self.world_master.restore_stats(saved_wm)

    def _inject_driver_personas(self) -> None:
        for sid, drv in self.drivers.items():
            s = self.state.saintesses.get(sid)
            if s is None or not s.persona_card.strip():
                continue
            civ = self.state.civilizations.get(s.civ_id)
            civ_title = f"{civ.name}（{civ.race_name}）" if civ else s.civ_id
            if hasattr(drv, "extra_system_prompt"):
                existing = str(getattr(drv, "extra_system_prompt", "") or "")
                persona_block = (
                    f"【圣女角色卡 · {s.name}（{s.nickname}）· 统御 {civ_title}】\n"
                    f"{s.persona_card.strip()}\n"
                    "【领袖野望与发言纪律】你是跨世纪的文明统御者，100% 第一人称纯口语，150–320 字鲜活锋利、竞争欲拉满！"
                    "面对大陆霸主扩张与圣物争夺，果断合纵反霸、威慑挑衅、掀桌宣战乃至发动灭国之战；"
                    "严禁和平种田客套，严禁括号动作描写、严禁 JSON、严禁“账师同验/双印齐封/虚报三倍赔付”等小商贩会计套话！"
                )
                if s.persona_card.strip()[:20] not in existing:
                    setattr(
                        drv,
                        "extra_system_prompt",
                        f"{existing}\n\n{persona_block}".strip() if existing else persona_block,
                    )

    def _init_fresh(self, config: dict[str, Any], seed: int, run_id: str | None) -> None:
        cfg = copy.deepcopy(config)
        wid = str(run_id or self.run_dir.name or cfg.get("world_id") or "aether_run")
        wname = str(cfg.get("world_name") or "星骸纪元：九圣女文明史")
        cname = str(cfg.get("continent_name") or "艾瑟尔大陆")
        max_years = int(cfg.get("default_years", 200))
        phys = cfg.get("physics") or {}
        init_tier = int(phys.get("initial_tier", 1))
        init_life = float(phys.get("initial_lifespan", 150.0))

        self.rng = random.Random(int(seed))

        provinces: dict[str, Province] = {}
        for p_raw in (cfg.get("provinces") or []):
            if isinstance(p_raw, dict):
                prov = Province.from_dict(p_raw)
                provinces[prov.province_id] = prov

        civilizations: dict[str, Civilization] = {}
        saintesses: dict[str, Saintess] = {}

        for sid, scfg in (cfg.get("saintesses") or {}).items():
            if not isinstance(scfg, dict):
                continue
            sid_s = str(sid)
            cid = str(scfg.get("civ_id") or f"civ_{sid_s}")
            cap = str(scfg.get("capital_province") or "")
            init_cap = max(1, min(10, int(scfg.get("initial_bloodline_cap", 5))))
            init_traits = [str(x) for x in (scfg.get("initial_traits") or [])]
            civ_obj = Civilization(
                civ_id=cid,
                name=str(scfg.get("civ_name") or cid),
                race_name=str(scfg.get("race_name") or cid),
                saintess_id=sid_s,
                is_player=True,
                color=str(scfg.get("color") or "#6366f1"),
                capital_province=cap,
                population=int(scfg.get("initial_population", 30000)),
                mana_crystals=int(scfg.get("initial_mana_crystals", 400)),
                faith=int(scfg.get("initial_faith", 250)),
                military_power=int(scfg.get("initial_military", 350)),
                race_tier=1,
                initial_bloodline_cap=init_cap,
                bloodline_cap=init_cap,
                maturation_years=max(20, int(scfg.get("maturation_years", 180))),
                bloodline_evolution_progress=0,
                growth_profile=str(scfg.get("growth_profile") or ""),
                bloodline_path=str(scfg.get("bloodline_path") or ""),
                civilization_stages=[str(x) for x in (scfg.get("civilization_stages") or [])],
                initial_traits=list(init_traits),
                traits=list(init_traits),
                prosperity_state=str(scfg.get("prosperity_state") or "rising"),
                current_dynasty=str(scfg.get("current_dynasty") or f"{scfg.get('civ_name', cid)}初立执政院"),
                mortal_ruler=str(scfg.get("mortal_ruler") or "初创大祭司"),
                status="active",
            )
            civ_obj.append_evolution_log(
                0,
                "milestone",
                f"火种初燃 · 迈入「{civ_obj.current_era_stage()}」",
                f"先天血脉上限 Cap.{init_cap}，自然成熟周期 {civ_obj.maturation_years} 年。",
            )
            civilizations[cid] = civ_obj
            saintesses[sid_s] = Saintess(
                saintess_id=sid_s,
                name=str(scfg.get("name") or sid_s),
                nickname=str(scfg.get("nickname") or ""),
                civ_id=cid,
                persona_card=str(scfg.get("persona_card") or ""),
                tier=init_tier,
                lifespan_remaining=init_life,
                age=18.0,
                state="awake",
                next_wake_year=0,
                last_wake_year=0,
                last_ascension_year=-999,
                wake_conditions=[str(x) for x in (scfg.get("default_wake_conditions") or [])],
                private_card_md=DEFAULT_PRIVATE_CARD_TEMPLATE,
            )

        for nid, ncfg in (cfg.get("neutral_civilizations") or {}).items():
            if not isinstance(ncfg, dict):
                continue
            nid_s = str(nid)
            rt = max(1, min(10, int(ncfg.get("race_tier", 3))))
            n_init_cap = max(rt, min(10, int(ncfg.get("initial_bloodline_cap", max(5, rt)))))
            n_traits = [str(x) for x in (ncfg.get("traits") or [])]
            nciv_obj = Civilization(
                civ_id=nid_s,
                name=str(ncfg.get("name") or nid_s),
                race_name=str(ncfg.get("race_name") or nid_s),
                saintess_id="",
                is_player=False,
                color=str(ncfg.get("color") or "#64748b"),
                capital_province=str(ncfg.get("capital_province") or ""),
                population=int(ncfg.get("population", 20000)),
                mana_crystals=int(ncfg.get("mana_crystals", 400)),
                faith=int(ncfg.get("faith", 200)),
                military_power=int(ncfg.get("military_power", 400)),
                race_tier=rt,
                initial_bloodline_cap=n_init_cap,
                bloodline_cap=n_init_cap,
                maturation_years=max(20, int(ncfg.get("maturation_years", 180))),
                bloodline_evolution_progress=0,
                growth_profile=str(ncfg.get("growth_profile") or ""),
                bloodline_path=str(ncfg.get("bloodline_path") or ""),
                civilization_stages=[str(x) for x in (ncfg.get("civilization_stages") or [])],
                initial_traits=list(n_traits),
                traits=list(n_traits),
                prosperity_state=str(ncfg.get("prosperity_state") or "rising"),
                current_dynasty=str(ncfg.get("current_dynasty") or f"{ncfg.get('name', nid_s)}古庭"),
                mortal_ruler=str(ncfg.get("mortal_ruler") or "守土大长老"),
                status="active",
                stance=str(ncfg.get("stance") or ""),
            )
            nciv_obj.append_evolution_log(
                0,
                "milestone",
                f"古族盘踞 · 「{nciv_obj.current_era_stage()}」",
                f"先天血脉上限 Cap.{n_init_cap}，起始族阶 Lv.{rt}，守土根基深厚。",
            )
            civilizations[nid_s] = nciv_obj

        relics: dict[str, HolyRelic] = {}
        for r_raw in (cfg.get("relics") or []):
            if isinstance(r_raw, dict):
                rel = HolyRelic.from_dict(r_raw)
                relics[rel.relic_id] = rel

        s_total = len(saintesses)
        n_total = sum(1 for c in civilizations.values() if not c.is_player)
        self.state = CivWorldState(
            world_id=wid,
            world_name=wname,
            continent_name=cname,
            year=0,
            max_years=max_years,
            paused_reason="",
            config=cfg,
            public_chronicle_md=f"圣历 0 年：星球意志「艾瑟尔」降下九枚初始神性火种，九大文明圣女降临艾瑟尔大陆！",
            public_headlines=["[圣历0年] 星球意志「艾瑟尔」点燃九枚创世神性火种，九大文明圣女降临！"],
            provinces=provinces,
            civilizations=civilizations,
            saintesses=saintesses,
            relics=relics,
        )
        # P1-2 & Bug #10: Enforce exact initial population & capital uniqueness invariants
        CivLedger.sync_civ_populations(self.state)
        CivLedger.enforce_capital_invariants(self.state)

        self.state.custom_data = {
            "_seed": int(seed),
            "_completed_years": 0,
            "_silent_decades": 0,
            "_msg_seq": 0,
            "_current_hegemon": None,
            "_hegemon_history": [],
            "_fog_audit": {
                "checks": 0,
                "leaks": 0,
                "twin_message_skips": 0,
                "details": [],
            },
            "_cumulative_client_stats": {},
            "_world_master_stats": {},
            "_progress": {
                "phase": "genesis",  # genesis | decade_tick | descents | conclaves | decade_close
                "wake_queue": [],
                "wake_reasons": {},
                "acted_in_decade": [],
                "pending_invites": [],
                "conclave_queue": [],
                "conclave_idx": 0,
                "pending_conclave": None,
                "decade_highlights": [],
            },
        }
        self.state.rng_state = self.rng.getstate()

        self._emit_event(
            "SIM_START",
            civs=list(self.state.civilizations.keys()),
            saintesses=list(self.state.saintesses.keys()),
            visibility="public",
            headline=f"《{self.state.world_name}》启动（seed={seed}，{s_total} 位圣女 / {n_total} 中立土著 / {len(provinces)} 行省 / {len(relics)} 圣物）",
            drama_score=6,
            payload={"seed": int(seed), "max_years": max_years},
            phase_override="创世",
        )
        self._record_atlas_snapshot(phase="genesis_open", note="圣历 0 年创世开局")
        self._save_snapshot("init")
        self._save_snapshot("latest")

    def _init_from_resume(
        self,
        snapshot_path: Path,
        config_override: dict[str, Any] | None = None,
        *,
        reseed: int | None = None,
        rollback_meta: dict[str, Any] | None = None,
    ) -> None:
        raw = json.loads(snapshot_path.read_text(encoding="utf-8"))
        self.state = CivWorldState.from_dict(raw)
        prev_paused = self.state.paused_reason
        self.state.paused_reason = ""
        snap_seq = int(self.state.event_seq)
        snap_year = int(self.state.year)

        if isinstance(config_override, dict):
            if config_override.get("_offline_mock"):
                self.state.config["_offline_mock"] = True
            if config_override.get("_profile_override"):
                self.state.config.setdefault("participants", {})["profile"] = str(
                    config_override["_profile_override"]
                ).strip()
            # Merge any newly introduced physics parameters & updated world_rules_summary on resume
            if isinstance(config_override.get("physics"), dict):
                dst_phys = self.state.config.setdefault("physics", {})
                for pk, pv in config_override["physics"].items():
                    dst_phys.setdefault(pk, copy.deepcopy(pv))
            if config_override.get("world_rules_summary"):
                self.state.config["world_rules_summary"] = config_override["world_rules_summary"]

        self.rng = random.Random()
        if reseed is not None:
            self.rng.seed(int(reseed))
            self.state.custom_data["_seed"] = int(reseed)
            self.state.rng_state = self.rng.getstate()
        elif self.state.rng_state is not None:
            self.rng.setstate(self.state.rng_state)
        else:
            self.rng.seed(int(self.state.custom_data.get("_seed", 42)))

        # Auto-guard against stale future-timeline events if resuming directly from an earlier snapshot!
        all_events = load_events(self.events_path)
        truncated_direct = 0
        if all_events and (int(all_events[-1].seq) > snap_seq or int(all_events[-1].year) > snap_year):
            kept = [
                ev for ev in all_events if int(ev.seq) <= snap_seq and int(ev.year) <= snap_year
            ]
            truncated_direct = len(all_events) - len(kept)
            self.events = kept
            CivRunner._write_events_atomic(self.events_path, kept)
            self.state.event_seq = snap_seq
        else:
            self.events = all_events
            if self.events:
                self.state.event_seq = max(self.state.event_seq, self.events[-1].seq)

        # Prune any future atlas snapshots & normalize legacy year-end progress state
        self.state.atlas_snapshots = [
            a
            for a in (self.state.atlas_snapshots or [])
            if isinstance(a, dict) and int(a.get("year", 0)) <= snap_year
        ]
        self.state.custom_data.setdefault(
            "_fog_audit", {"checks": 0, "leaks": 0, "twin_message_skips": 0, "details": []}
        )
        self.state.custom_data.setdefault("_cumulative_client_stats", {})
        self.state.custom_data.setdefault("_silent_decades", 0)
        self.state.custom_data.setdefault("_current_hegemon", None)
        self.state.custom_data.setdefault("_hegemon_history", [])
        self.state.custom_data.setdefault(
            "_progress",
            {
                "phase": "decade_tick",
                "wake_queue": [],
                "wake_reasons": {},
                "acted_in_decade": [],
                "pending_invites": [],
                "conclave_queue": [],
                "conclave_idx": 0,
                "pending_conclave": None,
                "decade_highlights": [],
            },
        )
        CivRunner._normalize_completed_progress(self.state)

        is_rollback = bool(rollback_meta is not None or truncated_direct > 0)
        if is_rollback:
            rb_info = dict(rollback_meta or {})
            tot_trunc = int(rb_info.get("truncated_events", 0)) + truncated_direct
            rb_mode = str(rb_info.get("mode") or "in_place")
            reseed_tag = f"，新随机种子 seed={reseed}" if reseed is not None else ""
            mode_zh = "平行世界分叉" if rb_mode == "fork" else "原地时光回滚"
            self._emit_event(
                "SIM_ROLLBACK",
                saintesses=list(self.state.saintesses.keys()),
                visibility="public",
                headline=(
                    f"【{mode_zh}】回档至圣历 {self.state.year} 年（phase={self.state.custom_data['_progress'].get('phase')}，"
                    f"截断旧时间线事件 {tot_trunc} 条{reseed_tag}）！"
                ),
                drama_score=5,
                payload={
                    "mode": rb_mode,
                    "resumed_from": str(rb_info.get("source_snapshot") or snapshot_path),
                    "target_year": snap_year,
                    "truncated_events": tot_trunc,
                    "backup_dir": rb_info.get("backup_dir"),
                    "reseed": reseed,
                },
                phase_override="时光回滚",
            )
        else:
            self._emit_event(
                "SIM_RESUMED",
                saintesses=list(self.state.saintesses.keys()),
                visibility="public",
                headline=f"从断点圣历 {self.state.year} 年（phase={self.state.custom_data['_progress'].get('phase')}）无损恢复续跑！",
                drama_score=4,
                payload={"resumed_from": str(snapshot_path), "previous_paused_reason": prev_paused},
                phase_override="断点续跑",
            )

    # ------------------------------------------------------------------
    # Events, Atlas Snapshots, Cumulative Client Stats & Atomic Checkpoints
    # ------------------------------------------------------------------
    def _emit_event(
        self,
        event_type: str,
        *,
        province_id: str = "",
        civs: list[str] | None = None,
        saintesses: list[str] | None = None,
        visibility: str = "public",
        visible_to: list[str] | None = None,
        headline: str = "",
        detail: str = "",
        drama_score: int = 3,
        payload: dict[str, Any] | None = None,
        phase_override: str = "",
    ) -> ChronicleEvent:
        self.state.event_seq += 1
        phase = phase_override or str((self.state.custom_data.get("_progress") or {}).get("phase") or "decade")
        time_str = f"圣历 {self.state.year} 年 · {phase}"
        ev = ChronicleEvent(
            seq=self.state.event_seq,
            year=int(self.state.year),
            phase=phase,
            time_str=time_str,
            type=event_type,
            province_id=province_id,
            civs=list(civs or []),
            saintesses=list(saintesses or []),
            visibility=visibility,
            visible_to=list(visible_to or []),
            headline=headline,
            detail=detail,
            drama_score=int(drama_score),
            payload=dict(payload or {}),
        )
        self.events.append(ev)
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ev.to_dict(), ensure_ascii=False) + "\n")
        return ev

    def _record_atlas_snapshot(self, *, phase: str, note: str = "") -> None:
        year_events = [
            ev
            for ev in self.events
            if ev.year == self.state.year and ev.type not in ("SIM_START", "SIM_RESUMED")
        ]
        snap = build_atlas_snapshot(self.state, phase=phase, note=note, year_events=year_events)
        # Replace existing snapshot if same (year, phase) on resume
        for idx, existing in enumerate(self.state.atlas_snapshots):
            if existing.get("year") == snap["year"] and existing.get("phase") == snap["phase"]:
                self.state.atlas_snapshots[idx] = snap
                return
        self.state.atlas_snapshots.append(snap)

    def _collect_process_client_stats(self) -> dict[str, dict[str, int]]:
        live: dict[str, dict[str, int]] = {}
        seen: set[int] = set()
        candidates: list[Any] = [self.gm_client, self.narrator_client]
        for drv in self.drivers.values():
            cli = getattr(drv, "client", None)
            if cli is not None:
                candidates.append(cli)
            if hasattr(drv, "get_stats"):
                candidates.append(drv)

        for cli in candidates:
            if cli is None or id(cli) in seen:
                continue
            seen.add(id(cli))
            if not hasattr(cli, "get_stats"):
                continue
            st = cli.get_stats()
            if isinstance(st, dict) and isinstance(st.get("by_model"), dict):
                for mdl, mdata in st["by_model"].items():
                    if not isinstance(mdata, dict):
                        continue
                    bucket = live.setdefault(
                        str(mdl),
                        {
                            "calls": 0,
                            "errors": 0,
                            "prompt_chars": 0,
                            "response_chars": 0,
                            "total_chars": 0,
                            "total_latency_ms": 0,
                            "estimated_tokens": 0,
                        },
                    )
                    for k in bucket:
                        bucket[k] += int(mdata.get(k, 0))
        return live

    def _flush_client_stats_into_state(self) -> dict[str, dict[str, int]]:
        live = self._collect_process_client_stats()
        cum_raw = self.state.custom_data.setdefault("_cumulative_client_stats", {})
        additive_keys = (
            "calls",
            "errors",
            "prompt_chars",
            "response_chars",
            "total_chars",
            "total_latency_ms",
        )
        for mdl, cur_data in live.items():
            prev_flushed = self._flushed_client_stats.setdefault(
                mdl, {k: 0 for k in (*additive_keys, "estimated_tokens")}
            )
            cum_bucket = cum_raw.setdefault(
                mdl, {k: 0 for k in (*additive_keys, "estimated_tokens")}
            )
            for k in additive_keys:
                cur_val = int(cur_data.get(k, 0))
                prev_val = int(prev_flushed.get(k, 0))
                delta = cur_val - prev_val if cur_val >= prev_val else cur_val
                if delta > 0:
                    cum_bucket[k] = int(cum_bucket.get(k, 0)) + delta
                prev_flushed[k] = cur_val
            if int(cum_bucket.get("total_chars", 0)) > 0:
                cum_bucket["estimated_tokens"] = int(round(int(cum_bucket["total_chars"]) / 1.8))

        merged: dict[str, dict[str, int]] = {}
        for mdl, raw_b in sorted(cum_raw.items()):
            if not isinstance(raw_b, dict):
                continue
            entry = {k: int(raw_b.get(k, 0)) for k in (*additive_keys, "estimated_tokens")}
            if entry["total_chars"] > 0:
                entry["estimated_tokens"] = int(round(entry["total_chars"] / 1.8))
            if entry["calls"] > 0 or entry["errors"] > 0 or entry["total_chars"] > 0:
                merged[str(mdl)] = entry
        return merged

    def _collect_client_stats(self) -> dict[str, Any]:
        merged = self._flush_client_stats_into_state()
        return {
            "models_used": sorted(merged.keys()),
            "by_model": merged,
            "total_calls": sum(v["calls"] for v in merged.values()),
            "total_errors": sum(v["errors"] for v in merged.values()),
            "total_prompt_chars": sum(v["prompt_chars"] for v in merged.values()),
            "total_response_chars": sum(v["response_chars"] for v in merged.values()),
            "total_chars": sum(v["total_chars"] for v in merged.values()),
        }

    def _save_snapshot(self, tag: str) -> Path:
        self._flush_client_stats_into_state()
        self.state.rng_state = self.rng.getstate()
        if getattr(self, "world_master", None) is not None:
            self.state.custom_data["_world_master_stats"] = self.world_master.get_stats()
        target = self.snapshots_dir / f"{tag}.json"
        tmp = self.snapshots_dir / f"{tag}.json.tmp"
        payload = self.state.to_dict(copy_snapshots=False)
        if tag == "final":
            serialized = json.dumps(payload, ensure_ascii=False, indent=2)
        else:
            serialized = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        tmp.write_text(serialized, encoding="utf-8")
        os.replace(tmp, target)
        return target

    def _seal_and_pause(self, exc: SeatPausedError) -> dict[str, Any]:
        reason = str(exc)
        self.state.paused_reason = reason
        self._emit_event(
            "PAUSED_SEALED",
            saintesses=[exc.actor_id] if exc.actor_id in self.state.saintesses else [],
            visibility="public",
            headline=f"圣历 {self.state.year} 年席位异常触发原子封存：{reason}",
            drama_score=5,
            payload={"actor_id": exc.actor_id, "reason": exc.reason},
            phase_override="封存暂停",
        )
        self._save_snapshot(f"paused_y{self.state.year:03d}")
        snap_path = self._save_snapshot("latest")
        client_stats = self._collect_client_stats()
        health = audit_health(
            self.state,
            self.events,
            client_stats=client_stats,
            fog_audit=self.state.custom_data.get("_fog_audit") or {},
            world_master=self.world_master,
        )
        export_health_check(health, self.run_dir / "health_check.json")
        return {
            "status": "PAUSED_SEALED",
            "run_dir": str(self.run_dir),
            "paused_actor": exc.actor_id,
            "paused_reason": reason,
            "snapshot_path": str(snap_path),
            "health": health,
        }

    def _fog_audit(self) -> dict[str, Any]:
        """P1-1: Always read live _fog_audit directly from state.custom_data (immune to restore_state())."""
        return self.state.custom_data.setdefault(
            "_fog_audit", {"checks": 0, "leaks": 0, "twin_message_skips": 0, "details": []}
        )

    def _progress(self) -> dict[str, Any]:
        """Always read live _progress directly from state.custom_data (immune to restore_state())."""
        return self.state.custom_data.setdefault(
            "_progress",
            {
                "phase": "decade_tick",
                "wake_queue": [],
                "wake_reasons": {},
                "acted_in_decade": [],
                "pending_invites": [],
                "conclave_queue": [],
                "conclave_idx": 0,
                "pending_conclave": None,
                "decade_highlights": [],
            },
        )

    def _emit_bloodline_events(self, receipts: dict[str, Any]) -> None:
        for cr in (receipts.get("civ_receipts") or []):
            if cr.get("ok") and cr.get("status") == "BLOODLINE_EVOLVED":
                cid = str(cr.get("civ_id") or "")
                civ = self.state.civilizations.get(cid)
                s = self.state.saintess_by_civ(cid)
                hl = (
                    f"【血脉破限】圣历 {self.state.year} 年，{cr.get('civ_name', cid)}（{cr.get('race_name', '')}）"
                    f"打破血脉天花板，上限跃升 Cap.{cr.get('from_cap')} → Cap.{cr.get('to_cap')}（烙印「{cr.get('trait', '')}」）！"
                )
                self._emit_event(
                    "BLOODLINE_EVOLVED",
                    province_id=(civ.capital_province if civ else ""),
                    civs=[cid] if cid else [],
                    saintesses=[s.saintess_id] if s else [],
                    visibility="public",
                    headline=hl,
                    drama_score=8,
                    payload=cr,
                    phase_override="血脉破限",
                )

    def _emit_tier_and_calamity_spawn_events(self, receipts: dict[str, Any]) -> None:
        """Bug #14: Uniformly emit TIER_ASCENSION and REGIONAL_CALAMITY_SPAWN across decade/descent/conclave."""
        for tr in (receipts.get("tier_receipts") or []):
            if not tr.get("ok"):
                continue
            sid = str(tr.get("saintess_id") or "")
            s_obj = self.state.saintesses.get(sid)
            cid = s_obj.civ_id if s_obj else ""
            civ_obj = self.state.civilizations.get(cid)
            sname = s_obj.name if s_obj else sid
            cname = civ_obj.name if civ_obj else cid
            to_t = int(tr.get("to_tier", s_obj.tier if s_obj else 1))
            bonus = float(tr.get("lifespan_bonus", 0.0))
            hl = (
                f"【破境飞升】圣历 {self.state.year} 年，{sname}（{cname}）成功突破至 "
                f"Lv.{to_t}（延寿 +{bonus:.0f} 年）！"
            )
            self.state.public_headlines.append(f"[圣历{self.state.year}年] {hl}")
            if len(self.state.public_headlines) > 60:
                self.state.public_headlines = self.state.public_headlines[-60:]
            self._emit_event(
                "TIER_ASCENSION",
                province_id=(civ_obj.capital_province if civ_obj else ""),
                civs=[cid] if cid else [],
                saintesses=[sid] if sid else [],
                visibility="public",
                headline=hl,
                drama_score=10 if to_t >= 9 else 7,
                payload=tr,
                phase_override="破境飞升",
            )

        for cr in (receipts.get("calamity_receipts") or []):
            if not cr.get("ok") or cr.get("status") != "REGIONAL_CALAMITY_SPAWNED":
                continue
            cal_id = str(cr.get("calamity_id") or "")
            cal_obj = self.state.calamities.get(cal_id)
            cname = str(cr.get("name") or (cal_obj.name if cal_obj else "区域天灾"))
            ctier = int(cr.get("tier", cal_obj.tier if cal_obj else 4))
            cmax_hp = int(cal_obj.max_hp) if cal_obj else 800
            cprovs = list(cal_obj.provinces) if cal_obj else []
            cdesc = cal_obj.desc if cal_obj else ""
            hl = (
                f"【区域天灾】圣历 {self.state.year} 年，{ctier} 阶区域天灾"
                f"「{cname}」（HP {cmax_hp}）席卷边境！"
            )
            self.state.public_headlines.append(f"[圣历{self.state.year}年] {hl}")
            if len(self.state.public_headlines) > 60:
                self.state.public_headlines = self.state.public_headlines[-60:]
            self._emit_event(
                "REGIONAL_CALAMITY_SPAWN",
                province_id=(cprovs[0] if cprovs else ""),
                visibility="public",
                headline=hl,
                detail=cdesc,
                drama_score=6,
                payload=(cal_obj.to_dict() if cal_obj else cr),
                phase_override="区域天灾",
            )

    def _emit_mortal_end_event(
        self,
        sid: str,
        headline: str,
        payload: dict[str, Any],
    ) -> None:
        """Bug #11: Unified SAINTESS_MORTAL_END emitter + public_headlines logger."""
        s_obj = self.state.saintesses.get(sid)
        cid = s_obj.civ_id if s_obj else str(payload.get("civ_id") or "")
        self.state.public_headlines.append(headline)
        if len(self.state.public_headlines) > 60:
            self.state.public_headlines = self.state.public_headlines[-60:]
        self._progress().setdefault("decade_highlights", []).append(headline)
        self._emit_event(
            "SAINTESS_MORTAL_END",
            civs=[cid] if cid else [],
            saintesses=[sid] if sid else [],
            visibility="public",
            headline=headline,
            drama_score=9,
            payload=payload,
            phase_override="寿元物理",
        )

    def _emit_racial_resonance_events(self, res_events: list[dict[str, Any]]) -> None:
        for ev in res_events:
            sid = str(ev["saintess_id"])
            cid = str(ev["civ_id"])
            civ = self.state.civilizations.get(cid)
            hl = (
                f"【血脉反哺共鸣】圣历 {self.state.year} 年，{ev['civ_name']}族阶跃升引发万民血脉共鸣，"
                f"圣女{ev['saintess_name']}借反哺之力稳步追平至 Lv.{ev['to_tier']}（延寿 +{ev['lifespan_bonus']:.0f} 年）！"
            )
            self.state.public_headlines.append(f"[圣历{self.state.year}年] {hl}")
            if len(self.state.public_headlines) > 60:
                self.state.public_headlines = self.state.public_headlines[-60:]
            self._progress().setdefault("decade_highlights", []).append(hl)
            self._emit_event(
                "TIER_ASCENSION",
                province_id=(civ.capital_province if civ else ""),
                civs=[cid],
                saintesses=[sid],
                visibility="public",
                headline=hl,
                drama_score=7,
                payload=ev,
                phase_override="血脉反哺",
            )

    def _sync_and_emit_racial_resonance(self) -> list[dict[str, Any]]:
        """Law 8: Trigger racial-faith resonance catch-up for any living Saintess weaker than her civ's race_tier."""
        res_events = CivLedger.sync_saintess_racial_resonance(self.state)
        self._emit_racial_resonance_events(res_events)
        return res_events

    def _snapshot_player_territories(self) -> tuple[dict[str, str], dict[str, int]]:
        """Law 12 helper: Record current capital province and province count for every living player civ."""
        caps: dict[str, str] = {}
        cnts: dict[str, int] = {}
        for cid, civ in self.state.civilizations.items():
            if civ.is_player and civ.status != "extinct":
                caps[cid] = civ.capital_province
                cnts[cid] = len(self.state.civ_provinces(cid))
        return caps, cnts

    def _emit_boss_slain_event(
        self,
        cr: dict[str, Any],
        *,
        fallback_civs: list[str],
        fallback_sids: list[str],
        is_coalition: bool = False,
    ) -> None:
        """P1-3 & P1-C: Bind BOSS_SLAIN strictly to true winner & contributors and name accurately by cal.kind."""
        winner_cid = str(cr.get("winner_civ_id") or "")
        part_civs = [c for c in (cr.get("participants") or []) if c in self.state.civilizations]
        if winner_cid and winner_cid not in part_civs:
            part_civs.insert(0, winner_cid)
        if not part_civs:
            part_civs = list(fallback_civs)

        part_sids: list[str] = []
        for cid in part_civs:
            s_obj = self.state.saintess_by_civ(cid)
            if s_obj and s_obj.saintess_id not in part_sids:
                part_sids.append(s_obj.saintess_id)
        if not part_sids:
            part_sids = list(fallback_sids)

        winner_name = (
            self.state.civilizations[winner_cid].name
            if winner_cid in self.state.civilizations
            else "大陆讨伐联军"
        )
        cal_id = str(cr.get("calamity_id") or "")
        cal_obj = self.state.calamities.get(cal_id)
        cal_kind = str(cr.get("calamity_kind") or (cal_obj.kind if cal_obj else "world_ender")).strip().lower()
        reward_rid = str(cr.get("reward_relic_id") or "")
        reward_txt = ""
        if reward_rid and reward_rid in self.state.relics:
            reward_txt = f"，缴获「{self.state.relics[reward_rid].name}」"

        if cal_kind == "regional":
            hl = f"【区域天灾平定】圣历 {self.state.year} 年，由{winner_name}斩获首功，区域天灾「{cr['name']}」被平定{reward_txt}！"
            drama = 7
            phase_lbl = "天灾平定"
        elif cal_kind == "epoch_lord":
            hl = f"【纪元大劫斩首】圣历 {self.state.year} 年，由{winner_name}斩获首功，纪元灾厄领主「{cr['name']}」被讨伐击杀{reward_txt}！"
            drama = 9
            phase_lbl = "大劫斩首"
        else:
            prefix = "【联军弑神】" if (is_coalition or len(part_civs) > 1) else "【弑神壮举】"
            hl = f"{prefix}圣历 {self.state.year} 年，由{winner_name}斩获首功，世界毁灭者「{cr['name']}」被彻底讨伐击杀{reward_txt}！"
            drama = 10
            phase_lbl = "讨伐凯旋"

        self.state.public_headlines.append(f"[圣历{self.state.year}年] {hl}")
        if len(self.state.public_headlines) > 60:
            self.state.public_headlines = self.state.public_headlines[-60:]
        self._emit_event(
            "BOSS_SLAIN",
            civs=part_civs,
            saintesses=part_sids,
            visibility="public",
            headline=hl,
            drama_score=drama,
            payload=cr,
            phase_override=phase_lbl,
        )

    def _check_and_emit_hegemon_shift(self) -> dict[str, Any] | None:
        shift = CivLedger.update_hegemon(self.state)
        if not shift:
            return None
        new_h = shift["new_hegemon"]
        old_h = shift.get("old_hegemon")
        civs_inv = [new_h["civ_id"]]
        sids_inv = [new_h["saintess_id"]] if new_h.get("saintess_id") else []
        if isinstance(old_h, dict) and old_h.get("civ_id") and old_h["civ_id"] != new_h["civ_id"]:
            civs_inv.append(old_h["civ_id"])
            if old_h.get("saintess_id"):
                sids_inv.append(old_h["saintess_id"])
        self.state.public_headlines.append(f"[圣历{self.state.year}年] {shift['headline']}")
        if len(self.state.public_headlines) > 60:
            self.state.public_headlines = self.state.public_headlines[-60:]
        self._progress().setdefault("decade_highlights", []).append(shift["headline"])
        self._emit_event(
            "HEGEMON_SHIFT",
            province_id=(
                self.state.civilizations[new_h["civ_id"]].capital_province
                if new_h["civ_id"] in self.state.civilizations
                else ""
            ),
            civs=civs_inv,
            saintesses=sids_inv,
            visibility="public",
            headline=shift["headline"],
            drama_score=9,
            payload=shift,
            phase_override="霸主更迭",
        )
        return shift

    # ------------------------------------------------------------------
    # Saintess Descent & Astral Conclave Execution
    # ------------------------------------------------------------------
    def _run_saintess_descent(self, sid: str, wake_reason: str) -> dict[str, Any] | None:
        s = self.state.saintesses.get(sid)
        if s is None or not s.is_alive():
            return None
        civ = self.state.civilizations.get(s.civ_id)
        if civ is None or civ.status == "extinct":
            return None

        briefing_md = build_saintess_briefing(self.state, sid, self.events, wake_reason=wake_reason)
        audit_fog(self.state, sid, briefing_md, audit_store=self._fog_audit())
        inbox_md = build_inbox_md(self.state, sid, max_items=8)

        life_str = "永生" if s.tier >= 10 else f"{s.lifespan_remaining:.1f}年"
        cap_prov = self.state.provinces.get(civ.capital_province)
        loc_name = cap_prov.name if cap_prov else civ.name
        world_rules = str(self.state.config.get("world_rules_summary") or "")

        ctx = TurnContext(
            actor_id=sid,
            actor_name=s.name,
            nickname=s.nickname,
            time_str=f"圣历 {self.state.year} 年",
            location=loc_name,
            briefing_md=briefing_md,
            prompt=_DESCENT_PROMPT_TEMPLATE.format(
                year=self.state.year,
                wake_banner=wake_reason or "如期苏醒降临",
                civ_name=civ.name,
                race_name=civ.race_name,
                era_stage=civ.current_era_stage(),
                tier=s.tier,
                life_str=life_str,
            ),
            world_rules_md=world_rules,
            inbox_md=inbox_md,
        )
        reply = self.drivers[sid].decide_turn(ctx)

        # Mark inbox read ONLY after driver succeeded
        for m in s.inbox:
            m.read = True

        dice = EpochDiceRoller.roll_descent_dice(self.rng)
        res = self.world_master.resolve_saintess_descent(
            self.state, sid, reply.raw_text, dice, gm_client=self.gm_client
        )

        # Bug #13: Sync Law 8 racial resonance BEFORE emitting SAINTESS_DESCENT so tier_after & lifespan_after 100% match final state!
        res_events = CivLedger.sync_saintess_racial_resonance(self.state)

        # P1-A: Re-fetch live Saintess & Civ references AFTER resolve_saintess_descent & resonance sync
        s = self.state.saintesses[sid]
        civ = self.state.civilizations[s.civ_id]
        awake_drain = res.get("awake_drain_receipt") or {}

        raw_speech = reply.raw_text.strip()
        self._emit_event(
            "SAINTESS_DESCENT",
            province_id=civ.capital_province,
            civs=[civ.civ_id],
            saintesses=[sid],
            visibility=res["visibility"],
            visible_to=[sid],
            headline=res["summary"],
            detail=raw_speech,
            drama_score=res["drama_score"],
            payload={
                "saintess_id": sid,
                "civ_id": civ.civ_id,
                "model_used": reply.model_used,
                "latency_ms": reply.latency_ms,
                "wake_reason": wake_reason,
                "dice": dice,
                "speech": raw_speech,
                "tier_after": s.tier,
                "lifespan_after": s.lifespan_remaining,
                "awake_drain_years": float(awake_drain.get("drain_years", 0.0)),
                "awake_drain_receipt": awake_drain,
                "slumber_receipt": res["slumber_receipt"],
                "gm_retried": res["gm_retried"],
                "used_fallback": res["used_fallback"],
            },
            phase_override="圣女降临",
        )

        # Law 9: If awake drain exhausted lifespan during descent, emit SAINTESS_MORTAL_END
        if awake_drain.get("mortal_end"):
            hl_me = f"【寿尽坐化】圣历 {self.state.year} 年，{s.name}（Lv.{s.tier}）在本次降临操劳后寿元耗尽，溘然坐化！"
            self._emit_mortal_end_event(
                sid,
                hl_me,
                {"saintess_id": sid, "civ_id": civ.civ_id, "tier": s.tier, "year": self.state.year},
            )

        # Emit bloodline breakthrough, tier ascension, regional calamity spawn & racial resonance events (Bug #13/#14)
        self._emit_bloodline_events(res["receipts"])
        self._emit_tier_and_calamity_spawn_events(res["receipts"])
        self._emit_racial_resonance_events(res_events)

        # Emit boss slain events (P1-3 & P1-C exact attribution & kind naming)
        for cr in (res["receipts"].get("calamity_receipts") or []):
            if cr.get("ok") and cr.get("status") == "BOSS_SLAIN":
                self._emit_boss_slain_event(
                    cr,
                    fallback_civs=[civ.civ_id],
                    fallback_sids=[sid],
                    is_coalition=False,
                )

        # Emit private astral messages
        for dm in res["delivered_messages"]:
            self._emit_event(
                "ASTRAL_MESSAGE",
                saintesses=[sid, dm["recipient_id"]],
                visibility="private",
                visible_to=[sid, dm["recipient_id"]],
                headline=f"{s.name} 向 {self.state.saintesses[dm['recipient_id']].name} 传去一道星界密信",
                detail=dm["content"],
                drama_score=3,
                payload=dm,
                phase_override="星界密信",
            )

        # Emit extinctions
        for ext in res["extinctions"]:
            self._emit_event(
                "CIV_EXTINCTION",
                civs=[ext["civ_id"]],
                saintesses=[ext["saintess_id"]] if ext.get("saintess_id") else [],
                visibility="public",
                headline=ext["headline"],
                drama_score=10,
                payload=ext,
                phase_override="灭族抹杀",
            )

        return res

    def _plan_decade_conclaves(
        self,
        woke_sids: list[str],
        pending_invites: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Streamlined v2 Conclaves: only convene on high-stakes historical inflection points
        (max 1 per normal decade, max 2 during World Ender crises)."""
        phys = self.state.config.get("physics") or {}
        active_wes = self.state.active_world_enders() + self.state.active_epoch_lords()
        max_conclaves = (
            int(phys.get("max_conclaves_world_ender", 2))
            if active_wes
            else int(phys.get("max_conclaves_per_decade", 1))
        )
        alive_woke = [
            sid
            for sid in woke_sids
            if sid in self.state.saintesses
            and self.state.saintesses[sid].is_alive()
            and self.state.civilizations[self.state.saintesses[sid].civ_id].status != "extinct"
        ]
        if len(alive_woke) < 2 or max_conclaves <= 0:
            return []

        plan: list[dict[str, Any]] = []
        used_pairs: set[frozenset[str]] = set()

        # 1. Active World Ender -> mandatory grand coalition conclave!
        if active_wes:
            boss = active_wes[0]
            coalition = alive_woke[:4] if len(alive_woke) > 4 else list(alive_woke)
            plan.append(
                {
                    "participants": coalition,
                    "topic": f"世界毁灭者「{boss.name}」灭世危机联军讨伐会议",
                    "is_world_ender_summit": True,
                    "transcript": [],
                    "round_idx": 0,
                    "speaker_idx": 0,
                }
            )
            used_pairs.add(frozenset(coalition))

        # 2. Honor explicit conclave invites among Saintesses awake this decade
        for inv in pending_invites:
            if len(plan) >= max_conclaves:
                break
            init_sid = inv.get("initiator")
            if init_sid not in alive_woke:
                continue
            targets = [t for t in (inv.get("targets") or []) if t in alive_woke and t != init_sid]
            if not targets:
                continue
            group = [init_sid, targets[0]]
            key = frozenset(group)
            if key in used_pairs:
                continue
            used_pairs.add(key)
            plan.append(
                {
                    "participants": group,
                    "topic": str(inv.get("topic") or "大陆霸权与圣物归属摊牌"),
                    "is_world_ender_summit": False,
                    "transcript": [],
                    "round_idx": 0,
                    "speaker_idx": 0,
                }
            )

        # 3. Inflection-point conclave ONLY if active war, Hegemon vs challenger, or bordering rivals!
        if not plan and len(alive_woke) >= 2:
            # 3a. Active war between two waking Saintesses
            woke_civ_to_sid = {self.state.saintesses[sid].civ_id: sid for sid in alive_woke}
            for tr in self.state.treaties.values():
                if tr.status == "active" and tr.kind == "war":
                    in_war = [woke_civ_to_sid[c] for c in tr.parties if c in woke_civ_to_sid]
                    if len(in_war) >= 2:
                        plan.append(
                            {
                                "participants": in_war[:2],
                                "topic": f"战火停停打打·阵前霸权摊牌（{tr.terms[:30]}）",
                                "is_world_ender_summit": False,
                                "transcript": [],
                                "round_idx": 0,
                                "speaker_idx": 0,
                            }
                        )
                        break

        if not plan and len(alive_woke) >= 2:
            # 3b. Current Hegemon awake alongside a rival -> anti-hegemon showdown!
            cur_heg = (self.state.custom_data or {}).get("_current_hegemon") or {}
            heg_sid = str(cur_heg.get("saintess_id") or "")
            if heg_sid in alive_woke:
                challengers = [sid for sid in alive_woke if sid != heg_sid]
                if challengers:
                    rival = challengers[0]
                    plan.append(
                        {
                            "participants": [heg_sid, rival],
                            "topic": "当世霸权质询与疆域圣物争夺摊牌",
                            "is_world_ender_summit": False,
                            "transcript": [],
                            "round_idx": 0,
                            "speaker_idx": 0,
                        }
                    )

        return plan[:max_conclaves]

    def _run_conclave(self, conclave: dict[str, Any]) -> dict[str, Any]:
        phys = self.state.config.get("physics") or {}
        max_rounds = int(phys.get("conclave_rounds", 2))
        participants = [
            sid
            for sid in (conclave.get("participants") or [])
            if sid in self.state.saintesses
            and self.state.saintesses[sid].is_alive()
            and self.state.saintesses[sid].civ_id in self.state.civilizations
            and self.state.civilizations[self.state.saintesses[sid].civ_id].status != "extinct"
        ]
        if len(participants) < 2:
            return {"summary": "与会圣女不足，议会取消。", "drama_score": 2}

        topic = str(conclave.get("topic") or "星界圣殿议会")
        transcript: list[dict[str, Any]] = conclave.setdefault("transcript", [])
        start_r = int(conclave.get("round_idx", 0))
        start_s = int(conclave.get("speaker_idx", 0))

        p_labels = [
            f"{self.state.saintesses[p].name}（{self.state.civilizations[self.state.saintesses[p].civ_id].race_name}）"
            for p in participants
        ]

        for r_idx in range(start_r, max_rounds):
            conclave["round_idx"] = r_idx
            s_begin = start_s if r_idx == start_r else 0
            for s_idx in range(s_begin, len(participants)):
                conclave["speaker_idx"] = s_idx
                sid = participants[s_idx]
                s = self.state.saintesses[sid]
                briefing_md = build_saintess_briefing(
                    self.state, sid, self.events, wake_reason=f"星界议会：{topic}"
                )
                audit_fog(self.state, sid, briefing_md, audit_store=self._fog_audit())
                others = "、".join(
                    self.state.saintesses[p].name for p in participants if p != sid
                )
                ctx = EncounterContext(
                    actor_id=sid,
                    actor_name=s.name,
                    nickname=s.nickname,
                    time_str=f"圣历 {self.state.year} 年",
                    location="星界圣殿",
                    participants=p_labels,
                    briefing_md=briefing_md,
                    transcript=list(transcript),
                    prompt=_CONCLAVE_PROMPT_TEMPLATE.format(
                        year=self.state.year,
                        others=others,
                        topic=topic,
                        round_idx=r_idx + 1,
                        max_rounds=max_rounds,
                    ),
                )
                reply = self.drivers[sid].speak_encounter(ctx)
                transcript.append(
                    {
                        "round": r_idx + 1,
                        "actor_id": sid,
                        "speaker_name": s.name,
                        "text": reply.raw_text.strip(),
                        "model_used": reply.model_used,
                    }
                )
                conclave["speaker_idx"] = s_idx + 1
                self._save_snapshot("latest")
            conclave["speaker_idx"] = 0
            conclave["round_idx"] = r_idx + 1

        dice = EpochDiceRoller.roll_conclave_dice(self.rng)
        res = self.world_master.resolve_astral_conclave(
            self.state, participants, transcript, dice, gm_client=self.gm_client, topic=topic
        )

        self._emit_event(
            "ASTRAL_CONCLAVE",
            civs=[self.state.saintesses[p].civ_id for p in participants],
            saintesses=participants,
            visibility=str(res.get("visibility") or "public"),
            visible_to=list(participants),
            headline=res["summary"],
            detail="\n".join(f"{e['speaker_name']}：{e['text']}" for e in transcript),
            drama_score=res["drama_score"],
            payload={
                "topic": topic,
                "participants": participants,
                "transcript": transcript,
                "dice": dice,
                "gm_retried": res["gm_retried"],
                "used_fallback": res["used_fallback"],
            },
            phase_override="星界议会",
        )

        self._emit_bloodline_events(res["receipts"])
        self._emit_tier_and_calamity_spawn_events(res["receipts"])
        self._sync_and_emit_racial_resonance()

        for cr in (res["receipts"].get("calamity_receipts") or []):
            if cr.get("ok") and cr.get("status") == "BOSS_SLAIN":
                self._emit_boss_slain_event(
                    cr,
                    fallback_civs=[self.state.saintesses[p].civ_id for p in participants],
                    fallback_sids=participants,
                    is_coalition=True,
                )
        for ext in res["extinctions"]:
            self._emit_event(
                "CIV_EXTINCTION",
                civs=[ext["civ_id"]],
                saintesses=[ext["saintess_id"]] if ext.get("saintess_id") else [],
                visibility="public",
                headline=ext["headline"],
                drama_score=10,
                payload=ext,
                phase_override="灭族抹杀",
            )

        return res

    # ------------------------------------------------------------------
    # Main Execution Loop
    # ------------------------------------------------------------------
    def run(self, max_years: int | None = None) -> dict[str, Any]:
        target_years = int(max_years if max_years is not None else self.state.max_years)
        self.state.max_years = target_years
        decade_step = max(1, int(self.state.config.get("decade_step", 10)))

        try:
            # --- Year 0 Genesis Phase ---
            if self._progress().get("phase") == "genesis":
                prog = self._progress()
                if not prog.get("wake_queue"):
                    order = [sid for sid, s in self.state.saintesses.items() if s.is_alive()]
                    self.rng.shuffle(order)
                    prog["wake_queue"] = order
                    prog["wake_reasons"] = {sid: "创世神性火种初燃·首次降临" for sid in order}
                    prog["acted_in_decade"] = []
                    prog["pending_invites"] = []
                    prog["decade_highlights"] = []

                acted = set(self._progress().get("acted_in_decade") or [])
                for sid in list(self._progress()["wake_queue"]):
                    if sid in acted:
                        continue
                    reason = (self._progress().get("wake_reasons") or {}).get(sid, "创世降临")
                    res = self._run_saintess_descent(sid, reason)
                    prog = self._progress()
                    if res:
                        prog["decade_highlights"].append(res["summary"])
                        if res.get("conclave_invite"):
                            prog["pending_invites"].append(res["conclave_invite"])
                    prog["acted_in_decade"].append(sid)
                    acted.add(sid)
                    self._save_snapshot("latest")

                # Genesis Conclave (at most 1 high-stakes summit)
                prog = self._progress()
                if not prog.get("conclave_queue"):
                    prog["conclave_queue"] = self._plan_decade_conclaves(
                        prog["wake_queue"], prog.get("pending_invites") or []
                    )[:1]
                    prog["conclave_idx"] = 0

                while int(self._progress().get("conclave_idx", 0)) < len(self._progress()["conclave_queue"]):
                    c_idx = int(self._progress()["conclave_idx"])
                    conclave = self._progress()["conclave_queue"][c_idx]
                    cres = self._run_conclave(conclave)
                    prog = self._progress()
                    prog["decade_highlights"].append(cres.get("public_summary") or cres["summary"])
                    prog["conclave_idx"] = c_idx + 1
                    self._save_snapshot("latest")

                # Crown inaugural continental Hegemon at Year 0 close
                self._check_and_emit_hegemon_shift()

                prog = self._progress()
                narration = self.world_master.narrate_decade_chronicle(
                    self.state,
                    "；".join(prog.get("decade_highlights") or ["九大圣女降临创世！"]),
                    narrator_client=self.narrator_client,
                    woke_saintesses=prog.get("wake_queue") or [],
                )
                self._emit_event(
                    "DECADE_CHRONICLE",
                    visibility="public",
                    headline=narration,
                    drama_score=6,
                    payload={"year": 0, "narration": narration},
                    phase_override="创世纪事",
                )
                self._record_atlas_snapshot(phase="genesis_end", note=narration)

                # Reset progress to enter Decade 10 BEFORE saving year_000 & latest (clean rollback point!)
                prog = self._progress()
                prog["phase"] = "decade_tick"
                prog["wake_queue"] = []
                prog["wake_reasons"] = {}
                prog["acted_in_decade"] = []
                prog["pending_invites"] = []
                prog["conclave_queue"] = []
                prog["conclave_idx"] = 0
                prog["decade_highlights"] = []
                self._save_snapshot("year_000")
                self._save_snapshot("latest")

            # --- Decade Loop (Year 10 -> target_years) ---
            while True:
                if self._progress().get("phase") == "decade_tick":
                    if self.state.year >= target_years:
                        break
                    dt = min(decade_step, target_years - self.state.year)
                    phys_res = CivLedger.advance_time_physics(self.state, dt)
                    self._progress()["decade_highlights"] = []

                    # Law 13: Remnant Torch Rebirth (50y after extinction -> 1-province exile uprising, max 2 rebirths!)
                    rebirths = CivLedger.process_remnant_rebirths(self.state, self.rng)
                    rebirth_wake_reasons: dict[str, str] = {}
                    for rb in rebirths:
                        self.state.public_headlines.append(f"[圣历{self.state.year}年] {rb['headline']}")
                        if len(self.state.public_headlines) > 60:
                            self.state.public_headlines = self.state.public_headlines[-60:]
                        self._progress()["decade_highlights"].append(rb["headline"])
                        rebirth_wake_reasons[rb["saintess_id"]] = (
                            f"五十载残党涅槃复国（第 {rb['rebirth_count']}/{rb['max_rebirths']} 次火种重燃 · "
                            f"光复「{rb['province_name']}」，享护火期至圣历 {rb['sanctuary_until']} 年）"
                        )
                        civs_inv = [rb["civ_id"]]
                        if rb.get("prev_owner_civ_id") and rb["prev_owner_civ_id"] != rb["civ_id"]:
                            civs_inv.append(rb["prev_owner_civ_id"])
                        self._emit_event(
                            "CIV_REBIRTH",
                            province_id=rb["province_id"],
                            civs=civs_inv,
                            saintesses=[rb["saintess_id"]],
                            visibility="public",
                            headline=rb["headline"],
                            drama_score=10,
                            payload=rb,
                            phase_override="火种涅槃",
                        )

                    # Emit mortal ends & hero eulogies
                    for me in phys_res["mortal_ends"]:
                        succ = me.get("torch_successor")
                        succ_txt = (
                            f"，临终将火种托付于{succ['new_tier']}阶英雄「{succ['name']}」"
                            if succ
                            else "，黯然坐化"
                        )
                        hl = f"【寿尽坐化】圣历 {self.state.year} 年，{me['name']}（{me['tier']}阶）寿元耗尽{succ_txt}！"
                        self.state.public_headlines.append(hl)
                        self._progress()["decade_highlights"].append(hl)
                        self._emit_event(
                            "SAINTESS_MORTAL_END",
                            civs=[me["civ_id"]],
                            saintesses=[me["saintess_id"]],
                            visibility="public",
                            headline=hl,
                            drama_score=9,
                            payload=me,
                            phase_override="寿元物理",
                        )

                    for hd in phys_res["hero_deaths"]:
                        self._emit_event(
                            "HERO_NATURAL_DEATH",
                            civs=[hd["civ_id"]],
                            visibility="public",
                            headline=hd["eulogy"],
                            drama_score=4,
                            payload=hd,
                            phase_override="英雄谢幕",
                        )

                    # Law 1: Roll decade dice & spawn tier-anchored calamity (regional / epoch_lord / world_ender / apocalypse_god)
                    silent_decades = int(self.state.custom_data.get("_silent_decades", 0))
                    dice = EpochDiceRoller.roll_decade_dice(self.rng, self.state, silent_decades)
                    world_ender_spawned = None
                    epoch_lord_spawned = None
                    regional_spawned = None
                    if dice.get("trigger_world_ender"):
                        world_ender_spawned = CivLedger.spawn_world_ender(self.state, self.rng)
                        if world_ender_spawned is not None:
                            self.state.custom_data["_silent_decades"] = 0
                            kind_lbl = "虚空终极星神" if world_ender_spawned.kind == "apocalypse_god" else "世界毁灭者"
                            we_hl = (
                                f"【末日警钟】圣历 {self.state.year} 年，{world_ender_spawned.tier} 阶{kind_lbl}"
                                f"「{world_ender_spawned.name}」（HP {world_ender_spawned.max_hp}）降临艾瑟尔！星球意志强制唤醒全体在世圣女！"
                            )
                            self.state.public_headlines.append(we_hl)
                            self._progress()["decade_highlights"].append(we_hl)
                            self._emit_event(
                                "WORLD_ENDER_SPAWN",
                                province_id=(world_ender_spawned.provinces[0] if world_ender_spawned.provinces else ""),
                                saintesses=[sid for sid, s in self.state.saintesses.items() if s.is_alive()],
                                visibility="public",
                                headline=we_hl,
                                detail=world_ender_spawned.desc,
                                drama_score=10,
                                payload=world_ender_spawned.to_dict(),
                                phase_override="灭世警钟",
                            )
                    elif dice.get("trigger_epoch_lord"):
                        epoch_lord_spawned = CivLedger.spawn_epoch_lord(self.state, self.rng)
                        if epoch_lord_spawned is not None:
                            self.state.custom_data["_silent_decades"] = 0
                            el_hl = (
                                f"【纪元大劫】圣历 {self.state.year} 年，{epoch_lord_spawned.tier} 阶纪元灾厄领主"
                                f"「{epoch_lord_spawned.name}」（HP {epoch_lord_spawned.max_hp}）肆虐艾瑟尔，震动周边诸国！"
                            )
                            self.state.public_headlines.append(el_hl)
                            self._progress()["decade_highlights"].append(el_hl)
                            self._emit_event(
                                "EPOCH_LORD_SPAWN",
                                province_id=(epoch_lord_spawned.provinces[0] if epoch_lord_spawned.provinces else ""),
                                saintesses=[sid for sid, s in self.state.saintesses.items() if s.is_alive()],
                                visibility="public",
                                headline=el_hl,
                                detail=epoch_lord_spawned.desc,
                                drama_score=9,
                                payload=epoch_lord_spawned.to_dict(),
                                phase_override="纪元大劫",
                            )
                    elif dice.get("trigger_regional"):
                        regional_spawned = CivLedger.spawn_regional_calamity(self.state, self.rng)
                        if regional_spawned is not None:
                            reg_hl = (
                                f"【区域天灾】圣历 {self.state.year} 年，{regional_spawned.tier} 阶区域天灾"
                                f"「{regional_spawned.name}」（HP {regional_spawned.max_hp}）席卷边境！"
                            )
                            self.state.public_headlines.append(reg_hl)
                            self._progress()["decade_highlights"].append(reg_hl)
                            self._emit_event(
                                "REGIONAL_CALAMITY_SPAWN",
                                province_id=(regional_spawned.provinces[0] if regional_spawned.provinces else ""),
                                visibility="public",
                                headline=reg_hl,
                                detail=regional_spawned.desc,
                                drama_score=6,
                                payload=regional_spawned.to_dict(),
                                phase_override="区域天灾",
                            )
                    if (
                        world_ender_spawned is None
                        and epoch_lord_spawned is None
                        and not self.state.active_world_enders()
                        and not self.state.active_epoch_lords()
                    ):
                        self.state.custom_data["_silent_decades"] = silent_decades + 1

                    # Law 12: Snapshot player capitals & province counts BEFORE decade evolution
                    pre_caps_evo, pre_cnts_evo = self._snapshot_player_territories()

                    # Evolve entire continent (1 GM call / decade)
                    evo = self.world_master.evolve_world_decade(
                        self.state, dt, dice, gm_client=self.gm_client
                    )
                    self._progress()["decade_highlights"].append(evo["summary"])
                    self._emit_event(
                        "DECADE_EVOLUTION",
                        visibility="public",
                        headline=evo["summary"],
                        detail="；".join(evo["headlines"]),
                        drama_score=evo["drama_score"],
                        payload={
                            "year": self.state.year,
                            "headlines": evo["headlines"],
                            "emergency_wakeups": evo["emergency_wakeups"],
                            "gm_retried": evo["gm_retried"],
                            "used_fallback": evo["used_fallback"],
                        },
                        phase_override="十年演化",
                    )
                    self._emit_bloodline_events(evo["receipts"])
                    self._emit_tier_and_calamity_spawn_events(evo["receipts"])

                    # Law 8: Racial-faith resonance catch-up after decade evolution
                    self._sync_and_emit_racial_resonance()

                    # P1-C: Emit BOSS_SLAIN for any regional/epoch_lord/world_ender slain during DECADE_EVOLUTION!
                    for cr in (evo["receipts"].get("calamity_receipts") or []):
                        if cr.get("ok") and cr.get("status") == "BOSS_SLAIN":
                            self._emit_boss_slain_event(
                                cr,
                                fallback_civs=list(cr.get("participants") or []),
                                fallback_sids=[],
                                is_coalition=len(cr.get("participants") or []) > 1,
                            )

                    for ext in evo["extinctions"]:
                        self._emit_event(
                            "CIV_EXTINCTION",
                            civs=[ext["civ_id"]],
                            saintesses=[ext["saintess_id"]] if ext.get("saintess_id") else [],
                            visibility="public",
                            headline=ext["headline"],
                            drama_score=10,
                            payload=ext,
                            phase_override="灭族抹杀",
                        )

                    # Law 12: 100% auto-trigger protective emergency bells for sleeping Saintesses who lost capital or dropped to 1 province!
                    auto_bells = CivLedger.detect_mandatory_emergency_bells(
                        self.state, pre_caps_evo, pre_cnts_evo
                    )
                    existing_ew_sids = {ew["saintess_id"] for ew in evo["emergency_wakeups"]}
                    for ab in auto_bells:
                        if ab["saintess_id"] not in existing_ew_sids:
                            evo["emergency_wakeups"].append(ab)
                            existing_ew_sids.add(ab["saintess_id"])

                    # Record Decade Open Atlas Snapshot
                    self._record_atlas_snapshot(phase="decade_open", note=evo["summary"])

                    # Determine waking Saintesses this decade
                    wake_queue: list[str] = []
                    wake_reasons: dict[str, str] = {}
                    active_wes = self.state.active_world_enders()
                    active_els = self.state.active_epoch_lords()

                    # A. World Ender planetary alarm wakes ALL living Saintesses!
                    if active_wes:
                        we_name = active_wes[0].name
                        for sid, s in sorted(self.state.saintesses.items()):
                            civ = self.state.civilizations.get(s.civ_id)
                            if s.is_alive() and civ and civ.status != "extinct":
                                if s.state == "sleeping":
                                    CivLedger.apply_emergency_wakeup(
                                        self.state, sid, f"末日警钟·世界毁灭者「{we_name}」降临", apply_penalty=False
                                    )
                                wake_queue.append(sid)
                                wake_reasons[sid] = f"末日警钟强制唤醒（世界毁灭者「{we_name}」肆虐）"
                    else:
                        # A2. Active Epoch Lord wakes affected / bordering Saintesses without backlash
                        if active_els:
                            el_boss = active_els[0]
                            affected_pids = set(el_boss.provinces)
                            for pid in list(affected_pids):
                                p = self.state.provinces.get(pid)
                                if p:
                                    affected_pids.update(p.neighbors)
                            for sid, s in sorted(self.state.saintesses.items()):
                                civ = self.state.civilizations.get(s.civ_id)
                                if not s.is_alive() or not civ or civ.status == "extinct":
                                    continue
                                owned_ids = {p.province_id for p in self.state.civ_provinces(civ.civ_id)}
                                if owned_ids & affected_pids:
                                    if s.state == "sleeping":
                                        CivLedger.apply_emergency_wakeup(
                                            self.state, sid, f"纪元大劫警钟·「{el_boss.name}」犯境", apply_penalty=False
                                        )
                                    if sid not in wake_queue:
                                        wake_queue.append(sid)
                                        wake_reasons[sid] = f"纪元大劫警钟唤醒（灾厄领主「{el_boss.name}」肆虐邻境）"

                        # B. Scheduled awakenings + currently awake Saintesses
                        for sid, s in sorted(self.state.saintesses.items()):
                            civ = self.state.civilizations.get(s.civ_id)
                            if not s.is_alive() or not civ or civ.status == "extinct":
                                continue
                            if sid in wake_queue:
                                continue
                            if s.state in ("awake", "ascended_god") or s.next_wake_year <= self.state.year:
                                if s.state == "sleeping":
                                    s.state = "awake"
                                    s.last_wake_year = self.state.year
                                wake_queue.append(sid)
                                wake_reasons[sid] = rebirth_wake_reasons.get(sid, "圣眠期满·按时苏醒降临")

                        # C. Priest & Law 12 mandatory emergency bell wakeups (-3.0y slumber-break backlash!)
                        for ew in evo["emergency_wakeups"]:
                            sid = ew["saintess_id"]
                            if sid in wake_queue:
                                continue
                            w_res = CivLedger.apply_emergency_wakeup(
                                self.state, sid, ew["reason"], apply_penalty=True
                            )
                            self._emit_event(
                                "EMERGENCY_WAKEUP",
                                saintesses=[sid],
                                civs=[self.state.saintesses[sid].civ_id],
                                visibility="public",
                                headline=(
                                    f"【圣钟强唤】圣历 {self.state.year} 年，{self.state.saintesses[sid].name} 被祭司敲响圣钟强行提前唤醒"
                                    f"（破眠反噬 -{w_res['penalty_years']:.0f} 年寿元）：{ew['reason']}"
                                ),
                                drama_score=7,
                                payload=w_res,
                                phase_override="紧急唤醒",
                            )
                            if w_res.get("status") == "SAINTESS_MORTAL_END":
                                s_dead = self.state.saintesses[sid]
                                hl_me = (
                                    f"【寿尽坐化】圣历 {self.state.year} 年，{s_dead.name}（Lv.{s_dead.tier}）"
                                    f"遭圣钟强行破眠反噬震尽残寿，溘然坐化！"
                                )
                                self._emit_mortal_end_event(
                                    sid,
                                    hl_me,
                                    {
                                        "saintess_id": sid,
                                        "civ_id": s_dead.civ_id,
                                        "tier": s_dead.tier,
                                        "year": self.state.year,
                                        "cause": "emergency_wakeup_backlash",
                                    },
                                )
                            elif w_res.get("ok"):
                                wake_queue.append(sid)
                                wake_reasons[sid] = f"圣钟紧急唤醒（-{w_res['penalty_years']:.0f}年反噬）：{ew['reason']}"

                    self.rng.shuffle(wake_queue)
                    prog = self._progress()
                    prog["wake_queue"] = wake_queue
                    prog["wake_reasons"] = wake_reasons
                    prog["acted_in_decade"] = []
                    prog["pending_invites"] = []
                    prog["conclave_queue"] = []
                    prog["conclave_idx"] = 0
                    prog["phase"] = "descents"
                    self._save_snapshot("latest")

                # --- Phase 2: Awakening Saintess Descents (dynamic queue supports mid-decade Law 12 emergency bells!) ---
                if self._progress().get("phase") == "descents":
                    acted = set(self._progress().get("acted_in_decade") or [])
                    while True:
                        prog = self._progress()
                        next_sid = None
                        for cand_sid in list(prog.get("wake_queue") or []):
                            if cand_sid not in acted:
                                next_sid = cand_sid
                                break
                        if next_sid is None:
                            break

                        pre_caps_d, pre_cnts_d = self._snapshot_player_territories()
                        w_reason = (prog.get("wake_reasons") or {}).get(next_sid, "如期苏醒")
                        res = self._run_saintess_descent(next_sid, w_reason)
                        prog = self._progress()
                        if res:
                            prog["decade_highlights"].append(res["summary"])
                            if res.get("conclave_invite"):
                                prog["pending_invites"].append(res["conclave_invite"])
                        prog["acted_in_decade"].append(next_sid)
                        acted.add(next_sid)

                        # Law 12: If this descent captured another sleeping Saintess's capital or dropped her to 1 prov,
                        # immediately ring her protective emergency bell and wake her to respond!
                        mid_bells = CivLedger.detect_mandatory_emergency_bells(
                            self.state, pre_caps_d, pre_cnts_d, skip_sids=acted | set(prog.get("wake_queue") or [])
                        )
                        # Law 12 + Bug #12: Insert mid-decade protective bells at the FRONT of the unacted queue!
                        wq = prog.setdefault("wake_queue", [])
                        insert_pos = next((i for i, x in enumerate(wq) if x not in acted), len(wq))
                        for mb in mid_bells:
                            msid = mb["saintess_id"]
                            w_res = CivLedger.apply_emergency_wakeup(
                                self.state, msid, mb["reason"], apply_penalty=True
                            )
                            self._emit_event(
                                "EMERGENCY_WAKEUP",
                                saintesses=[msid],
                                civs=[self.state.saintesses[msid].civ_id],
                                visibility="public",
                                headline=(
                                    f"【护国圣钟自鸣】圣历 {self.state.year} 年，{self.state.saintesses[msid].name} 被护国圣钟强行唤醒"
                                    f"（破眠反噬 -{w_res['penalty_years']:.0f} 年寿元）：{mb['reason']}"
                                ),
                                drama_score=8,
                                payload=w_res,
                                phase_override="紧急唤醒",
                            )
                            if w_res.get("status") == "SAINTESS_MORTAL_END":
                                s_dead = self.state.saintesses[msid]
                                hl_me = (
                                    f"【寿尽坐化】圣历 {self.state.year} 年，{s_dead.name}（Lv.{s_dead.tier}）"
                                    f"在护国圣钟强唤反噬中燃尽最后寿元，溘然坐化！"
                                )
                                self._emit_mortal_end_event(
                                    msid,
                                    hl_me,
                                    {
                                        "saintess_id": msid,
                                        "civ_id": s_dead.civ_id,
                                        "tier": s_dead.tier,
                                        "year": self.state.year,
                                        "cause": "mid_decade_bell_backlash",
                                    },
                                )
                            elif w_res.get("ok"):
                                if msid not in wq:
                                    wq.insert(insert_pos, msid)
                                    insert_pos += 1
                                prog.setdefault("wake_reasons", {})[msid] = (
                                    f"护国圣钟紧急唤醒（-{w_res['penalty_years']:.0f}年反噬）：{mb['reason']}"
                                )
                        self._save_snapshot("latest")

                    prog = self._progress()
                    prog["conclave_queue"] = self._plan_decade_conclaves(
                        prog.get("wake_queue") or [],
                        prog.get("pending_invites") or [],
                    )
                    prog["conclave_idx"] = 0
                    prog["phase"] = "conclaves"
                    self._save_snapshot("latest")

                # --- Phase 3: Astral Conclaves ---
                if self._progress().get("phase") == "conclaves":
                    while int(self._progress().get("conclave_idx", 0)) < len(self._progress().get("conclave_queue") or []):
                        c_idx = int(self._progress()["conclave_idx"])
                        conclave = self._progress()["conclave_queue"][c_idx]
                        cres = self._run_conclave(conclave)
                        prog = self._progress()
                        prog["decade_highlights"].append(cres.get("public_summary") or cres["summary"])
                        prog["conclave_idx"] = c_idx + 1
                        self._save_snapshot("latest")
                    self._progress()["phase"] = "decade_close"

                # --- Phase 4: Era Hegemon Shift, Decade Chronicle & Close Snapshot ---
                if self._progress().get("phase") == "decade_close":
                    self._check_and_emit_hegemon_shift()
                    prog = self._progress()
                    decade_digest = "；".join(prog.get("decade_highlights") or [f"圣历 {self.state.year} 年风平浪静。"])
                    narration = self.world_master.narrate_decade_chronicle(
                        self.state,
                        decade_digest,
                        narrator_client=self.narrator_client,
                        woke_saintesses=prog.get("wake_queue") or [],
                    )
                    self._emit_event(
                        "DECADE_CHRONICLE",
                        visibility="public",
                        headline=narration,
                        drama_score=6,
                        payload={"year": self.state.year, "narration": narration},
                        phase_override="编年史官",
                    )
                    self._record_atlas_snapshot(phase="decade_close", note=narration)
                    self.state.custom_data["_completed_years"] = int(self.state.year)

                    if self.verbose:
                        alive_cnt = sum(1 for s in self.state.saintesses.values() if s.is_alive())
                        total_cnt = len(self.state.saintesses)
                        ext_cnt = sum(1 for c in self.state.civilizations.values() if c.status == "extinct")
                        heg_cur = (self.state.custom_data.get("_current_hegemon") or {}).get("civ_name", "-")
                        print(
                            f"[圣历 {self.state.year:03d} 年完成] 霸主={heg_cur} | 存活圣女={alive_cnt}/{total_cnt} | 灭族={ext_cnt} | "
                            f"迷雾 leaks={self._fog_audit().get('leaks', 0)} | {narration[:55]}...",
                            flush=True,
                        )

                    # Transition to decade_tick BEFORE saving year_XXX & latest (clean rollback point!)
                    prog = self._progress()
                    prog["phase"] = "decade_tick"
                    prog["wake_queue"] = []
                    prog["wake_reasons"] = {}
                    prog["acted_in_decade"] = []
                    prog["pending_invites"] = []
                    prog["conclave_queue"] = []
                    prog["conclave_idx"] = 0
                    prog["decade_highlights"] = []
                    self._save_snapshot(f"year_{self.state.year:03d}")
                    self._save_snapshot("latest")

                    if self.state.year >= target_years:
                        break

        except SeatPausedError as exc:
            return self._seal_and_pause(exc)

        # Finalization & Artifact Exports (P1-1: live read _fog_audit directly!)
        self._emit_event(
            "SIM_END",
            saintesses=list(self.state.saintesses.keys()),
            visibility="public",
            headline=f"《{self.state.world_name}》圆满推演至圣历 {self.state.year} 年！",
            drama_score=8,
            payload={"years_completed": int(self.state.year)},
            phase_override="终局定榜",
        )
        return self.export_current_artifacts(save_final=True, status_label="COMPLETED")

    def export_current_artifacts(
        self,
        *,
        save_final: bool = False,
        status_label: str = "ROLLED_BACK",
    ) -> dict[str, Any]:
        """Export health_check.json, chronicle_report.md, atlas_snapshots.json & atlas.html at current state."""
        client_stats = self._collect_client_stats()
        health = audit_health(
            self.state,
            self.events,
            client_stats=client_stats,
            fog_audit=self._fog_audit(),
            world_master=self.world_master,
        )
        if save_final:
            self._save_snapshot("final")
        self._save_snapshot("latest")

        health_path = export_health_check(health, self.run_dir / "health_check.json")
        report_path = export_chronicle_report(
            self.state, self.events, health, self.run_dir / "chronicle_report.md"
        )
        snaps_path = export_atlas_snapshots(
            self.state.atlas_snapshots, self.run_dir / "atlas_snapshots.json"
        )
        atlas_path = export_atlas_html(
            self.state, self.events, self.run_dir / "atlas.html"
        )

        return {
            "status": status_label,
            "run_dir": str(self.run_dir),
            "years_completed": int(self.state.year),
            "health": health,
            "health_check_path": str(health_path),
            "chronicle_report_path": str(report_path),
            "atlas_snapshots_path": str(snaps_path),
            "atlas_html_path": str(atlas_path),
        }
