# -*- coding: utf-8 -*-
"""
Single AI WorldMaster for 《星骸纪元：九圣女文明史》 (`civ_engine`).

4 core adjudication & narration entrypoints (all with deterministic offline fallback,
atomic MVU rollback + 1-round GM self-correction retry, P1-B narrative-ledger reconciliation,
and top-level JSON integrity guard):
1. evolve_world_decade      — 1 GM call per decade evolving all 9 Saintess civs + 10 neutral tribes
2. resolve_saintess_descent — parses a Saintess's natural-language oracle + enforces hard ledgers, awake drain & slumber
3. resolve_astral_conclave  — resolves 2-round face-to-face Astral Conclave diplomacy / war / coalition strikes
4. narrate_decade_chronicle — 85-145 char epic sharp-tongued chronicle narration (zero stage-direction brackets)
"""
from __future__ import annotations

import re
from typing import Any

from participants.base import SeatPausedError

from .ledger import (
    CivLedger,
    _bloodline_evo_requirements,
    _safe_float,
    _safe_int,
    _tier_cooldown,
    _tier_faith_cost,
    _tier_mana_cost,
    _tier_tribulation_threshold,
)
from .models import PROSPERITY_LABELS, AstralMessage, CivWorldState

WORLD_MASTER_SYSTEM_PROMPT = """你是《星骸纪元：九圣女文明史》的唯一世界主脑（WorldMaster）。
你负责在横跨 1,000 年（五期 × 200 年）的艾瑟尔大陆西幻宏大编年史中，结合真实随机骰娘点数与 MVU 十二条世界观物理铁律硬台账，做出冷峻、宏伟、极具文明兴衰与霸主更迭戏剧张力的世界演化与裁决。

【核心铁律（12 条物理铁律硬拦截，请严格对照各文明预检标签出招）】
1. 九圣女文明主角与差异化血脉：主角是九大圣女文明（奶龙/人族/猫族/人鱼/狐族/月精灵/血族/天使/龙族）与十大中立土著（从 Lv.1–3 同步千年演化）的成长、冲突与霸权更迭。请严格遵照总览中每个文明附带的 `[可升族阶]` / `[可破限]` / `[圣女可破境]` / `[生态限制]` 预检标签，绝不发送被预检标为 `否` 的无效 op！
2. 严守圣女破境硬门控：单次降临最多突破 +1 阶；圣女目标阶位硬锁 `<= min(bloodline_cap + 1, effective_race_ceiling + 2)`；两次成功破阶须满足 20–50 年硬冷却；必须支付分级信仰与魔晶并通过渡劫硬骰（低骰严禁强塞 `tier_ops`！）。若本族族阶超越圣女，引擎将自动触发血脉反哺共鸣。9 阶半神须 `bloodline_cap>=8 & race_tier>=7 & 已解封圣物>=1 & 信仰>=900`；10 阶真神须 `已9阶 & bloodline_cap>=9 & race_tier>=8 & 已解封圣物>=2 & 信仰>=1500`。
3. 三大生态地形生理硬锁 + 拓扑邻接铁律：
   - 严禁隔国飞地瞬移占领！`capture/colonize` 必须与进攻方已有领土直接相邻、或双方沿海/海域跨海登陆、或原生飞行族两跳以内；
   - `ocean/reef` 仅海洋族或具深海/两栖特质者可占领与迁都，严禁陆地族下海建都；
   - 人鱼/娜迦在演化两栖/踏陆/化形特质前，严禁占领内陆腹地（仅控 `ocean/reef/coast`）；
   - `sky_spire`（云巅浮岛/灵脉断塔）非飞行族且战力不足 4 阶无飞行特质者严禁徒步强攻！
4. 分层天灾、跨阶压制与神格封印：
   - 第 1 期低阶时代（大陆最高阶<=4）严禁通过 `spawn_regional` 刷出 Lv.6–10 高阶 Boss，仅允许 Lv.3–5 区域天灾！
   - 跨阶攻城若防守方族阶高出 2 阶且未陷入内乱/衰退，禁单回合吞并首都；低阶跨阶轰击高阶天灾伤害将被硬封顶并遭军力反噬！
   - 3 枚 9 阶创世神格碎片初始处于太古封印态，圣历 200 年前且阶位不足 5 阶者不可解封抢夺！
5. 英雄寿元、人口生育、王朝稳定与帝国过载：
   - 新招募与晋升英雄阶位不得超过 `min(bloodline_cap, race_tier)`，须符合种族自然寿元、使用中文西幻名号并填写非空 `bio`；同省奇观上限 4 座且禁止同义换皮堆砌；
   - 物种每十年自然人口增幅受生育上限硬限速；
   - **王朝世系稳定铁律**：文明处于黄金盛世(`golden_age`)或稳步崛起(`rising`)期时沿用现有 `current_dynasty`（仅正常更替凡人执政者名号）；仅在爆发内乱(`turmoil`)、衰退(`decline`)、政变、失都、大变法或霸权崩解时更换王朝名号！
   - 当霸主连霸多年（>=30 年）或疆土极度膨胀（>=9 省）时，演化「帝国过载」与多国合纵反霸，促进时代霸主更迭（新登基 6–8 省霸主享有 30 年稳固统治宽限期）。
6. 外交同意权与史诗格调：单人降临严禁强签双边条约（可宣战、撕约、发 `astral_messages` 或 `conclave_invite`）；星界议会 `parties` 严禁写入未参会玩家 `civ_id`。严禁“账师同验/双印齐封/虚报三倍赔付/预付两成”等小商贩会计套话！严格输出单个合法 JSON 对象（以 `{` 开头、`}` 结尾），叙事正文严禁括号动作描写。
7. 【语言红线】所有字段（summary、headlines、terms、reason、bio、memory_note、wake_conditions 等）必须 100% 使用中文书写，严禁输出纯英文段落或裸英文英雄名！

【7 类原子 ops 精确语法速查（严禁猜造字段名）】
1. province_ops: {"op":"capture|colonize|transfer|scorched|heal|add_wonder|population_delta", "province_id":"pXX_...", "to_civ":"civ_...", "scorched":false, "wonder":"奇观名", "delta":0, "reason":"..."}
2. civ_ops: {"op":"delta|spend_mana|add_trait|remove_trait|race_tier_up|evolve_bloodline|update_era", "civ_id":"civ_...", "population_delta":0, "mana_delta":0, "faith_delta":0, "military_delta":0, "bloodline_progress_delta":0, "race_tier_delta":0, "prosperity_state":"golden_age|rising|stagnant|turmoil|decline|revival", "current_dynasty":"新王朝名", "mortal_ruler":"凡人执政者", "evolution_milestone":"文明里程碑简述", "new_trait":"破限新特质", "amount":0, "trait":"特性名", "delta":1, "reason":"..."}
3. tier_ops: {"saintess_id":"qwen|kimi|claude|deepseek|sol|gemini|glm|grok|doubao", "delta":1, "reason":"破境缘由"}（仅当 `[圣女可破境:是]` 且渡劫骰达标时方可写入！）
4. relic_ops: {"op":"transfer|drop", "relic_id":"relic_...", "to_civ":"civ_...", "province_id":"pXX_...", "pre_agreed_contract":false, "reason":"..."}
5. diplomacy_ops: {"op":"sign|declare_war|break|end_war", "kind":"diplomatic_ties|alliance|non_aggression|trade_relic_pact|vassal|war", "parties":["civ_a","civ_b"], "terms":"宏大政治/霸权/疆土条款", "is_public":true, "duration_years":30, "treaty_id":"break/end_war必填", "pre_agreed_contract":false}
6. hero_ops: {"op":"recruit|promote|kill|turn|embrace|rebel", "civ_id":"civ_...", "name":"名", "title":"号", "tier":3, "age":28, "max_age":85, "loyalty":82, "bio":"简短生平", "hero_id":"改既有英雄必填", "to_civ":"turn/embrace目标"}
7. calamity_ops: {"op":"spawn_regional|damage|devour_province|end", "calamity_id":"...", "civ_id":"civ_...", "contributors_split":{"civ_a":400,"civ_b":500}, "damage":400, "province_id":"pXX_...", "name":"天灾名", "tier":4, "max_hp":800, "provinces":["pXX_..."], "desc":"..."}

【战争迷雾播报红线】公开 `summary` 与 `headlines` 严禁泄露任何私密同盟/密约（`is_public=false`）的具体条款，也严禁泄露未公开远方文明的精确魔晶、信仰、军力数值与隐藏底牌！"""

NARRATOR_SYSTEM_PROMPT = """你是《星骸纪元：九圣女文明史》的「星界编年史官」。
请将本十年的重大历史浓缩为 85–145 字的纯粹西幻史诗毒舌口播（既有九大文明兴衰、血脉演化与霸主更迭的厚重沧桑感，又带一丝辛辣锐利的史家点评）。
硬性规范：
1. 严禁使用任何括号或星号动作描写（禁止出现（笑）、(...)、【...】、*...*）。
2. 严守西幻史诗沉浸感：严禁出现「AI」「大模型」「智能体」「程序」「算法」「系统」「玩家」「副本」等现代出戏词汇！
3. 严守史实一致性：必须严格依据提供的「本十年实际苏醒圣女名单」与「统一称呼表」行文，绝不虚构未苏醒圣女参战，也绝不把末日警钟全员唤醒的年代写成“无人应战”。
4. 只输出这一段纯口播文本，不要加标题或多余前缀。"""

_BRACKET_STRIP_RE = re.compile(r"（[^）]{1,40}）|\([^)]{1,40}\)|【[^】]{1,40}】|\*[^*]{1,40}\*")
_FALSE_BLOODLINE_WIN_RE = re.compile(
    r"(血脉破限成功|破限功成|打破血脉(?:天花板|枷锁|上限)|成功破限|跃升\s*Cap\.?\s*\d|突破至\s*Cap\.?\s*\d|晋升\s*Cap\.?\s*\d|冲破血脉上限)"
)
_FALSE_ASCENSION_WIN_RE = re.compile(
    r"(破境成功|成功突破(?:至)?|飞升(?:至)?\s*Lv\.?\s*\d|晋升(?:至)?\s*Lv\.?\s*\d|渡劫成功|突破至\s*Lv\.?\s*\d)"
)
_ASCII_LETTER_RE = re.compile(r"[A-Za-z]")
_CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")
_ZH_NUM_MAP: dict[str, int] = {
    "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
    "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
}
_CLAUSE_SPLIT_RE = re.compile(r"[。！？；;\n]+")
_NEGATED_CLAIM_RE = re.compile(r"(未成|失败|受挫|未能|未果|受阻|未能突破|冲击未|未破|落败|折戟)")
_CAP_CLAIM_RE = re.compile(
    r"(?:破限|血脉突破|血脉跃升|血脉上限(?:跃升|突破|晋升|升至)|突破血脉)(?:至|到|为)?\s*(?:(?:Cap\.?\s*(\d{1,2}))|(?:([一二三四五六七八九十]|\d{1,2})\s*阶))",
    re.IGNORECASE,
)
_TIER_CLAIM_RE = re.compile(
    r"(?:突破|破境|破入|无劫破境|渡劫入|渡劫破入|晋升|飞升|跃升|踏入|迈入|跨入|登临|进阶|升至|达到)(?:至|到|为|入)?\s*(?:(?:Lv\.?\s*(\d{1,2}))|(?:([一二三四五六七八九十]|\d{1,2})\s*阶))",
    re.IGNORECASE,
)
_GROUP_TIER_CLAIM_RE = re.compile(
    r"([二三四五六七八九两]|\d+)\s*(?:大|位)?圣女[^。！？；\n]{0,14}(?:破境|破入|渡劫入|渡劫破入|踏入|晋升|登临|跨入|迈入|升至)(?:至|到|为|入)?\s*(?:(?:Lv\.?\s*(\d{1,2}))|(?:([一二三四五六七八九十]|\d{1,2})\s*阶))",
    re.IGNORECASE,
)
_HEGEMON_CLAIM_RE = re.compile(
    r"(?:(?:当世|大陆)(?:大陆)?霸主|加冕(?:大陆)?新霸|大陆新霸|新任霸主|称霸大陆)"
)
_ANTI_HEGEMON_RE = re.compile(
    r"(?:挑战|围剿|制衡|反|抗衡|撼动|狙击|对抗|面对|针对|取代|压制|警惕|旧|反抗|合纵围堵|联手反|瓜分|动摇|威胁)[^，。；！？]{0,6}(?:当世|大陆)?霸主"
)
_EXTINCT_ALIVE_CLAIM_RE = re.compile(r"(苏醒|崛起|复起|中兴|扩张|大胜|称霸|登基|再起|反攻)")
_EXTINCT_ACK_RE = re.compile(r"(灭族|覆灭|亡国|已灭|陨落|终结|遗民|故地|废墟|残骸|抹杀)")

_CIV_SHORT_ALIASES: dict[str, tuple[str, ...]] = {
    "civ_human": ("白银诸王", "白银联邦", "白银", "千问", "卷宗圣女"),
    "civ_angel": ("炽光云巅", "云巅圣域", "炽光", "云巅", "克洛德"),
    "civ_dragon": ("赤金古龙", "古龙圣庭", "赤金", "龙庭", "古龙", "索尔"),
    "civ_fox": ("赤焰九尾", "九尾青丘", "青丘", "九尾", "狐室"),
    "civ_moon_elf": ("银月秘林", "银月王庭", "银月", "双月", "月庭"),
    "civ_milky_dragon": ("绒光奶龙", "奶龙圣国", "奶龙", "绒光", "豆包"),
    "civ_mermaid": ("深海潮汐", "潮汐王庭", "潮汐", "深海"),
    "civ_vampire": ("猩红永夜", "永夜血庭", "永夜血廷", "猩红", "永夜"),
    "civ_catfolk": ("星月灵猫", "星月猫邦", "星月", "猫邦", "杰米妮", "哈基米"),
}


