# Folklore Novel Pipeline

**面向古代惊悚悬疑、真民俗志怪与中式规则怪谈的短篇创作 Agent Skill + 零依赖 Gemini API 生产管线 + 小说专属去 AI 味质检工具。**

- **纯 Python 3.9+ 标准库零依赖**：Windows / macOS / Linux 无需 `pip install`，克隆即可运行；
- **全 Agent 兼容**：原生遵循开放 Agent Skills 规范（`SKILL.md`），开箱支持 **Antigravity、Codex CLI、Claude Code、Cursor**，并附带面向 **豆包 / Kimi / 网页版聊天端**的免代码单文件 Prompt；
- **MIT 协议**：自由商用、二开、集成，无非商业授权限制。

---

## 为什么做这个项目？（为什么通用“去 AI 味”工具管不住小说）

市面上多数去 AI 味脚本和提示词基于**商业评论 / 非虚构议论文**标定，直接拿来写古代志怪小说会踩三个坑：
1. **体裁错位**：小说让人出戏的不是“核心是：”“对于……来说”，而是**感官微表情套话**（空气仿佛凝固、嘴角勾起一抹弧度、眼底闪过一丝光芒）、**廉价鬼怪词**（青面獠牙、黑雾缭绕、阴风阵阵）、**现代规则说明书套古装皮**（“规则一：违者后果自负”）、**时代穿帮词**（明代写“零下/小时/公里”）和**章尾鸡汤升华**。
2. **误伤正常叙事**：通用脚本不区分**人物对白**与**叙述旁白**，容易把台词里的停顿破折号、口语感叹号和线性叙事误判成 AI 味。
3. **盲目润色返祖**：只靠后处理让模型“润色一遍”，极易把顺畅的句子拆碎或重新写满翻译腔。

本项目的核心原则是：**80% 的质量靠上游细纲与民俗规则锁死，20% 靠下游“定量检测 + 语义四查 + 最小改动定点手术”清洗。**

---

## 四阶段生产架构

```text
story.json (选题卡)
   │
   ▼  [Stage 1: outline]
01_outline.md  ◀── ★ 人工把关门：确认民俗规则真伪对照表 & 物理伏笔闭环
   │
   ▼  [Stage 2: draft]
02_draft.md    (注入文风圣经 v2 + 锁定细纲，一气呵成生成初稿)
   │
   ▼  [Stage 3: audit]
before.json + semantic_audit.json + 03_audit_report.md
               (detect_novel.py v2 分离对白/旁白量化检测 + 模型封闭 JSON 语义四查)
   │
   ▼  [Stage 4: revise]
04_final.md + after.json + 05_recheck_report.md
               (严格最小改动定点手术 + 前后指标复测对比)
```

---

## 实测案例：《渡驿簿》（5,577 汉字）

完整前后产物见 [examples/du_yi_bu/](./examples/du_yi_bu/README.md)（明嘉靖深山荒驿，四段嵌在旧《夜宿簿》里的老驿规与篡改伪规）：

| 指标 (`detect_novel.py` v2) | 初稿 (`02_draft.md`) | 定稿 (`04_final.md`) | 变化 |
|---|---:|---:|---|
| A 级硬毒瘤（套话/鬼怪词/现代规则体/时代穿帮） | 1 (`与此同时`) | **0** | 清零 |
| B 级句法/副词瑕疵 | 1 (同段 `猛地/骤然`) | **0** | 清零 |
| 旁白弱副词密度 (/千字) | 3.18 | **0.00** | -3.18 |
| 旁白破折号密度 (/千字) | 1.59 | **0.40** | -1.19（对白破折号 10.14 完好保留） |
| 旁白感叹号密度 (/千字) | 2.38 | **0.00** | -2.38（对白感叹号 18.58 完好保留） |
| 旁白句长 CV（参考） | 0.543 | **0.542** | 保持原节奏，未机械拉扯 |

此外，语义四查在初稿中揪出了 3 处纯正则脚本无法发现的物理与道具硬伤（封皮内页与撕夹层矛盾、蘸油棉纸燃成火球夸大、翻窗后闲置大算盘），均在定稿中定点修平。

---

## 安装与使用（按你的工具选择）

### 方式一：作为 Agent Skill 安装（Antigravity / Codex CLI / Claude Code / Cursor）

```bash
# 使用开放 Skills CLI 安装
npx skills add dongxuw40-alt/folklore-novel-pipeline
```

