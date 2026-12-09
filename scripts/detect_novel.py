#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
古代惊悚悬疑 / 民俗志怪小说 · 专属去 AI 味质检脚本 v2 (detect_novel.py)

v2 升级点（来自第一篇实测与民俗志怪/规则怪谈需求）：
1. 显式分离【叙述旁白】与【人物对白】，避免误伤对话停顿破折号和口语；
2. 新增 A 级硬毒瘤检测：
   - 廉价灵异鬼怪套话（青面獠牙/黑雾缭绕/阴风阵阵/森然一笑等）
   - 现代规则怪谈体出戏词（规则一/违者后果自负/记住，这里没有等）
   - 廉价惊悚预告句（更可怕的一幕出现了等）
   - 古代时代穿帮词（零下/公里/小时/分钟/气压/心理阴影等）
3. 新增旁白标点与弱副词密度告警（感叹号 > 0.6/千字、破折号 > 1.2/千字、弱副词 > 1.5/千字），
   并附带旁白感叹号/破折号行号采样，供管线精修阶段精准定位；
4. 优化嵌套“的”字链匹配，降低跨主谓宾短定语的误报率；
5. 原生支持 Windows UTF-8 输出、JSON 导出、改前/改后复测对比及作为 Python 模块导入。

用法：
    python detect_novel.py <文稿.md/.txt>
    python detect_novel.py <文稿.md/.txt> --json --out before.json
    python detect_novel.py <改后.md/.txt> --compare before.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

# 确保 Windows 控制台/重定向不触发 GBK 编码错误
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
DIALOGUE_RE = re.compile(r"“[^”\n]*”|「[^」\n]*」")
HEADING_RE = re.compile(r"^\s*#{1,6}\s+")
META_LINE_RE = re.compile(r"^\s*(?:>|---|\*\*\*|```)")

