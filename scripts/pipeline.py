#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
古代惊悚悬疑 / 真民俗志怪与规则怪谈短篇 · Gemini 零依赖便携生产管线 (pipeline.py)

零第三方依赖：仅使用 Python 3.9+ 标准库（urllib.request + 内置 .env 解析），
在 Windows / macOS / Linux 裸 Python 环境下无需 pip install 即可直接运行。

流程架构（80% 质量靠上游，20% 靠下游定点微创）：
  check-env -> 安全预检 API 配置与代理（绝不打印密钥明文）
  init      -> 初始化故事目录与 story.json 选题卡
  outline   -> 01_outline.md（四幕细纲 + 民俗规则真伪表 + 伏笔闭环；默认停下供人工把关）
  draft     -> 02_draft.md（按文风圣经与锁定细纲生成初稿）
  audit     -> before.json + semantic_audit.json + 03_audit_report.md
               （本地 detect_novel.py v2 量化检测 + 模型封闭 JSON 语义四查）
  revise    -> 04_final.md + after.json + 05_recheck_report.md
               （严格最小改动定点手术 + 前后量化对比验收）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

# Windows UTF-8 输出保护
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SCRIPT_DIR = Path(__file__).resolve().parent
PACKAGE_ROOT = SCRIPT_DIR.parent

# 兼容 Skill 包布局 (references/prompts) 与独立项目布局 (prompts/)
PROMPTS_DIR = (
    PACKAGE_ROOT / "references" / "prompts"
    if (PACKAGE_ROOT / "references" / "prompts").is_dir()
    else PACKAGE_ROOT / "prompts"
)
STYLE_BIBLE_PATH = (
    PACKAGE_ROOT / "references" / "style_bible.md"
    if (PACKAGE_ROOT / "references" / "style_bible.md").is_file()
    else PACKAGE_ROOT / "prompts" / "style_bible.md"
)
ENV_EXAMPLE_PATH = (
    PACKAGE_ROOT / "references" / "env.example"
    if (PACKAGE_ROOT / "references" / "env.example").is_file()
    else PACKAGE_ROOT / ".env.example"
)

# 导入同目录的 v2 小说质检模块
sys.path.insert(0, str(SCRIPT_DIR))
import detect_novel  # noqa: E402

DEFAULT_GENRE = "古代民俗志怪 / 灵异规则怪谈（嵌入古代行规与旧账，非现代说明书体）"


# ---------------------------------------------------------------------------
# 零依赖 .env 解析与路径推断（绝不打印敏感密钥值）
# ---------------------------------------------------------------------------
def parse_and_load_dotenv(env_path: Path, override: bool = False) -> None:
    """纯标准库解析 .env 文件并写入 os.environ。"""
    for raw_line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if not key:
            continue
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        else:
            # 去掉未加引号值尾部的行内注释（如 FOO=bar # comment）
            val = re.sub(r"\s+#.*$", "", val).strip()
        if override or key not in os.environ:
            os.environ[key] = val


def resolve_workspace(explicit: str | None = None) -> Path:
    if explicit:
        return Path(explicit).expanduser().resolve()
    env_ws = os.getenv("NOVEL_WORKSPACE", "").strip()
    if env_ws:
        return Path(env_ws).expanduser().resolve()
    cwd = Path.cwd().resolve()
    if (cwd / "stories").is_dir() or (cwd / ".env").is_file():
        return cwd
    if (cwd / "novel").is_dir():
        return (cwd / "novel").resolve()
    return cwd


def infer_workspace_from_story(story_dir: Path) -> Path:
    if story_dir.parent.name == "stories":
        return story_dir.parent.parent
    return story_dir.parent


def load_env(workspace: Path | None = None, env_file: str | None = None) -> Path | None:
    """按优先级查找并加载 .env（进程已有环境变量优先生效）。"""
    candidates: list[Path] = []
    if env_file:
        candidates.append(Path(env_file).expanduser().resolve())
    if workspace:
        candidates.append(workspace / ".env")
    cwd = Path.cwd().resolve()
    candidates.append(cwd / ".env")
    if (cwd / "novel").is_dir():
        candidates.append(cwd / "novel" / ".env")
    candidates.append(PACKAGE_ROOT / ".env")

    seen: set[Path] = set()
    for p in candidates:
        if p in seen:
            continue
        seen.add(p)
        if p.is_file():
            parse_and_load_dotenv(p, override=False)
            return p
    return None


