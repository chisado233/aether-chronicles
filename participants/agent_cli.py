# -*- coding: utf-8 -*-
"""
Embodied Agent CLI participant mode: isolated per-actor sandbox + headless
adapters for 10 local Agent CLIs and ``custom_cmd``.

Security & runtime guarantees:
- Strict fog-of-war physical isolation: every ``agent_cli`` seat is locked to
  ``runs/<run_id>/sandboxes/<actor_id>/`` with a persistent ``private_notes/``
  directory; master ledger paths and other actors' secrets are never written.
- Zero visible console windows on Windows: every subprocess call passes
  ``creationflags=0x08000000`` (``CREATE_NO_WINDOW``).
- Any timeout, non-zero exit code, ``is_error=true``, or empty output raises
  ``SeatPausedError`` so the simulation seals cleanly.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from typing import Any

from .base import (
    EncounterContext,
    ParticipantReply,
    SeatPausedError,
    TurnContext,
)

CREATE_NO_WINDOW = 0x08000000
SUBPROCESS_CREATION_FLAGS = CREATE_NO_WINDOW if os.name == "nt" else 0

SUPPORTED_CLI_PROVIDERS: tuple[str, ...] = (
    "claude",
    "codex",
    "agy",
    "kimi",
    "opencode",
    "qodercn",
    "zcode",
    "dsh",
    "mcode",
    "codebuddy",
    "custom_cmd",
)

_SAFE_ACTOR_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$")
_MAX_INLINE_PROMPT_CHARS = 24000
_WORLD_RULES_PLACEHOLDER = "<!-- WORLD_RULES_PLACEHOLDER -->"


def _extract_unread_inbox_lines(inbox_md: str, max_lines: int = 10) -> str:
    """Extract only unread message lines from inbox markdown to avoid repeating full history."""
    unread = [
        line.strip()
        for line in (inbox_md or "").splitlines()
        if "[未读]" in line
    ]
    if not unread:
        return ""
    return "\n".join(unread[-max_lines:])


def _assemble_bounded_prompt(
    head_parts: list[str],
    middle_label: str,
    middle_body: str,
    tail_parts: list[str],
    *,
    max_chars: int = _MAX_INLINE_PROMPT_CHARS,
    ellipsis_note: str = "\n\n…（中间简报较长已节选，完整状态请见当前目录 CURRENT_STATUS.md）",
) -> str:
    """Assemble an inline CLI prompt while strictly preserving head identity and ALL tail blocks.

    When total length exceeds ``max_chars``, trims ONLY the middle ``middle_body``
    (e.g. ``briefing_md``) so unread inbox reminders, live encounter transcripts,
    turn prompts, and reply instructions at the tail are NEVER silently dropped.
    """
    head_str = "\n\n".join(p for p in head_parts if p and p.strip())
    tail_str = "\n\n".join(p for p in tail_parts if p and p.strip())
    body = (middle_body or "").strip()
    middle_full = f"{middle_label}\n{body}" if body else ""

    full = "\n\n".join(p for p in (head_str, middle_full, tail_str) if p)
    if len(full) <= max_chars:
        return full

    sep_overhead = (2 if head_str and middle_full else 0) + (2 if middle_full and tail_str else 0) + (2 if not middle_full and head_str and tail_str else 0)
    avail = max_chars - len(head_str) - len(tail_str) - len(middle_label) - 1 - len(ellipsis_note) - sep_overhead - 8
    if body:
        if avail >= 200:
            trimmed_middle = f"{middle_label}\n{body[:avail].rstrip()}{ellipsis_note}"
        else:
            trimmed_middle = f"{middle_label}\n{ellipsis_note.strip()}"
    else:
        trimmed_middle = ""

    return "\n\n".join(p for p in (head_str, trimmed_middle, tail_str) if p)

_NON_RETRYABLE_CLI_ERROR_TOKENS: tuple[str, ...] = (
    "unauthorized",
    "invalid api key",
    "authentication",
    "auth failed",
    "not logged in",
    "token expired",
    "forbidden",
    "unsupported cli_provider",
    "unknown model",
    "model not found",
    "permission denied",
    "usage limit",
    "quota exceeded",
    "insufficient quota",
)

_RETRYABLE_CLI_ERROR_TOKENS: tuple[str, ...] = (
    "timed out",
    "timeout",
    "econnreset",
    "econnrefused",
    "etimedout",
    "enotfound",
    "network",
    "connection",
    "connect",
    "proxy",
    "socket",
    "reset by peer",
    "broken pipe",
    "eof",
    "tls",
    "ssl",
    "dns",
    "429",
    "500",
    "502",
    "503",
    "504",
    "529",
    "rate limit",
    "rate_limit",
    "overloaded",
    "unavailable",
    "temporarily",
    "fetch failed",
    "bad gateway",
    "gateway",
    "service",
    "try again",
    "empty output",
    "returned empty",
    "internal error",
    "upstream",
)


def _is_retryable_cli_error(reason: str) -> bool:
    low = str(reason or "").lower()
    if any(tok in low for tok in _NON_RETRYABLE_CLI_ERROR_TOKENS):
        return False
    return any(tok in low for tok in _RETRYABLE_CLI_ERROR_TOKENS)


def _validate_actor_id(actor_id: str) -> str:
    clean = str(actor_id or "").strip()
    if not clean or ".." in clean or "/" in clean or "\\" in clean or not _SAFE_ACTOR_ID_RE.match(clean):
        raise ValueError(f"Unsafe actor_id for sandbox directory: {actor_id!r}")
    return clean


def _format_transcript(transcript: list[dict[str, Any]]) -> str:
    if not transcript:
        return "（这是开场第一句，尚无先前对话。）"
    lines: list[str] = []
    for idx, entry in enumerate(transcript, start=1):
        if not isinstance(entry, dict):
            lines.append(f"{idx}. {entry}")
            continue
        speaker = (
            entry.get("speaker_name")
            or entry.get("actor_name")
            or entry.get("speaker")
            or entry.get("actor_id")
            or "未知角色"
        )
        content = (
            entry.get("text")
            or entry.get("content")
            or entry.get("line")
            or entry.get("raw_text")
            or ""
        )
        lines.append(f"{idx}. {speaker}：{str(content).strip()}")
    return "\n".join(lines)


def _resolve_agy_bin() -> str:
    found = shutil.which("agy.exe") or shutil.which("agy")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        cand = pathlib.Path(local_app) / "agy" / "bin" / "agy.exe"
        if cand.is_file():
            return str(cand)
    return "agy.exe"


def _resolve_codex_bin() -> str:
    found = shutil.which("codex.exe") or shutil.which("codex")
    if found:
        return found
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        c_dir = pathlib.Path(local_app) / "OpenAI" / "Codex" / "bin"
        if c_dir.is_dir():
            cands = sorted(c_dir.rglob("codex.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
            if cands:
                return str(cands[0])
    return "codex"


def _resolve_dsh_script() -> pathlib.Path | None:
    env_path = os.environ.get("DSH_RUNNER_SCRIPT", "").strip()
    if env_path:
        cand = pathlib.Path(env_path)
        if cand.is_file():
            return cand
    found = shutil.which("run-dsh.ps1")
    return pathlib.Path(found) if found else None


def _split_custom_cmd_template(template: str) -> list[str]:
    """Split a command template while preserving Windows backslashes safely."""
    raw_tokens = shlex.split(template, posix=False)
    cleaned: list[str] = []
    for tok in raw_tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            cleaned.append(tok[1:-1])
        else:
            cleaned.append(tok)
    return cleaned


def _substitute_placeholders(
    tokens: list[str],
    *,
    sandbox_dir: str,
    prompt_file: str,
    output_file: str,
    model: str,
    prompt_text: str,
) -> list[str]:
    replacements = {
        "{sandbox}": sandbox_dir,
        "{prompt_file}": prompt_file,
        "{output_file}": output_file,
        "{model}": model,
        "{prompt}": prompt_text,
        "{python}": sys.executable,
    }
    out: list[str] = []
    for tok in tokens:
        val = str(tok)
        for placeholder, target in replacements.items():
            if placeholder in val:
                val = val.replace(placeholder, target)
        out.append(val)
    return out


def _has_flag(args: list[str], prefix: str) -> bool:
    for arg in args:
        if arg == prefix or arg.startswith(prefix + "="):
            return True
    return False


def build_cli_command(
    provider: str,
    model: str,
    sandbox_dir: str | pathlib.Path,
    prompt_text: str,
    prompt_file: str | pathlib.Path,
    output_file: str | pathlib.Path,
    custom_cmd: str | list[str] | None = None,
    extra_args: list[str] | None = None,
    effort: str = "",
) -> list[str]:
    """Build the headless CLI argv list for any of the 10 local CLIs or ``custom_cmd``."""
    prov = str(provider or "").strip().lower()
    mdl = str(model or "").strip()
    eff_clean = str(effort or "").strip()
    sb_str = str(sandbox_dir)
    pf_str = str(prompt_file)
    of_str = str(output_file)
    extras = [str(x) for x in (extra_args or [])]

    if prov == "custom_cmd":
        if not custom_cmd:
            raise ValueError("custom_cmd provider requires a non-empty custom_cmd template")
        if isinstance(custom_cmd, str):
            base_tokens = _split_custom_cmd_template(custom_cmd)
        elif isinstance(custom_cmd, (list, tuple)):
            base_tokens = [str(x) for x in custom_cmd]
        else:
            raise ValueError(f"Unsupported custom_cmd type: {type(custom_cmd).__name__}")
        cmd = _substitute_placeholders(
            base_tokens,
            sandbox_dir=sb_str,
            prompt_file=pf_str,
            output_file=of_str,
            model=mdl,
            prompt_text=prompt_text,
        )
        if extras:
            cmd.extend(extras)
        return cmd

    if prov == "claude":
        cmd = ["claude", "-p", "--output-format", "json"]
        if mdl:
            cmd.extend(["--model", mdl])
        if eff_clean and not _has_flag(extras, "--effort"):
            cmd.extend(["--effort", eff_clean])
        if not _has_flag(extras, "--tools"):
            cmd.append("--tools=")
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    if prov == "codex":
        use_effort = eff_clean or "low"
        cmd = [_resolve_codex_bin(), "-a", "never", "exec"]
        if mdl:
            cmd.extend(["-m", mdl])
        if not any("model_reasoning_effort" in x for x in extras):
            cmd.extend(["-c", f'model_reasoning_effort="{use_effort}"'])
        cmd.extend(["-c", "mcp_servers={}"])
        if not _has_flag(extras, "--sandbox"):
            cmd.extend(["--sandbox", "read-only"])
        cmd.extend(["--skip-git-repo-check", "-C", sb_str, "--json"])
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    if prov == "agy":
        use_model = mdl or "gemini-4-argon-low"
        if eff_clean:
            use_effort = eff_clean
        elif use_model.endswith("-high"):
            use_effort = "high"
        elif use_model.endswith("-medium"):
            use_effort = "medium"
        else:
            use_effort = "low"
        cmd = [_resolve_agy_bin(), "--mode=plan", "--model", use_model]
        if not _has_flag(extras, "--effort"):
            cmd.extend(["--effort", use_effort])
        cmd.extend(["--output-format", "json"])
        cmd.extend(extras)
        cmd.extend(["-p", prompt_text])
        return cmd

    if prov == "kimi":
        kimi_model = mdl if "/" in mdl else f"local-9100/{mdl or 'k3.1-pro'}"
        cmd = ["kimi", "-m", kimi_model, "-p", prompt_text, "--output-format", "stream-json"]
        cmd.extend(extras)
        return cmd

    if prov == "opencode":
        oc_model = mdl if "/" in mdl else f"local-9100/{mdl or 'auto'}"
        cmd = [
            "opencode",
            "run",
            "--dir",
            sb_str,
            "--agent",
            "plan",
            "--format",
            "json",
            "-m",
            oc_model,
        ]
        if eff_clean and not _has_flag(extras, "--variant"):
            cmd.extend(["--variant", eff_clean])
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    if prov == "qodercn":
        cmd = ["qodercn", "--cwd", sb_str]
        if mdl:
            cmd.extend(["-m", mdl])
        if eff_clean and not _has_flag(extras, "--reasoning-effort"):
            cmd.extend(["--reasoning-effort", eff_clean])
        cmd.extend(
            [
                "--permission-mode",
                "dont_ask",
                "--no-session-persistence",
                "--output-format",
                "json",
            ]
        )
        # Keep extra_args (such as --tools) strictly after -m / --reasoning-effort and right before -p.
        cmd.extend(extras)
        cmd.extend(["-p", prompt_text])
        return cmd

    if prov == "zcode":
        cmd = ["zcode", "--cwd", sb_str, "--mode", "plan", "--json", "--no-color"]
        cmd.extend(extras)
        cmd.extend(["-p", prompt_text])
        return cmd

    if prov == "dsh":
        use_effort = eff_clean or "low"
        dsh_script = _resolve_dsh_script()
        if dsh_script is not None:
            pwsh = shutil.which("pwsh") or shutil.which("powershell") or "pwsh"
            cmd = [
                pwsh,
                "-NoLogo",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(dsh_script),
                "-WorkingDirectory",
                sb_str,
                "-Model",
                mdl or "deepseek-flash",
                "-Effort",
                use_effort,
                "-Task",
                prompt_text,
                "-Json",
            ]
            cmd.extend(extras)
            return cmd
        cmd = ["dsh", "headless", "--json"]
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    if prov == "mcode":
        cmd = ["mcode", "exec", "--cwd", sb_str]
        if not _has_flag(extras, "--mode"):
            cmd.extend(["--mode", "lightweight"])
        if mdl:
            cmd.extend(["--model", mdl])
        if eff_clean and not _has_flag(extras, "--effort"):
            cmd.extend(["--effort", eff_clean])
        cmd.extend(["--output-format", "json"])
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    if prov == "codebuddy":
        cmd = ["codebuddy", "-p", "--permission-mode", "dontAsk"]
        if not _has_flag(extras, "--tools"):
            cmd.extend(["--tools", "Read,Glob,Grep"])
        if mdl:
            cmd.extend(["--model", mdl])
        if eff_clean and not _has_flag(extras, "--effort"):
            cmd.extend(["--effort", eff_clean])
        cmd.extend(["--output-format", "json"])
        cmd.extend(extras)
        cmd.append(prompt_text)
        return cmd

    raise ValueError(
        f"Unsupported cli_provider {provider!r}; supported: {', '.join(SUPPORTED_CLI_PROVIDERS)}"
    )


def _extract_text_from_content(content: Any) -> str:
    """Extract plain text from a string or Anthropic/OpenAI-style content block list."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict):
                itype = str(item.get("type") or "").lower()
                # Skip reasoning/thinking blocks; keep textual answers.
                if itype in ("thinking", "think", "reasoning"):
                    continue
                if itype in ("text", "output_text", ""):
                    txt = item.get("text") or item.get("content") or ""
                    if isinstance(txt, str) and txt:
                        parts.append(txt)
        return "".join(parts).strip()
    if isinstance(content, dict):
        if isinstance(content.get("text"), str):
            return content["text"].strip()
        if "content" in content:
            return _extract_text_from_content(content["content"])
    return ""