# ---------------------------------------------------------------------------
# 规则定义：(level, name, scope, regex, advice)
# scope: "narration" (仅旁白) | "all" (全文，含对白)
# ---------------------------------------------------------------------------
RULES: list[tuple[str, str, str, str, str]] = [
    # ---- [A] 硬毒瘤：小说专属高频 AI 陈词滥调与出戏穿帮 ----
    (
        "A",
        "感官与微表情套话",
        "narration",
        r"(?:空气(?:仿佛|似乎|瞬间)?凝固|死一般的寂静|嘴角(?:微微)?勾起一抹|眼底闪过一丝"
        r"|眸子里闪过|深邃的眸子|心脏(?:猛地)?漏跳了一拍|瞳孔(?:骤然|猛地)一缩"
        r"|呼吸(?:仿佛|瞬间)?停滞|一股(?:刺骨的)?寒意顺着脊背|脊背(?:一阵|窜起)发凉"
        r"|空气中弥漫着一股|冷冷地吐出(?:几个|这几个)字|嘴角泛起一丝(?:冷笑|苦笑|弧度)"
        r"|仿佛一头蓄势待发|宛如地狱爬出|如同鬼魅一般|令人毛骨悚然的笑)",
        "删掉模板形容，改用具体器物、声响、生理微动作呈现",
    ),
    (
        "A",
        "廉价灵异鬼怪套话",
        "narration",
        r"(?:青面獠牙|血盆大口|黑雾缭绕|阴风阵阵|鬼哭狼嚎|苍白如纸的脸|毫无生气的双眼"
        r"|森然一笑|阴森森地(?:说道|笑|看)|毛骨悚然的笑声|仿佛来自九幽|透着一股邪气|渗人的冷笑)",
        "改用微小而确凿的物理/感官错位（如温差、倒影、鞋泥、异常静默）制造寒意",
    ),
    (
        "A",
        "现代规则怪谈体出戏词",
        "all",
        r"(?:规则[一二三四五六七八九十1-9]|守则[一二三四五六七八九十1-9]"
        r"|违者后果自负|记住[，,]这里没有|千万不要相信|它不是人|请务必遵守)",
        "把规则自然揉进古代民俗顺口溜、行话忌讳或旧账批注，去现代告示牌体",
    ),
    (
        "A",
        "廉价惊悚预告句",
        "narration",
        r"(?:更可怕的一幕出现了|令人震惊的一幕|接下来发生的事|万万没想到的是|更加诡异的是)",
        "直接删掉预告句，让具体画面直接撞出来",
    ),
    (
        "A",
        "古代时代穿帮词",
        "all",
        r"(?:零下|摄氏度|公里|公斤|小时|分钟|秒钟|气压|重力|心理阴影|逻辑|概率|反应速度|肾上腺素)",
        "换成明清时代真实计量与表达（如滴水成冰、里、斤、时辰、刻、息）",
    ),
    (
        "A",
        "章尾/段尾廉价升华",
        "narration",
        r"(?:命运的齿轮|真正的(?:风暴|战斗|噩梦|较量|博弈)才刚刚开始"
        r"|那一刻[，,]?我终于明白|原来[，,]?真正的|人心(?:永远)?比鬼(?:更|还要)可怕"
        r"|有些(?:秘密|真相|债)[，,]?注定|这世间最(?:可怕|冰冷)的)",
        "直接删去议论升华，把结尾留在具体画面或动作上",
    ),
    (
        "A",
        "现代/翻译腔出戏词",
        "narration",
        r"(?:令人发指|匪夷所思|不可思议|显而易见|不言而喻|与此同时|换句话说|总而言之"
        r"|在某种程度上|以一种[^，。\n]{1,10}的方式|仿佛置身于|某种难以言喻的|一种莫名的)",
        "换成符合古代口吻的平实白描，去现代书面词",
    ),
    # ---- [B] 句法与节奏瑕疵：复核后最小改动 ----
    (
        "B",
        "Gemini高频长前置定语",
        "narration",
        r"(?:一个|一种|一道|一股|一阵|一张|一双|那[个双张道股只副])[^，。、；：！？\n]{14,}的[\u4e00-\u9fff]{1,5}",
        "拆成两个短分句，先立名词再补状态，避免名词前挂长修饰",
    ),
    (
        "B",
        "紧密嵌套的字链",
        "narration",
        r"[\u4e00-\u9fff]{2,6}的[\u4e00-\u9fff]{2,5}的[\u4e00-\u9fff]{1,5}",
        "检查是否为冗余嵌套定语；正常领属或固定词可保留",
    ),
    (
        "B",
        "翻案腔旁白",
        "narration",
        r"(?:不是|并非|不在于|与其说)[^，。！？\n]{1,18}[，,]?(?:而是|而在于|不如说)",
        "仅检查旁白中的议论文式对举，改正面直写；必要转折可保留",
    ),
    (
        "B",
        "情绪直述(Tell警示)",
        "narration",
        r"(?:感到一阵|心里涌起一股|内心(?:充满|升起)了|无比(?:恐惧|震惊|惊恐|绝望|愤怒|慌乱)"
        r"|满心(?:恐惧|绝望|惊惧)|陷入了(?:深深|极大)的(?:恐惧|绝望|沉思)|心中大骇|大惊失色)",
        "优先用动作、失态细节或生理反应替换抽象情绪标签",
    ),
    (
        "B",
        "翻译腔当…时从句",
        "narration",
        r"当[^，。！？\n]{2,18}(?<!的时候)时[，,]",
        "去掉「当…时」壳子，直接按时间顺序写动作",
    ),
    (
        "B",
        "句首议论连接词",
        "narration",
        r"(?:^|\n)\s*(?:然而|因此|此外|不过|事实上|实际上)[，,]",
        "小说段首尽量直接起动作或对话，减少论文路标词",
    ),
]

# 高频弱修饰副词（单篇密度过高或单段连用易显水/AI味）
WEAK_ADVERBS = [
    "微微", "轻轻", "缓缓", "悄悄", "猛地", "骤然",
    "不由自主", "下意识", "似乎", "仿佛", "隐隐", "渐渐",
]

# 旁白标点与副词密度告警阈值（来自实测标定）
TH_NARR_EXCL_KK = 0.60   # 旁白感叹号 > 0.6/千字 → 易显一惊一乍
TH_NARR_DASH_KK = 1.20   # 旁白破折号 > 1.2/千字 → 易显解说癖
TH_WEAK_ADV_KK = 1.50    # 旁白弱副词 > 1.5/千字 → 易显水词复读

# 常见无害停用二字组（排除在 N-gram 复读榜之外）
NGRAM_STOPWORDS = {
    "没有", "不是", "一个", "什么", "怎么", "自己", "已经", "知道", "起来", "出来",
    "下来", "过去", "回来", "进去", "我们", "他们", "这个", "那个", "这么", "那么",
    "只是", "还是", "可是", "因为", "所以", "如果", "虽然", "但是", "一样", "一边",
    "时候", "东西", "地方", "声音", "眼睛", "看着", "说道", "问道", "笑道", "听见",
    "看见", "伸手", "抬头", "低头", "转身", "眉头", "手里", "脸上", "心里", "身上",
    "里头", "外头", "旁边", "面前", "身后", "脚下", "屋里", "门外", "了一", "一声",
}


