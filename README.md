# 《星骸纪元：九圣女文明史》| Aether Chronicles Engine

> **多 AI 西幻千年文明演化沙盘引擎（v3.3）**  
> Multi-AI High-Fantasy Civilization Evolution Engine — **AI-Native Freeform RP × MVU Hard Ledger × 13 Worldview Physics Laws × Dual Fog of War × Time-Travel Rollback × Offline Interactive Atlas**

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776ab.svg)](https://www.python.org/)
[![Dependencies: PyYAML only](https://img.shields.io/badge/dependencies-PyYAML%20only-10b981.svg)](requirements.txt)
[![License: MIT](https://img.shields.io/badge/license-MIT-f59e0b.svg)](LICENSE)

---

## ✨ 这是什么？ / What Is This?

**Aether Chronicles（《星骸纪元：九圣女文明史》引擎）** 是一套专为**多模型长周期文明演进推演**打造的开源沙盘引擎：

- **9 位 AI 文明圣女** 分别由不同大模型（或不同 CLI / API 通道）独立扮演，各自统御一个先天血脉上限（3–8 阶）与自然成熟周期（80–450 年）迥异的奇幻种族；
- **10 大中立土著古族** 同步跨越千年自然成长与演化，与玩家文明争夺 **44 块海陆行省**、**11 件先天圣物** 与 **3 枚太古封印的 9 阶创世神格碎片**；
- **AI 100% 纯自然语言自由发挥**（下达神谕、星界密信密谋、面对面星界议会圆桌对喷、掀桌宣战、破境渡劫、血脉破限），**Python MVU 硬台账引擎** 在后台以 **13 条不可违背的世界观物理铁律** 原子裁决、自动纠偏并杜绝数值幻觉；
- 每次推演自动输出**零外链离线交互式手绘历史地图册 `atlas.html`**、完整 Markdown 编年史 `chronicle_report.md`、全量 JSONL 事件流与逐十年可回滚快照！

> 本仓库仅开源**纯引擎源码、世界书设定、手绘地形底图与 51 项自动化测试套件**，不包含任何具体实弹对局数据。

---

## 🏛️ 核心特性 / Key Features

- **零固定动作菜单（AI-Native 酒馆架构）**：圣女角色只需以第一人称自然语言发言，无需填写任何 JSON；由世界主宰（WorldMaster）结合真随机气运/战骰/渡劫骰解析意图，再交由确定性 `CivLedger` 原子落地（遇违规自动原子回滚并触发 GM 自纠重试）。
- **十三条世界观物理铁律（MVU Hard Laws）**：从底层杜绝“圣历 100 年刷出 9 阶灭世 Boss”“步兵徒步攻占天空浮岛”“陆地族迁都海底”“飞地瞬移扩张”“1 阶部落白嫖 9 阶神器”“人口失控暴涨”“已灭绝角色诈尸”等经典 LLM 推演崩坏问题。
- **双重战争迷雾与零泄露审计**：每座圣女在降临前仅能看到本族视野、情报网与私密星界收件箱，内置 `audit_fog()` 逐回合自动校验私密条约与第三方密信泄露（`leaks == 0`）。
- **无损断点续跑 + 时光回滚 + 平行宇宙分叉**：
  - 任意 API/CLI 遇限流或故障时立即**零降级原子封存**（`PAUSED_SEALED`），修好后一条 `--resume` 接力续跑；
  - 支持 `--list-snapshots`、`--rollback-year <Y>` 原地回档（自动备份旧时间线尾部），以及 `--fork-to <branch_id> --seed <S>` 零破坏分叉平行历史线！
- **多通道混合编排（零外部 HTTP 依赖）**：
  - 内置通用标准库 HTTP/SSE 客户端，同时兼容 **OpenAI `/v1/chat/completions`**（OpenAI / OpenRouter / DeepSeek / SiliconFlow / Ollama / vLLM）与 **Anthropic `/v1/messages`**；
  - 支持接入本地 **Agent CLI**（`claude`、`codex`、`agy`、`kimi`、`qodercn`、`custom_cmd`）及可选的桌面端 CDP 驱动（`doubao_work`）。
- **离线零外链交互式手绘史诗图谱（`atlas.html`）**：内嵌手绘奇幻地形底图、Sutherland-Hodgman 裁剪 Voronoi 疆域、平滑缩放漫游、42+ 帧时间轴回放、当世霸主徽章、五标签文明演化志（血脉双轨进度条/特质链/圣物/英雄谱/涅槃与护火徽章）。
- **极简依赖**：核心引擎仅需 **Python 3.11+ 与 `PyYAML`**，附带 **51 项单元/不变量/回归测试** + **500 轮对抗混沌 Fuzz + 千年五期接力压测**。

---

## 🗺️ 架构一览 / Architecture

```mermaid
flowchart LR
    WB["world_bible_aether.yaml<br/>9 Saintesses · 10 Neutrals · 44 Provinces · 14 Relics"] --> RUN["CivRunner<br/>Decade Loop / Resume / Rollback & Fork"]
    RUN --> FOG["Fog of War & Inbox<br/>audit_fog() leaks == 0"]
    FOG --> DRV["Participant Drivers<br/>OpenAI / Anthropic / Agent CLI / Offline Mock"]
    DRV -- "100% Natural Language Speech" --> WM["WorldMaster (GM)<br/>Dice + Intent Parsing + Hallucination Guard"]
    WM -- "MVU Patch + 1-Round Atomic Retry" --> LED["CivLedger (Hard Ledger)<br/>13 Physics Laws & 15+1 Global Invariants"]
    LED --> SNAP["Atomic Snapshots & Events<br/>snapshots/year_XXX.json · events.jsonl"]
    SNAP --> EXP["Exporters<br/>atlas.html · chronicle_report.md · health_check.json"]
```

---

## 🚀 快速开始 / Quick Start

### 1. 安装依赖（仅需 PyYAML）

```bash
git clone https://github.com/chisado233/aether-chronicles.git
cd aether-chronicles
pip install -r requirements.txt
```

### 2. 零成本离线冒烟体验（无需任何 API Key，10 秒跑完 200 年并生成交互图谱！）

```bash
python run_chronicle.py --offline-mock --years 200 --seed 2026 --run-id demo_200y
```

运行完成后直接用浏览器打开 `runs/demo_200y/atlas.html` 即可全屏回放 200 年艾瑟尔大陆版图演变，同时可在 `runs/demo_200y/chronicle_report.md` 阅读完整编年史战报！

### 3. 接入真实大模型实弹推演

#### 方式 A：单模型一键快速体验（兼容 OpenAI / DeepSeek / OpenRouter / Ollama / Anthropic）

```bash
# OpenAI / OpenRouter / DeepSeek 等兼容 /v1/chat/completions 接口
export AETHER_API_KEY="sk-your-key"
python run_chronicle.py \
  --profile openai_compatible \
  --endpoint "https://api.deepseek.com/v1/chat/completions" \
  --model "deepseek-chat" \
  --years 200 --seed 2026 --run-id live_ep1_200y

# 或 Anthropic /v1/messages 接口
export ANTHROPIC_API_KEY="sk-ant-your-key"
python run_chronicle.py \
  --profile anthropic_compatible \
  --model "claude-sonnet-4-20250514" \
  --years 200 --seed 2026 --run-id live_claude_200y
```

> Windows PowerShell 下用 `$env:AETHER_API_KEY = "sk-your-key"` 替代 `export`。

#### 方式 B：9 大不同模型异构全明星混战

在 [`world_bible_aether.yaml`](world_bible_aether.yaml) 的 `participants.profiles` 中为 9 个席位（`doubao`、`qwen`、`gemini`、`deepseek`、`glm`、`kimi`、`grok`、`claude`、`sol`）分别配置不同的 `mode`（`llm_api` / `agent_cli` / `doubao_work`）与模型名，然后指定 `--profile <your_profile>` 启动即可。

---

## ⏳ 千年五期接力、时光回滚与平行世界分叉

引擎原生为 **1,000 年（5 期 × 200 年）** 连续剧设计，所有整十年节点均自动原子落盘：

```bash
# 1. 无损续跑下一期（例如从第 1 期 200 年无缝接力至第 2 期 400 年）
python run_chronicle.py --resume runs/live_ep1_200y --years 400

# 2. 查看某个存档的所有可回滚历史快照
python run_chronicle.py --list-snapshots runs/live_ep1_200y

# 3. 平行宇宙分叉（100% 保留原存档完好！从圣历 100 年换新种子另开支线）
python run_chronicle.py \
  --resume runs/live_ep1_200y \
  --rollback-year 100 \
  --fork-to live_ep1_alt_branch \
  --seed 9999 \
  --years 200

# 4. 原地时光回滚（自动将截断的旧时间线备份至 rollback_backups/）
python run_chronicle.py --resume runs/live_ep1_200y --rollback-year 120 --years 200

# 5. 仅回滚并重绘该年份的 atlas.html（零模型调用）
python run_chronicle.py --resume runs/live_ep1_200y --rollback-year 120 --rollback-only
```

---

## ⚖️ 十三条世界观物理铁律一览

完整设计细则请参阅 [`docs/WORLD_DESIGN.md`](docs/WORLD_DESIGN.md)：

| # | 物理铁律 | 核心约束 |
|:-:|---|---|
| **Law 1** | 天灾阶位动态锚定 | 按大陆在世最高阶位与年份分层解禁（前期仅 Lv.3–5 区域天灾，中后期依次解锁 Lv.6–7 纪元领主、Lv.8–9 世界毁灭者与 Lv.10 虚空星神） |
| **Law 2** | 跨阶战斗代差压制 | 高阶 Boss 与高阶文明首都具备跨阶物理减伤、反噬与攻坚军力门槛 |
| **Law 3** | 三大生态生理硬锁 | 陆族禁占深海/礁石；未演化「两栖化形」的海洋族禁入内陆；非飞行且不足 4 阶步兵禁攻天空浮岛 |
| **Law 4** | 疆域拓扑可达校验 | 扩张必须直接邻接、海路登陆或飞行两跳可达，彻底禁绝飞地瞬移 |
| **Law 5** | 伴生圣物成长 & 神格封印 | 伴生圣物随宿主阶位显现；3 枚 9 阶创世神格碎片在圣历 200 年或 5 阶前处于太古封印态 |
| **Law 6** | 中立古族千年同步演化 | 10 大土著古族从 Lv.1–3 起步，随成熟曲线同步成长、扩张与对抗玩家 |
| **Law 7** | 凡人英雄阶位与种族寿元 | 英雄阶位严格不超过族阶（圣女临终火种传承除外），按物种自然寿元生老病死 |
| **Law 8** | 圣女血脉反哺共鸣 | 圣女阶位永不弱于本族族阶（`tier >= race_tier`，凡俗巅峰封顶 Lv.8，9/10 阶须渡神劫） |
| **Law 9** | 圣眠 1:15 寿元博弈 | 初始 150 年寿元；常规降临耗 3 年、大战耗 5 年、圣钟强唤额外反噬 3 年，圣眠流速降为 1/15 |
| **Law 10** | 霸权 12% 卫冕带 & 帝国过载 | 挑战大陆霸主须超出 12% 霸权分或令旧霸陷入动荡，防止乒乓球横跳与一家独大 |
| **Law 11** | 物种生育率跨 op 累计封顶 | 单十年每省累计人口增幅严守物种上限（人族 ≤22%、龙族/天使 ≤6% 等） |
| **Law 12** | 护国圣钟自动硬触发 | 沉睡圣女一旦失都或领土跌至 1 省，引擎 100% 自动敲响护国圣钟强唤其应战 |
| **Law 13** | 末省决死壁垒 & 五十载残党涅槃 | 末省灭国须 ≥1.25× 军力或战骰 ≥60；圣女亡国 50 年后在残党中起义复国（保留血脉上限 + 20 年护火期，千年最多涅槃 2 次） |

---

## 📁 项目结构 / Project Structure

```text
aether-chronicles/
├── run_chronicle.py               # CLI 主入口（推演 / 续跑 / 回滚 / 分叉 / 离线冒烟）
├── world_bible_aether.yaml        # 完整世界书（9 圣女 / 10 土著 / 44 省拓扑 / 14 圣物 / 路由档位）
├── assets/
│   └── aether_terrain_map.webp    # 手绘艾瑟尔大陆地形底图（内嵌进离线 atlas.html）
├── civ_engine/
│   ├── models.py                  # 核心数据模型（行省 / 文明 / 圣女 / 英雄 / 圣物 / 条约 / 天灾 / 事件）
│   ├── ledger.py                  # MVU 确定性硬台账与十三条物理铁律裁判引擎
│   ├── world_master.py            # WorldMaster 裁决提示词、原子重试、台账叙事防幻觉守卫与编年史官
│   ├── fog.py                     # 双重战争迷雾构建与零泄露审计器
│   ├── runner.py                  # 十年主循环、星界议会调度、无损封存、时光回滚与分叉引擎
│   ├── atlas_exporter.py          # 零外链离线交互式历史地图册 (atlas.html) 生成器
│   └── reporter.py                # 诸神榜、健康度审计 (health_check.json) 与编年史战报导出
├── participants/
│   ├── base.py                    # ParticipantDriver 协议与零降级 SeatPausedError
│   ├── llm_api.py                 # 标准库通用 OpenAI + Anthropic HTTP/SSE 客户端与 LLMAPIDriver
│   ├── agent_cli.py               # 本地 Agent CLI 沙箱驱动（codex / claude / agy / kimi / custom_cmd）
│   ├── doubao_work.py             # 可选：豆包工作桌面端后台 CDP 驱动
│   ├── doubao_work_bridge.mjs     # 可选：Playwright CDP 桥接脚本
│   └── factory.py                 # 多档位混合驱动工厂
├── docs/
│   └── WORLD_DESIGN.md            # 世界观与十三条物理铁律详细设计文档
└── tests/
    ├── test_civ_engine.py         # 51 项核心机制、规则铁律、回滚分叉与安全扫描回归测试
    └── stress_sim_v31.py          # 15+1 全局不变量校验器、500 轮对抗混沌 Fuzzer 与千年接力压测
```

---

## 🧪 运行测试 / Running Tests

```bash
# 运行全部 51 项测试（包含对抗混沌 Fuzzer、5 种子矩阵与 1,000 年五期接力压测，约 3 分钟）
python -m unittest discover -s tests -v

# 快速运行全部 48 项单元与 E2E 测试（约 25 秒）
python -m unittest tests.test_civ_engine.TestAetherCivEngine.test_08_offline_mock_100y_cli_and_atlas_validation \
  tests.test_civ_engine.TestAetherCivEngine.test_10_dual_profiles_build_drivers_and_static_redlines \
  tests.test_civ_engine.TestAetherCivEngine.test_50_remnant_rebirth_max_two_sanctuary_and_last_province_bastion \
  tests.test_civ_engine.TestAetherCivEngine.test_51_oss_openai_and_anthropic_api_formats_and_profiles -v
```

---

## 🎨 自定义你的世界观 / Customizing Your Own World

引擎与具体世界观高度解耦——你只需复制并修改 [`world_bible_aether.yaml`](world_bible_aether.yaml)，即可用 `--config my_world.yaml` 跑出完全不同题材的文明演化史（如科幻星海帝国、修仙宗门争霸、三国群雄割据等）！

## 📄 License

本项目采用 [MIT License](LICENSE) 开源。欢迎 Star、Fork、二创世界书与提交 PR！