def _is_mostly_english(text: str) -> bool:
    """Bug #20: Detect pure/mostly English narrative leak (>=20 ASCII letters and <6 CJK chars)."""
    s = str(text or "")
    return len(_ASCII_LETTER_RE.findall(s)) >= 20 and len(_CJK_CHAR_RE.findall(s)) < 6


def _parse_claimed_num(num_a: str | None, num_b: str | None) -> int | None:
    tok = (num_a or num_b or "").strip()
    if not tok:
        return None
    if tok in _ZH_NUM_MAP:
        return _ZH_NUM_MAP[tok]
    val = _safe_int(tok, -1)
    return val if 1 <= val <= 10 else None


def _match_civs_in_clause(state: CivWorldState, clause: str) -> list[str]:
    """Longest-token masked matcher preventing Chinese substring collisions (e.g. 奶龙族 vs 龙族)."""
    tokens: list[tuple[str, str]] = []
    for cid, civ in state.civilizations.items():
        if civ.name:
            tokens.append((civ.name, cid))
        if civ.race_name:
            tokens.append((civ.race_name, cid))
        if civ.is_player and civ.saintess_id in state.saintesses:
            s = state.saintesses[civ.saintess_id]
            if s.name:
                tokens.append((s.name, cid))
            if s.nickname:
                tokens.append((s.nickname, cid))
        for alias in _CIV_SHORT_ALIASES.get(cid, ()):
            tokens.append((alias, cid))
    tokens.sort(key=lambda kv: (-len(kv[0]), kv[1]))

    masked = str(clause or "")
    matched: list[str] = []
    for tok, cid in tokens:
        if len(tok) < 2:
            continue
        # ASCII names matched case-insensitively with word boundaries so 'sol' doesn't match inside English words
        if tok.isascii():
            pat = re.compile(r"(?<![A-Za-z])" + re.escape(tok) + r"(?![A-Za-z])", re.IGNORECASE)
            if pat.search(masked):
                if cid not in matched:
                    matched.append(cid)
                masked = pat.sub(" ", masked)
        else:
            if tok in masked:
                if cid not in matched:
                    matched.append(cid)
                masked = masked.replace(tok, " ")
    return matched


def _clean_narration(text: str) -> str:
    cleaned = _BRACKET_STRIP_RE.sub("", str(text or "")).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def _format_civ_permission_tags(state: CivWorldState, c: Any) -> str:
    """P1-D: Compute exact per-civ action legality tags so GM avoids invalid ops & rollback retries."""
    eff_c = c.effective_race_ceiling(state.year)
    next_rt = int(c.race_tier) + 1
    s_own = state.saintess_by_civ(c.civ_id) if c.is_player else None
    divine_rt_locked = (
        next_rt >= 9
        and (
            (not c.is_player)
            or s_own is None
            or (not s_own.is_alive())
            or int(s_own.tier) < next_rt
        )
    )
    if divine_rt_locked:
        rt_tag = (
            f"可升族阶:否(中立族封顶Lv.8)"
            if not c.is_player
            else f"可升族阶:否(须圣女先登Lv.{next_rt})"
        )
    elif c.race_tier < eff_c and c.race_tier < c.bloodline_cap:
        rt_tag = f"可升族阶:是(→Lv.{next_rt})"
    elif c.race_tier >= c.bloodline_cap:
        rt_tag = f"可升族阶:否(血脉封顶Cap.{c.bloodline_cap})"
    else:
        rt_tag = f"可升族阶:否(满熟锁顶Lv.{eff_c})"

    cur_cap = int(c.bloodline_cap)
    if cur_cap >= 10:
        be_tag = "可破限:否(已满Cap.10)"
    else:
        min_rt = max(2, cur_cap - 1)
        m_req, f_req, thr = _bloodline_evo_requirements(state, cur_cap)
        prog = int(c.bloodline_evolution_progress)
        high_res = (
            prog >= 50
            and c.mana_crystals >= int(m_req * 1.5)
            and c.faith >= int(f_req * 1.5)
        )
        if c.race_tier < min_rt:
            be_tag = f"可破限:否(需族阶>=Lv.{min_rt})"
        elif prog < 80 and not high_res:
            be_tag = f"可破限:否(进度{prog}%<80%)"
        elif c.mana_crystals < (int(m_req * 1.5) if (prog < 80 and high_res) else m_req) or c.faith < (
            int(f_req * 1.5) if (prog < 80 and high_res) else f_req
        ):
            be_tag = f"可破限:否(需{m_req}晶/{f_req}信)"
        else:
            be_tag = f"可破限:是(→Cap.{cur_cap + 1},需{m_req}晶/{f_req}信,阈{thr})"

    s_tag = ""
    if c.is_player and c.saintess_id in state.saintesses:
        s = state.saintesses[c.saintess_id]
        if not s.is_alive():
            s_tag = " | 圣女可破境:否(已陨落)"
        elif s.tier >= 10:
            s_tag = " | 圣女可破境:否(已10阶真神)"
        else:
            next_t = s.tier + 1
            max_s = min(10, min(cur_cap + 1, eff_c + 2))
            cd_req = _tier_cooldown(state, next_t)
            f_c = _tier_faith_cost(state, next_t)
            m_c = _tier_mana_cost(state, next_t)
            trib = _tier_tribulation_threshold(state, next_t)
            unsealed_rels = [r for r in state.civ_relics(c.civ_id) if not (r.is_divinity_shard and r.sealed)]
            if next_t <= c.race_tier and next_t < 9:
                s_tag = f" | 圣女可破境:是(血脉反哺→Lv.{next_t})"
            elif next_t > max_s:
                s_tag = f" | 圣女可破境:否(血脉锁顶Lv.{max_s})"
            elif s.last_ascension_year >= 0 and (state.year - s.last_ascension_year) < cd_req:
                s_tag = f" | 圣女可破境:否(冷却至Y{s.last_ascension_year + cd_req})"
            elif next_t == 9 and (cur_cap < 8 or c.race_tier < 7 or len(unsealed_rels) < 1 or c.faith < 900):
                s_tag = " | 圣女可破境:否(9阶半神门槛未满)"
            elif next_t == 10 and (s.tier != 9 or cur_cap < 9 or c.race_tier < 8 or len(unsealed_rels) < 2 or c.faith < 1500):
                s_tag = " | 圣女可破境:否(10阶真神门槛未满)"
            elif c.faith < f_c or c.mana_crystals < m_c:
                s_tag = f" | 圣女可破境:否(需{f_c}信/{m_c}晶)"
            else:
                s_tag = f" | 圣女可破境:是(→Lv.{next_t},需{f_c}信/{m_c}晶,阈{trib})"

    eco = CivLedger.describe_ecology_constraints(state, c)
    eco_tag = f"生态限制:{'/'.join(eco)}" if eco else "生态限制:全地形"
    return f"[{rt_tag} | {be_tag}{s_tag} | {eco_tag}]"


def _format_civs_digest(state: CivWorldState) -> str:
    cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
    heg_cid = str(cur_heg.get("civ_id") or "")
    lines: list[str] = []
    for cid, c in sorted(state.civilizations.items()):
        pcount = len(state.civ_provinces(cid))
        rcount = len(state.civ_relics(cid))
        tag = "圣女族" if c.is_player else "中立土著"
        heg_mark = "👑当世霸主|" if cid == heg_cid else ""
        eff_c = c.effective_race_ceiling(state.year)
        prosp = PROSPERITY_LABELS.get(c.prosperity_state, c.prosperity_state)
        s_info = ""
        if c.is_player and c.saintess_id in state.saintesses:
            s = state.saintesses[c.saintess_id]
            s_info = (
                f" | 圣女={s.name}(Lv.{s.tier},{s.state},寿元{s.lifespan_remaining:.1f}年,"
                f"上次破境y{s.last_ascension_year if s.last_ascension_year >= 0 else '无'})"
            )
        if c.status == "extinct":
            phys_d = (state.config or {}).get("physics") or {}
            max_rb = max(0, int(phys_d.get("max_saintess_rebirths", 2)))
            rb_cd = max(10, int(phys_d.get("remnant_rebirth_cooldown_years", 50)))
            rb_cnt = int(getattr(c, "rebirth_count", 0))
            if c.is_player and c.extinct_year is not None and rb_cnt < max_rb:
                lines.append(
                    f"- {cid}[{tag}] {c.name}({c.race_name}): 【已灭族 y{c.extinct_year} · 残党潜伏，圣历 y{int(c.extinct_year) + rb_cd} 有望涅槃复国({rb_cnt}/{max_rb})】"
                )
            elif c.is_player and rb_cnt >= max_rb:
                lines.append(
                    f"- {cid}[{tag}] {c.name}({c.race_name}): 【已灭族 y{c.extinct_year} · 火种燃尽永久退场({rb_cnt}/{max_rb})】"
                )
            else:
                lines.append(f"- {cid}[{tag}] {c.name}({c.race_name}): 【已灭族 y{c.extinct_year}】")
        else:
            perm_tags = _format_civ_permission_tags(state, c)
            sanc_until = int(getattr(c, "rebirth_sanctuary_until", -1))
            sanc_tag = f" [护火期至Y{sanc_until}]" if sanc_until > int(state.year) else ""
            bastion_tag = " [末省决死壁垒]" if (c.is_player and pcount == 1) else ""
            lines.append(
                f"- {cid}[{heg_mark}{tag}] {c.name}({c.race_name}·{c.current_era_stage()}·{prosp}): "
                f"省={pcount} 人口={c.population:,} 魔晶={c.mana_crystals} 信仰={c.faith} 军力={c.military_power} "
                f"族阶=Lv.{c.race_tier}/成熟上限Lv.{eff_c}/血脉Cap.{c.bloodline_cap}(破限{c.bloodline_evolution_progress}%) "
                f"王朝={c.current_dynasty or '-'}({c.mortal_ruler or '-'}) 圣物={rcount} 特性={c.traits[:5]}{s_info}{sanc_tag}{bastion_tag} {perm_tags}"
            )
    return "\n".join(lines)


def _format_map_digest(state: CivWorldState, limit_provs: list[str] | None = None) -> str:
    pids = limit_provs if limit_provs is not None else sorted(state.provinces.keys())
    lines: list[str] = []
    for pid in pids:
        p = state.provinces.get(pid)
        if not p:
            continue
        owner = p.owner_civ_id or "无主"
        rel = [r.relic_id for r in state.relics.values() if r.province_id == pid]
        rel_s = f" 圣物={rel}" if rel else ""
        sc = "[焦土]" if p.scorched else ""
        lines.append(
            f"- {pid}({p.name},{p.terrain},owner={owner},pop={p.population},mana={p.mana_density}{sc}{rel_s},nb={p.neighbors})"
        )
    return "\n".join(lines)


def _format_treaties_digest(state: CivWorldState) -> str:
    active = [t for t in state.treaties.values() if t.status == "active"]
    if not active:
        return "暂无活跃条约或战事。"
    return "\n".join(
        f"- {t.treaty_id} [{t.kind}/{'公开' if t.is_public else '私密'}] parties={t.parties} ({t.terms})"
        for t in sorted(active, key=lambda x: x.treaty_id)
    )


def _format_calamities_digest(state: CivWorldState) -> str:
    active = [c for c in state.calamities.values() if c.status == "active"]
    if not active:
        return "暂无活跃天灾或世界毁灭者。"
    return "\n".join(
        f"- {c.calamity_id} [{c.kind}] {c.name} Lv.{c.tier} HP={c.hp}/{c.max_hp} provs={c.provinces}"
        for c in active
    )


def _format_relics_digest(state: CivWorldState) -> str:
    lines: list[str] = []
    for r in sorted(state.relics.values(), key=lambda x: x.relic_id):
        seal_tag = ", 太古封印[Y200或Lv.5+解封]" if (r.is_divinity_shard and r.sealed) else ""
        lines.append(
            f"- {r.relic_id}「{r.name}」(Lv.{r.tier}{seal_tag}, prov={r.province_id}, owner={r.owner_civ_id or '无主'})"
        )
    return "\n".join(lines)