def count_hanzi(text: str) -> int:
    return len(HANZI_RE.findall(text))


def split_paragraphs(text: str) -> list[tuple[int, str]]:
    """提取正文段落，返回 [(首行行号, 段落文本)]，跳过标题与分隔线。"""
    paras: list[tuple[int, str]] = []
    buf: list[str] = []
    start_line = 0
    in_fence = False

    for idx, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if line.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if not line:
            if buf:
                paras.append((start_line, "".join(buf)))
                buf = []
            continue
        if HEADING_RE.match(line) or META_LINE_RE.match(line):
            if buf:
                paras.append((start_line, "".join(buf)))
                buf = []
            continue
        if not buf:
            start_line = idx
        buf.append(line)

    if buf:
        paras.append((start_line, "".join(buf)))
    return paras


def split_narration_dialogue(para: str) -> tuple[str, list[str]]:
    """把段落拆成纯旁白文本与对白列表。
    仅把较长引语或冒号引出的对话视为对白，保留文内短拟声/专名引号（如“滋滋”“周三”）避免截断旁白句子。
    """
    dialogues: list[str] = []

    def _repl(match: re.Match[str]) -> str:
        quoted = match.group(0)
        inner = quoted[1:-1]
        prev_char = para[match.start() - 1] if match.start() > 0 else ""
        is_spoken = prev_char in "：:" or count_hanzi(inner) >= 6 or any(p in inner for p in "，。！？")
        if is_spoken:
            dialogues.append(quoted)
            return "。" if prev_char in "：:" else ""
        return quoted

    narration = DIALOGUE_RE.sub(_repl, para)
    return narration, dialogues


def split_sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"[。！？；]", text) if count_hanzi(s) >= 3]