def _parse_json_records(stdout: str) -> list[dict[str, Any]]:
    """Parse stdout that contains a single JSON object, a JSON array, or JSONL records."""
    text = (stdout or "").strip()
    if not text:
        return []

    # 1. Try whole-document JSON first.
    try:
        doc = json.loads(text)
        if isinstance(doc, dict):
            return [doc]
        if isinstance(doc, list):
            return [item for item in doc if isinstance(item, dict)]
    except json.JSONDecodeError:
        pass

    # 2. Parse line-by-line JSONL (skipping non-JSON log prefixes if any).
    records: list[dict[str, Any]] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("data:"):
            line = line[5:].strip()
            if not line or line == "[DONE]":
                continue
        if not (line.startswith("{") or line.startswith("[")):
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(obj, dict):
            records.append(obj)
        elif isinstance(obj, list):
            records.extend(item for item in obj if isinstance(item, dict))
    return records


def _error_detail(obj: dict[str, Any]) -> str:
    for key in ("error", "message", "result", "detail", "reason", "status"):
        val = obj.get(key)
        if val:
            return str(val)[:220]
    return str(obj)[:220]


def _check_common_error(provider: str, obj: dict[str, Any], actor_id: str) -> None:
    if obj.get("is_error") is True:
        raise SeatPausedError(actor_id, f"{provider} reported is_error=true: {_error_detail(obj)}")
    otype = str(obj.get("type") or "").lower()
    if otype in ("error", "turn.failed", "failed"):
        raise SeatPausedError(actor_id, f"{provider} error event ({otype}): {_error_detail(obj)}")
    if obj.get("error"):
        raise SeatPausedError(actor_id, f"{provider} error payload: {_error_detail(obj)}")
    subtype = str(obj.get("subtype") or "").lower()
    if otype == "result" and subtype in ("error", "error_during_execution", "error_max_turns"):
        raise SeatPausedError(actor_id, f"{provider} result error ({subtype}): {_error_detail(obj)}")


