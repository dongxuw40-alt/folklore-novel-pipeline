---
name: folklore-novel-pipeline
description: >-
  古代惊悚悬疑、真民俗志怪与中式规则怪谈短篇创作及去 AI 味生产管线（内置纯 Python 标准库零依赖的 Gemini REST / OpenAI 兼容中转 API 自动化脚本、v2 小说去 AI 味质检工具与分阶段提示词模板）。
  当用户要写古代惊悚悬疑短篇、真民俗志怪或中式规则怪谈、用 Gemini API 生成或批量试水短篇小说、给小说做去 AI 味质检与定点精修，或管理小说工程目录（初始化选题、生成细纲/初稿/语义四查/复测对比、离线导出 Prompt）时触发。
  不用于普通非虚构文章润色、现代言情/科幻网文或纯学术文档改写。
---

# 古代民俗志怪与规则怪谈短篇管线（Gemini API + 去 AI 味闭环）

本 Skill 将“古代惊悚悬疑 / 真民俗志怪 × 规则怪谈”短篇创作拆为 **4 个可断点续跑的阶段**：**选题与细纲 → 初稿生成 → 脚本量化 + 语义四查 → 最小改动定点精修与复测**。

适用平台：遵循开放 Agent Skills 规范的本地编码代理（Antigravity、Codex CLI、Claude Code、Cursor、OpenCode 等，Python 3.9+ 零第三方依赖开箱即用）；在无外网沙箱（如 Claude.ai）中也可直接运行模式 B 与本地量化质检。

之所以不一步生成全文、也不对成品下达“润色一遍”指令，是因为两轮实测表明：
1. **80% 的质量决定于上游细纲**：民俗规则真伪表、物理伏笔闭环与信息差一旦定死，正文才不会落入“现代守则 1/2/3 套古装皮”或“青面獠牙/黑雾缭绕”的廉价套路；
2. **下游精修必须坚持最小改动**：让模型盲目润色全篇极易返祖出翻译腔和紫文，只有“先定量 + 语义定位，再局部微创手术，最后前后复测对比”才能稳定压低 AI 味。

---

## 第一步：环境预检与模式分流（必跑）

先用自带的脱敏预检命令检查目标小说目录（`<WORKSPACE>`）是否已配置 API Key 与代理。**严禁读取、打印或回显 `.env` 中的任何密钥明文。**

```bash
python "<SKILL_DIR>/scripts/pipeline.py" check-env --workspace "<WORKSPACE>"
```

根据 `api_key_configured` 与用户意愿自动分流：
- **模式 A · 外部 Gemini API 管线（`api_key_configured: True` 且用户希望调 API 执行）**：直接通过 [scripts/pipeline.py](./scripts/pipeline.py) 调用远端 Gemini REST API（或 OpenAI 兼容中转）自动完成各阶段，自动记录耗时与 token 用量到 `run_meta.json`。
- **模式 B · 当前会话直写 / 离线导出（未配置 Key，或用户偏好当前会话直接创作）**：
  - 按需读取 [references/style_bible.md](./references/style_bible.md) 与 [references/prompts/](./references/prompts/) 里的阶段模板，在当前会话按同一四步结构产出 `01_outline.md`、`02_draft.md`、`03_audit_report.md`、`04_final.md`，并调用 [scripts/detect_novel.py](./scripts/detect_novel.py) 做量化检测与前后复测；
  - 若用户要粘贴到网页版 Gemini / AI Studio，使用 `export-prompts` 导出完整渲染后的 Prompt 文本。
  - 若用户需要配置远端 API，引导其将 [references/env.example](./references/env.example) 复制为 `<WORKSPACE>/.env` 并自行填写 Key（切勿让用户在聊天中直接粘贴密钥）。

---

## 第二步：标准四阶段工作流

默认在每个故事目录 `<WORKSPACE>/stories/<slug>/` 下按顺序产出文件：

### 1. 初始化选题卡 (`init`)
```bash
python "<SKILL_DIR>/scripts/pipeline.py" init --workspace "<WORKSPACE>" --slug "01_ye_du_chuan" --topic "你的民俗怪谈点子" --words 5000
```