或手动克隆到对应平台的 Skills 目录：
- **Antigravity / Codex CLI / Cursor**：克隆到项目 `.agents/skills/folklore-novel-pipeline`（或用户全局 `~/.agents/skills/folklore-novel-pipeline`）
- **Claude Code**：克隆到项目 `.claude/skills/folklore-novel-pipeline`（或用户全局 `~/.claude/skills/folklore-novel-pipeline`）

安装后直接对 Agent 说：
> “用 `folklore-novel-pipeline` 写一篇明代夜渡黄河的民俗规则怪谈短篇，先给我细纲。”

Agent 会自动执行脱敏环境预检（`check-env`）：若已配置 `.env` 则走远端 Gemini API 管线，未配置则自动切换当前会话直写 + 本地 `detect_novel.py` 质检闭环。

### 方式二：直接命令行运行 Gemini API 自动化管线

要求：**Python 3.9+**（零第三方依赖，无需 `pip install`）。

1. 复制 [references/env.example](./references/env.example) 为工作目录下的 `.env`，填入 `GEMINI_API_KEY`（也支持 `API_PROVIDER=openai_compat` 接入 OpenRouter / OneAPI 等兼容中转；自动继承系统 `HTTP_PROXY`/`HTTPS_PROXY`；默认针对惊悚题材配置 `GEMINI_SAFETY_THRESHOLD=BLOCK_ONLY_HIGH` 防误拦截）。
2. 执行脱敏预检与四阶段流水线：

```bash
# 0. 安全预检（绝不打印密钥明文）
python scripts/pipeline.py check-env --workspace ./my_novels

# 1. 初始化选题
python scripts/pipeline.py init --workspace ./my_novels --slug 01_ye_du_chuan \
  --topic "明代黄河渡口老艄公，夜渡三条忌讳与被改过的木牌" --words 5000

# 2. 先生成细纲，人工审查修改 01_outline.md
python scripts/pipeline.py run ./my_novels/stories/01_ye_du_chuan --stage outline

# 3. 确认细纲无漏洞后，一键跑完 初稿 -> 脚本+语义四查 -> 最小改动精修 -> 复测对比
python scripts/pipeline.py run ./my_novels/stories/01_ye_du_chuan --stage all

# 4. 查看全部短篇进度与 A/B 瑕疵看板
python scripts/pipeline.py status --workspace ./my_novels
```

无 API Key 时，也可离线导出各阶段渲染后的完整 Prompt，直接粘贴到网页版 Gemini / AI Studio：

```bash
python scripts/pipeline.py export-prompts ./my_novels/stories/01_ye_du_chuan --stage all
```

### 方式三：单独使用小说去 AI 味质检脚本 (`detect_novel.py`)

```bash
# 单篇质检
python scripts/detect_novel.py draft.md

# 导出改前快照并做改后复测对比
python scripts/detect_novel.py draft.md --json --out before.json
python scripts/detect_novel.py final.md --compare before.json
```

### 方式四：豆包 / Kimi / DeepSeek / ChatGPT 等网页端免代码使用

普通对话 App 不识别 `SKILL.md` 目录协议，直接打开 [references/standalone_web_prompt.md](./references/standalone_web_prompt.md)，复制里面的单文件指令粘贴为新对话首句（或填入豆包自定义智能体人设），即可零代码体验同样的四步创作与反 AI 味自审流程。

---

## 目录结构

```text
folklore-novel-pipeline/
├── SKILL.md                             # Agent Skill 核心定义与工作流
├── README.md                            # 项目说明
├── LICENSE                              # MIT License
├── scripts/
│   ├── pipeline.py                      # 纯标准库零依赖 Gemini / 中转四阶段生产管线
│   └── detect_novel.py                  # 纯标准库 v2 小说专属去 AI 味质检脚本
├── references/
│   ├── style_bible.md                   # 古代民俗志怪 / 规则怪谈文风圣经 v2
│   ├── env.example                      # 环境变量配置模板
│   ├── standalone_web_prompt.md         # 面向豆包 / 网页端用户的免代码单文件指令
│   └── prompts/
│       ├── 01_outline.md                # 阶段 1：细纲与民俗规则真伪表模板
│       ├── 02_draft.md                  # 阶段 2：初稿生成模板
│       ├── 03_semantic_audit.md         # 阶段 3：封闭 JSON 语义四查模板
│       └── 04_surgical_revise.md        # 阶段 4：最小改动定点精修模板
└── examples/
    └── du_yi_bu/                        # 公开示范案例：《渡驿簿》完整四阶段产物与复测对比
```

---

## License

[MIT License](./LICENSE)