def parse_cli_output(
    provider: str,
    stdout: str,
    stderr: str,
    returncode: int,
    output_file: str | pathlib.Path | None = None,
    actor_id: str = "cli_seat",
) -> str:
    """Parse stdout/output_file for any supported CLI provider or raise ``SeatPausedError``."""
    prov = str(provider or "").strip().lower()
    out_str = stdout or ""
    err_str = stderr or ""

    if returncode != 0:
        # Surface structured JSON error events from stdout (e.g., codex usage limit)
        # before falling back to generic stderr chatter such as "Reading additional input from stdin...".
        if prov != "custom_cmd":
            for rec in _parse_json_records(out_str):
                _check_common_error(prov, rec, actor_id)
        tail = (err_str.strip() or out_str.strip())[-260:]
        raise SeatPausedError(actor_id, f"{prov} exited with code {returncode}: {tail}")

    if prov == "custom_cmd":
        if output_file is not None:
            out_path = pathlib.Path(output_file)
            if out_path.is_file():
                file_text = out_path.read_text(encoding="utf-8", errors="replace").strip()
                if file_text:
                    return file_text
        stdout_text = out_str.strip()
        if stdout_text:
            return stdout_text
        raise SeatPausedError(actor_id, "custom_cmd produced empty output")

    records = _parse_json_records(out_str)
    if not records:
        snippet = (out_str.strip() or err_str.strip())[:200]
        raise SeatPausedError(actor_id, f"{prov} returned empty or non-JSON output: {snippet}")

    if prov in ("claude", "qodercn", "codebuddy"):
        # Inspect every record for errors first (codebuddy/claude may exit 0 on error).
        for rec in records:
            _check_common_error(prov, rec, actor_id)
        # Prefer explicit type="result" record.
        for rec in reversed(records):
            if str(rec.get("type") or "").lower() == "result":
                text = _extract_text_from_content(rec.get("result")) or _extract_text_from_content(
                    rec.get("response") or rec.get("text")
                )
                if text:
                    return text
        # Fallback: single JSON object containing result/response/text/message.
        for rec in reversed(records):
            for key in ("result", "response", "text", "output"):
                text = _extract_text_from_content(rec.get(key))
                if text:
                    return text
            msg = rec.get("message")
            if isinstance(msg, dict):
                text = _extract_text_from_content(msg.get("content"))
                if text:
                    return text
        raise SeatPausedError(actor_id, f"{prov} JSON response contained no text result")

    if prov == "codex":
        last_msg = ""
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            if rec.get("type") == "item.completed":
                item = rec.get("item")
                if isinstance(item, dict) and item.get("type") == "agent_message":
                    txt = _extract_text_from_content(item.get("text")) or _extract_text_from_content(
                        item.get("content")
                    )
                    if txt:
                        last_msg = txt
            elif rec.get("type") == "message" and rec.get("role") == "assistant":
                txt = _extract_text_from_content(rec.get("content"))
                if txt:
                    last_msg = txt
        if last_msg:
            return last_msg
        raise SeatPausedError(actor_id, "codex JSONL contained no agent_message")

    if prov == "agy":
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            if "status" in rec:
                status = str(rec.get("status") or "").upper()
                if status not in ("SUCCESS", "OK", "COMPLETED"):
                    raise SeatPausedError(actor_id, f"agy status={status}: {_error_detail(rec)}")
        for rec in reversed(records):
            for key in ("response", "result", "text", "output"):
                txt = _extract_text_from_content(rec.get(key))
                if txt:
                    return txt
        raise SeatPausedError(actor_id, "agy JSON contained empty response")

    if prov == "kimi":
        final_result = ""
        last_assistant = ""
        delta_parts: list[str] = []
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            rtype = str(rec.get("type") or "").lower()
            if rtype == "result":
                txt = _extract_text_from_content(rec.get("result") or rec.get("text"))
                if txt:
                    final_result = txt
            elif rtype == "content_block_delta":
                delta = rec.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                    delta_parts.append(str(delta.get("text") or ""))
            elif rtype in ("text", "final"):
                txt = _extract_text_from_content(rec.get("text") or rec.get("content"))
                if txt:
                    delta_parts.append(txt)
            elif rec.get("role") == "assistant":
                txt = _extract_text_from_content(rec.get("content"))
                if txt:
                    last_assistant = txt
            elif isinstance(rec.get("message"), dict) and rec["message"].get("role") == "assistant":
                txt = _extract_text_from_content(rec["message"].get("content"))
                if txt:
                    last_assistant = txt
        answer = (final_result or last_assistant or "".join(delta_parts)).strip()
        if answer:
            return answer
        raise SeatPausedError(actor_id, "kimi stream-json contained no assistant text")

    if prov == "opencode":
        text_parts: list[str] = []
        fallback_result = ""
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            rtype = str(rec.get("type") or "").lower()
            if rtype == "text":
                part = rec.get("part")
                if isinstance(part, dict) and isinstance(part.get("text"), str):
                    text_parts.append(part["text"])
                elif isinstance(rec.get("text"), str):
                    text_parts.append(rec["text"])
            elif rtype == "result":
                txt = _extract_text_from_content(rec.get("result") or rec.get("text"))
                if txt:
                    fallback_result = txt
            elif rtype == "message" and rec.get("role") == "assistant":
                txt = _extract_text_from_content(rec.get("content"))
                if txt:
                    text_parts.append(txt)
        answer = ("".join(text_parts).strip() or fallback_result).strip()
        if answer:
            return answer
        raise SeatPausedError(actor_id, "opencode JSONL contained no text output")

    if prov == "zcode":
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            if "status" in rec and str(rec["status"]).lower() in ("error", "failed", "failure"):
                raise SeatPausedError(actor_id, f"zcode status={rec['status']}: {_error_detail(rec)}")
        for rec in reversed(records):
            for key in ("response", "result", "text", "output"):
                txt = _extract_text_from_content(rec.get(key))
                if txt:
                    return txt
        raise SeatPausedError(actor_id, "zcode JSON contained empty response")

    if prov == "dsh":
        delta_parts = []
        direct_text = ""
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            if "status" in rec and str(rec["status"]).lower() in ("error", "failed", "failure"):
                raise SeatPausedError(actor_id, f"dsh status={rec['status']}: {_error_detail(rec)}")
            rtype = str(rec.get("type") or "").lower()
            if rtype == "content_block_delta":
                delta = rec.get("delta")
                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                    delta_parts.append(str(delta.get("text") or ""))
            for key in ("result", "response", "output", "text"):
                txt = _extract_text_from_content(rec.get(key))
                if txt:
                    direct_text = txt
            if rec.get("role") == "assistant":
                txt = _extract_text_from_content(rec.get("content"))
                if txt:
                    direct_text = txt
            elif isinstance(rec.get("message"), dict):
                txt = _extract_text_from_content(rec["message"].get("content"))
                if txt:
                    direct_text = txt
        answer = (direct_text or "".join(delta_parts)).strip()
        if answer:
            return answer
        raise SeatPausedError(actor_id, "dsh JSON contained empty response")

    if prov == "mcode":
        for rec in records:
            _check_common_error(prov, rec, actor_id)
            if "status" in rec:
                status = str(rec.get("status") or "").lower()
                if status in ("error", "failed", "failure", "timeout", "cancelled"):
                    raise SeatPausedError(actor_id, f"mcode status={status}: {_error_detail(rec)}")
        for rec in reversed(records):
            for key in ("output", "result", "response", "text"):
                txt = _extract_text_from_content(rec.get(key))
                if txt:
                    return txt
        raise SeatPausedError(actor_id, "mcode JSON contained empty output")

    raise SeatPausedError(actor_id, f"Unsupported cli_provider for output parsing: {provider!r}")