### 2. 生成细纲与民俗规则真伪表 (`outline`) —— 人工把关门
```bash
python "<SKILL_DIR>/scripts/pipeline.py" run "<story_dir>" --stage outline
```
- 生成 `01_outline.md` 后，**向用户简要汇报核心行当、3–4 条嵌入行规的真伪规则、物理错位伏笔与结尾收束，并等待用户确认**再进入正文生成（仅当用户明确要求“直接全自动跑完”时跳过暂停，改用 `--stage all`）。

### 3. 生成初稿与双层审计 (`draft` → `audit`)
```bash
python "<SKILL_DIR>/scripts/pipeline.py" run "<story_dir>" --stage draft
python "<SKILL_DIR>/scripts/pipeline.py" run "<story_dir>" --stage audit
```
- `audit` 会自动串行执行两层检测：
  1. **脚本层**（[scripts/detect_novel.py](./scripts/detect_novel.py)）：显式分离旁白与对白，检测 A 级硬毒瘤（感官微表情套话、廉价鬼怪词、现代规则体、古代时代穿帮词、惊悚预告句、章尾升华）和 B 级句法瑕疵，统计旁白破折号/感叹号/弱副词密度，输出 `before.json`；
  2. **语义层**：调用模型按封闭 JSON 判据执行四查（规则与物理硬伤、时代穿帮、Show vs Tell 与大段内心喂饭、结尾纯度），合并输出 `03_audit_report.md` 与 `semantic_audit.json`。
- 仅需本地免费量化检测时可追加 `--script-only`。

### 4. 最小改动精修与复测验收 (`revise`)
```bash
python "<SKILL_DIR>/scripts/pipeline.py" run "<story_dir>" --stage revise
```
- 严格依据 `03_audit_report.md` 的定位清单做局部手术，产出 `04_final.md`，自动生成 `after.json` 与前后对比报告 `05_recheck_report.md`。

---

## 常用辅助命令

```bash
# 查看全部故事的阶段进度、终稿字数与 A/B 瑕疵数
python "<SKILL_DIR>/scripts/pipeline.py" status --workspace "<WORKSPACE>"

# 不发起 API 请求，只校验各阶段 Prompt 拼装是否正常
python "<SKILL_DIR>/scripts/pipeline.py" run "<story_dir>" --stage all --dry-run

# 离线导出完整渲染后的 Prompt 到 <story_dir>/prompts_export/
python "<SKILL_DIR>/scripts/pipeline.py" export-prompts "<story_dir>" --stage all

# 单独运行 v2 小说质检或对比改前/改后
python "<SKILL_DIR>/scripts/detect_novel.py" "<story_dir>/04_final.md" --compare "<story_dir>/before.json"
```

---

## 验收标准与红线

交付定稿前必须核验以下 5 项硬指标（以复测脚本输出为实证）：
1. **A 级硬毒瘤 = 0**（无感官套话、廉价鬼怪词、现代规则体、时代穿帮词与廉价升华）；
2. **旁白标点与弱副词达标**：旁白感叹号 ≤ `0.6`/千字、旁白破折号 ≤ `1.2`/千字、旁白弱副词 ≤ `1.5`/千字（对白标点不强压）；
3. **不制造机械参差**：`05_recheck_report.md` 中旁白句长 CV 相对初稿无大幅剧烈摆动；
4. **逻辑与器物闭环**：时辰、季节、天象、器物材质、前后动线与民俗规则真伪无自相矛盾；
5. **结尾纯度**：最后三段收在冷硬画面或物证上，无任何说教总结或鸡汤升华。

---

## 按需读取的内置参考（Progressive Disclosure）

- 美学铁律、民俗规则设计法与 Gemini 反 AI 味清单：[references/style_bible.md](./references/style_bible.md)
- `.env` 环境变量说明（原生 Gemini REST / OpenAI 中转 / 惊悚题材安全阈值）：[references/env.example](./references/env.example)
- 四阶段原始 Prompt 模板：[01_outline.md](./references/prompts/01_outline.md) · [02_draft.md](./references/prompts/02_draft.md) · [03_semantic_audit.md](./references/prompts/03_semantic_audit.md) · [04_surgical_revise.md](./references/prompts/04_surgical_revise.md)
- 面向豆包 / Kimi / 网页版对话端免代码复制版：[references/standalone_web_prompt.md](./references/standalone_web_prompt.md)