def read_utf8(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def write_utf8(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


def render_template(template_name: str, variables: dict[str, str]) -> str:
    tpl_path = PROMPTS_DIR / template_name
    if not tpl_path.is_file():
        raise FileNotFoundError(f"Prompt 模板不存在：{tpl_path}")
    text = read_utf8(tpl_path)
    for key, val in variables.items():
        text = text.replace(f"{{{{{key}}}}}", str(val))
    return text


def number_lines(text: str) -> str:
    return "\n".join(f"L{idx}: {line}" for idx, line in enumerate(text.splitlines(), 1))


def extract_json_payload(raw_text: str) -> dict[str, Any]:
    """容错解析模型返回的 JSON（自动剥离 Markdown 代码围栏）。"""
    cleaned = raw_text.strip()
    fence_match = re.search(r"```(?:json)?\s*(\{.*\})\s*```", cleaned, re.DOTALL)
    if fence_match:
        cleaned = fence_match.group(1)
    else:
        brace_start = cleaned.find("{")
        brace_end = cleaned.rfind("}")
        if brace_start != -1 and brace_end != -1 and brace_end > brace_start:
            cleaned = cleaned[brace_start : brace_end + 1]
    return json.loads(cleaned)


def strip_markdown_fence(text: str) -> str:
    s = text.strip()
    if s.startswith("```") and s.endswith("```"):
        lines = s.splitlines()
        if len(lines) >= 3:
            return "\n".join(lines[1:-1]).strip() + "\n"
    return s + "\n"


def update_run_meta(story_dir: Path, stage: str, info: dict[str, Any]) -> None:
    meta_path = story_dir / "run_meta.json"
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(read_utf8(meta_path))
        except json.JSONDecodeError:
            meta = {}
    history = meta.setdefault("stages", {})
    history[stage] = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        **info,
    }
    write_utf8(meta_path, json.dumps(meta, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------------------
# 纯标准库 HTTP JSON 客户端 + LLM 适配层（原生 Gemini REST + OpenAI 兼容中转）
# ---------------------------------------------------------------------------
def http_post_json(
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout: int,
    proxy_url: str = "",
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")

    if proxy_url:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
        )
    else:
        # 自动继承系统环境变量 HTTP_PROXY / HTTPS_PROXY
        opener = urllib.request.build_opener()

    try:
        with opener.open(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw)
    except urllib.error.HTTPError as err:
        err_body = err.read().decode("utf-8", errors="replace")[:500]
        raise RuntimeError(f"HTTP {err.code}: {err_body}") from err
    except urllib.error.URLError as err:
        raise RuntimeError(f"网络请求失败：{err.reason}") from err


class LLMClient:
    def __init__(self, workspace: Path | None = None, env_file: str | None = None) -> None:
        self.workspace = workspace
        self.loaded_env_file = load_env(workspace=workspace, env_file=env_file)
        self.provider = os.getenv("API_PROVIDER", "gemini").strip().lower()
        self.timeout = int(os.getenv("REQUEST_TIMEOUT", "240"))
        self.max_retries = int(os.getenv("MAX_RETRIES", "3"))
        self.max_output_tokens = int(os.getenv("MAX_OUTPUT_TOKENS", "16384"))

        self.proxy_url = os.getenv("PROXY_URL", "").strip()
        self.proxy_configured = bool(
            self.proxy_url
            or os.getenv("HTTPS_PROXY")
            or os.getenv("HTTP_PROXY")
            or os.getenv("https_proxy")
            or os.getenv("http_proxy")
        )

        if self.provider == "gemini":
            self.api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
            self.base_url = os.getenv(
                "GEMINI_BASE_URL", "https://generativelanguage.googleapis.com/v1beta"
            ).rstrip("/")
            self.default_model = os.getenv("GEMINI_MODEL", "gemini-2.5-pro").strip()
            self.audit_model = os.getenv("GEMINI_AUDIT_MODEL", "").strip() or self.default_model
            self.safety_threshold = os.getenv("GEMINI_SAFETY_THRESHOLD", "BLOCK_ONLY_HIGH").strip()
        elif self.provider == "openai_compat":
            self.api_key = os.getenv("OPENAI_API_KEY", "")
            self.base_url = os.getenv("OPENAI_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/")
            self.default_model = os.getenv("OPENAI_MODEL", "google/gemini-2.5-pro").strip()
            self.audit_model = os.getenv("OPENAI_AUDIT_MODEL", "").strip() or self.default_model
            self.safety_threshold = ""
        else:
            raise ValueError(f"不支持的 API_PROVIDER: {self.provider}（仅支持 gemini 或 openai_compat）")

    def inspect_safe(self) -> dict[str, Any]:
        """返回脱敏配置摘要（绝不包含 API Key 明文）。"""
        return {
            "workspace": str(self.workspace) if self.workspace else None,
            "env_file_loaded": str(self.loaded_env_file) if self.loaded_env_file else None,
            "provider": self.provider,
            "base_url": self.base_url,
            "model": self.default_model,
            "audit_model": self.audit_model,
            "api_key_configured": bool(self.api_key),
            "proxy_configured": self.proxy_configured,
            "safety_threshold": self.safety_threshold or None,
            "prompts_dir": str(PROMPTS_DIR),
            "style_bible": str(STYLE_BIBLE_PATH),
        }

    def require_key(self) -> None:
        if not self.api_key:
            env_hint = "GEMINI_API_KEY" if self.provider == "gemini" else "OPENAI_API_KEY"
            target_env = (self.workspace / ".env") if self.workspace else (Path.cwd() / ".env")
            raise RuntimeError(
                f"未检测到 {env_hint}。\n"
                f"请先复制 {ENV_EXAMPLE_PATH} 为 {target_env} 并填入 API Key，\n"
                f"或改用 `export-prompts` 命令导出完整提示词到网页版 Gemini 手动运行。"
            )

    def generate(
        self,
        prompt: str,
        *,
        temperature: float = 0.7,
        use_audit_model: bool = False,
        expect_json: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        self.require_key()
        model = self.audit_model if use_audit_model else self.default_model
        t0 = time.time()

        last_err: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                if self.provider == "gemini":
                    text, usage = self._call_gemini(
                        model=model,
                        prompt=prompt,
                        temperature=temperature,
                        expect_json=expect_json,
                    )
                else:
                    text, usage = self._call_openai_compat(
                        model=model,
                        prompt=prompt,
                        temperature=temperature,
                        expect_json=expect_json,
                    )
                elapsed = round(time.time() - t0, 2)
                return text, {
                    "provider": self.provider,
                    "model": model,
                    "elapsed_sec": elapsed,
                    "usage": usage,
                }
            except Exception as exc:
                last_err = exc
                if attempt < self.max_retries:
                    wait = 2 ** attempt
                    print(f"  [重试 {attempt}/{self.max_retries}] 调用失败：{exc}，{wait}s 后重试…", file=sys.stderr)
                    time.sleep(wait)
        raise RuntimeError(f"连续 {self.max_retries} 次调用失败：{last_err}") from last_err

    def _call_gemini(
        self,
        *,
        model: str,
        prompt: str,
        temperature: float,
        expect_json: bool,
    ) -> tuple[str, dict[str, Any]]:
        url = f"{self.base_url}/models/{model}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key,
            "User-Agent": "folklore-novel-pipeline/2.0",
        }
        gen_cfg: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": self.max_output_tokens,
        }
        if expect_json:
            gen_cfg["responseMimeType"] = "application/json"

        payload: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        if self.safety_threshold:
            payload["safetySettings"] = [
                {"category": cat, "threshold": self.safety_threshold}
                for cat in [
                    "HARM_CATEGORY_HARASSMENT",
                    "HARM_CATEGORY_HATE_SPEECH",
                    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
                    "HARM_CATEGORY_DANGEROUS_CONTENT",
                ]
            ]

        body = http_post_json(url, headers, payload, self.timeout, self.proxy_url)
        candidates = body.get("candidates") or []
        if not candidates:
            block = body.get("promptFeedback", {})
            raise RuntimeError(f"Gemini 未返回候选文本（可能被安全策略拦截）：{block}")

        parts = candidates[0].get("content", {}).get("parts", [])
        text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
        if not text.strip():
            finish = candidates[0].get("finishReason")
            raise RuntimeError(f"Gemini 返回空文本，finishReason={finish}")

        usage_raw = body.get("usageMetadata", {})
        usage = {
            "prompt_tokens": usage_raw.get("promptTokenCount"),
            "output_tokens": usage_raw.get("candidatesTokenCount"),
            "total_tokens": usage_raw.get("totalTokenCount"),
        }
        return text, usage

    def _call_openai_compat(
        self,
        *,
        model: str,
        prompt: str,
        temperature: float,
        expect_json: bool,
    ) -> tuple[str, dict[str, Any]]:
        url = f"{self.base_url}/chat/completions"
        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": "folklore-novel-pipeline/2.0",
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "max_tokens": self.max_output_tokens,
        }
        if expect_json:
            payload["response_format"] = {"type": "json_object"}

        body = http_post_json(url, headers, payload, self.timeout, self.proxy_url)
        choices = body.get("choices") or []
        if not choices:
            raise RuntimeError(f"接口未返回 choices：{str(body)[:400]}")
        text = choices[0].get("message", {}).get("content", "")
        if not text.strip():
            raise RuntimeError("接口返回空文本")
        usage_raw = body.get("usage", {})
        usage = {
            "prompt_tokens": usage_raw.get("prompt_tokens"),
            "output_tokens": usage_raw.get("completion_tokens"),
            "total_tokens": usage_raw.get("total_tokens"),
        }
        return text, usage


# ---------------------------------------------------------------------------
# 各阶段 Prompt 拼装（在线运行与离线导出共享同一份逻辑）
# ---------------------------------------------------------------------------
def load_story_seed(story_dir: Path) -> dict[str, Any]:
    seed_path = story_dir / "story.json"
    if not seed_path.is_file():
        raise FileNotFoundError(
            f"未找到选题文件：{seed_path}\n请先执行 `pipeline.py init` 创建故事目录。"
        )
    return json.loads(read_utf8(seed_path))


def build_stage_prompt(story_dir: Path, stage: str) -> str:
    style_bible = read_utf8(STYLE_BIBLE_PATH)

    if stage == "outline":
        seed = load_story_seed(story_dir)
        return render_template(
            "01_outline.md",
            {
                "STYLE_BIBLE": style_bible,
                "GENRE": seed.get("genre", DEFAULT_GENRE),
                "TOPIC": seed.get("topic", ""),
                "TARGET_WORDS": str(seed.get("target_words", 5000)),
                "EXTRA_NOTES": seed.get("extra_notes", "无"),
            },
        )

    if stage == "draft":
        seed = load_story_seed(story_dir)
        outline_path = story_dir / "01_outline.md"
        if not outline_path.is_file():
            raise FileNotFoundError(f"缺少细纲文件：{outline_path}，请先运行 outline 阶段。")
        return render_template(
            "02_draft.md",
            {
                "STYLE_BIBLE": style_bible,
                "OUTLINE": read_utf8(outline_path),
                "TARGET_WORDS": str(seed.get("target_words", 5000)),
            },
        )

    if stage == "audit":
        outline_path = story_dir / "01_outline.md"
        draft_path = story_dir / "02_draft.md"
        if not draft_path.is_file():
            raise FileNotFoundError(f"缺少初稿文件：{draft_path}，请先运行 draft 阶段。")
        draft_text = read_utf8(draft_path)
        script_data = detect_novel.analyze_text(draft_text, draft_path.name)
        script_report = detect_novel.format_report(script_data)
        outline_text = read_utf8(outline_path) if outline_path.is_file() else "（未提供细纲）"
        return render_template(
            "03_semantic_audit.md",
            {
                "OUTLINE": outline_text,
                "SCRIPT_REPORT": script_report,
                "NUMBERED_DRAFT": number_lines(draft_text),
            },
        )

    if stage == "revise":
        draft_path = story_dir / "02_draft.md"
        audit_path = story_dir / "03_audit_report.md"
        if not draft_path.is_file():
            raise FileNotFoundError(f"缺少初稿文件：{draft_path}")
        if not audit_path.is_file():
            raise FileNotFoundError(f"缺少审计报告：{audit_path}，请先运行 audit 阶段。")
        return render_template(
            "04_surgical_revise.md",
            {
                "STYLE_BIBLE": style_bible,
                "FIX_PLAN": read_utf8(audit_path),
                "DRAFT": read_utf8(draft_path),
            },
        )

    raise ValueError(f"未知阶段：{stage}")


# ---------------------------------------------------------------------------
# 阶段执行函数
# ---------------------------------------------------------------------------
def run_outline(story_dir: Path, client: LLMClient, force: bool, dry_run: bool) -> None:
    out_path = story_dir / "01_outline.md"
    if out_path.is_file() and not force:
        print(f"[outline] 已存在 {out_path.name}，跳过（加 --force 可覆盖）。")
        return

    prompt = build_stage_prompt(story_dir, "outline")
    if dry_run:
        print(f"[dry-run][outline] Prompt 拼装成功，长度 {len(prompt)} 字符。")
        return

    temp = float(os.getenv("TEMPERATURE_OUTLINE", "0.75"))
    print(f"[outline] 正在调用 {client.provider}/{client.default_model} 生成民俗细纲…")
    text, info = client.generate(prompt, temperature=temp)
    write_utf8(out_path, strip_markdown_fence(text))
    update_run_meta(story_dir, "outline", info)
    print(f"[outline] 完成 -> {out_path}（耗时 {info['elapsed_sec']}s，tokens={info['usage']}）")


def run_draft(story_dir: Path, client: LLMClient, force: bool, dry_run: bool) -> None:
    out_path = story_dir / "02_draft.md"
    if out_path.is_file() and not force:
        print(f"[draft] 已存在 {out_path.name}，跳过（加 --force 可覆盖）。")
        return

    prompt = build_stage_prompt(story_dir, "draft")
    if dry_run:
        print(f"[dry-run][draft] Prompt 拼装成功，长度 {len(prompt)} 字符。")
        return

    temp = float(os.getenv("TEMPERATURE_DRAFT", "0.85"))
    print(f"[draft] 正在调用 {client.provider}/{client.default_model} 生成短篇初稿…")
    text, info = client.generate(prompt, temperature=temp)
    cleaned = strip_markdown_fence(text)
    write_utf8(out_path, cleaned)
    hanzi = detect_novel.count_hanzi(cleaned)
    info["hanzi"] = hanzi
    update_run_meta(story_dir, "draft", info)
    print(f"[draft] 完成 -> {out_path}（{hanzi} 汉字，耗时 {info['elapsed_sec']}s）")


def compose_audit_markdown(
    script_report: str, semantic: dict[str, Any] | None, raw_fallback: str | None = None
) -> str:
    parts = [script_report, "", "---", "", "## 二、模型语义四查（逻辑 / 时代穿帮 / Show-Tell / 结尾纯度）", ""]
    if semantic:
        parts.append(f"- **终审总评**：{semantic.get('overall_verdict', '（无）')}")
        parts.append("")
        must_fix = semantic.get("must_fix") or []
        if must_fix:
            parts.append("### 必改清单（供 revise 阶段定点手术）")
            for item in must_fix:
                parts.append(
                    f"- **[{item.get('id', '?')} · {item.get('category', '')}] L{item.get('line', '?')}**："
                    f"`{item.get('original_quote', '')}`"
                )
                parts.append(f"  - 问题：{item.get('problem', '')}")
                parts.append(f"  - 最小改法：{item.get('minimal_fix', '')}")
        else:
            parts.append("- 语义层未发现必改硬伤。")

        keep = semantic.get("keep_as_is") or []
        if keep:
            parts.append("")
            parts.append("### 复核保留项（防止过度改写）")
            for item in keep:
                parts.append(f"- L{item.get('line', '?')}：{item.get('note', '')}")
    elif raw_fallback:
        parts.append("（模型返回的 JSON 解析失败，保留原始审稿内容如下）")
        parts.append("")
        parts.append(raw_fallback)
    return "\n".join(parts) + "\n"


def run_audit(story_dir: Path, client: LLMClient, force: bool, dry_run: bool, script_only: bool) -> None:
    draft_path = story_dir / "02_draft.md"
    if not draft_path.is_file():
        raise FileNotFoundError(f"缺少初稿文件：{draft_path}")

    report_path = story_dir / "03_audit_report.md"
    if report_path.is_file() and not force:
        print(f"[audit] 已存在 {report_path.name}，跳过（加 --force 可覆盖）。")
        return

    # 第一层：必跑零成本本地脚本检测
    draft_text = read_utf8(draft_path)
    script_data = detect_novel.analyze_text(draft_text, draft_path.name)
    if not dry_run:
        write_utf8(story_dir / "before.json", json.dumps(script_data, ensure_ascii=False, indent=2))
    script_report = detect_novel.format_report(script_data)
    print(
        f"[audit] 脚本层完成：A级={script_data['summary']['A级硬毒瘤总数']}，"
        f"B级={script_data['summary']['B级句法瑕疵总数']}，"
        f"弱副词={script_data['summary']['弱副词总密度/千旁白字']}/千字"
    )

    if script_only:
        if not dry_run:
            write_utf8(report_path, script_report + "\n")
            print(f"[audit] --script-only 模式已写入：{report_path}")
        return

    prompt = build_stage_prompt(story_dir, "audit")
    if dry_run:
        print(f"[dry-run][audit] 语义审稿 Prompt 拼装成功，长度 {len(prompt)} 字符。")
        return

    temp = float(os.getenv("TEMPERATURE_AUDIT", "0.20"))
    print(f"[audit] 正在调用 {client.provider}/{client.audit_model} 执行语义四查…")
    raw_text, info = client.generate(
        prompt, temperature=temp, use_audit_model=True, expect_json=True
    )

    semantic_obj: dict[str, Any] | None = None
    fallback: str | None = None
    try:
        semantic_obj = extract_json_payload(raw_text)
        write_utf8(
            story_dir / "semantic_audit.json",
            json.dumps(semantic_obj, ensure_ascii=False, indent=2),
        )
    except Exception as exc:
        print(f"  [警告] 语义审稿 JSON 解析失败（{exc}），已保留原文。", file=sys.stderr)
        fallback = raw_text

    full_report = compose_audit_markdown(script_report, semantic_obj, fallback)
    write_utf8(report_path, full_report)
    info["script_summary"] = script_data["summary"]
    info["must_fix_count"] = len((semantic_obj or {}).get("must_fix", []))
    update_run_meta(story_dir, "audit", info)
    print(
        f"[audit] 完成 -> {report_path}（语义必改 {info['must_fix_count']} 项，耗时 {info['elapsed_sec']}s）"
    )


def run_revise(story_dir: Path, client: LLMClient, force: bool, dry_run: bool) -> None:
    out_path = story_dir / "04_final.md"
    if out_path.is_file() and not force:
        print(f"[revise] 已存在 {out_path.name}，跳过（加 --force 可覆盖）。")
        return

    prompt = build_stage_prompt(story_dir, "revise")
    if dry_run:
        print(f"[dry-run][revise] 定点精修 Prompt 拼装成功，长度 {len(prompt)} 字符。")
        return

    temp = float(os.getenv("TEMPERATURE_REVISE", "0.35"))
    print(f"[revise] 正在调用 {client.provider}/{client.default_model} 执行最小改动精修…")
    text, info = client.generate(prompt, temperature=temp)
    final_text = strip_markdown_fence(text)
    write_utf8(out_path, final_text)

    # 自动复测并与 before.json 对比
    after_data = detect_novel.analyze_text(final_text, out_path.name)
    write_utf8(story_dir / "after.json", json.dumps(after_data, ensure_ascii=False, indent=2))

    before_path = story_dir / "before.json"
    before_data = json.loads(read_utf8(before_path)) if before_path.is_file() else None
    compare_md = detect_novel.format_report(after_data, before_data)
    write_utf8(story_dir / "05_recheck_report.md", compare_md + "\n")

    info["hanzi"] = after_data["meta"]["总汉字"]
    info["after_summary"] = after_data["summary"]
    update_run_meta(story_dir, "revise", info)
    print(f"[revise] 完成 -> {out_path}（{info['hanzi']} 汉字，耗时 {info['elapsed_sec']}s）")
    print(f"[revise] 复测对比报告已写入 -> {story_dir / '05_recheck_report.md'}")


# ---------------------------------------------------------------------------
# CLI 命令处理
# ---------------------------------------------------------------------------
def cmd_check_env(args: argparse.Namespace) -> None:
    ws = resolve_workspace(args.workspace)
    client = LLMClient(workspace=ws, env_file=args.env_file)
    info = client.inspect_safe()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return
    print("Gemini 小说生产管线 · 环境预检（脱敏）")
    print("-" * 48)
    for k, v in info.items():
        print(f"  {k:<20}: {v}")
    print("-" * 48)
    if info["api_key_configured"]:
        print("状态：API 模式就绪，可直接运行 `run` 执行远端 Gemini 管线。")
    else:
        print("状态：未配置 API Key（可选：复制 references/env.example 为 <workspace>/.env，")
        print("      或直接使用当前会话直写 / `export-prompts` 离线导出模式）。")


def cmd_init(args: argparse.Namespace) -> None:
    ws = resolve_workspace(args.workspace)
    slug = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fff-]", "_", args.slug.strip())
    story_dir = ws / "stories" / slug
    story_dir.mkdir(parents=True, exist_ok=True)
    seed_path = story_dir / "story.json"
    if seed_path.is_file() and not args.force:
        print(f"目录已存在选题卡：{seed_path}（如需覆盖请加 --force）")
        return

    seed = {
        "slug": slug,
        "genre": args.genre or DEFAULT_GENRE,
        "topic": args.topic,
        "target_words": args.words,
        "extra_notes": args.notes or "无",
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    write_utf8(seed_path, json.dumps(seed, ensure_ascii=False, indent=2))
    script_path = Path(__file__).resolve()
    print(f"已初始化短篇工程目录：{story_dir}")
    print(f"  下一步建议（先出细纲人工把关）：")
    print(f'  python "{script_path}" run "{story_dir}" --stage outline')
    print(f"  或离线导出 Prompt 到网页版 Gemini：")
    print(f'  python "{script_path}" export-prompts "{story_dir}" --stage outline')


def cmd_run(args: argparse.Namespace) -> None:
    story_dir = Path(args.story_dir).expanduser().resolve()
    if not story_dir.is_dir():
        raise FileNotFoundError(f"故事目录不存在：{story_dir}")

    ws = resolve_workspace(args.workspace) if args.workspace else infer_workspace_from_story(story_dir)
    client = LLMClient(workspace=ws, env_file=args.env_file)
    stages = (
        ["outline", "draft", "audit", "revise"]
        if args.stage == "all"
        else [args.stage]
    )

    for st in stages:
        if st == "outline":
            run_outline(story_dir, client, args.force, args.dry_run)
        elif st == "draft":
            run_draft(story_dir, client, args.force, args.dry_run)
        elif st == "audit":
            run_audit(story_dir, client, args.force, args.dry_run, args.script_only)
        elif st == "revise":
            run_revise(story_dir, client, args.force, args.dry_run)


def cmd_export_prompts(args: argparse.Namespace) -> None:
    story_dir = Path(args.story_dir).expanduser().resolve()
    export_dir = story_dir / "prompts_export"
    stages = (
        ["outline", "draft", "audit", "revise"]
        if args.stage == "all"
        else [args.stage]
    )
    for st in stages:
        try:
            prompt = build_stage_prompt(story_dir, st)
            out_file = export_dir / f"prompt_{st}.txt"
            write_utf8(out_file, prompt)
            print(f"[export] {st} -> {out_file}（{len(prompt)} 字符）")
        except FileNotFoundError as exc:
            print(f"[export] 跳过 {st}：{exc}")


def cmd_status(args: argparse.Namespace) -> None:
    targets: list[Path]
    if args.story_dir:
        targets = [Path(args.story_dir).expanduser().resolve()]
    else:
        ws = resolve_workspace(args.workspace)
        stories_root = ws / "stories"
        targets = sorted(p for p in stories_root.iterdir() if p.is_dir()) if stories_root.is_dir() else []

    if not targets:
        print("尚无任何故事目录。")
        return

    print(f"{'目录':<22} {'细纲':^4} {'初稿':^4} {'审稿':^4} {'定稿':^4} {'终稿字数':>8} {'A/B瑕疵':>9}")
    print("-" * 68)
    for d in targets:
        f1 = "✓" if (d / "01_outline.md").is_file() else "-"
        f2 = "✓" if (d / "02_draft.md").is_file() else "-"
        f3 = "✓" if (d / "03_audit_report.md").is_file() else "-"
        f4 = "✓" if (d / "04_final.md").is_file() else "-"

        words_s = "-"
        ab_s = "-"
        target_doc = d / "04_final.md" if (d / "04_final.md").is_file() else (
            d / "02_draft.md" if (d / "02_draft.md").is_file() else None
        )
        if target_doc:
            res = detect_novel.analyze_text(read_utf8(target_doc), target_doc.name)
            words_s = str(res["meta"]["总汉字"])
            ab_s = f"{res['summary']['A级硬毒瘤总数']}/{res['summary']['B级句法瑕疵总数']}"
        print(f"{d.name:<22} {f1:^4} {f2:^4} {f3:^4} {f4:^4} {words_s:>8} {ab_s:>9}")


def main() -> None:
    parser = argparse.ArgumentParser(description="古代民俗志怪短篇 · Gemini 零依赖生产管线")
    sub = parser.add_subparsers(dest="command", required=True)

    p_chk = sub.add_parser("check-env", help="安全预检 API Key、模型与代理配置（不暴露密钥）")
    p_chk.add_argument("--workspace", help="小说工作目录（含 stories/ 与可选 .env）")
    p_chk.add_argument("--env-file", help="显式指定 .env 文件路径")
    p_chk.add_argument("--json", action="store_true", help="输出 JSON 格式")
    p_chk.set_defaults(func=cmd_check_env)

    p_init = sub.add_parser("init", help="初始化新短篇目录与 story.json")
    p_init.add_argument("--slug", required=True, help="目录标识，如 01_ye_du_chuan")
    p_init.add_argument("--topic", required=True, help="核心选题与民俗怪谈灵感")
    p_init.add_argument("--workspace", help="小说输出工作目录（默认当前目录或 ./novel）")
    p_init.add_argument("--genre", default=DEFAULT_GENRE, help="题材风味说明")
    p_init.add_argument("--words", type=int, default=5000, help="目标汉字数（默认 5000）")
    p_init.add_argument("--notes", default="", help="补充要求")
    p_init.add_argument("--force", action="store_true", help="覆盖已有 story.json")
    p_init.set_defaults(func=cmd_init)

    p_run = sub.add_parser("run", help="执行指定阶段或全流程")
    p_run.add_argument("story_dir", help="故事目录路径")
    p_run.add_argument(
        "--stage",
        choices=["outline", "draft", "audit", "revise", "all"],
        default="outline",
        help="执行阶段（默认先停在 outline 供人工把关）",
    )
    p_run.add_argument("--workspace", help="可选：显式指定 .env 所在工作目录")
    p_run.add_argument("--env-file", help="可选：显式指定 .env 文件路径")
    p_run.add_argument("--force", action="store_true", help="强制覆盖已有阶段产物")
    p_run.add_argument("--dry-run", action="store_true", help="仅校验 Prompt 拼装，不发起 API 请求")
    p_run.add_argument("--script-only", action="store_true", help="audit 阶段仅跑本地脚本检测")
    p_run.set_defaults(func=cmd_run)

    p_exp = sub.add_parser("export-prompts", help="离线导出拼装好的 Prompt（无 API Key 也能用）")
    p_exp.add_argument("story_dir", help="故事目录路径")
    p_exp.add_argument(
        "--stage",
        choices=["outline", "draft", "audit", "revise", "all"],
        default="all",
        help="要导出的阶段",
    )
    p_exp.set_defaults(func=cmd_export_prompts)

    p_st = sub.add_parser("status", help="查看短篇进度与去 AI 味质检总览")
    p_st.add_argument("story_dir", nargs="?", help="可选：指定单个故事目录")
    p_st.add_argument("--workspace", help="可选：指定小说工作目录")
    p_st.set_defaults(func=cmd_status)

    args = parser.parse_args()
    try:
        args.func(args)
    except Exception as exc:
        print(f"执行中止：{exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