class SandboxManager:
    """Manages physically isolated per-actor workspaces under ``runs/<run_id>/sandboxes/<actor_id>/``."""

    def __init__(self, run_dir: str | pathlib.Path) -> None:
        self.run_dir: pathlib.Path = pathlib.Path(run_dir).resolve()
        self.sandboxes_root: pathlib.Path = self.run_dir / "sandboxes"

    def ensure_sandbox(self, actor_id: str) -> pathlib.Path:
        safe_id = _validate_actor_id(actor_id)
        sandbox_dir = self.sandboxes_root / safe_id
        notes_dir = sandbox_dir / "private_notes"
        notes_dir.mkdir(parents=True, exist_ok=True)
        return sandbox_dir

    def get_sandbox_dir(self, actor_id: str) -> pathlib.Path:
        return self.ensure_sandbox(actor_id)

    @staticmethod
    def _ensure_dir_layout(sandbox_dir: pathlib.Path) -> pathlib.Path:
        sandbox_dir.mkdir(parents=True, exist_ok=True)
        notes_dir = sandbox_dir / "private_notes"
        notes_dir.mkdir(parents=True, exist_ok=True)
        return notes_dir

    @staticmethod
    def _write_world_rules_if_needed(
        sandbox_dir: pathlib.Path,
        actor_name: str,
        nickname: str,
        world_rules_md: str,
    ) -> pathlib.Path:
        rules_path = sandbox_dir / "WORLD_RULES.md"
        incoming = (world_rules_md or "").strip()
        if rules_path.is_file():
            existing = rules_path.read_text(encoding="utf-8", errors="replace")
            if existing.strip() and _WORLD_RULES_PLACEHOLDER not in existing:
                return rules_path
            if not incoming:
                return rules_path

        identity = f"{actor_name}（{nickname}）" if nickname else actor_name
        if incoming:
            content = f"# 世界公开规则与角色档案（{identity}）\n\n{incoming}\n"
        else:
            content = (
                f"{_WORLD_RULES_PLACEHOLDER}\n"
                f"# 世界公开规则与角色档案（{identity}）\n\n"
                "本沙盒仅包含公开世界规则与你本人的私有状态，严禁跨出本目录访问外部路径。\n"
                "你可以自由使用 `private_notes/` 目录记录个人复盘、算账、备忘与计划。\n"
            )
        rules_path.write_text(content, encoding="utf-8")
        return rules_path

    @staticmethod
    def _update_inbox(sandbox_dir: pathlib.Path, time_str: str, inbox_md: str) -> pathlib.Path:
        """Atomically overwrite ``INBOX.md`` with the latest complete inbox snapshot (prevents O(N^2) bloat)."""
        inbox_path = sandbox_dir / "INBOX.md"
        incoming = (inbox_md or "").strip()
        if not incoming:
            if inbox_path.is_file():
                # Preserve existing inbox during encounters where inbox_md is omitted
                return inbox_path
            content = "# 收件箱与公开动态\n\n（暂无未读私信）\n"
        else:
            content = f"# 收件箱与公开动态\n\n## [{time_str or '当前'}]\n\n{incoming}\n"

        tmp_path = sandbox_dir / ".INBOX.md.tmp"
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, inbox_path)
        return inbox_path

    def prepare_turn_files(
        self,
        ctx: TurnContext,
        sandbox_override: str | pathlib.Path | None = None,
    ) -> dict[str, pathlib.Path]:
        """Write fog-of-war-filtered files for a normal decision turn."""
        if sandbox_override:
            sandbox_dir = pathlib.Path(sandbox_override).resolve()
            notes_dir = self._ensure_dir_layout(sandbox_dir)
        else:
            sandbox_dir = self.ensure_sandbox(ctx.actor_id)
            notes_dir = sandbox_dir / "private_notes"

        world_rules_path = self._write_world_rules_if_needed(
            sandbox_dir, ctx.actor_name, ctx.nickname, ctx.world_rules_md
        )

        status_sections = [
            f"# 当前个人状态与公开简报（{ctx.actor_name}）",
            f"- 当前时间：{ctx.time_str or '未知'}",
            f"- 当前位置：{ctx.location or '未知'}",
        ]
        if ctx.briefing_md.strip():
            status_sections.append(f"\n{ctx.briefing_md.strip()}")
        if ctx.recent_events_md.strip():
            status_sections.append(f"\n## 近期动态\n\n{ctx.recent_events_md.strip()}")
        status_path = sandbox_dir / "CURRENT_STATUS.md"
        status_path.write_text("\n".join(status_sections).strip() + "\n", encoding="utf-8")

        inbox_path = self._update_inbox(sandbox_dir, ctx.time_str, ctx.inbox_md)

        identity = f"{ctx.actor_name}（{ctx.nickname}）" if ctx.nickname else ctx.actor_name
        turn_prompt_content = (
            f"# 本回合行动决策（{identity}）\n\n"
            f"- 当前时间：{ctx.time_str or '未知'}\n"
            f"- 当前位置：{ctx.location or '未知'}\n\n"
            f"## 情境与问题\n\n{ctx.prompt.strip()}\n\n"
            "## 回复要求\n"
            "1. 请直接以第一人称 100% 纯自然语言回复你的想法、行动打算与要说的话。\n"
            "2. 严禁括号动作描写、严禁输出 JSON 或代码块。\n"
            "3. 你可以查阅当前目录下的 `WORLD_RULES.md`、`CURRENT_STATUS.md`、`INBOX.md` "
            "并在 `private_notes/` 中保存跨回合个人笔记。\n"
        )
        turn_prompt_path = sandbox_dir / "TURN_PROMPT.md"
        turn_prompt_path.write_text(turn_prompt_content, encoding="utf-8")

        return {
            "sandbox_dir": sandbox_dir,
            "private_notes_dir": notes_dir,
            "world_rules": world_rules_path,
            "current_status": status_path,
            "inbox": inbox_path,
            "turn_prompt": turn_prompt_path,
            "output_file": sandbox_dir / ".last_reply.txt",
        }

    def prepare_encounter_files(
        self,
        ctx: EncounterContext,
        sandbox_override: str | pathlib.Path | None = None,
    ) -> dict[str, pathlib.Path]:
        """Write fog-of-war-filtered files for a live face-to-face encounter."""
        if sandbox_override:
            sandbox_dir = pathlib.Path(sandbox_override).resolve()
            notes_dir = self._ensure_dir_layout(sandbox_dir)
        else:
            sandbox_dir = self.ensure_sandbox(ctx.actor_id)
            notes_dir = sandbox_dir / "private_notes"

        world_rules_path = self._write_world_rules_if_needed(
            sandbox_dir, ctx.actor_name, ctx.nickname, ""
        )
        inbox_path = self._update_inbox(sandbox_dir, ctx.time_str, "")

        participants_str = "、".join(ctx.participants) if ctx.participants else "现场众人"
        status_sections = [
            f"# 当前个人状态与交锋现场（{ctx.actor_name}）",
            f"- 当前时间：{ctx.time_str or '未知'}",
            f"- 当前位置：{ctx.location or '未知'}",
            f"- 在场人物：{participants_str}",
        ]
        if ctx.briefing_md.strip():
            status_sections.append(f"\n{ctx.briefing_md.strip()}")
        status_path = sandbox_dir / "CURRENT_STATUS.md"
        status_path.write_text("\n".join(status_sections).strip() + "\n", encoding="utf-8")

        identity = f"{ctx.actor_name}（{ctx.nickname}）" if ctx.nickname else ctx.actor_name
        encounter_content = (
            f"# 面对面交锋现场（{identity}）\n\n"
            f"- 当前时间：{ctx.time_str or '未知'}\n"
            f"- 当前位置：{ctx.location or '未知'}\n"
            f"- 在场人物：{participants_str}\n\n"
            f"## 现场已发生对话\n\n{_format_transcript(ctx.transcript)}\n\n"
            f"## 轮到你发言\n\n{ctx.prompt.strip()}\n\n"
            "## 回复要求\n"
            "1. 请直接用 100% 纯自然语言对在场诸位圣女开口回应（严禁括号动作描写、严禁 JSON）。\n"
            "2. 如涉及建交、结盟、互不侵犯、圣物交易、联军讨伐或宣战，请在口语中说清具体条件与边界。\n"
        )
        encounter_prompt_path = sandbox_dir / "ENCOUNTER_PROMPT.md"
        encounter_prompt_path.write_text(encounter_content, encoding="utf-8")

        return {
            "sandbox_dir": sandbox_dir,
            "private_notes_dir": notes_dir,
            "world_rules": world_rules_path,
            "current_status": status_path,
            "inbox": inbox_path,
            "encounter_prompt": encounter_prompt_path,
            "output_file": sandbox_dir / ".last_encounter_reply.txt",
        }


