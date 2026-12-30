#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
CLI Entrypoint for 《星骸纪元：九圣女文明史》 (`civ_engine`).

Supports:
- Multiple routing profiles:
  * `openai_compatible` (OpenAI / OpenRouter / DeepSeek / Ollama `/v1/chat/completions`)
  * `anthropic_compatible` (Anthropic `/v1/messages`)
  * `pilot_9100` & `official_cast` (multi-model / local gateway / Agent CLI / Doubao Work CDP)
- One-command quick override via `--endpoint`, `--api-format`, and `--model`
- Lossless `--resume` from `runs/<run_id>` or `snapshots/latest.json`
- Time-travel rollback & parallel-timeline fork (`--list-snapshots`, `--rollback-year`, `--fork-to`, `--rollback-only`)
- Zero-network `--offline-mock` full 200-year smoke & interactive `atlas.html` generation
"""
from __future__ import annotations

import argparse
import copy
import datetime
import json
import sys
from pathlib import Path
from typing import Any

import yaml

_ROOT_DIR = Path(__file__).resolve().parent
if str(_ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(_ROOT_DIR))

from civ_engine.runner import CivRunner
from participants.base import EncounterContext, ParticipantReply, TurnContext
from participants.factory import build_drivers


class OfflineMockSaintessDriver:
    """Deterministic zero-network Saintess driver for offline 100y smoke & regression tests."""

    mode: str = "offline_mock"

    _VOICES: dict[str, tuple[str, ...]] = {
        "qwen": (
            "黄金王城身处四战之地，人族先天四阶虽是凡人枷锁，却也是全大陆最快建国爆兵的利刃！传令白银诸王联邦广开粮仓、以万卷法典整军经武，抢占创世古碑原夺取人皇万民玉玺，提前铺开魔导变法准备击穿四阶血脉天花板！本圣女先圣眠 20 年，强邻压境或霸权更迭良机即刻敲钟。",
            "看清大陆霸主的虚弱处了吗？人族立刻以万民气运与万卷法典强冲血脉破限，同时合纵诸国围堵当世霸主、趁乱抄底疆土与圣物，随后圣眠 20 年。",
        ),
        "deepseek": (
            "潮汐海峡的制海权绝不能落入他人之手！传令深海潮汐王庭先控紧海域与沿海咽喉、推进渊鲸古血与两栖化形破限工程，待化形踏陆之日便剑指深海潮汐王冠与大陆霸主宝座！本圣女圣眠 20 年，若珊瑚主岛遇袭或圣物异动即刻敲钟唤我。",
            "沧溟海权既定，便该向陆地霸主亮出潮汐锋芒！全族全力推进两栖化形血脉破限并伺机冲击下一阶位，敢挡人鱼族海陆霸业者一并吞没！事毕再圣眠 20 年。",
        ),
        "sol": (
            "龙族幼生漫长却天生八阶龙威，急功近利只会自毁龙契！传令赤金古龙圣庭稳控黑曜隘口、结交铁炉矮人并隐忍积蓄古龙真血，待成年潮降临再以焚天龙炎清算全大陆霸权！本圣女圣眠 20 年，龙脊圣峰遇袭或古龙焚天之心异动立刻敲钟。",
            "那些早熟的短寿种族此刻再怎么张狂，也不过是替赤金龙庭暖场罢了！继续厚积龙族底蕴、稳步破境，谁敢趁幼龙期犯境必叫他焦土偿命！本轮降临后圣眠 20 年。",
        ),
        "gemini": (
            "天生四阶天花板算什么，本哈基米直接用星泉炼金把它炸穿！传令星月灵猫邦联向坠星古迹进军，大搞血脉突变实验冲击破限，顺手把星月窃时怀表摸进兜里！我先圣眠 20 年，有血脉大突破或霸主露破绽就敲钟喊我出来掀桌！",
            "既然醒了就干票撼动全大陆的狠活！推进星月幻血破限并挑动诸强合纵反霸，谁霸占着大陆宝座我就第一个去撬他墙角！随后圣眠 20 年。",
        ),
        "glm": (
            "少在星界扯那些虚头巴脑的废话！青丘狐族给我全军整备、待突破升空手段后杀向灵脉断塔夺下九尾业火宝珠，谁敢挡路或当世霸主敢摆架子，我就直接宣战放九尾业火烧穿他老巢！本圣女顺手冲破血脉与阶位，之后圣眠 20 年，敢惹狐族随时敲钟！",
            "赤焰九尾青丘只认铁血与妖火！扩军燃血推进九尾返祖破限，随时准备向宿敌与霸主全面开战！本圣女再圣眠 20 年。",
        ),
        "kimi": (
            "翡翠圣树与白银林海乃月精灵的千年秘境，翠绿幽谷那些顽固的森精灵旧庭与地窟暗精灵迟早要分出正统！传令银月秘林王庭布设月华暗网、稳控雾语湿地，沉淀六阶月影秘法并紧盯世界树枯荣枝！本女仆先圣眠 20 年，古林告警或霸主露破绽立刻敲钟。",
            "早熟诸邦此刻蹦跶得再欢，也掩不住根基浅薄！月精灵稳步推进银月星潮秘术、暗网收割情报并合纵制衡当世霸主，随后圣眠 20 年。",
        ),
        "claude": (
            "艾瑟尔大陆的文明秩序终将由炽光云巅圣域裁决。传令天使议庭稳守云巅浮岛、借助炽光圣翼俯瞰曜阳通衢与黑曜隘口，以天界宪章威慑北方血族与深渊恶魔，静待八阶太古光翼逐百年解封！本大小姐圣眠 30 年，若有人胆敢侵犯浮岛或肆行灭族暴行，立刻敲钟唤我降下审判圣焰。",
            "粗鄙的凡俗霸权终会在过载中瓦解，炽光云巅圣域以八阶天界底蕴厚积薄发，推进炽光神焰纯化并向僭越者颁布天界制裁令，随后圣眠 20 年。",
        ),
        "grok": (
            "云巅天使那套虚伪圣律和月精灵的矫情优雅真是可笑至极！传令猩红永夜亲王庭趁夜向影刃裂网渗透，猎血提纯永夜真血并死盯幽暗地窟的猩红初祖圣杯，敢挡路的就统统化作血宴祭品！本魔女随后圣眠 20 年，天使南下或发现强敌露怯立刻敲钟放我出关收割。",
            "永夜的狩猎才刚刚升温！推进血月真祖血脉破限、初拥敌国名将，哪个霸主坐稳了王座我就亲手把她拽进血夜！随后圣眠 20 年。",
        ),
        "doubao": (
            "哼哼，别看我们奶龙先天血脉才三阶，吃起魔晶和灵果来全九圣女里没人能拦得住！传令绒光奶龙圣国占住琥珀果原与暖流南湾，抱回吞星奶龙晶核，大口吞晶疯狂推进暴食血脉破限——迟早从三阶萌龙一路吃成吞星古圣龙，把北方大龙和天使大姐姐全吓一跳！我先圣眠 20 年，谁抢晶矿就敲钟喊我坐扁他！",
            "哇居然又攒满一肚子魔晶能量啦！立刻发动暴食血脉破限冲破天花板，谁要是小看三阶出身的奶龙圣国，本团宠就带着吞晶巨兽大军去拆他老家！随后圣眠 20 年。",
        ),
    }

    def __init__(self, actor_id: str, seed: int = 42) -> None:
        self.actor_id = actor_id
        self.model_label = "offline-mock"
        self._turn = 0
        self._seed = seed

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        self._turn += 1
        lines = self._VOICES.get(self.actor_id) or (
            "传令本族稳固疆土、积攒信仰与魔晶并尝试冲击下一阶位，本圣女随后圣眠 20 年，若首都遇袭立刻敲钟唤醒我。",
        )
        text = lines[(self._turn - 1) % len(lines)]
        if "灭世警报 · 世界毁灭者降临" in ctx.briefing_md:
            text = (
                "末日警钟已经敲响，世界毁灭者正威胁整个艾瑟尔大陆！传令本族全军立刻协同出征讨伐灭世巨兽、"
                "抢夺神格碎片归属，同时做好圣界联军议会准备！战后再行休整圣眠 10 年。"
            )
        return ParticipantReply(
            actor_id=self.actor_id,
            raw_text=text,
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=1,
            meta={"turn": self._turn},
        )

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        idx = len(ctx.transcript)
        if "世界毁灭者" in ctx.prompt:
            line = (
                "眼下灭世巨兽就在头顶，别窝里斗了！咱们立刻结成星界讨伐联军齐射轰杀它，掉落的神格碎片按输出战功分配！"
                if idx == 0
                else "同意联军讨伐！先保住艾瑟尔大陆再算旧账，我族主力即刻投入决战阵线！"
            )
        elif idx == 0:
            line = "正好在星界圣殿撞见，我把话挑明：眼下大陆霸权胶着，你我是联手合纵围剿当世霸主、平分核心圣物，还是现在就划清生死界线兵戎相见？"
        elif idx == 1:
            line = "合纵反霸可以谈，但核心圣物与咽喉疆土各凭铁血本事！谁敢暗中背刺或独占神格碎片，我立刻掀桌宣战打到一方灭国！"
        else:
            line = "好！立此霸权之约，下个百年看看究竟谁能打破血脉天花板登顶大陆霸主！"
        return ParticipantReply(
            actor_id=self.actor_id,
            raw_text=line,
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=1,
            meta={"phase": "conclave"},
        )


def _resolve_resume_target(resume_arg: str) -> tuple[Path, Path]:
    p = Path(resume_arg).resolve()
    if p.is_file():
        run_dir = p.parent.parent if p.parent.name == "snapshots" else p.parent
        return run_dir, p
    if p.is_dir():
        cand = p / "snapshots" / "latest.json"
        if cand.is_file():
            return p, cand
        raise FileNotFoundError(f"未在目录 {p} 下找到 snapshots/latest.json")
    raise FileNotFoundError(f"断点续跑路径不存在：{p}")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="《星骸纪元：九圣女文明史》西幻文明演进酒馆引擎 CLI"
    )
    parser.add_argument(
        "--config",
        type=str,
        default=str(_ROOT_DIR / "world_bible_aether.yaml"),
        help="世界书 YAML 路径（默认 world_bible_aether.yaml）",
    )
    parser.add_argument("--run-id", type=str, default="", help="运行 ID（默认时间戳）")
    parser.add_argument("--years", type=int, default=None, help="推演目标年份（默认单期 200 年，千年五期最高 1000 年，支持 --resume 分期接力）")
    parser.add_argument("--profile", type=str, default="", help="路由档位（openai_compatible / anthropic_compatible / pilot_9100 / official_cast）")
    parser.add_argument("--endpoint", type=str, default="", help="覆盖 API 接口 URL（如 https://api.openai.com/v1/chat/completions 或 https://api.anthropic.com/v1/messages）")
    parser.add_argument("--api-format", type=str, default="", choices=["", "auto", "openai", "anthropic"], help="接口协议格式（默认 auto 根据 URL 自动识别）")
    parser.add_argument("--model", type=str, default="", help="一键将全部 9 圣女、世界主宰与编年史官统一路由到指定模型（快速开箱体验）")
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="确定性随机种子（新开局默认 42；配合 --resume / --rollback-year 显式传入时会重置随机数流以探索不同平行时间线）",
    )
    parser.add_argument("--resume", type=str, default="", help="断点续跑或回滚源路径（run 目录或具体 snapshots/*.json 文件）")
    parser.add_argument(
        "--rollback-year",
        type=int,
        default=None,
        help="时光回滚到指定历史年份快照（如 --rollback-year 120 定位 snapshots/year_120.json；须配合 --resume）",
    )
    parser.add_argument(
        "--fork-to",
        type=str,
        default="",
        help="平行世界分叉目标运行 ID（或完整目录路径）：保留原目录 100% 完好，将截断后的时间线复制到新目录继续推演",
    )
    parser.add_argument(
        "--rollback-only",
        action="store_true",
        help="仅执行回滚/分叉并刷新该年份的图谱与战报后退出，不推进新十年（零模型调用）",
    )
    parser.add_argument(
        "--list-snapshots",
        type=str,
        default="",
        help="列出指定 run 目录下所有可回滚的历史快照（年份、阶段、事件序号、当世霸主）后退出",
    )
    parser.add_argument("--offline-mock", action="store_true", help="零网络离线假脑冒烟模式")
    parser.add_argument(
        "--runs-dir",
        type=str,
        default=str(_ROOT_DIR / "runs"),
        help="运行产物根目录（默认 ./runs）",
    )
    parser.add_argument("--quiet", action="store_true", help="静默模式，仅打印终局摘要")
    return parser.parse_args(argv)


def _resolve_fork_dir(fork_arg: str, src_run_dir: Path, runs_dir: Path) -> Path:
    raw = str(fork_arg or "").strip()
    p = Path(raw)
    if p.is_absolute() or ("/" in raw) or ("\\" in raw):
        return p.resolve()
    base = src_run_dir.parent if src_run_dir.parent.is_dir() else runs_dir.resolve()
    return (base / raw).resolve()


def _is_historical_rollback_snapshot(src_run_dir: Path, target_snap: Path) -> bool:
    """Return True when resuming directly from a non-latest snapshot earlier than latest/events."""
    latest = src_run_dir / "snapshots" / "latest.json"
    if latest.is_file() and target_snap.resolve() == latest.resolve():
        return False
    try:
        t_raw = json.loads(target_snap.read_text(encoding="utf-8"))
        t_year = int(t_raw.get("year", 0))
        t_seq = int(t_raw.get("event_seq", 0))
    except Exception:
        return False
    if latest.is_file():
        try:
            l_raw = json.loads(latest.read_text(encoding="utf-8"))
            if t_year < int(l_raw.get("year", 0)) or t_seq < int(l_raw.get("event_seq", 0)):
                return True
        except Exception:
            pass
    # Also treat explicit year_XXX.json / init.json as rollback if events.jsonl moved past it
    ev_path = src_run_dir / "events.jsonl"
    if ev_path.is_file():
        lines = [ln for ln in ev_path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
        if lines:
            try:
                last_ev = json.loads(lines[-1])
                if int(last_ev.get("seq", 0)) > t_seq or int(last_ev.get("year", 0)) > t_year:
                    return True
            except Exception:
                pass
    return False


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    args = parse_args(argv)

    # Utility mode: list all rollback checkpoints in a run directory
    if args.list_snapshots:
        points = CivRunner.list_rollback_points(args.list_snapshots)
        if not points:
            print(f"[INFO] 未在 {Path(args.list_snapshots).resolve()} 下找到可用快照。")
            return 0
        print(f"可用历史快照列表（{Path(args.list_snapshots).resolve()}）：")
        print(f"{'快照名':<16} {'年份':>6} {'事件seq':>8} {'阶段':<14} {'当世霸主'}")
        print("-" * 68)
        for pt in points:
            print(
                f"{pt['tag']:<16} Y{pt['year']:>5} {pt['event_seq']:>8} "
                f"{(pt['phase'] or '-'):<14} {pt['hegemon'] or '-'}"
            )
        return 0

    if (args.rollback_year is not None or args.fork_to or args.rollback_only) and not args.resume:
        print("[ERROR] --rollback-year / --fork-to / --rollback-only 必须配合 --resume <run目录> 使用！", file=sys.stderr)
        return 1

    config_path = Path(args.config).resolve()
    if not config_path.is_file():
        print(f"[ERROR] 世界书配置文件不存在：{config_path}", file=sys.stderr)
        return 1

    raw_cfg = yaml.safe_load(config_path.read_text(encoding="utf-8")) or {}
    config: dict[str, Any] = copy.deepcopy(raw_cfg)

    if args.profile:
        prof = str(args.profile).strip()
        config.setdefault("participants", {})["profile"] = prof
        config["_profile_override"] = prof
    if args.endpoint:
        ep = str(args.endpoint).strip()
        config.setdefault("participants", {})["gateway_url"] = ep
        config["_endpoint_override"] = ep
    if args.api_format:
        af = str(args.api_format).strip()
        config.setdefault("participants", {})["api_format"] = af
        config["_api_format_override"] = af
    if args.model:
        mdl = str(args.model).strip()
        p_cfg = config.setdefault("participants", {})
        cur_prof = str(p_cfg.get("profile") or "openai_compatible")
        if cur_prof == "pilot_9100":
            cur_prof = "openai_compatible"
            p_cfg["profile"] = cur_prof
            config["_profile_override"] = cur_prof
        p_cfg["arbiter_model"] = mdl
        p_cfg["narrator_model"] = mdl
        p_cfg["narrator_model_official"] = mdl
        wm_cfg = config.setdefault("world_master", {})
        wm_cfg["pilot_model"] = mdl
        wm_cfg["official_model"] = mdl
        profs = p_cfg.setdefault("profiles", {})
        target_p = profs.setdefault(cur_prof, {})
        seats_map = target_p.setdefault("seats", {})
        for sid in (config.get("saintesses") or {}).keys():
            seats_map[str(sid)] = {
                "mode": "llm_api",
                "model": mdl,
                "official_model": mdl,
                "max_tokens": 2048,
                "timeout_sec": 180,
            }
    if args.years is not None:
        config["default_years"] = int(args.years)
    if args.offline_mock:
        config["_offline_mock"] = True

    effective_seed = 42 if args.seed is None else int(args.seed)
    reseed_on_resume: int | None = int(args.seed) if (args.resume and args.seed is not None) else None
    resume_snapshot: Path | None = None
    rollback_meta: dict[str, Any] | None = None

    if args.resume:
        src_run_dir, target_snapshot = _resolve_resume_target(args.resume)
        if args.rollback_year is not None:
            target_snapshot = CivRunner.resolve_snapshot_for_year(src_run_dir, int(args.rollback_year))

        needs_rollback_or_fork = bool(
            args.rollback_year is not None
            or args.fork_to
            or args.rollback_only
            or _is_historical_rollback_snapshot(src_run_dir, target_snapshot)
        )
        if needs_rollback_or_fork:
            fork_dir = (
                _resolve_fork_dir(args.fork_to, src_run_dir, Path(args.runs_dir))
                if args.fork_to
                else None
            )
            rollback_meta = CivRunner.prepare_rollback_or_fork(
                src_run_dir,
                target_snapshot,
                fork_run_dir=fork_dir,
                reseed=reseed_on_resume,
            )
            run_dir = Path(rollback_meta["run_dir"]).resolve()
            resume_snapshot = Path(rollback_meta["snapshot_path"]).resolve()
        else:
            run_dir = src_run_dir
            resume_snapshot = target_snapshot

        run_id = run_dir.name
        if not args.profile:
            try:
                snap_raw = json.loads(resume_snapshot.read_text(encoding="utf-8"))
                snap_prof = ((snap_raw.get("config") or {}).get("participants") or {}).get("profile")
                if snap_prof:
                    config.setdefault("participants", {})["profile"] = str(snap_prof).strip()
            except Exception:
                pass
    else:
        run_id = args.run_id.strip() or f"aether_{datetime.datetime.now().strftime('%Y%m%d_%H%M%S')}"
        run_dir = Path(args.runs_dir).resolve() / run_id

    if args.offline_mock or args.rollback_only:
        s_ids = list((config.get("saintesses") or {}).keys())
        drivers: dict[str, Any] = {
            sid: OfflineMockSaintessDriver(sid, seed=effective_seed) for sid in s_ids
        }
        gm_client = None
        narrator_client = None
    else:
        drivers, shared_client = build_drivers(config, run_dir=run_dir)
        gm_client = shared_client
        narrator_client = shared_client

    runner = CivRunner(
        config=config,
        drivers=drivers,
        run_dir=run_dir,
        gm_client=gm_client,
        narrator_client=narrator_client,
        seed=effective_seed,
        run_id=run_id,
        resume_snapshot=resume_snapshot,
        reseed=reseed_on_resume,
        rollback_meta=rollback_meta,
        verbose=not args.quiet,
    )

    if args.rollback_only:
        result = runner.export_current_artifacts(save_final=False, status_label="ROLLED_BACK")
        health = result.get("health") or {}
        mode_lbl = "平行世界分叉" if (rollback_meta and rollback_meta.get("mode") == "fork") else "原地时光回滚"
        print(f"\n================ 星骸纪元 · {mode_lbl}完成 ================")
        print(f"Run ID          : {run_id}")
        print(f"Run Dir         : {run_dir}")
        print(f"Rolled Back To  : 圣历 {result.get('years_completed')} 年")
        if rollback_meta:
            print(f"Events Kept     : {rollback_meta.get('kept_events')}（已截断旧时间线 {rollback_meta.get('truncated_events')} 条）")
            if rollback_meta.get("backup_dir"):
                print(f"Auto Backup Dir : {rollback_meta.get('backup_dir')}")
        print(f"Chronicle Report: {result.get('chronicle_report_path')}")
        print(f"Atlas HTML      : {result.get('atlas_html_path')}")
        return 0

    result = runner.run(max_years=args.years)
    status = result.get("status", "UNKNOWN")

    if status == "PAUSED_SEALED":
        print(f"\n[PAUSED_SEALED] {result.get('paused_reason')}")
        print(f"快照已封存：{result.get('snapshot_path')}")
        print(f"恢复命令：python run_chronicle.py --resume \"{run_dir}\"")
        return 2

    health = result.get("health") or {}
    s_total = health.get("saintesses_total_count") or len(runner.state.saintesses)
    print("\n================ 星骸纪元文明引擎运行完成 ================")
    print(f"Run ID          : {run_id}")
    print(f"Years Completed : 圣历 {health.get('years_completed')} 年")
    print(f"Saintesses Alive: {health.get('saintesses_alive_count')}/{s_total}")
    print(f"World Enders    : 降临 {health.get('world_enders_spawned')} / 击杀 {health.get('world_enders_slain')}")
    print(f"Fog Leaks       : {(health.get('fog_audit') or {}).get('leaks', 0)}")
    print(f"Chronicle Report: {result.get('chronicle_report_path')}")
    print(f"Atlas HTML      : {result.get('atlas_html_path')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