def sent_signature(sent: str) -> tuple[int, bool, int]:
    return (sent.count("，"), ("：" in sent or ":" in sent), count_hanzi(sent) // 12)


def calc_cv(values: list[int]) -> float | None:
    if len(values) < 3:
        return None
    mean = sum(values) / len(values)
    if mean == 0:
        return None
    var = sum((v - mean) ** 2 for v in values) / len(values)
    return round((var ** 0.5) / mean, 3)


def analyze_text(text: str, filename: str) -> dict[str, Any]:
    paras = split_paragraphs(text)
    all_hanzi = sum(count_hanzi(p) for _, p in paras)

    narration_blocks: list[tuple[int, str]] = []
    all_dialogues: list[str] = []
    for ln, p in paras:
        narr, dlgs = split_narration_dialogue(p)
        narration_blocks.append((ln, narr))
        all_dialogues.extend(dlgs)

    dialogue_hanzi = sum(count_hanzi(d) for d in all_dialogues)
    narration_hanzi = max(all_hanzi - dialogue_hanzi, 1)
    kk_narr = max(narration_hanzi / 1000.0, 0.001)

    # 1. 正则规则检测
    hits: dict[str, list[dict[str, Any]]] = {name: [] for _, name, *_ in RULES}
    rule_meta = {name: {"level": lv, "scope": sc, "advice": adv} for lv, name, sc, _, adv in RULES}

    for _, name, scope, pat, _ in RULES:
        regex = re.compile(pat)
        source = narration_blocks if scope == "narration" else paras
        for ln, block in source:
            for m in regex.finditer(block):
                excerpt = m.group(0)
                ctx_start = max(0, m.start() - 12)
                ctx_end = min(len(block), m.end() + 14)
                context = block[ctx_start:ctx_end].strip("。")
                hits[name].append(
                    {"line": ln, "match": excerpt, "context": context}
                )

    # 2. 弱副词统计与单段复读检测
    adverb_counts: Counter[str] = Counter()
    adverb_cluster_hits: list[dict[str, Any]] = []
    for ln, narr in narration_blocks:
        para_found: list[str] = []
        for adv in WEAK_ADVERBS:
            c = narr.count(adv)
            if c > 0:
                adverb_counts[adv] += c
                para_found.extend([adv] * c)
        if len(para_found) >= 2:
            adverb_cluster_hits.append(
                {
                    "line": ln,
                    "words": " / ".join(para_found),
                    "context": narr.replace("。", " ").strip()[:65],
                }
            )

    # 3. 连续三句同构（仅旁白）
    iso3_hits: list[dict[str, Any]] = []
    for ln, narr in narration_blocks:
        sents = [s for s in split_sentences(narr) if count_hanzi(s) >= 8]
        for i in range(len(sents) - 2):
            sigs = [sent_signature(s) for s in sents[i : i + 3]]
            if sigs[0] == sigs[1] == sigs[2] and sigs[0][0] >= 1:
                iso3_hits.append(
                    {"line": ln, "sents": " ／ ".join(sents[i : i + 3])}
                )

    # 4. 句长与标点分布（分别统计旁白与对白，并定位超标行号）
    narr_sent_lens: list[int] = []
    narr_excl_lines: list[dict[str, Any]] = []
    narr_dash_lines: list[dict[str, Any]] = []

    for ln, narr in narration_blocks:
        for s in split_sentences(narr):
            narr_sent_lens.append(count_hanzi(s))
        if "！" in narr:
            narr_excl_lines.append({"line": ln, "context": narr.replace("。", " ").strip()[:60]})
        if "——" in narr:
            narr_dash_lines.append({"line": ln, "context": narr.replace("。", " ").strip()[:60]})

    short_ratio = (
        round(sum(1 for x in narr_sent_lens if x <= 12) / len(narr_sent_lens) * 100, 1)
        if narr_sent_lens
        else 0.0
    )
    long_ratio = (
        round(sum(1 for x in narr_sent_lens if x >= 45) / len(narr_sent_lens) * 100, 1)
        if narr_sent_lens
        else 0.0
    )
    median_len = (
        sorted(narr_sent_lens)[len(narr_sent_lens) // 2] if narr_sent_lens else 0
    )

    narr_joined = "\n".join(b for _, b in narration_blocks)
    dlg_joined = "\n".join(all_dialogues)

    narr_dash_kk = round(narr_joined.count("——") / kk_narr, 2)
    narr_excl_kk = round(narr_joined.count("！") / kk_narr, 2)
    weak_adv_kk = round(sum(adverb_counts.values()) / kk_narr, 2)

    punct = {
        "旁白破折号/千字": narr_dash_kk,
        "对白破折号/千字": round(dlg_joined.count("——") / max(dialogue_hanzi / 1000.0, 0.001), 2)
        if dialogue_hanzi
        else 0.0,
        "旁白分号/千字": round(narr_joined.count("；") / kk_narr, 2),
        "旁白感叹号/千字": narr_excl_kk,
        "对白感叹号/千字": round(dlg_joined.count("！") / max(dialogue_hanzi / 1000.0, 0.001), 2)
        if dialogue_hanzi
        else 0.0,
    }

    # 密度告警清单
    density_alerts: list[str] = []
    if narr_excl_kk > TH_NARR_EXCL_KK:
        density_alerts.append(
            f"旁白感叹号偏密：{narr_excl_kk}/千字（建议 ≤{TH_NARR_EXCL_KK}，冷峻白描尽量少用旁白感叹号）"
        )
    if narr_dash_kk > TH_NARR_DASH_KK:
        density_alerts.append(
            f"旁白破折号偏密：{narr_dash_kk}/千字（建议 ≤{TH_NARR_DASH_KK}，收敛解释性破折号）"
        )
    if weak_adv_kk > TH_WEAK_ADV_KK:
        density_alerts.append(
            f"旁白弱副词偏高：{weak_adv_kk}/千字（建议 ≤{TH_WEAK_ADV_KK}，清理冗余微微/轻轻/仿佛/下意识）"
        )

    # 5. 旁白高频二字词复读榜
    bigram_counter: Counter[str] = Counter()
    for _, narr in narration_blocks:
        for seg in re.findall(r"[\u4e00-\u9fff]{2,}", narr):
            for i in range(len(seg) - 1):
                bg = seg[i : i + 2]
                if bg not in NGRAM_STOPWORDS and bg[0] != bg[1]:
                    bigram_counter[bg] += 1
    top_bigrams = [(w, c) for w, c in bigram_counter.most_common(25) if c >= 4][:10]

    # 6. 汇总统计
    a_total = sum(len(hits[nm]) for nm, meta in rule_meta.items() if meta["level"] == "A")
    b_total = (
        sum(len(hits[nm]) for nm, meta in rule_meta.items() if meta["level"] == "B")
        + len(adverb_cluster_hits)
        + len(iso3_hits)
    )

    ending_tail = [{"line": ln, "text": p} for ln, p in paras[-3:]]

    return {
        "file": filename,
        "meta": {
            "总汉字": all_hanzi,
            "旁白汉字": narration_hanzi,
            "对白汉字": dialogue_hanzi,
            "对白占比%": round(dialogue_hanzi / max(all_hanzi, 1) * 100, 1),
            "总段数": len(paras),
        },
        "summary": {
            "A级硬毒瘤总数": a_total,
            "B级句法瑕疵总数": b_total,
            "弱副词总密度/千旁白字": weak_adv_kk,
            "旁白破折号/千字": narr_dash_kk,
            "旁白感叹号/千字": narr_excl_kk,
            "三连同构数": len(iso3_hits),
        },
        "density_alerts": density_alerts,
        "rule_meta": rule_meta,
        "hits": hits,
        "adverb_counts": dict(adverb_counts.most_common()),
        "adverb_clusters": adverb_cluster_hits,
        "iso3_hits": iso3_hits,
        "narr_excl_samples": narr_excl_lines[:10],
        "narr_dash_samples": narr_dash_lines[:10],
        "rhythm": {
            "旁白句数": len(narr_sent_lens),
            "中位句长": median_len,
            "短句占比%(<=12字)": short_ratio,
            "长句占比%(>=45字)": long_ratio,
            "句长CV(仅供参考不强调)": calc_cv(narr_sent_lens),
        },
        "punctuation": punct,
        "top_bigrams": top_bigrams,
        "ending_tail": ending_tail,
    }


def format_report(data: dict[str, Any], compare_before: dict[str, Any] | None = None) -> str:
    m = data["meta"]
    s = data["summary"]
    lines: list[str] = []

    lines.append(f"# 小说去 AI 味质检报告 (v2)：{data['file']}")
    lines.append("")
    lines.append(
        f"- 字数统计：总 **{m['总汉字']}** 字（旁白 {m['旁白汉字']} 字 / 对白 {m['对白汉字']} 字，对白占比 **{m['对白占比%']}%**，共 {m['总段数']} 段）"
    )
    lines.append(
        f"- 风险总览：**A 级硬毒瘤 {s['A级硬毒瘤总数']} 处** ｜ **B 级句法瑕疵 {s['B级句法瑕疵总数']} 处** ｜ "
        f"弱副词 **{s['弱副词总密度/千旁白字']}/千字** ｜ 旁白破折号 **{s['旁白破折号/千字']}/千字** ｜ 旁白感叹号 **{s['旁白感叹号/千字']}/千字**"
    )

    if data.get("density_alerts"):
        lines.append("")
        lines.append("## ⚠ 密度告警（精修阶段建议顺手收敛）")
        for alert in data["density_alerts"]:
            lines.append(f"- {alert}")
        if s["旁白感叹号/千字"] > TH_NARR_EXCL_KK and data.get("narr_excl_samples"):
            sample_lines = "、".join(f"L{x['line']}" for x in data["narr_excl_samples"])
            lines.append(f"  - 旁白感叹号出现行号（抽样）：{sample_lines}")
        if s["旁白破折号/千字"] > TH_NARR_DASH_KK and data.get("narr_dash_samples"):
            sample_lines = "、".join(f"L{x['line']}" for x in data["narr_dash_samples"])
            lines.append(f"  - 旁白破折号出现行号（抽样）：{sample_lines}")

    if compare_before:
        bs = compare_before["summary"]
        lines.append("")
        lines.append("## 前后复测对比")
        lines.append("| 指标 | 改前 | 改后 | 变化 |")
        lines.append("|---|---:|---:|---:|")
        for key in [
            "A级硬毒瘤总数",
            "B级句法瑕疵总数",
            "弱副词总密度/千旁白字",
            "旁白破折号/千字",
            "旁白感叹号/千字",
            "三连同构数",
        ]:
            v0 = bs.get(key, compare_before.get("punctuation", {}).get(key, 0))
            v1 = s.get(key, 0)
            diff = round(v1 - v0, 2)
            sign = "+" if diff > 0 else ""
            lines.append(f"| {key} | {v0} | {v1} | {sign}{diff} |")

    lines.append("")
    lines.append("## [A] 硬毒瘤（感官套话 / 廉价鬼怪词 / 现代规则体 / 时代穿帮 / 廉价升华）")
    a_any = False
    for name, meta in data["rule_meta"].items():
        if meta["level"] != "A":
            continue
        items = data["hits"][name]
        if not items:
            continue
        a_any = True
        lines.append(f"- **{name}**：命中 {len(items)} 处（建议：{meta['advice']}）")
        for it in items:
            lines.append(f"  - L{it['line']} `{it['match']}` → {it['context']}")
    if not a_any:
        lines.append("- 未检出硬毒瘤命中。")

    lines.append("")
    lines.append("## [B] 句法与节奏瑕疵（复核后按最小改动处理）")
    b_any = False
    for name, meta in data["rule_meta"].items():
        if meta["level"] != "B":
            continue
        items = data["hits"][name]
        if not items:
            continue
        b_any = True
        lines.append(f"- **{name}**：命中 {len(items)} 处（建议：{meta['advice']}）")
        for it in items[:12]:
            lines.append(f"  - L{it['line']} `{it['match']}` → {it['context']}")
        if len(items) > 12:
            lines.append(f"  - …其余 {len(items) - 12} 处略")

    if data["adverb_clusters"]:
        b_any = True
        lines.append(
            f"- **单段弱副词复读（同段 ≥2 次）**：命中 {len(data['adverb_clusters'])} 段"
        )
        for it in data["adverb_clusters"][:10]:
            lines.append(f"  - L{it['line']} `{it['words']}` → {it['context']}")

    if data["iso3_hits"]:
        b_any = True
        lines.append(f"- **旁白三连同构**：命中 {len(data['iso3_hits'])} 组")
        for it in data["iso3_hits"]:
            lines.append(f"  - L{it['line']} {it['sents']}")

    if not b_any:
        lines.append("- 未检出明显 B 级句法瑕疵。")

    lines.append("")
    lines.append("## [C] 全篇分布与节奏参考（只观察，严禁机械拉扯句长）")
    r = data["rhythm"]
    lines.append(
        f"- 旁白句长：共 {r['旁白句数']} 句，中位 {r['中位句长']} 字，"
        f"短句(≤12字) {r['短句占比%(<=12字)']}%，长句(≥45字) {r['长句占比%(>=45字)']}%，"
        f"句长 CV = {r['句长CV(仅供参考不强调)']}"
    )
    p = data["punctuation"]
    lines.append(
        f"- 标点密度(/千字)：旁白破折号 {p['旁白破折号/千字']} ｜ 对白破折号 {p['对白破折号/千字']} ｜ "
        f"旁白分号 {p['旁白分号/千字']} ｜ 旁白感叹号 {p['旁白感叹号/千字']} ｜ 对白感叹号 {p['对白感叹号/千字']}"
    )
    if data["adverb_counts"]:
        adv_str = "、".join(f"{k}({v})" for k, v in list(data["adverb_counts"].items())[:8])
        lines.append(f"- 旁白弱副词明细：{adv_str}")
    if data["top_bigrams"]:
        bg_str = "、".join(f"{w}({c})" for w, c in data["top_bigrams"])
        lines.append(f"- 旁白高频复读二字组（排查无意识口头禅）：{bg_str}")

    lines.append("")
    lines.append("## [S] 结尾纯度抽样（人工/模型语义复核：严禁说教与鸡汤升华）")
    for tail in data["ending_tail"]:
        lines.append(f"- L{tail['line']}：{tail['text']}")

    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description="古代惊悚悬疑/民俗志怪小说去 AI 味质检脚本 v2")
    parser.add_argument("target", help="待检测文稿路径 (.md / .txt)")
    parser.add_argument("--json", action="store_true", help="输出 JSON 格式")
    parser.add_argument("--out", help="将结果写入指定文件 (UTF-8)")
    parser.add_argument("--compare", help="传入改前 JSON 文件路径，生成前后对比表")
    args = parser.parse_args()

    target = Path(args.target)
    if not target.is_file():
        print(f"错误：文件不存在 -> {target}", file=sys.stderr)
        sys.exit(1)

    text = target.read_text(encoding="utf-8", errors="ignore")
    data = analyze_text(text, target.name)

    before_data = None
    if args.compare:
        cmp_path = Path(args.compare)
        if cmp_path.is_file():
            before_data = json.loads(cmp_path.read_text(encoding="utf-8"))

    output = (
        json.dumps(data, ensure_ascii=False, indent=2)
        if args.json
        else format_report(data, before_data)
    )

    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        print(f"已写入报告：{out_path}")
    else:
        print(output)


if __name__ == "__main__":
    main()