class AgentCLIDriver:
    """Participant driver invoking a local Agent CLI (or ``custom_cmd``) inside an isolated sandbox."""

    mode: str = "agent_cli"

    def __init__(
        self,
        actor_id: str,
        cli_provider: str,
        model: str = "",
        sandbox_manager: SandboxManager | None = None,
        sandbox_dir: str | pathlib.Path | None = None,
        *,
        timeout_sec: int = 120,
        retries: int = 0,
        no_tools_hint: bool = False,
        retry_delay_sec: float = 3.0,
        custom_cmd: str | list[str] | None = None,
        extra_args: list[str] | None = None,
        allow_sandbox_notes: bool = True,
        env_overrides: dict[str, str] | None = None,
        effort: str = "",
    ) -> None:
        prov = str(cli_provider or "").strip().lower()
        if prov not in SUPPORTED_CLI_PROVIDERS:
            raise ValueError(
                f"Unsupported cli_provider {cli_provider!r}; supported: {', '.join(SUPPORTED_CLI_PROVIDERS)}"
            )
        if prov == "custom_cmd" and not custom_cmd:
            raise ValueError("AgentCLIDriver with cli_provider='custom_cmd' requires custom_cmd")

        self.actor_id: str = actor_id
        self.cli_provider: str = prov
        self.model: str = str(model or "").strip()
        self.model_label: str = f"{prov}:{self.model}" if self.model else prov
        self.sandbox_manager: SandboxManager | None = sandbox_manager
        self.sandbox_dir_override: pathlib.Path | None = (
            pathlib.Path(sandbox_dir).resolve() if sandbox_dir else None
        )
        self.timeout_sec: int = max(1, int(timeout_sec))
        self.retries: int = max(0, int(retries))
        self.no_tools_hint: bool = bool(no_tools_hint)
        self.retry_delay_sec: float = max(0.0, float(retry_delay_sec))
        self.custom_cmd: str | list[str] | None = custom_cmd
        self.extra_args: list[str] = [str(x) for x in (extra_args or [])]
        self.allow_sandbox_notes: bool = bool(allow_sandbox_notes)
        self.env_overrides: dict[str, str] = dict(env_overrides or {})
        self.effort: str = str(effort or "").strip()
        self._stats_lock = threading.Lock()
        self._stats: dict[str, int] = {
            "calls": 0,
            "errors": 0,
            "prompt_chars": 0,
            "response_chars": 0,
            "total_chars": 0,
            "total_latency_ms": 0,
        }

    def _record_usage(
        self,
        prompt_chars: int,
        response_chars: int,
        latency_ms: int,
        success: bool,
    ) -> None:
        with self._stats_lock:
            if success:
                self._stats["calls"] += 1
                self._stats["prompt_chars"] += max(0, int(prompt_chars))
                self._stats["response_chars"] += max(0, int(response_chars))
                self._stats["total_chars"] += max(0, int(prompt_chars)) + max(0, int(response_chars))
                self._stats["total_latency_ms"] += max(0, int(latency_ms))
            else:
                self._stats["errors"] += 1

    def get_stats(self) -> dict[str, Any]:
        """Return thread-safe usage statistics keyed by ``self.model_label``."""
        with self._stats_lock:
            entry = dict(self._stats)
        total_chars = int(entry["total_chars"])
        entry["estimated_tokens"] = int(round(total_chars / 1.8)) if total_chars else 0
        has_activity = (entry["calls"] > 0) or (entry["errors"] > 0)
        by_model = {self.model_label: entry} if has_activity else {}
        return {
            "endpoint": f"cli://{self.cli_provider}",
            "total_calls": entry["calls"],
            "total_errors": entry["errors"],
            "total_prompt_chars": entry["prompt_chars"],
            "total_response_chars": entry["response_chars"],
            "total_chars": total_chars,
            "models_used": sorted(by_model.keys()),
            "by_model": by_model,
        }

    @property
    def stats(self) -> dict[str, Any]:
        """Convenience property returning ``get_stats()``."""
        return self.get_stats()

    def reset_stats(self) -> None:
        with self._stats_lock:
            for k in self._stats:
                self._stats[k] = 0

    def _get_manager_and_override(
        self,
        ctx_sandbox_dir: str,
    ) -> tuple[SandboxManager, pathlib.Path | None]:
        if self.sandbox_manager is not None:
            return self.sandbox_manager, self.sandbox_dir_override
        if self.sandbox_dir_override is not None:
            return SandboxManager(self.sandbox_dir_override.parent), self.sandbox_dir_override
        if ctx_sandbox_dir:
            resolved = pathlib.Path(ctx_sandbox_dir).resolve()
            return SandboxManager(resolved.parent), resolved
        raise SeatPausedError(
            self.actor_id,
            "AgentCLIDriver has no sandbox_manager or sandbox_dir configured",
        )

    @staticmethod
    def _build_inline_turn_prompt(ctx: TurnContext, *, no_tools_hint: bool = False) -> str:
        identity = f"{ctx.actor_name}（{ctx.nickname}）" if ctx.nickname else ctx.actor_name
        head_parts = [
            f"你是《星骸纪元：九圣女文明史》中的文明圣女 {identity}。当前时间：{ctx.time_str}，圣殿所在：{ctx.location}。",
        ]
        if not no_tools_hint:
            head_parts.append(
                "你的专属工作目录已更新 WORLD_RULES.md、CURRENT_STATUS.md、INBOX.md、TURN_PROMPT.md（可在 private_notes/ 保存跨回合笔记）。"
            )
        head_parts.append(
            "请直接用 100% 纯自然语言说出你的想法、行动打算与要说的话（严禁括号动作描写，严禁 JSON）。"
        )
        if no_tools_hint and ctx.world_rules_md.strip():
            head_parts.append(f"【世界公开规则】\n{ctx.world_rules_md.strip()}")

        briefing = (ctx.briefing_md or "").strip()
        briefing_has_events = "可见近期事件" in briefing
        briefing_has_inbox = "私信收件箱" in briefing

        tail_parts: list[str] = []
        if no_tools_hint and ctx.recent_events_md.strip() and not briefing_has_events:
            tail_parts.append(f"【近期动态】\n{ctx.recent_events_md.strip()}")
        if ctx.inbox_md.strip():
            if briefing_has_inbox:
                unread_only = _extract_unread_inbox_lines(ctx.inbox_md)
                if unread_only:
                    tail_parts.append(f"【未读私信提醒】\n{unread_only}")
            else:
                tail_parts.append(f"【收件箱】\n{ctx.inbox_md.strip()}")
        tail_parts.append(f"【本回合问题】\n{ctx.prompt.strip()}")
        if no_tools_hint:
            tail_parts.append(
                "【作答指令】完整简报与收件箱已直接附在上方，本回合请直接用 100% 纯自然语言作答，严禁调用任何工具或执行命令。"
            )

        ellipsis = (
            "\n\n…（中间简报较长已自动节选，核心资产、未读私信与本回合问题均已完整保留）"
            if no_tools_hint
            else "\n\n…（中间简报较长已节选，完整内容请查看当前目录的 CURRENT_STATUS.md、INBOX.md 与 TURN_PROMPT.md）"
        )
        return _assemble_bounded_prompt(
            head_parts=head_parts,
            middle_label="【当前简报】",
            middle_body=briefing,
            tail_parts=tail_parts,
            max_chars=_MAX_INLINE_PROMPT_CHARS,
            ellipsis_note=ellipsis,
        )

    @staticmethod
    def _build_inline_encounter_prompt(ctx: EncounterContext, *, no_tools_hint: bool = False) -> str:
        identity = f"{ctx.actor_name}（{ctx.nickname}）" if ctx.nickname else ctx.actor_name
        participants_str = "、".join(ctx.participants) if ctx.participants else "现场众人"
        head_parts = [
            f"你是《星骸纪元：九圣女文明史》中的文明圣女 {identity}。当前时间：{ctx.time_str}，星界议会地点：{ctx.location}，在场圣女：{participants_str}。",
        ]
        if not no_tools_hint:
            head_parts.append("你的专属工作目录已更新 CURRENT_STATUS.md 与 ENCOUNTER_PROMPT.md。")
        head_parts.append(
            "请直接用 100% 纯自然语言对在场的人发言回应（严禁括号动作描写，严禁 JSON）。"
        )

        briefing = (ctx.briefing_md or "").strip()
        tail_parts = [
            f"【现场对话记录】\n{_format_transcript(ctx.transcript)}",
            f"【轮到你发言】\n{ctx.prompt.strip()}",
        ]
        if no_tools_hint:
            tail_parts.append(
                "【作答指令】完整简报与收件箱已直接附在上方，本回合请直接用 100% 纯自然语言作答，严禁调用任何工具或执行命令。"
            )

        ellipsis = (
            "\n\n…（中间简报较长已自动节选，现场对话记录与发言指令均已完整保留）"
            if no_tools_hint
            else "\n\n…（中间简报较长已节选，完整内容请查看当前目录的 CURRENT_STATUS.md 与 ENCOUNTER_PROMPT.md）"
        )
        return _assemble_bounded_prompt(
            head_parts=head_parts,
            middle_label="【当前简报】",
            middle_body=briefing,
            tail_parts=tail_parts,
            max_chars=_MAX_INLINE_PROMPT_CHARS,
            ellipsis_note=ellipsis,
        )

    def _build_subprocess_env(self) -> dict[str, str]:
        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("PYTHONUTF8", "1")
        if self.cli_provider == "qodercn":
            for proxy_key in (
                "HTTP_PROXY",
                "HTTPS_PROXY",
                "ALL_PROXY",
                "http_proxy",
                "https_proxy",
                "all_proxy",
            ):
                env.pop(proxy_key, None)
        if self.cli_provider == "kimi" and "KIMI_SHELL_PATH" not in env:
            bash_found = (
                env.get("CLAUDE_CODE_GIT_BASH_PATH")
                or shutil.which("bash")
                or (r"C:\Program Files\Git\bin\bash.exe" if pathlib.Path(r"C:\Program Files\Git\bin\bash.exe").is_file() else "")
            )
            if bash_found and pathlib.Path(bash_found).is_file():
                env["KIMI_SHELL_PATH"] = str(bash_found)
        for k, v in self.env_overrides.items():
            if v is None or str(v) == "":
                env.pop(k, None)
            else:
                env[str(k)] = str(v)
        return env

    def _run_cli(
        self,
        actor_id: str,
        sandbox_dir: pathlib.Path,
        prompt_text: str,
        prompt_file: pathlib.Path,
        output_file: pathlib.Path,
    ) -> tuple[str, int]:
        try:
            cmd = build_cli_command(
                provider=self.cli_provider,
                model=self.model,
                sandbox_dir=sandbox_dir,
                prompt_text=prompt_text,
                prompt_file=prompt_file,
                output_file=output_file,
                custom_cmd=self.custom_cmd,
                extra_args=self.extra_args,
                effort=self.effort,
            )
        except Exception as exc:
            raise SeatPausedError(actor_id, f"Failed to build {self.cli_provider} command: {exc}") from exc

        if not cmd:
            raise SeatPausedError(actor_id, f"Empty command generated for {self.cli_provider}")

        exec_cmd = list(cmd)
        # On Windows, resolve .cmd/.bat/.exe wrappers on PATH without invoking shell=True.
        if os.name == "nt" and not pathlib.Path(exec_cmd[0]).is_file():
            resolved = shutil.which(exec_cmd[0])
            if resolved:
                exec_cmd[0] = resolved

        env = self._build_subprocess_env()
        prompt_chars = len(prompt_text or "")
        total_attempts = 1 + self.retries

        for attempt in range(1, total_attempts + 1):
            # Remove any stale output file before launching the subprocess.
            if output_file.is_file():
                try:
                    output_file.unlink()
                except OSError:
                    pass

            t0 = time.monotonic()
            try:
                proc = subprocess.run(
                    exec_cmd,
                    cwd=str(sandbox_dir),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout_sec,
                    creationflags=SUBPROCESS_CREATION_FLAGS,
                    env=env,
                )
            except subprocess.TimeoutExpired as exc:
                latency_ms = int((time.monotonic() - t0) * 1000)
                self._record_usage(prompt_chars, 0, latency_ms, success=False)
                if attempt < total_attempts:
                    if self.retry_delay_sec > 0:
                        time.sleep(self.retry_delay_sec)
                    continue
                raise SeatPausedError(
                    actor_id,
                    f"{self.cli_provider} timed out after {self.timeout_sec}s",
                ) from exc
            except OSError as exc:
                latency_ms = int((time.monotonic() - t0) * 1000)
                self._record_usage(prompt_chars, 0, latency_ms, success=False)
                raise SeatPausedError(
                    actor_id,
                    f"{self.cli_provider} subprocess launch failed: {exc}",
                ) from exc

            latency_ms = int((time.monotonic() - t0) * 1000)
            try:
                reply_text = parse_cli_output(
                    provider=self.cli_provider,
                    stdout=proc.stdout,
                    stderr=proc.stderr,
                    returncode=proc.returncode,
                    output_file=output_file,
                    actor_id=actor_id,
                )
            except SeatPausedError as exc:
                self._record_usage(prompt_chars, 0, latency_ms, success=False)
                if attempt < total_attempts and _is_retryable_cli_error(exc.reason):
                    if self.retry_delay_sec > 0:
                        time.sleep(self.retry_delay_sec)
                    continue
                raise

            self._record_usage(prompt_chars, len(reply_text), latency_ms, success=True)
            return reply_text, latency_ms

        raise SeatPausedError(actor_id, f"{self.cli_provider} failed after {total_attempts} attempts")

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        manager, override = self._get_manager_and_override(ctx.sandbox_dir)
        files = manager.prepare_turn_files(ctx, sandbox_override=override)
        sandbox_dir = files["sandbox_dir"]
        prompt_text = self._build_inline_turn_prompt(ctx, no_tools_hint=self.no_tools_hint)
        raw_text, latency_ms = self._run_cli(
            actor_id=ctx.actor_id,
            sandbox_dir=sandbox_dir,
            prompt_text=prompt_text,
            prompt_file=files["turn_prompt"],
            output_file=files["output_file"],
        )
        return ParticipantReply(
            actor_id=ctx.actor_id,
            raw_text=raw_text.strip(),
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=latency_ms,
            meta={
                "phase": "turn",
                "provider": self.cli_provider,
                "sandbox_dir": str(sandbox_dir),
                "time_str": ctx.time_str,
                "location": ctx.location,
            },
        )

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        manager, override = self._get_manager_and_override(ctx.sandbox_dir)
        files = manager.prepare_encounter_files(ctx, sandbox_override=override)
        sandbox_dir = files["sandbox_dir"]
        prompt_text = self._build_inline_encounter_prompt(ctx, no_tools_hint=self.no_tools_hint)
        raw_text, latency_ms = self._run_cli(
            actor_id=ctx.actor_id,
            sandbox_dir=sandbox_dir,
            prompt_text=prompt_text,
            prompt_file=files["encounter_prompt"],
            output_file=files["output_file"],
        )
        return ParticipantReply(
            actor_id=ctx.actor_id,
            raw_text=raw_text.strip(),
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=latency_ms,
            meta={
                "phase": "encounter",
                "provider": self.cli_provider,
                "sandbox_dir": str(sandbox_dir),
                "time_str": ctx.time_str,
                "location": ctx.location,
                "participants": list(ctx.participants),
            },
        )