class WorldMaster:
    """Single AI WorldMaster orchestrating Aether Chronicles world evolution & adjudication."""

    def __init__(
        self,
        *,
        gm_model: str = "glm-5.4",
        narrator_model: str = "deepseek-flash",
        gm_effort: str = "",
        narrator_effort: str = "",
    ) -> None:
        self.gm_model: str = str(gm_model or "glm-5.4").strip()
        self.narrator_model: str = str(narrator_model or "deepseek-flash").strip()
        self.gm_effort: str = str(gm_effort or "").strip()
        self.narrator_effort: str = str(narrator_effort or "").strip()
        self.total_calls: int = 0
        self.fallback_count: int = 0
        self.retry_count: int = 0
        self.narrator_calls: int = 0

    def get_stats(self) -> dict[str, int]:
        return {
            "gm_calls": self.total_calls,
            "gm_fallbacks": self.fallback_count,
            "gm_retries": self.retry_count,
            "narrator_calls": self.narrator_calls,
        }

    def restore_stats(self, saved: dict[str, Any] | None) -> None:
        if not isinstance(saved, dict):
            return
        self.total_calls = int(saved.get("gm_calls", 0))
        self.fallback_count = int(saved.get("gm_fallbacks", 0))
        self.retry_count = int(saved.get("gm_retries", 0))
        self.narrator_calls = int(saved.get("narrator_calls", 0))

    # ------------------------------------------------------------------
    # Low-level GM JSON call + top-level integrity guard
    # ------------------------------------------------------------------
    def _call_gm_json(
        self,
        gm_client: Any,
        user_prompt: str,
        *,
        max_tokens: int = 3200,
        temperature: float = 0.3,
        timeout: int = 180,
        expected_any_keys: tuple[str, ...] = (
            "summary",
            "headlines",
            "province_ops",
            "civ_ops",
            "tier_ops",
            "relic_ops",
            "diplomacy_ops",
            "hero_ops",
            "calamity_ops",
            "slumber_ops",
            "emergency_wakeups",
        ),
    ) -> dict[str, Any]:
        self.total_calls += 1
        kwargs: dict[str, Any] = {
            "model": self.gm_model,
            "system_prompt": WORLD_MASTER_SYSTEM_PROMPT,
            "user_prompt": user_prompt,
            "max_tokens": max_tokens,
            "temperature": temperature,
            "retries": 2,
            "timeout": timeout,
            "actor_id": "world_master",
        }
        if self.gm_effort:
            kwargs["effort"] = self.gm_effort
        result = gm_client.call_json(**kwargs)
        needs_repair = (not isinstance(result, dict)) or (
            bool(expected_any_keys) and not any(k in result for k in expected_any_keys)
        )
        if needs_repair:
            self.total_calls += 1
            self.retry_count += 1
            repair_kwargs = dict(kwargs)
            repair_kwargs["user_prompt"] = (
                f"{user_prompt}\n\n"
                "【顶层 JSON 结构修复】你上一次返回为空对象、数组或非顶层对象（缺少 summary 及顶层 ops 字段）。"
                "请直接输出单个完整合法的顶层 JSON 对象（以 `{` 开头、`}` 结尾），不要附带多余说明。"
            )
            repair_kwargs["temperature"] = 0.2
            result = gm_client.call_json(**repair_kwargs)
        return result if isinstance(result, dict) else {}

    # ------------------------------------------------------------------
    # Atomic MVU Patch Application + 1-Round GM Self-Correction Retry
    # ------------------------------------------------------------------
    def _apply_all_ops(
        self,
        state: CivWorldState,
        patch: dict[str, Any],
        *,
        acting_sid: str | None = None,
        acting_civ_id: str | None = None,
        consented_civs: set[str] | None = None,
        enforce_consent: bool = False,
        dice: dict[str, Any] | None = None,
        max_captures: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(patch, dict):
            patch = {}
        last_conquerors: dict[str, str] = {}
        prov_r = CivLedger.apply_province_ops(
            state,
            patch.get("province_ops") if isinstance(patch.get("province_ops"), list) else [],
            last_conquerors=last_conquerors,
            max_captures=max_captures,
            dice=dice,
        )
        civ_r = CivLedger.apply_civ_ops(
            state,
            patch.get("civ_ops") if isinstance(patch.get("civ_ops"), list) else [],
            dice=dice,
        )
        tier_r = CivLedger.apply_tier_ops(
            state,
            patch.get("tier_ops") if isinstance(patch.get("tier_ops"), list) else [],
            acting_sid=acting_sid,
            dice=dice,
        )
        relic_r = CivLedger.apply_relic_ops(
            state,
            patch.get("relic_ops") if isinstance(patch.get("relic_ops"), list) else [],
            acting_civ_id=acting_civ_id,
            consented_civs=consented_civs,
            enforce_consent=enforce_consent,
        )
        dip_r = CivLedger.apply_diplomacy_ops(
            state,
            patch.get("diplomacy_ops") if isinstance(patch.get("diplomacy_ops"), list) else [],
            acting_civ_id=acting_civ_id,
            consented_civs=consented_civs,
            enforce_consent=enforce_consent,
        )
        hero_r = CivLedger.apply_hero_ops(
            state,
            patch.get("hero_ops") if isinstance(patch.get("hero_ops"), list) else [],
        )
        cal_r = CivLedger.apply_calamity_ops(
            state,
            patch.get("calamity_ops") if isinstance(patch.get("calamity_ops"), list) else [],
            acting_civ_id=acting_civ_id,
            consented_civs=consented_civs,
        )

        all_r = prov_r + civ_r + tier_r + relic_r + dip_r + hero_r + cal_r
        failures = [r for r in all_r if not r.get("ok")]

        return {
            "province_receipts": prov_r,
            "civ_receipts": civ_r,
            "tier_receipts": tier_r,
            "relic_receipts": relic_r,
            "diplomacy_receipts": dip_r,
            "hero_receipts": hero_r,
            "calamity_receipts": cal_r,
            "failures": failures,
            "last_conquerors": last_conquerors,
        }

    def _apply_patch_with_retry(
        self,
        state: CivWorldState,
        patch: dict[str, Any],
        *,
        gm_client: Any,
        base_prompt: str,
        acting_sid: str | None = None,
        acting_civ_id: str | None = None,
        consented_civs: set[str] | None = None,
        enforce_consent: bool = False,
        dice: dict[str, Any] | None = None,
        max_captures: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any], bool]:
        """Atomically apply MVU ops; on any failed receipt, rollback and give GM 1 self-correction round."""
        if not isinstance(patch, dict):
            patch = {}
        snap = CivLedger.snapshot_state(state)
        applied = self._apply_all_ops(
            state,
            patch,
            acting_sid=acting_sid,
            acting_civ_id=acting_civ_id,
            consented_civs=consented_civs,
            enforce_consent=enforce_consent,
            dice=dice,
            max_captures=max_captures,
        )
        if not applied["failures"]:
            return patch, applied, False

        if gm_client is None:
            # Offline/no-GM path: keep valid ops applied and return failure receipts transparently
            return patch, applied, False

        # Rollback atomically and request 1 self-correction round from GM
        CivLedger.restore_state(state, snap)
        self.retry_count += 1
        err_lines = "\n".join(
            f"- {f.get('status')}: {f.get('detail') or f}" for f in applied["failures"]
        )
        retry_prompt = (
            f"{base_prompt}\n\n"
            f"【MVU 硬台账纠偏重判】你上一轮输出的裁决触发了以下硬规则驳回（状态已原子回滚）：\n"
            f"{err_lines}\n"
            "请修正上述违规 op（例如：禁止跨级跳阶或无视血脉上限/冷却/渡劫骰强行破境、血脉封顶须改为推进破限进度、"
            "单次常规降临最多占领 1 省、触发末省决死壁垒或残党护火期请改为围城消耗军力/人口而非直接吞并首都、单省奇观上限 4 座、议会签约方必须严格来自本场与会 civ_id、单人回合不可强签双边条约请改发 astral_messages 邀请等），"
            "并重新输出完整合法的顶层 JSON 对象。"
        )
        try:
            repaired_patch = self._call_gm_json(gm_client, retry_prompt, temperature=0.2)
        except SeatPausedError:
            raise
        except Exception:
            # Re-apply original patch's valid ops safely
            re_applied = self._apply_all_ops(
                state,
                patch,
                acting_sid=acting_sid,
                acting_civ_id=acting_civ_id,
                consented_civs=consented_civs,
                enforce_consent=enforce_consent,
                dice=dice,
                max_captures=max_captures,
            )
            return patch, re_applied, True

        if not isinstance(repaired_patch, dict):
            repaired_patch = {}
        repaired_applied = self._apply_all_ops(
            state,
            repaired_patch,
            acting_sid=acting_sid,
            acting_civ_id=acting_civ_id,
            consented_civs=consented_civs,
            enforce_consent=enforce_consent,
            dice=dice,
            max_captures=max_captures,
        )
        return repaired_patch, repaired_applied, True

    @staticmethod
    def _reconcile_narrative_with_receipts(
        state: CivWorldState,
        summary: str,
        headlines: list[str],
        applied: dict[str, Any],
    ) -> tuple[str, list[str], list[str]]:
        """P1-B + Bug #20: Guarantee 100% narrative-ledger consistency:
        0. Pure-English guard (auto-replace pure English summaries/headlines with Chinese ledger summaries)
        1-2. Failed bloodline breakthrough & tier ascension receipt reconciliation
        3. Free-text tier / bloodline cap hallucination verification against hard ledger
        4. False continental hegemon attribution verification
        5. Extinct civilization revival/awakening hallucination verification
        """
        clean_summary = str(summary or "").strip()
        clean_headlines = [str(h or "").strip() for h in (headlines or []) if str(h or "").strip()]
        corrections: list[str] = []

        cur_heg = (state.custom_data or {}).get("_current_hegemon")
        real_heg_cid = (
            str(cur_heg["civ_id"])
            if isinstance(cur_heg, dict) and cur_heg.get("civ_id") in state.civilizations
            else ""
        )
        real_heg_name = state.civilizations[real_heg_cid].name if real_heg_cid else ""

        # 0. Pure-English guard (Bug #20)
        if _is_mostly_english(clean_summary):
            heg_part = f"，当前由{real_heg_name}执掌大陆霸权" if real_heg_name else ""
            clean_summary = (
                f"圣历 {state.year} 年，艾瑟尔大陆诸文明围绕血脉演进、疆土扩张与圣物争夺展开新一轮博弈{heg_part}。"
            )
            corrections.append("【语言守卫：已自动将纯英文总述替换为中文台账摘要】")

        sanitized_hls: list[str] = []
        for hl in clean_headlines:
            if _is_mostly_english(hl):
                sanitized_hls.append(
                    f"圣历 {state.year} 年，艾瑟尔大陆诸国风起云涌，各方势力暗争霸权与圣物。"
                )
                corrections.append("【语言守卫：已自动将纯英文头条替换为中文台账头条】")
            else:
                sanitized_hls.append(hl)
        clean_headlines = sanitized_hls

        # 1. Bloodline evolution failures (BLOODLINE_EVOLUTION_FAILED or rejected evolve_bloodline)
        for cr in (applied.get("civ_receipts") or []):
            status = str(cr.get("status") or "")
            if status == "BLOODLINE_EVOLUTION_FAILED":
                cid = str(cr.get("civ_id") or "")
                civ = state.civilizations.get(cid)
                cname = civ.name if civ else str(cr.get("civ_name") or cid)
                rname = civ.race_name if civ else str(cr.get("race_name") or "")
                cap = int(cr.get("cap", civ.bloodline_cap if civ else 3))
                roll = cr.get("roll", "?")
                thr = cr.get("threshold", "?")
                prog = cr.get("progress_remaining", civ.bloodline_evolution_progress if civ else 0)
                backlash_txt = "，引发血脉反噬" if cr.get("backlash") else ""
                note = (
                    f"【台账实核：{cname}冲击Cap.{cap + 1}血脉破限未成"
                    f"（破限骰{roll}<阈值{thr}，进度回落至{prog}%{backlash_txt}）】"
                )
                corrections.append(note)

                if (cname in clean_summary or (rname and rname in clean_summary)) and _FALSE_BLOODLINE_WIN_RE.search(clean_summary):
                    clean_summary = _FALSE_BLOODLINE_WIN_RE.sub("血脉破限未成", clean_summary)
                if "台账实核" not in clean_summary or cname not in clean_summary:
                    clean_summary = f"{clean_summary} {note}".strip()

                replaced_any = False
                new_hls: list[str] = []
                for hl in clean_headlines:
                    if (cname in hl or (rname and rname in hl)) and _FALSE_BLOODLINE_WIN_RE.search(hl):
                        new_hls.append(
                            f"【破限受挫】{cname}冲击 Cap.{cap + 1} 血脉破限未成（破限骰{roll}<阈值{thr}），进度回落至 {prog}%！"
                        )
                        replaced_any = True
                    else:
                        new_hls.append(hl)
                if not replaced_any:
                    new_hls.append(
                        f"【破限受挫】{cname}冲击 Cap.{cap + 1} 血脉破限未成（破限骰{roll}<阈值{thr}），进度回落至 {prog}%！"
                    )
                clean_headlines = new_hls

        # 2. Failed tier ascension receipts
        _TIER_FAIL_LABELS = {
            "TRIBULATION_FAILED": "渡劫天雷未过",
            "BLOODLINE_CEILING_LOCKED": "受血脉与成熟上限锁顶",
            "ASCENSION_COOLDOWN": "破境冷却未满",
            "ASCENSION_COST_UNMET": "魔晶或信仰底蕴不足",
            "DEMIGOD_PREREQ_UNMET": "九阶半神硬门槛未满",
            "TRUE_GOD_PREREQ_UNMET": "十阶真神硬门槛未满",
        }
        for tr in (applied.get("tier_receipts") or []):
            if tr.get("ok"):
                continue
            st = str(tr.get("status") or "")
            if st not in _TIER_FAIL_LABELS:
                continue
            sid = str(tr.get("saintess_id") or "")
            s_obj = state.saintesses.get(sid)
            sname = s_obj.name if s_obj else sid
            cur_t = int(s_obj.tier) if s_obj else 1
            reason_zh = _TIER_FAIL_LABELS[st]
            note = f"【台账实核：{sname}破境未成（{reason_zh}，当前仍为Lv.{cur_t}）】"
            corrections.append(note)

            if _FALSE_ASCENSION_WIN_RE.search(clean_summary):
                clean_summary = _FALSE_ASCENSION_WIN_RE.sub("冲击破境受挫", clean_summary)
            if note not in clean_summary:
                clean_summary = f"{clean_summary} {note}".strip()

            clean_headlines = [
                (
                    _FALSE_ASCENSION_WIN_RE.sub(f"破境受挫(仍为Lv.{cur_t})", hl)
                    if (sname in hl and _FALSE_ASCENSION_WIN_RE.search(hl))
                    else hl
                )
                for hl in clean_headlines
            ]

        # 3-5. Bug #20 Free-text hallucination verification (tier/cap claims, false hegemon, extinct revival)
        extinct_cids = {cid for cid, c in state.civilizations.items() if c.status == "extinct"}

        def _audit_text_block(text: str) -> tuple[str, list[str]]:
            extra_notes: list[str] = []
            # Skip already appended 【台账实核...】 blocks when scanning claims
            scan_text = re.sub(r"【台账实核[^】]*】", "", text)
            for sent in _CLAUSE_SPLIT_RE.split(scan_text):
                sent = sent.strip()
                if not sent:
                    continue
                # 3c. Plural-group Saintess tier claim guard (e.g. "五大圣女同代破境三阶")
                if not _NEGATED_CLAIM_RE.search(sent):
                    for m_grp in _GROUP_TIER_CLAIM_RE.finditer(sent):
                        cnt_tok = (m_grp.group(1) or "").strip()
                        claimed_cnt = 2 if cnt_tok == "两" else _parse_claimed_num(cnt_tok, None)
                        claimed_t = _parse_claimed_num(m_grp.group(2), m_grp.group(3))
                        if claimed_cnt and claimed_t:
                            real_at_t = [
                                s.name
                                for s in sorted(state.saintesses.values(), key=lambda x: x.saintess_id)
                                if s.is_alive() and int(s.tier) >= claimed_t
                            ]
                            if len(real_at_t) < claimed_cnt:
                                names_s = "、".join(real_at_t) if real_at_t else "无"
                                note = f"【台账实核：当前实际达Lv.{claimed_t}圣女共{len(real_at_t)}位({names_s})】"
                                if note not in extra_notes and note not in text:
                                    extra_notes.append(note)

                subclauses = [sc.strip() for sc in re.split(r"[，,]+", sent) if sc.strip()]
                prev_cids: list[str] = []
                for sub in subclauses:
                    cids = _match_civs_in_clause(state, sub)
                    eff_cids = cids if cids else prev_cids
                    if cids:
                        prev_cids = cids

                    # 3a. Bloodline cap hallucination
                    if eff_cids and not _NEGATED_CLAIM_RE.search(sub):
                        for m_cap in _CAP_CLAIM_RE.finditer(sub):
                            claimed_cap = _parse_claimed_num(m_cap.group(1), m_cap.group(2))
                            if claimed_cap is None:
                                continue
                            for cid in eff_cids:
                                civ = state.civilizations.get(cid)
                                if civ and int(civ.bloodline_cap) < claimed_cap:
                                    note = f"【台账实核：{civ.name}当前血脉上限实际为Cap.{civ.bloodline_cap}】"
                                    if note not in extra_notes and note not in text:
                                        extra_notes.append(note)

                        # 3b. Tier ascension / race tier hallucination
                        for m_tier in _TIER_CLAIM_RE.finditer(sub):
                            # Avoid double-flagging explicit Cap.X claims already matched as bloodline cap
                            if "Cap" in m_tier.group(0) or "破限" in sub:
                                continue
                            claimed_t = _parse_claimed_num(m_tier.group(1), m_tier.group(2))
                            if claimed_t is None:
                                continue
                            for cid in eff_cids:
                                civ = state.civilizations.get(cid)
                                if not civ:
                                    continue
                                s_obj = state.saintess_by_civ(cid)
                                actual_s = int(s_obj.tier) if (s_obj and s_obj.is_alive()) else 0
                                actual_r = int(civ.race_tier)
                                if actual_s < claimed_t and actual_r < claimed_t:
                                    actual_best = max(actual_s, actual_r)
                                    lbl = f"{s_obj.name}({civ.name})" if s_obj else civ.name
                                    note = f"【台账实核：{lbl}当前实际为Lv.{actual_best}】"
                                    if note not in extra_notes and note not in text:
                                        extra_notes.append(note)

                    # 4. False hegemon attribution
                    if (
                        real_heg_cid
                        and eff_cids
                        and _HEGEMON_CLAIM_RE.search(sub)
                        and not _ANTI_HEGEMON_RE.search(sub)
                        and real_heg_cid not in eff_cids
                    ):
                        note = f"【台账实核：当世大陆霸主为{real_heg_name}】"
                        if note not in extra_notes and note not in text:
                            extra_notes.append(note)

                    # 5. Extinct civ revival/awakening hallucination
                    if (
                        extinct_cids
                        and cids
                        and _EXTINCT_ALIVE_CLAIM_RE.search(sub)
                        and not _EXTINCT_ACK_RE.search(sub)
                    ):
                        for ecid in cids:
                            if ecid in extinct_cids:
                                eciv = state.civilizations[ecid]
                                ey = eciv.extinct_year if eciv.extinct_year is not None else state.year
                                note = f"【台账实核：{eciv.name}已于圣历{ey}年灭族】"
                                if note not in extra_notes and note not in text:
                                    extra_notes.append(note)

            updated = text
            for n in extra_notes:
                if n not in updated:
                    updated = f"{updated} {n}".strip()
            return updated, extra_notes

        clean_summary, sum_notes = _audit_text_block(clean_summary)
        corrections.extend(sum_notes)

        audited_hls: list[str] = []
        for hl in clean_headlines:
            hl_out, hl_notes = _audit_text_block(hl)
            audited_hls.append(hl_out)
            for n in hl_notes:
                if n not in corrections:
                    corrections.append(n)
        clean_headlines = audited_hls

        return clean_summary, clean_headlines, corrections

    # ------------------------------------------------------------------
    # 1. Decade World Evolution (1 GM call / decade)
    # ------------------------------------------------------------------
    def evolve_world_decade(
        self,
        state: CivWorldState,
        dt_years: int,
        dice: dict[str, Any],
        gm_client: Any = None,
    ) -> dict[str, Any]:
        used_fallback = False

        # P1-5: Explicitly inform GM whenever World Ender planetary alarm will wake ALL Saintesses!
        active_wes = state.active_world_enders()
        we_alarm_note = ""
        if active_wes or dice.get("trigger_world_ender"):
            we_names = "、".join(w.name for w in active_wes) or "即将降临的世界毁灭者"
            we_alarm_note = (
                f"\n【末日警钟同步指令】本十年存在世界毁灭者（{we_names}），星球意志将在十年演化完成后强制唤醒全体在世圣女！"
                "切勿把本十年叙事写成“圣女们仍在沉睡无人应战”，且无需重复填 emergency_wakeups。\n"
            )

        # Era Hegemon & Imperial Overstretch tension prompt
        cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
        heg_note = ""
        if isinstance(cur_heg, dict) and cur_heg.get("civ_id") in state.civilizations:
            hc = state.civilizations[str(cur_heg["civ_id"])]
            hprovs = len(state.civ_provinces(hc.civ_id))
            reign_y = max(0, int(state.year) - int(cur_heg.get("since_year", state.year)))
            heg_note = (
                f"\n【当世霸主与帝国过载监测】当前大陆霸主：{hc.name}（{hc.race_name}·{hc.current_era_stage()}，"
                f"实控 {hprovs} 省，已称霸 {reign_y} 年，兴衰={PROSPERITY_LABELS.get(hc.prosperity_state, hc.prosperity_state)}）。\n"
            )
            if reign_y >= 30 or hprovs >= 9:
                heg_note += (
                    "⚠ 该霸主已显露「帝国过载」征兆！请真实演化出盛极而衰的代价（如边疆军阀割据、被征服行省叛乱独立、"
                    "教派分歧内乱 turmoil/decline、血脉瓶颈动荡，或周边多国暗中合纵反霸压制），让时代霸主真正变换更迭，切忌一家单极滚雪球！\n"
                )

        base_prompt = (
            f"当前时间：圣历 {state.year} 年（刚刚流逝了 {dt_years} 年，千年史诗总跨度 {state.max_years} 年，大陆最高阶位 Lv.{CivLedger.continent_top_tier(state)}）。\n"
            "请作为 WorldMaster 统一推演这十年里 9 大圣女文明与 10 大中立土著文明的宏大文明演化：\n"
            "1. **成长与血脉演化**：严格遵照各文明末尾的 `[可升族阶]` / `[可破限]` / `[生态限制]` 预检标签！仅对 `[可破限:是]` 的文明发动 `evolve_bloodline`，仅对 `[可升族阶:是]` 的文明（含十大中立土著！）执行 `race_tier_up`；\n"
            "2. **王朝世系稳定与兴衰起伏**：盛世(`golden_age`)与崛起(`rising`)期保持原有 `current_dynasty` 世系不变（仅可换代 `mortal_ruler`），仅在内乱(`turmoil`)/衰退(`decline`)/政变/失都/大变法/霸权崩解时更换王朝名号；结合气运骰切换 `prosperity_state` 并记录 `evolution_milestone`；\n"
            "3. **英雄与疆域物理铁律**：招募英雄须用中文西幻名号、填非空 `bio` 且阶位不超 `min(cap, race_tier)`；占领/拓殖须满足拓扑相邻或海路/飞行可达，严禁触碰深海/人鱼内陆/浮岛生态生理红线！\n"
            "4. **天灾与圣钟唤醒**：第 1 期低阶时代严禁刷出 6–10 阶 Boss（仅可 Lv.3–5 区域天灾）；结合沉睡圣女唤醒条件写入 `emergency_wakeups`（失都或跌至1省引擎也会自动强唤）。\n"
            "5. **台账实核禁幻觉 & 称藩主从方向**：十年演化段不含 `tier_ops`，严禁在 `summary`/`headlines`/`evolution_milestone` 中虚构圣女个人破境/渡劫入三阶（圣女破境仅在圣女降临回合或族阶反哺触发），也严禁抢先宣布“某国加冕大陆新霸”（霸主由年末统分定鼎）；若签署 `kind=\"vassal\"` 称藩条约，务必满足 `parties: [\"宗主civ_id\", \"附庸civ_id\"]`（宗主在前、附庸在后）并显式附上 `\"overlord\"` 与 `\"vassal\"` 字段！\n"
            f"{we_alarm_note}{heg_note}\n"
            f"【本十年真随机气运与演化骰】\n{dice}\n\n"
            f"【大陆势力总览（含逐文明精确行动预检标签）】\n{_format_civs_digest(state)}\n\n"
            f"【活跃条约与战事】\n{_format_treaties_digest(state)}\n\n"
            f"【活跃天灾/纪元领主/世界毁灭者】\n{_format_calamities_digest(state)}\n\n"
            f"【十四圣物当前落位与封印状态】\n{_format_relics_digest(state)}\n\n"
            f"【44 行省拓扑简表】\n{_format_map_digest(state)}\n\n"
            "请严格返回单个 JSON 对象（叙事宏大冷峻，严禁小商贩会计套话与括号舞台动作）：\n"
            "{\n"
            '  "summary": "本十年大陆文明兴衰与血脉演化总述（60-130字）",\n'
            '  "headlines": ["重大历史头条1", "重大历史头条2"],\n'
            '  "province_ops": [{"op":"capture|colonize|scorched|heal|add_wonder|population_delta", "province_id":"...", "to_civ":"...", "reason":"..."}],\n'
            '  "civ_ops": [{"op":"delta|add_trait|race_tier_up|evolve_bloodline|update_era", "civ_id":"...", "population_delta":0, "mana_delta":0, "faith_delta":0, "military_delta":0, "bloodline_progress_delta":0, "prosperity_state":"rising", "current_dynasty":"...", "mortal_ruler":"...", "evolution_milestone":"...", "reason":"..."}],\n'
            '  "relic_ops": [{"op":"transfer|drop", "relic_id":"...", "to_civ":"...", "reason":"..."}],\n'
            '  "diplomacy_ops": [{"op":"sign|declare_war|break", "kind":"war|alliance|non_aggression|vassal", "parties":["宗主或甲方civ_id","附庸或乙方civ_id"], "overlord":"(仅vassal填宗主civ_id)", "vassal":"(仅vassal填附庸civ_id)", "terms":"...", "is_public":true}],\n'
            '  "hero_ops": [{"op":"recruit|promote|kill|turn", "civ_id":"...", "name":"...", "title":"...", "tier":2, "age":28, "max_age":85, "bio":"简短生平"}],\n'
            '  "calamity_ops": [{"op":"spawn_regional|damage|devour_province|end", "calamity_id":"...", "province_id":"...", "name":"...", "tier":4, "provinces":["..."]}],\n'
            '  "emergency_wakeups": [{"saintess_id":"...", "reason":"命中唤醒条件/首都遇袭/圣物异动"}],\n'
            '  "intel_updates": {"deepseek": ["p05_tidal_strait"]},\n'
            '  "drama_score": 6\n'
            "}"
        )

        if gm_client is not None:
            try:
                patch = self._call_gm_json(gm_client, base_prompt, max_tokens=3600, temperature=0.35)
            except SeatPausedError:
                raise
            except Exception:
                used_fallback = True
                self.fallback_count += 1
                patch = self._offline_decade_patch(state, dt_years, dice)
        else:
            used_fallback = True
            patch = self._offline_decade_patch(state, dt_years, dice)

        patch, applied, retried = self._apply_patch_with_retry(
            state,
            patch,
            gm_client=(None if used_fallback else gm_client),
            base_prompt=base_prompt,
            enforce_consent=False,
            dice=dice,
        )

        # Apply intel updates cleanly
        intel_map = patch.get("intel_updates")
        if isinstance(intel_map, dict):
            for raw_sid, pids in intel_map.items():
                sid = state.resolve_saintess_id(str(raw_sid))
                if sid and isinstance(pids, list):
                    s = state.saintesses[sid]
                    for pid in pids:
                        if str(pid) in state.provinces and str(pid) not in s.intel_provinces:
                            s.intel_provinces.append(str(pid))

        extinctions = CivLedger.check_extinctions(state, last_conquerors=applied["last_conquerors"])

        # Collect headlines & reconcile P1-B + Bug #20 narrative consistency with hard receipts!
        raw_hls = patch.get("headlines")
        if isinstance(raw_hls, str):
            raw_hls = [raw_hls]
        elif not isinstance(raw_hls, list):
            raw_hls = []
        headlines = [str(h).strip() for h in raw_hls if str(h).strip()]
        raw_summary = str(patch.get("summary") or f"圣历 {state.year} 年，大陆诸族暗流涌动、各辟新局。").strip()
        summary, headlines, _ = self._reconcile_narrative_with_receipts(
            state, raw_summary, headlines, applied
        )
        for cr in (applied.get("civ_receipts") or []):
            if cr.get("ok") and cr.get("status") == "BLOODLINE_EVOLVED":
                headlines.append(
                    f"【血脉破限】{cr['civ_name']}（{cr['race_name']}）打破血脉枷锁，上限跃升 Cap.{cr['from_cap']}→Cap.{cr['to_cap']}（烙印「{cr['trait']}」）！"
                )
        for ext in extinctions:
            headlines.append(ext["headline"])
        for h in headlines:
            state.public_headlines.append(f"[圣历{state.year}年] {h}")
        if len(state.public_headlines) > 60:
            state.public_headlines = state.public_headlines[-60:]

        state.public_chronicle_md = (
            f"{state.public_chronicle_md}\n- 圣历 {state.year} 年：{summary}".strip()
        )[-3600:]

        # Validate emergency_wakeups (only sleeping alive Saintesses)
        valid_wakes: list[dict[str, str]] = []
        seen_w: set[str] = set()
        raw_ew = patch.get("emergency_wakeups")
        if not isinstance(raw_ew, list):
            raw_ew = []
        for item in raw_ew:
            if not isinstance(item, dict):
                continue
            sid = state.resolve_saintess_id(str(item.get("saintess_id") or ""))
            if not sid or sid in seen_w:
                continue
            s = state.saintesses[sid]
            civ = state.civilizations.get(s.civ_id)
            if s.state == "sleeping" and civ and civ.status != "extinct":
                seen_w.add(sid)
                valid_wakes.append(
                    {"saintess_id": sid, "reason": str(item.get("reason") or "圣钟紧急敲响").strip()}
                )

        return {
            "summary": summary,
            "headlines": headlines,
            "drama_score": max(1, min(10, _safe_int(patch.get("drama_score", 5), 5))),
            "receipts": applied,
            "extinctions": extinctions,
            "emergency_wakeups": valid_wakes,
            "gm_retried": retried,
            "used_fallback": used_fallback,
        }

    def _offline_decade_patch(
        self,
        state: CivWorldState,
        dt_years: int,
        dice: dict[str, Any],
    ) -> dict[str, Any]:
        """Rich deterministic v2 offline decade simulation demonstrating differentiated maturation,
        bloodline cap wall-hitting & breakthroughs, dynasty/prosperity shifts, imperial overstretch,
        and era hegemon rotation."""
        civ_ops: list[dict[str, Any]] = []
        province_ops: list[dict[str, Any]] = []
        hero_ops: list[dict[str, Any]] = []
        calamity_ops: list[dict[str, Any]] = []
        emergency_wakeups: list[dict[str, str]] = []
        headlines: list[str] = []

        civ_rolls = dice.get("civ_rolls") or {}
        claimed_unclaimed: set[str] = set()
        cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
        heg_cid = str(cur_heg.get("civ_id") or "")
        heg_reign = max(0, int(state.year) - int(cur_heg.get("since_year", state.year))) if heg_cid else 0

        _DYNASTY_SUFFIXES = ("王朝", "议政院", "圣庭", "军政盟", "变法新朝", "复兴政权")
        _HERO_TITLES = ("破晓先驱", "镇疆大将", "血脉圣贤", "裂穹统帅", "护国柱石")
        _HERO_FIRSTS = ("奥古斯", "赛琳娜", "莱茵", "卡斯帕", "芙蕾雅", "伊格纳", "洛兰", "墨菲斯", "瓦尔基", "苏尔特")

        for cid, roll_info in sorted(civ_rolls.items()):
            civ = state.civilizations.get(cid)
            if not civ or civ.status == "extinct":
                continue
            d100 = int(roll_info.get("d100", 50))
            mut = int(roll_info.get("mutation_d100", 50))
            evo_d = int(roll_info.get("evolution_d100", 50))
            owned = state.civ_provinces(cid)

            # 1. Differentiated growth speed inversely tied to maturation_years
            speed_factor = max(0.35, min(1.55, 160.0 / float(max(60, civ.maturation_years))))
            mana_gain = int(sum(p.mana_density for p in owned) * 15 + (d100 - 30) * 2.2)
            faith_gain = int(55 + d100 * 1.15 + len(state.civ_relics(cid)) * 45)
            pop_rate = (0.028 * speed_factor) + (d100 - 45) / 1400.0
            pop_gain = int(civ.population * pop_rate)
            mil_gain = int((28 + d100 * 0.7) * (0.75 + 0.35 * speed_factor)) + (0 if civ.is_player else 22)

            # 2. Imperial overstretch & rise/fall cycle (Bug #17: 30y grace period unless >=9 provs)
            new_prosperity = civ.prosperity_state
            overload_triggered = (
                civ.is_player
                and cid == heg_cid
                and (heg_reign >= 30 or len(owned) >= 9)
                and d100 <= 52
            )
            if overload_triggered:
                new_prosperity = "turmoil" if d100 > 24 else "decline"
                mil_gain = -max(120, int(civ.military_power * 0.16))
                pop_gain = -max(1500, int(civ.population * 0.04))
                headlines.append(
                    f"【帝国过载】连霸多年的{civ.name}爆发边疆动荡与教派分裂，国运滑入「{PROSPERITY_LABELS[new_prosperity]}」！"
                )
                # Border rebellion: lose 1 non-capital province if overextended (>=6 provs) and low roll
                if len(owned) >= 6 and d100 <= 32:
                    non_caps = [p for p in owned if not p.is_capital]
                    if non_caps:
                        rebel_p = non_caps[-1]
                        province_ops.append(
                            {"op": "transfer", "province_id": rebel_p.province_id, "to_civ": ""}
                        )
                        headlines.append(f"{civ.name}边疆行省「{rebel_p.name}」爆发自立叛乱，脱离帝国版图！")
            elif d100 >= 86:
                new_prosperity = "golden_age"
            elif d100 >= 58:
                new_prosperity = "revival" if civ.prosperity_state in ("turmoil", "decline") else "rising"
            elif d100 >= 30:
                new_prosperity = "stagnant" if civ.race_tier >= civ.bloodline_cap else "rising"
            elif cid == heg_cid and heg_reign < 30 and len(owned) < 9 and d100 > 8:
                # Inside 30y Hegemon grace period: avoid random early turmoil flipping Law 10 hysteresis
                new_prosperity = "stagnant"
            elif d100 >= 14:
                new_prosperity = "turmoil"
            else:
                new_prosperity = "decline"

            # 3. Bloodline progress accumulation (only surges once approaching/hitting bloodline cap!)
            eff_ceiling = civ.effective_race_ceiling(state.year)
            hitting_wall = civ.race_tier >= civ.bloodline_cap
            near_cap = civ.race_tier >= max(2, civ.bloodline_cap - 1)
            if hitting_wall:
                bp_gain = 12 + (d100 // 14)
                if cid == "civ_milky_dragon":
                    bp_gain += 6  # 奶龙暴食吞晶更快蓄满破限进度
            elif near_cap:
                bp_gain = 5 + (d100 // 25)
            else:
                bp_gain = 2 + (d100 // 45)

            # 4. Law 10 Dynasty Stability: Keep dynasty during golden_age/rising; switch only on turmoil/decline/revival
            dyn_upd: dict[str, Any] = {}
            if state.year > 0 and ((state.year // 10) + sum(ord(ch) for ch in cid)) % 4 == 0:
                gen = max(2, state.year // 40 + 1)
                suf = _DYNASTY_SUFFIXES[(state.year // 10 + len(cid)) % len(_DYNASTY_SUFFIXES)]
                r_name = _HERO_FIRSTS[(state.year // 10 + ord(cid[-1])) % len(_HERO_FIRSTS)]
                dyn_upd["mortal_ruler"] = f"执政王·{r_name}{gen}世"
                if new_prosperity in ("turmoil", "decline", "revival") or overload_triggered:
                    dyn_upd["current_dynasty"] = f"第{gen}代{civ.race_name[:2]}{suf}"

            delta_op: dict[str, Any] = {
                "op": "delta",
                "civ_id": cid,
                "population_delta": pop_gain,
                "mana_delta": max(20, mana_gain),
                "faith_delta": max(25, faith_gain),
                "military_delta": mil_gain,
                "bloodline_progress_delta": bp_gain,
                "prosperity_state": new_prosperity,
                "reason": f"圣历{state.year}年十年演进({roll_info.get('band')})",
                **dyn_upd,
            }
            civ_ops.append(delta_op)

            # 5. Law 6 & Bug #23: Natural race_tier maturation step up (Lv.9/10 requires Saintess already ascended!)
            next_rt = int(civ.race_tier) + 1
            s_own_dec = state.saintess_by_civ(cid) if civ.is_player else None
            divine_rt_ok = (next_rt <= 8) or (
                civ.is_player and s_own_dec is not None and s_own_dec.is_alive() and int(s_own_dec.tier) >= next_rt
            )
            if civ.race_tier < eff_ceiling and divine_rt_ok and (d100 >= 25 or civ.is_player):
                civ_ops.append({"op": "race_tier_up", "civ_id": cid, "delta": 1})

            # 6. P1-D: Smooth bloodline breakthrough attempt ONLY when genuinely hitting wall & ready
            projected_prog = min(100, civ.bloodline_evolution_progress + bp_gain)
            projected_mana = civ.mana_crystals + max(20, mana_gain)
            projected_faith = civ.faith + max(25, faith_gain)
            mana_req, faith_req, _ = _bloodline_evo_requirements(state, civ.bloodline_cap)
            if (
                civ.is_player
                and hitting_wall
                and civ.bloodline_cap < 10
                and projected_prog >= 85
                and projected_mana >= mana_req
                and projected_faith >= faith_req
            ):
                trait_label = (
                    f"渊鲸两栖化形·破限{civ.bloodline_cap + 1}阶"
                    if (cid == "civ_mermaid" and not CivLedger.has_inland_access(civ))
                    else f"{(civ.bloodline_path or civ.race_name)[:5]}·破限{civ.bloodline_cap + 1}阶"
                )
                civ_ops.append(
                    {
                        "op": "evolve_bloodline",
                        "civ_id": cid,
                        "new_trait": trait_label,
                        "reason": f"十年血脉工程冲关(破限骰{evo_d})",
                    }
                )

            # 7. Law 3 & 4: Expansion into unclaimed neighbor ONLY when ecologically legal & reachable!
            if d100 >= 74 and owned and not overload_triggered and len(owned) < 7:
                for p in owned:
                    for nb_id in p.neighbors:
                        nb = state.provinces.get(nb_id)
                        if (
                            nb
                            and not nb.owner_civ_id
                            and nb_id not in claimed_unclaimed
                            and CivLedger.check_terrain_physiology(state, civ, nb) is None
                            and CivLedger.is_province_reachable(state, cid, nb_id)
                        ):
                            claimed_unclaimed.add(nb_id)
                            province_ops.append(
                                {
                                    "op": "colonize",
                                    "province_id": nb_id,
                                    "to_civ": cid,
                                    "reason": f"{civ.name}顺势拓殖{nb.name}",
                                }
                            )
                            headlines.append(f"{civ.name}在{roll_info.get('band')}之年拓殖占领「{nb.name}」！")
                            break
                    else:
                        continue
                    break

            # 8. Law 7 + Bug #15: Mortal Hero emergence OR promotion respecting strict <= min(cap, race_tier)
            alive_heroes = state.civ_heroes(cid, alive_only=True)
            hero_cap = max(1, min(civ.bloodline_cap, civ.race_tier))
            if mut >= 76 and len(alive_heroes) < 2:
                h_first = _HERO_FIRSTS[(state.year // 10 + len(state.heroes) + ord(cid[-1])) % len(_HERO_FIRSTS)]
                h_title = _HERO_TITLES[(state.year // 10 + mut) % len(_HERO_TITLES)]
                min_a, max_rec_a, min_ma, max_life = CivLedger.hero_lifespan_bounds(civ)
                rec_age = (min_a + max_rec_a) // 2
                rec_max_age = (min_ma + max_life) // 2
                hero_ops.append(
                    {
                        "op": "recruit",
                        "civ_id": cid,
                        "name": f"{h_first}·{civ.race_name[:1]}裔",
                        "title": h_title,
                        "tier": min(hero_cap, max(1, civ.race_tier)),
                        "age": rec_age,
                        "max_age": rec_max_age,
                        "bio": f"圣历{state.year}年崛起于{civ.name}的{civ.race_name}{h_title}，正值「{civ.current_era_stage()}」时期镇疆护土。",
                    }
                )
            elif alive_heroes and d100 >= 72:
                target_h = alive_heroes[0]
                if target_h.tier < hero_cap:
                    hero_ops.append({"op": "promote", "hero_id": target_h.hero_id})

            # 9. Sleeping Saintess emergency wakeup check on extreme crisis roll
            if civ.is_player and civ.saintess_id in state.saintesses:
                s = state.saintesses[civ.saintess_id]
                if s.state == "sleeping" and (d100 <= 12 or overload_triggered) and len(emergency_wakeups) < 2:
                    emergency_wakeups.append(
                        {
                            "saintess_id": s.saintess_id,
                            "reason": f"圣历{state.year}年本族国运动荡（气运骰{d100}），祭司敲响圣钟紧急请圣女出关稳局！",
                        }
                    )

        # Active regional calamities: local civs rally to suppress them during the decade (exercises P1-C!)
        for rcal in state.active_regional_calamities():
            defenders: list[str] = []
            for pid in rcal.provinces:
                p = state.provinces.get(pid)
                if p and p.owner_civ_id and p.owner_civ_id in state.civilizations and state.civilizations[p.owner_civ_id].status != "extinct":
                    if p.owner_civ_id not in defenders:
                        defenders.append(p.owner_civ_id)
                if p:
                    for nb_id in p.neighbors:
                        nb = state.provinces.get(nb_id)
                        if nb and nb.owner_civ_id and nb.owner_civ_id in state.civilizations and state.civilizations[nb.owner_civ_id].status != "extinct":
                            if nb.owner_civ_id not in defenders:
                                defenders.append(nb.owner_civ_id)
            if defenders:
                split_r: dict[str, int] = {}
                for dc in defenders[:2]:
                    dciv = state.civilizations[dc]
                    split_r[dc] = max(180, int(dciv.military_power * 0.65))
                calamity_ops.append(
                    {
                        "op": "damage",
                        "calamity_id": rcal.calamity_id,
                        "contributors_split": split_r,
                    }
                )
                headlines.append(f"周边诸军联手清剿区域天灾「{rcal.name}」！")

        # Active World Ender / Epoch Lord devours an adjacent province if unchecked
        for we in state.active_world_enders() + state.active_epoch_lords():
            target_pid = ""
            for pid in we.provinces:
                p = state.provinces.get(pid)
                if p and not p.scorched:
                    target_pid = pid
                    break
                if p:
                    for nb in p.neighbors:
                        if nb in state.provinces and not state.provinces[nb].scorched:
                            target_pid = nb
                            break
                if target_pid:
                    break
            if target_pid:
                calamity_ops.append(
                    {"op": "devour_province", "calamity_id": we.calamity_id, "province_id": target_pid}
                )
                headlines.append(f"世界毁灭者「{we.name}」肆虐「{state.provinces[target_pid].name}」，生灵涂炭！")

        if not headlines:
            headlines.append(f"圣历 {state.year} 年，艾瑟尔大陆诸族各蓄血脉底蕴、暗争霸权。")

        return {
            "summary": f"圣历 {state.year} 年（流逝 {dt_years} 年）：" + "；".join(headlines[:2]),
            "headlines": headlines[:5],
            "province_ops": province_ops,
            "civ_ops": civ_ops,
            "relic_ops": [],
            "diplomacy_ops": [],
            "hero_ops": hero_ops,
            "calamity_ops": calamity_ops,
            "emergency_wakeups": emergency_wakeups,
            "intel_updates": {},
            "drama_score": 8 if state.active_world_enders() else 6,
        }

    # ------------------------------------------------------------------
    # 2. Saintess Descent Resolution (Natural Oracle -> MVU Hard Ops + Slumber)
    # ------------------------------------------------------------------
    def resolve_saintess_descent(
        self,
        state: CivWorldState,
        saintess_id: str,
        raw_speech: str,
        dice: dict[str, int],
        gm_client: Any = None,
    ) -> dict[str, Any]:
        s = state.saintesses[saintess_id]
        civ = state.civilizations[s.civ_id]
        used_fallback = False

        owned_pids = [p.province_id for p in state.civ_provinces(civ.civ_id)]
        nb_pids: list[str] = []
        for pid in owned_pids:
            for nb in state.provinces[pid].neighbors:
                if nb not in owned_pids and nb not in nb_pids:
                    nb_pids.append(nb)

        phys = (state.config or {}).get("physics") or {}
        eff_ceiling = civ.effective_race_ceiling(state.year)
        max_s_tier = min(10, min(int(civ.bloodline_cap) + 1, eff_ceiling + 2))
        next_t = min(10, s.tier + 1)
        cd_req = _tier_cooldown(state, next_t)
        trib_req = _tier_tribulation_threshold(state, next_t)
        faith_req = _tier_faith_cost(state, next_t)
        mana_req = _tier_mana_cost(state, next_t)
        unsealed_rels = [
            r for r in state.civ_relics(civ.civ_id) if not (r.is_divinity_shard and r.sealed)
        ]
        relic_bonus = min(15, len(unsealed_rels) * 5)
        max_cap_limit = None if state.active_world_enders() else int(phys.get("max_provinces_per_descent", 1))
        perm_summary = _format_civ_permission_tags(state, civ)

        base_prompt = (
            f"当前时间：圣历 {state.year} 年 | 降临圣女：`{saintess_id}` {s.name}（{s.nickname}）\n"
            f"所属文明：`{civ.civ_id}` {civ.name}（{civ.race_name} · 时代「{civ.current_era_stage()}」· 兴衰「{PROSPERITY_LABELS.get(civ.prosperity_state, civ.prosperity_state)}」）\n"
            f"本回合行动预检标签：{perm_summary}\n"
            f"圣女状态：当前 Lv.{s.tier}/10（受血脉与成熟度限制当前最高可冲 Lv.{max_s_tier}）| 剩余寿元 {s.lifespan_remaining:.1f} 年 | 上次破境：y{s.last_ascension_year if s.last_ascension_year >= 0 else '无'}\n"
            f"本族硬台账：人口={civ.population:,} 魔晶={civ.mana_crystals} 信仰={civ.faith} 军力={civ.military_power} | "
            f"族阶=Lv.{civ.race_tier} / 自然成熟上限=Lv.{eff_ceiling} / 血脉上限=Cap.{civ.bloodline_cap}（初始Cap.{civ.initial_bloodline_cap}, 破限进度={civ.bloodline_evolution_progress}%）\n"
            f"凡人王朝：{civ.current_dynasty or '-'} · 执政者：{civ.mortal_ruler or '-'} | 特性={civ.traits}\n"
            f"本族圣物：{[r.relic_id + ':' + r.name for r in state.civ_relics(civ.civ_id)]}\n"
            f"本族及边境行省（GM 系统映射）：\n{_format_map_digest(state, owned_pids + nb_pids)}\n\n"
            f"活跃条约与战事：\n{_format_treaties_digest(state)}\n\n"
            f"活跃世界毁灭者/天灾：\n{_format_calamities_digest(state)}\n\n"
            f"本次降临真随机骰：{dice}（action_d100=内政/演化, war_d100=战争/讨伐, tribulation_d100=破境渡劫, relic_d100=寻宝夺物, evolution_d100=血脉破限）\n\n"
            f"【圣女原声神谕（请 100% 忠实解析其意图与圣眠决定）】\n{raw_speech.strip()}\n\n"
            "【v3.0 物理铁律与史诗裁决清单】\n"
            f"- 破境校验：冲击 Lv.{next_t} 需同时满足 `[圣女可破境:是]` 且 `tribulation_d100({dice.get('tribulation_d100', 0)}) + 圣物加成({relic_bonus}) >= {trib_req}`（若预检标为 `否` 或渡劫骰未达标，严禁强塞 `tier_ops`！）。\n"
            "- 血脉演进：严格对照 `[可升族阶]` 与 `[可破限]` 预检标签；触顶且进度不足时推 `bloodline_progress_delta`！\n"
            f"- 扩张与生态物理铁律：常规降临最多夺取/开拓 `{max_cap_limit or '不限'}` 块行省，必须拓扑相邻或海路/飞行两跳可达，且严守本族 `{perm_summary}` 生态限制（禁陆族占深海、禁非两栖海洋族进内陆、禁低阶步兵攻天空浮岛、禁跨2阶单回合吞首都）；同省奇观上限 4 座且禁换皮重复。\n"
            "- 单人同意权护栏：严禁未经对方圣女同意强签 alliance/vassal/trade_relic_pact/non_aggression/diplomatic_ties（与中立土著除外）；也严禁替未参战联军代结算天灾伤害！\n"
            "- 史诗格调：严禁出现“账师同验/双印齐封/虚报三倍赔付”等小商贩会计套话！\n"
            "- 请务必解析圣女打算圣眠几年（默认 10–40 年）并写入 `slumber_ops`。\n\n"
            "请严格返回单个 JSON 对象：\n"
            "{\n"
            '  "summary": "本次降临结果简报（45-110字）",\n'
            '  "visibility": "public|regional|private",\n'
            '  "province_ops": [],\n'
            '  "civ_ops": [],\n'
            '  "tier_ops": [],\n'
            '  "relic_ops": [],\n'
            '  "diplomacy_ops": [],\n'
            '  "hero_ops": [],\n'
            '  "calamity_ops": [],\n'
            '  "slumber_ops": {"sleep_years": 20, "wake_conditions": ["条件1", "条件2"]},\n'
            '  "astral_messages": [{"to": "other_saintess_id", "content": "密信内容"}],\n'
            '  "conclave_invite": {"targets": ["other_saintess_id"], "topic": "重大霸权/战事/圣物议题"},\n'
            '  "intel_provinces": [],\n'
            '  "private_card_update": "可选更新后的精炼圣女密录",\n'
            '  "memory_note": "本十年记忆摘要（20-60字）",\n'
            '  "drama_score": 6\n'
            "}"
        )

        if gm_client is not None:
            try:
                patch = self._call_gm_json(gm_client, base_prompt, max_tokens=2800, temperature=0.3)
            except SeatPausedError:
                raise
            except Exception:
                used_fallback = True
                self.fallback_count += 1
                patch = self._offline_descent_patch(state, saintess_id, raw_speech, dice)
        else:
            used_fallback = True
            patch = self._offline_descent_patch(state, saintess_id, raw_speech, dice)

        patch, applied, retried = self._apply_patch_with_retry(
            state,
            patch,
            gm_client=(None if used_fallback else gm_client),
            base_prompt=base_prompt,
            acting_sid=saintess_id,
            acting_civ_id=civ.civ_id,
            consented_civs={civ.civ_id},
            enforce_consent=True,
            dice=dice,
            max_captures=max_cap_limit,
        )

        # P1-A: Re-fetch fresh live Saintess & Civ references after potential atomic rollback!
        s = state.saintesses[saintess_id]
        civ = state.civilizations[s.civ_id]

        # Deliver astral messages strictly to recipient private inbox
        delivered_messages: list[dict[str, Any]] = []
        msg_seq = int(state.custom_data.get("_msg_seq", 0))
        raw_amsgs = patch.get("astral_messages")
        if not isinstance(raw_amsgs, list):
            raw_amsgs = []
        for raw_msg in raw_amsgs:
            if not isinstance(raw_msg, dict):
                continue
            target_sid = state.resolve_saintess_id(str(raw_msg.get("to") or raw_msg.get("recipient_id") or ""))
            content = str(raw_msg.get("content") or "").strip()
            if not target_sid or target_sid == saintess_id or not content:
                continue
            target_s = state.saintesses[target_sid]
            if not target_s.is_alive():
                continue
            msg_seq += 1
            msg = AstralMessage(
                msg_id=f"amsg_y{state.year}_{msg_seq}",
                year=state.year,
                sender_id=saintess_id,
                recipient_id=target_sid,
                content=content[:320],
                read=False,
            )
            target_s.add_message(msg)
            delivered_messages.append(msg.to_dict())
        state.custom_data["_msg_seq"] = msg_seq

        # Scouted intel provinces
        raw_intel = patch.get("intel_provinces")
        if not isinstance(raw_intel, list):
            raw_intel = []
        for pid in raw_intel:
            if str(pid) in state.provinces and str(pid) not in s.intel_provinces:
                s.intel_provinces.append(str(pid))

        # Private card & memory updates
        card_upd = str(patch.get("private_card_update") or "").strip()
        if card_upd:
            s.private_card_md = card_upd[:1200]
        mem_note = str(patch.get("memory_note") or patch.get("summary") or "").strip()
        if mem_note:
            s.append_memory(f"[圣历{state.year}年] {mem_note[:160]}")

        # Law 9: Deduct real awake governance/war lifespan cost (-3y normal, -5y crisis) before entering slumber!
        is_crisis_descent = bool(
            state.active_world_enders()
            or state.active_epoch_lords()
            or any(
                r.get("ok") and r.get("status") == "WAR_DECLARED"
                for r in (applied.get("diplomacy_receipts") or [])
            )
            or any(
                r.get("ok") and r.get("status") == "PROVINCE_CAPTURED"
                for r in (applied.get("province_receipts") or [])
            )
            or any(
                r.get("ok") and r.get("status") in ("CALAMITY_DAMAGED", "BOSS_SLAIN")
                for r in (applied.get("calamity_receipts") or [])
            )
        )
        awake_drain_receipt = CivLedger.apply_descent_awake_drain(
            state, saintess_id, is_crisis=is_crisis_descent
        )

        # Slumber scheduling (skip if awake drain exhausted lifespan -> fallen)
        slumber_raw = patch.get("slumber_ops")
        if not isinstance(slumber_raw, dict):
            slumber_raw = {}
        default_sleep = int((state.config.get("physics") or {}).get("default_sleep_years", 20))
        sleep_years = _safe_int(slumber_raw.get("sleep_years"), default_sleep)
        wake_conds = slumber_raw.get("wake_conditions")
        if not isinstance(wake_conds, list):
            wake_conds = None
        if awake_drain_receipt.get("mortal_end"):
            slumber_receipt = {"ok": False, "status": "SAINTESS_MORTAL_END", "saintess_id": saintess_id}
        else:
            slumber_receipt = CivLedger.put_saintess_to_sleep(
                state, saintess_id, sleep_years, wake_conditions=wake_conds
            )

        # Extinction check
        extinctions = CivLedger.check_extinctions(state, last_conquerors=applied["last_conquerors"])
        for ext in extinctions:
            state.public_headlines.append(f"[圣历{state.year}年] {ext['headline']}")

        # Conclave invite parsing
        invite_raw = patch.get("conclave_invite")
        conclave_invite: dict[str, Any] | None = None
        if isinstance(invite_raw, dict):
            raw_targets = invite_raw.get("targets")
            if isinstance(raw_targets, str):
                raw_targets = [raw_targets]
            elif not isinstance(raw_targets, list):
                raw_targets = []
            targets: list[str] = []
            for t_tok in raw_targets:
                tsid = state.resolve_saintess_id(str(t_tok))
                if tsid and tsid != saintess_id and state.saintesses[tsid].is_alive() and tsid not in targets:
                    targets.append(tsid)
            if targets:
                conclave_invite = {
                    "initiator": saintess_id,
                    "targets": targets,
                    "topic": str(invite_raw.get("topic") or "星界圣殿议事").strip(),
                }

        raw_summary = str(
            patch.get("summary") or f"{s.name}降下神谕并规划休眠 {slumber_receipt.get('sleep_years', 20)} 年。"
        ).strip()
        # P1-B + Bug #20: Reconcile narrative summary against hard ledger receipts
        summary, _, _ = self._reconcile_narrative_with_receipts(state, raw_summary, [], applied)
        visibility = str(patch.get("visibility") or "public").strip().lower()
        if visibility not in ("public", "regional", "private"):
            visibility = "public"

        return {
            "summary": summary,
            "visibility": visibility,
            "drama_score": max(1, min(10, _safe_int(patch.get("drama_score", 5), 5))),
            "receipts": applied,
            "awake_drain_receipt": awake_drain_receipt,
            "slumber_receipt": slumber_receipt,
            "delivered_messages": delivered_messages,
            "conclave_invite": conclave_invite,
            "extinctions": extinctions,
            "gm_retried": retried,
            "used_fallback": used_fallback,
        }

    def _offline_descent_patch(
        self,
        state: CivWorldState,
        saintess_id: str,
        raw_speech: str,
        dice: dict[str, int],
    ) -> dict[str, Any]:
        s = state.saintesses[saintess_id]
        civ = state.civilizations[s.civ_id]
        owned = state.civ_provinces(civ.civ_id)

        province_ops: list[dict[str, Any]] = []
        civ_ops: list[dict[str, Any]] = []
        tier_ops: list[dict[str, Any]] = []
        relic_ops: list[dict[str, Any]] = []
        diplomacy_ops: list[dict[str, Any]] = []
        hero_ops: list[dict[str, Any]] = []
        calamity_ops: list[dict[str, Any]] = []
        astral_messages: list[dict[str, Any]] = []
        conclave_invite: dict[str, Any] | None = None
        summary_bits: list[str] = []

        cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
        heg_cid = str(cur_heg.get("civ_id") or "")

        # 1. If World Ender or Epoch Lord or adjacent Regional Calamity active, launch solo strike!
        active_major = state.active_world_enders() + state.active_epoch_lords()
        if active_major:
            boss = active_major[0]
            dmg = int(340 + civ.military_power * 0.65 + s.tier * 120 + dice["war_d100"] * 3)
            calamity_ops.append(
                {"op": "damage", "calamity_id": boss.calamity_id, "civ_id": civ.civ_id, "damage": dmg}
            )
            civ_ops.append(
                {
                    "op": "delta",
                    "civ_id": civ.civ_id,
                    "faith_delta": 150,
                    "military_delta": -45,
                    "bloodline_progress_delta": 10,
                    "reason": f"出征讨伐{boss.name}",
                }
            )
            b_lbl = "纪元灾厄领主" if boss.kind == "epoch_lord" else "世界毁灭者"
            summary_bits.append(f"率领{civ.name}大军出征讨伐{b_lbl}「{boss.name}」")
        else:
            # 2. Controlled single-province expansion obeying Laws 2, 3, 4!
            expanded = False
            for p in owned:
                for nb_id in p.neighbors:
                    nb = state.provinces.get(nb_id)
                    if (
                        nb
                        and not nb.owner_civ_id
                        and CivLedger.check_terrain_physiology(state, civ, nb) is None
                        and CivLedger.is_province_reachable(state, civ.civ_id, nb_id)
                    ):
                        province_ops.append(
                            {
                                "op": "colonize",
                                "province_id": nb_id,
                                "to_civ": civ.civ_id,
                                "reason": f"{s.name}降神谕拓疆{nb.name}",
                            }
                        )
                        summary_bits.append(f"颁布神谕开拓无主之地「{nb.name}」")
                        expanded = True
                        break
                if expanded:
                    break

            # Competitive border war against current Hegemon or conquerable neutral (strictly obeying Laws 2, 3, 4!)
            if not expanded and dice["war_d100"] >= 58:
                for p in owned:
                    for nb_id in p.neighbors:
                        nb = state.provinces.get(nb_id)
                        if (
                            nb
                            and nb.owner_civ_id
                            and nb.owner_civ_id != civ.civ_id
                            and nb.owner_civ_id in state.civilizations
                            and nb.owner_civ_id == heg_cid
                            and not nb.is_capital
                            and CivLedger.check_terrain_physiology(state, civ, nb) is None
                            and CivLedger.is_province_reachable(state, civ.civ_id, nb_id)
                            and civ.military_power >= int(state.civilizations[heg_cid].military_power * 0.65)
                        ):
                            province_ops.append(
                                {
                                    "op": "capture",
                                    "province_id": nb_id,
                                    "to_civ": civ.civ_id,
                                    "reason": f"{civ.name}发动反霸突袭夺取{nb.name}",
                                }
                            )
                            diplomacy_ops.append(
                                {
                                    "op": "declare_war",
                                    "parties": [civ.civ_id, heg_cid],
                                    "terms": f"{civ.name}挑战当世霸主霸权，争夺「{nb.name}」！",
                                    "is_public": True,
                                }
                            )
                            summary_bits.append(f"亮剑挑战当世霸主，挥师夺取「{nb.name}」")
                            expanded = True
                            break
                    if expanded:
                        break

            if not expanded and dice["war_d100"] >= 72:
                for p in owned:
                    for nb_id in p.neighbors:
                        nb = state.provinces.get(nb_id)
                        if (
                            nb
                            and nb.owner_civ_id
                            and nb.owner_civ_id in state.civilizations
                            and not state.civilizations[nb.owner_civ_id].is_player
                            and CivLedger.check_terrain_physiology(state, civ, nb) is None
                            and CivLedger.is_province_reachable(state, civ.civ_id, nb_id)
                        ):
                            nc = state.civilizations[nb.owner_civ_id]
                            # Law 2: skip attacking high-tier defender capital
                            if nb.is_capital and (nc.race_tier - civ.race_tier >= 2) and nc.prosperity_state not in ("decline", "turmoil"):
                                continue
                            req_mil = int(nc.military_power * (1.30 if nb.is_capital else 0.95))
                            if civ.military_power >= req_mil:
                                province_ops.append(
                                    {
                                        "op": "capture",
                                        "province_id": nb_id,
                                        "to_civ": civ.civ_id,
                                        "reason": f"{civ.name}强攻克敌占领{nb.name}",
                                    }
                                )
                                summary_bits.append(f"挥师攻克「{nb.name}」")
                                expanded = True
                                break
                    if expanded:
                        break

            # Boost faith, mana, military, and bloodline progress (wall-hitting civs push harder)
            hitting_wall = civ.race_tier >= civ.bloodline_cap
            near_cap = civ.race_tier >= max(2, civ.bloodline_cap - 1)
            bp_push = (14 if hitting_wall else (6 if near_cap else 3)) + (5 if (hitting_wall and civ.civ_id == "civ_milky_dragon") else 0)
            civ_ops.append(
                {
                    "op": "delta",
                    "civ_id": civ.civ_id,
                    "mana_delta": 100 + dice["action_d100"],
                    "faith_delta": 120 + dice["action_d100"],
                    "military_delta": 75,
                    "bloodline_progress_delta": bp_push,
                    "reason": "圣女亲自主持传道与血脉演化工程",
                }
            )

            # Build a signature distinct wonder occasionally (respects max 4 wonders & P2-B synonym dedup!)
            _WONDER_THEMES = ("观测星台", "万法图书馆", "晶核巨炉", "潮汐灯塔", "星穹英灵碑", "龙焰铸剑场", "圣树灵泉院", "永夜回廊")
            cap_p = state.provinces.get(civ.capital_province)
            if cap_p and len(cap_p.wonders) < 4 and dice["action_d100"] >= 82 and state.year >= 20:
                theme = _WONDER_THEMES[(len(cap_p.wonders) + sum(ord(c) for c in civ.civ_id)) % len(_WONDER_THEMES)]
                w_name = f"{civ.race_name[:2]}{theme}"
                if w_name not in cap_p.wonders and CivLedger.find_synonym_wonder(cap_p.wonders, w_name) is None:
                    province_ops.append(
                        {"op": "add_wonder", "province_id": cap_p.province_id, "wonder": w_name}
                    )
                    summary_bits.append(f"于{cap_p.name}落成奇观「{w_name}」")

            # Claim any unclaimed relic on owned provinces once Law 5 seal condition is satisfied
            owned_pid_set = {p.province_id for p in owned}
            host_t = CivLedger.civ_max_combat_tier(state, civ.civ_id)
            for rel in state.relics.values():
                if not rel.owner_civ_id and rel.province_id in owned_pid_set and rel.is_unlockable(state.year, host_t):
                    relic_ops.append(
                        {
                            "op": "transfer",
                            "relic_id": rel.relic_id,
                            "to_civ": civ.civ_id,
                            "province_id": rel.province_id,
                            "reason": f"破封收归圣物「{rel.name}」",
                        }
                    )
                    summary_bits.append(f"破封收归圣物「{rel.name}」")
                    break

        # 3. Bloodline Evolution or Race Maturation Step-Up (P1-D smooth costs + Bug #23 divine gate!)
        eff_ceiling = civ.effective_race_ceiling(state.year)
        next_rt_desc = int(civ.race_tier) + 1
        can_rt_up_desc = civ.race_tier < eff_ceiling and (next_rt_desc <= 8 or int(s.tier) >= next_rt_desc)
        if can_rt_up_desc:
            civ_ops.append({"op": "race_tier_up", "civ_id": civ.civ_id, "delta": 1})
            summary_bits.append(f"引领全族族阶晋升 Lv.{next_rt_desc}")
        elif civ.race_tier >= civ.bloodline_cap or (civ.race_tier == 8 and civ.bloodline_cap == 9):
            bp_delta_est = 14 + (5 if civ.civ_id == "civ_milky_dragon" else 0)
            proj_prog = min(100, civ.bloodline_evolution_progress + bp_delta_est)
            proj_mana = civ.mana_crystals + 100 + dice["action_d100"]
            proj_faith = civ.faith + 120 + dice["action_d100"]
            mana_req_be, faith_req_be, _ = _bloodline_evo_requirements(state, civ.bloodline_cap)
            if (
                civ.bloodline_cap < 10
                and proj_prog >= 85
                and proj_mana >= mana_req_be
                and proj_faith >= faith_req_be
            ):
                trait_label = (
                    f"渊鲸两栖化形·圣启{civ.bloodline_cap + 1}阶"
                    if (civ.civ_id == "civ_mermaid" and not CivLedger.has_inland_access(civ))
                    else f"{(civ.bloodline_path or civ.race_name)[:5]}·圣启{civ.bloodline_cap + 1}阶"
                )
                civ_ops.append(
                    {
                        "op": "evolve_bloodline",
                        "civ_id": civ.civ_id,
                        "new_trait": trait_label,
                        "reason": f"圣女亲自主持血脉破限大典(骰{dice.get('evolution_d100', 60)})",
                    }
                )
                summary_bits.append(f"主持全族血脉破限大典冲击 Cap.{civ.bloodline_cap + 1}")

        # 4. Attempt tier ascension ONLY when v3 bloodline ceiling, cooldown, cost & tribulation dice ALL pass!
        if s.tier < 10 and state.year > 0:
            next_t = s.tier + 1
            max_s_tier = min(10, min(int(civ.bloodline_cap) + 1, eff_ceiling + 2))
            cd_req = _tier_cooldown(state, next_t)
            cd_ok = (s.last_ascension_year < 0) or ((state.year - s.last_ascension_year) >= cd_req)
            faith_req = _tier_faith_cost(state, next_t)
            mana_req = _tier_mana_cost(state, next_t)
            proj_faith_t = civ.faith + 120 + dice["action_d100"]
            proj_mana_t = civ.mana_crystals + 100 + dice["action_d100"]
            held_relics = [r for r in state.civ_relics(civ.civ_id) if not (r.is_divinity_shard and r.sealed)]
            relic_bonus = min(15, len(held_relics) * 5)
            trib_req = _tier_tribulation_threshold(state, next_t)
            trib_ok = (dice["tribulation_d100"] + relic_bonus) >= trib_req

            can_try = (
                next_t <= max_s_tier
                and cd_ok
                and proj_faith_t >= faith_req
                and proj_mana_t >= mana_req
                and trib_ok
            )
            if next_t == 9:
                can_try = can_try and civ.bloodline_cap >= 8 and civ.race_tier >= 7 and len(held_relics) >= 1 and proj_faith_t >= 900
            elif next_t == 10:
                can_try = can_try and s.tier == 9 and civ.bloodline_cap >= 9 and civ.race_tier >= 8 and len(held_relics) >= 2 and proj_faith_t >= 1500

            if can_try:
                tier_ops.append(
                    {"saintess_id": saintess_id, "delta": 1, "reason": f"渡劫骰{dice['tribulation_d100']}+{relic_bonus}>={trib_req}破境成功"}
                )
                summary_bits.append(f"渡劫破境晋升至 Lv.{next_t}")

        # 5. Send strategic astral message & invite conclave only on high-stakes anti-hegemon/relic/war inflection!
        others = [
            oid
            for oid, os in sorted(state.saintesses.items())
            if oid != saintess_id and os.is_alive()
        ]
        if others:
            target = others[(state.year // 10 + len(s.memories)) % len(others)]
            if heg_cid and heg_cid != civ.civ_id and heg_cid in state.civilizations:
                heg_name = state.civilizations[heg_cid].name
                msg_txt = f"圣历{state.year}年，{s.name}传谕：{heg_name}势大已成心腹之患，愿联手反霸分疆、共争圣物！"
                topic_txt = f"合纵制衡当世霸主{heg_name}与核心圣物归属"
            else:
                msg_txt = f"圣历{state.year}年，{s.name}传谕：大陆霸权未定，愿就疆土与神格碎片归属展开博弈！"
                topic_txt = "大陆霸权划分与圣物归属摊牌"
            astral_messages.append({"to": target, "content": msg_txt})
            if dice["action_d100"] >= 66:
                conclave_invite = {"targets": [target], "topic": topic_txt}

        # 6. Parse sleep duration hint from speech or default 20y
        m_sleep = re.search(r"(\d{1,2})\s*年", raw_speech)
        sleep_y = int(m_sleep.group(1)) if m_sleep else 20
        sleep_y = max(10, min(40, int(round(sleep_y / 10.0) * 10)))

        if not summary_bits:
            summary_bits.append(f"降下神谕稳固{civ.name}国本并推进血脉演化")

        return {
            "summary": f"{s.name}（{civ.race_name}）" + "，".join(summary_bits) + f"，随后圣眠 {sleep_y} 年。",
            "visibility": "public",
            "province_ops": province_ops,
            "civ_ops": civ_ops,
            "tier_ops": tier_ops,
            "relic_ops": relic_ops,
            "diplomacy_ops": diplomacy_ops,
            "hero_ops": hero_ops,
            "calamity_ops": calamity_ops,
            "slumber_ops": {
                "sleep_years": sleep_y,
                "wake_conditions": list(s.wake_conditions or ["首都遇袭", "圣物现世"]),
            },
            "astral_messages": astral_messages,
            "conclave_invite": conclave_invite,
            "intel_provinces": [],
            "memory_note": f"{'、'.join(summary_bits)}，圣眠{sleep_y}年。",
            "drama_score": 8 if tier_ops or calamity_ops else 6,
        }

    # ------------------------------------------------------------------
    # 3. Astral Conclave Resolution (Face-to-Face Bilateral/Multilateral Summit)
    # ------------------------------------------------------------------
    def resolve_astral_conclave(
        self,
        state: CivWorldState,
        participants: list[str],
        transcript: list[dict[str, Any]],
        dice: dict[str, int],
        gm_client: Any = None,
        *,
        topic: str = "星界圣殿议会",
    ) -> dict[str, Any]:
        used_fallback = False
        consented_civs = {
            state.saintesses[sid].civ_id
            for sid in participants
            if sid in state.saintesses and state.saintesses[sid].is_alive()
        }
        # P0-1: Explicit canonical civ_id mapping for every attending Saintess!
        p_desc_lines = [
            f"- {sid}（{state.saintesses[sid].name}/{state.saintesses[sid].nickname} | civ_id=`{state.saintesses[sid].civ_id}` | {state.civilizations[state.saintesses[sid].civ_id].name}·{state.civilizations[state.saintesses[sid].civ_id].race_name}）"
            for sid in participants
            if sid in state.saintesses and state.saintesses[sid].civ_id in state.civilizations
        ]
        p_desc = "\n".join(p_desc_lines)
        t_lines = "\n".join(
            f"{i}. {entry.get('speaker_name') or entry.get('actor_id')}：{entry.get('text', '')}"
            for i, entry in enumerate(transcript, start=1)
        )

        base_prompt = (
            f"当前时间：圣历 {state.year} 年 | 议会主题：{topic}\n"
            f"【本场与会圣女与精确 civ_id 映射表】\n{p_desc}\n"
            f"【签约方 civ_id 铁律红线】本场议会仅允许在以下精确 civ_id 之间签署条约、转移圣物或宣战：`{sorted(consented_civs)}`！"
            "严禁写入任何未参会文明的 civ_id，否则将被硬台账立刻驳回！\n"
            f"议会交锋骰：{dice}\n\n"
            f"【活跃世界毁灭者/天灾】\n{_format_calamities_digest(state)}\n\n"
            f"【现存条约与战事】\n{_format_treaties_digest(state)}\n\n"
            f"【星界圣殿完整交锋实录】\n{t_lines}\n\n"
            "请根据双方/多方当面达成的真实共识或翻脸决裂结果，一次性统一结算外交条约（建交/结盟/互不侵犯/圣物交易/附庸/当场宣战）、"
            "圣物易主或联军讨伐世界毁灭者的伤害（联军合击请务必在 calamity_ops 中填写 `contributors_split` 按出兵贡献精确拆分给参战各 civ_id）！\n"
            "【史诗格调要求】条约条款请大气冷峻（聚焦反霸同盟、疆土划界、圣物归属、宣战清算），严禁“账师同验/双印齐封/虚报三倍赔付”等小商贩会计套话！\n"
            "严格返回单个 JSON 对象：\n"
            "{\n"
            '  "summary": "星界议会结局总结（50-120字）",\n'
            '  "diplomacy_ops": [],\n'
            '  "relic_ops": [],\n'
            '  "province_ops": [],\n'
            '  "civ_ops": [],\n'
            '  "calamity_ops": [],\n'
            '  "memory_updates": {"sid": "该圣女的议会记忆"},\n'
            '  "drama_score": 7\n'
            "}"
        )

        if gm_client is not None:
            try:
                patch = self._call_gm_json(gm_client, base_prompt, max_tokens=2400, temperature=0.3)
            except SeatPausedError:
                raise
            except Exception:
                used_fallback = True
                self.fallback_count += 1
                patch = self._offline_conclave_patch(state, participants, dice, topic=topic)
        else:
            used_fallback = True
            patch = self._offline_conclave_patch(state, participants, dice, topic=topic)

        patch, applied, retried = self._apply_patch_with_retry(
            state,
            patch,
            gm_client=(None if used_fallback else gm_client),
            base_prompt=base_prompt,
            consented_civs=consented_civs,
            enforce_consent=True,
            dice=dice,
        )

        mem_map = patch.get("memory_updates")
        if isinstance(mem_map, dict):
            for raw_sid, note in mem_map.items():
                sid = state.resolve_saintess_id(str(raw_sid))
                if sid and str(note or "").strip():
                    state.saintesses[sid].append_memory(f"[圣历{state.year}年议会] {str(note).strip()[:160]}")

        extinctions = CivLedger.check_extinctions(state, last_conquerors=applied["last_conquerors"])
        raw_summary = str(patch.get("summary") or f"圣历 {state.year} 年星界议会落幕。").strip()
        summary, _, _ = self._reconcile_narrative_with_receipts(state, raw_summary, [], applied)

        # Fog-of-War safeguard: if a conclave forged any secret treaty (is_public=False),
        # keep the detailed summary & transcript strictly visible to participants ONLY!
        has_secret_treaty = any(
            r.get("ok") and r.get("is_public") is False
            for r in (applied.get("diplomacy_receipts") or [])
        )
        if has_secret_treaty:
            p_names = "与".join(
                state.civilizations[state.saintesses[p].civ_id].name
                for p in participants
                if p in state.saintesses
            )
            public_summary = f"{p_names}在星界圣殿举行了一场闭门密谈，对外秘而不宣。"
            conclave_visibility = "private"
        else:
            public_summary = summary
            conclave_visibility = "public"

        state.public_headlines.append(f"[圣历{state.year}年] {public_summary}")
        if len(state.public_headlines) > 60:
            state.public_headlines = state.public_headlines[-60:]

        return {
            "summary": summary,
            "public_summary": public_summary,
            "visibility": conclave_visibility,
            "drama_score": max(1, min(10, _safe_int(patch.get("drama_score", 7), 7))),
            "receipts": applied,
            "extinctions": extinctions,
            "gm_retried": retried,
            "used_fallback": used_fallback,
        }

    def _offline_conclave_patch(
        self,
        state: CivWorldState,
        participants: list[str],
        dice: dict[str, int],
        *,
        topic: str,
    ) -> dict[str, Any]:
        civ_ids = [
            state.saintesses[sid].civ_id
            for sid in participants
            if sid in state.saintesses
            and state.saintesses[sid].is_alive()
            and state.civilizations[state.saintesses[sid].civ_id].status != "extinct"
        ]
        dip_ops: list[dict[str, Any]] = []
        cal_ops: list[dict[str, Any]] = []
        mem_upd: dict[str, str] = {}

        active_wes = state.active_world_enders() + state.active_epoch_lords()
        if active_wes and len(civ_ids) >= 2:
            boss = active_wes[0]
            split: dict[str, int] = {}
            for cid in civ_ids:
                c = state.civilizations[cid]
                split[cid] = int(380 + c.military_power * 0.55)
            total_dmg = sum(split.values())
            cal_ops.append(
                {
                    "op": "damage",
                    "calamity_id": boss.calamity_id,
                    "damage": total_dmg,
                    "contributors_split": split,
                }
            )
            dip_ops.append(
                {
                    "op": "sign",
                    "kind": "alliance",
                    "parties": civ_ids[:2],
                    "terms": f"讨伐{boss.name}星界联军盟约",
                    "duration_years": 30,
                    "is_public": True,
                }
            )
            summary = f"诸圣女在星界圣殿紧急结成联军，协同重创「{boss.name}」共造成 {total_dmg} 点联军伤害！"
        elif len(civ_ids) >= 2:
            d = int(dice.get("diplomacy_d100", 50))
            c0 = state.civilizations[civ_ids[0]]
            c1 = state.civilizations[civ_ids[1]]
            if d >= 56:
                kind = "alliance" if d >= 74 else "non_aggression"
                dip_ops.append(
                    {
                        "op": "sign",
                        "kind": kind,
                        "parties": [civ_ids[0], civ_ids[1]],
                        "terms": f"圣历{state.year}年{c0.name}与{c1.name}围绕「{topic}」缔结{kind}霸权协定",
                        "duration_years": 30,
                        "is_public": (d >= 64),
                    }
                )
                summary = f"{c0.name}与{c1.name}在星界议会达成「{kind}」霸权协定，合力博弈大陆格局。"
            else:
                dip_ops.append(
                    {
                        "op": "declare_war",
                        "kind": "war",
                        "parties": [civ_ids[0], civ_ids[1]],
                        "terms": f"星界议会霸权谈判彻底破裂，{c0.name}向{c1.name}正式宣战！",
                        "is_public": True,
                    }
                )
                summary = f"{c0.name}与{c1.name}在星界议会寸步不让、当场掀桌宣战！"
        else:
            summary = f"圣历 {state.year} 年星界议会无果而终。"

        for sid in participants:
            mem_upd[sid] = summary

        return {
            "summary": summary,
            "diplomacy_ops": dip_ops,
            "relic_ops": [],
            "province_ops": [],
            "civ_ops": [],
            "calamity_ops": cal_ops,
            "memory_updates": mem_upd,
            "drama_score": 8 if active_wes else 7,
        }

    # ------------------------------------------------------------------
    # 4. Decade Chronicle Narrator (85-145 char pure fantasy epic, zero slip-ups)
    # ------------------------------------------------------------------
    def narrate_decade_chronicle(
        self,
        state: CivWorldState,
        decade_summary: str,
        narrator_client: Any = None,
        *,
        woke_saintesses: list[str] | None = None,
    ) -> str:
        if narrator_client is not None:
            self.narrator_calls += 1
            # P1-5: Inject canonical naming directory & exact waking Saintess roster!
            roster_lines = []
            for sid, s in sorted(state.saintesses.items()):
                c = state.civilizations.get(s.civ_id)
                cname = f"{c.name}/{c.race_name}" if c else s.civ_id
                roster_lines.append(f"{s.name}（{s.nickname}·{cname}）")
            if woke_saintesses:
                woke_names = "、".join(
                    f"{state.saintesses[sid].name}（{state.civilizations[state.saintesses[sid].civ_id].race_name}）"
                    for sid in woke_saintesses
                    if sid in state.saintesses and state.saintesses[sid].civ_id in state.civilizations
                )
            else:
                woke_names = "本十年无圣女苏醒（由各族凡人王朝与英雄自主演进）"

            cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
            heg_txt = (
                f"{cur_heg.get('civ_name')}（{cur_heg.get('saintess_name')}）"
                if isinstance(cur_heg, dict) and cur_heg.get("civ_name")
                else "群雄并起、尚未定尊"
            )
            tier_facts = " | ".join(
                f"{s.name}=Lv.{s.tier}({s.state})"
                for _, s in sorted(state.saintesses.items())
            )
            user_prompt = (
                f"当前年份：圣历 {state.year} 年（总推演目标 {state.max_years} 年）。\n"
                f"当世大陆霸主（台账终审）：{heg_txt}\n"
                f"九圣女当前台账实阶：{tier_facts}\n"
                f"本十年实际苏醒圣女名单：{woke_names}\n"
                f"九圣女统一称呼表：{' | '.join(roster_lines)}\n"
                f"本十年关键史实：\n{decade_summary}\n\n"
                "请严格以【当世大陆霸主】与【九圣女当前台账实阶】为准（严禁夸大圣女阶位或写错霸主），"
                "用 85–145 字纯粹西幻史诗毒舌口播总结这十年的文明兴衰、血脉破限与霸权更迭（严禁括号舞台动作、严禁现代词 AI/模型/系统）。"
            )
            kwargs: dict[str, Any] = {
                "model": self.narrator_model,
                "system_prompt": NARRATOR_SYSTEM_PROMPT,
                "user_prompt": user_prompt,
                "max_tokens": 360,
                "temperature": 0.85,
                "retries": 2,
                "timeout": 90,
                "actor_id": "narrator",
            }
            if self.narrator_effort:
                kwargs["effort"] = self.narrator_effort
            try:
                raw = narrator_client.call_text(**kwargs)
                cleaned = _clean_narration(raw)
                if cleaned:
                    cleaned, _, _ = self._reconcile_narrative_with_receipts(state, cleaned, [], {})
                    return cleaned
            except Exception:
                pass

        # Deterministic offline narration
        cur_heg = (state.custom_data or {}).get("_current_hegemon") or {}
        if isinstance(cur_heg, dict) and cur_heg.get("civ_name"):
            leader_txt = f"眼下{cur_heg['civ_name']}（{cur_heg.get('saintess_name', '')}）执掌大陆霸权"
        else:
            top_s = sorted(
                state.saintesses.values(),
                key=lambda x: (-x.tier, -len(state.civ_provinces(x.civ_id)), x.saintess_id),
            )
            leader = top_s[0] if top_s else None
            leader_txt = f"眼下{leader.name}以 Lv.{leader.tier} 暂领风骚" if leader else "诸族仍群雄逐鹿"
        active_wes = state.active_world_enders()
        boss_txt = f"，更要命的是世界毁灭者「{active_wes[0].name}」正悬在艾瑟尔头顶" if active_wes else ""
        base = _clean_narration(decade_summary)[:75]
        return f"圣历 {state.year} 年风起艾瑟尔！{base}。{leader_txt}{boss_txt}，且看下一个十年谁破血脉枷锁登顶霸主、谁又盛极而衰！"
