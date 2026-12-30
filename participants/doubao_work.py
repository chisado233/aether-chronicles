# -*- coding: utf-8 -*-
"""
Doubao Work Desktop Driver (`DoubaoWorkDriver`) via background CDP bridge (`127.0.0.1:19841`).

Allows any Saintess seat (e.g. `qwen` running `"Qwen 4 Max"` with effort `"高"`) to run
through the local logged-in Doubao Work desktop client in the background:
- Uses `participants/doubao_work_bridge.mjs` over CDP (zero OS window activation, zero mouse/keyboard hijack).
- Politely yields/waits if Doubao Work is currently the user's foreground window (`desktop_in_use`).
- Waits until `receive_message` renders completion actions (`message_action_copy` / `message_action_regenerate`)
  and returns ONLY the final reply text (excluding thinking blocks).
- Strictly ZERO fallback: on runtime offline, quota/UI error, or timeout, raises `SeatPausedError` so the
  engine atomically seals the run for lossless `--resume`.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import time
from typing import Any

from .agent_cli import (
    CREATE_NO_WINDOW,
    SUBPROCESS_CREATION_FLAGS,
    SandboxManager,
    _assemble_bounded_prompt,
    _format_transcript,
)
from .base import EncounterContext, ParticipantReply, SeatPausedError, TurnContext

DEFAULT_DOUBAO_WORK_PORT = 19841
_BRIDGE_SCRIPT = pathlib.Path(__file__).resolve().parent / "doubao_work_bridge.mjs"
_MAX_PROMPT_CHARS = 10000


def _is_doubao_foreground_windows() -> bool:
    """Return True if a DoubaoWork.exe window is currently the active OS foreground window."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return False
        pid = wintypes.DWORD(0)
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if not pid.value:
            return False
        kernel32 = ctypes.windll.kernel32
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        hproc = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
        if not hproc:
            return False
        try:
            buf = ctypes.create_unicode_buffer(512)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(hproc, 0, buf, ctypes.byref(size)):
                return pathlib.Path(buf.value).name.lower() == "doubaowork.exe"
        finally:
            kernel32.CloseHandle(hproc)
    except Exception:
        return False
    return False


def parse_doubao_work_output(
    stdout: str,
    stderr: str,
    returncode: int,
    *,
    actor_id: str = "qwen",
) -> dict[str, Any]:
    """Parse JSON response from `doubao_work_bridge.mjs` or raise `SeatPausedError`."""
    out_text = (stdout or "").strip()
    err_text = (stderr or "").strip()

    parsed: dict[str, Any] | None = None
    for raw_blob in (out_text, err_text):
        if not raw_blob:
            continue
        for line in reversed(raw_blob.splitlines()):
            ln = line.strip()
            if ln.startswith("{") and ln.endswith("}"):
                try:
                    obj = json.loads(ln)
                    if isinstance(obj, dict):
                        parsed = obj
                        break
                except json.JSONDecodeError:
                    continue
        if parsed is not None:
            break

    if returncode != 0:
        err_msg = (
            str(parsed.get("error"))
            if isinstance(parsed, dict) and parsed.get("error")
            else (err_text or out_text)[-260:]
        )
        raise SeatPausedError(actor_id, f"doubao_work bridge exited {returncode}: {err_msg}")

    if not isinstance(parsed, dict) or not parsed.get("ok"):
        err_msg = str(parsed.get("error")) if isinstance(parsed, dict) else (out_text or err_text)[:220]
        raise SeatPausedError(actor_id, f"doubao_work bridge failed: {err_msg}")

    text = str(parsed.get("text") or "").strip()
    if not text:
        raise SeatPausedError(actor_id, "doubao_work bridge returned empty reply text")
    return parsed


class DoubaoWorkDriver:
    """Participant driver backed by local Doubao Work desktop app via CDP (`127.0.0.1:19841`)."""

    mode: str = "doubao_work"

    def __init__(
        self,
        actor_id: str,
        model: str = "Qwen 4 Max",
        *,
        effort: str = "高",
        port: int = DEFAULT_DOUBAO_WORK_PORT,
        sandbox_manager: SandboxManager | None = None,
        sandbox_dir: str | pathlib.Path | None = None,
        timeout_sec: int = 240,
        retries: int = 2,
        retry_delay_sec: float = 3.0,
        foreground_wait_sec: float = 25.0,
        extra_system_prompt: str = "",
        bridge_script: str | pathlib.Path | None = None,
    ) -> None:
        self.actor_id: str = str(actor_id)
        self.model: str = str(model or "Qwen 4 Max").strip()
        self.effort: str = str(effort or "高").strip()
        self.port: int = int(port or DEFAULT_DOUBAO_WORK_PORT)
        self.sandbox_manager: SandboxManager | None = sandbox_manager
        self._explicit_sandbox_dir: pathlib.Path | None = (
            pathlib.Path(sandbox_dir) if sandbox_dir else None
        )
        self.timeout_sec: int = max(30, int(timeout_sec))
        self.retries: int = max(0, int(retries))
        self.retry_delay_sec: float = max(0.0, float(retry_delay_sec))
        self.foreground_wait_sec: float = max(0.0, float(foreground_wait_sec))
        self.extra_system_prompt: str = str(extra_system_prompt or "")
        self.bridge_script: pathlib.Path = (
            pathlib.Path(bridge_script) if bridge_script else _BRIDGE_SCRIPT
        )
        self.model_label: str = f"doubao_work/{self.model}"

        self._calls: int = 0
        self._errors: int = 0
        self._prompt_chars: int = 0
        self._response_chars: int = 0
        self._total_latency_ms: int = 0

    def get_stats(self) -> dict[str, Any]:
        total_chars = self._prompt_chars + self._response_chars
        return {
            "by_model": {
                self.model_label: {
                    "calls": self._calls,
                    "errors": self._errors,
                    "prompt_chars": self._prompt_chars,
                    "response_chars": self._response_chars,
                    "total_chars": total_chars,
                    "total_latency_ms": self._total_latency_ms,
                    "estimated_tokens": int(round(total_chars / 1.8)) if total_chars else 0,
                }
            }
        }

    def _record_usage(self, prompt_chars: int, response_chars: int, latency_ms: int, ok: bool) -> None:
        self._calls += 1
        if not ok:
            self._errors += 1
        self._prompt_chars += max(0, int(prompt_chars))
        self._response_chars += max(0, int(response_chars))
        self._total_latency_ms += max(0, int(latency_ms))

    def _resolve_sandbox(self, ctx_sandbox: str, actor_id: str) -> pathlib.Path:
        if ctx_sandbox:
            p = pathlib.Path(ctx_sandbox)
            p.mkdir(parents=True, exist_ok=True)
            return p
        if self._explicit_sandbox_dir is not None:
            self._explicit_sandbox_dir.mkdir(parents=True, exist_ok=True)
            return self._explicit_sandbox_dir
        if self.sandbox_manager is not None:
            return self.sandbox_manager.ensure_sandbox(actor_id)
        fallback = pathlib.Path.cwd() / ".doubao_work_sandbox" / actor_id
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback

    def _build_turn_prompt(self, ctx: TurnContext) -> str:
        head_parts: list[str] = []
        if self.extra_system_prompt.strip():
            head_parts.append(self.extra_system_prompt.strip())
        head_parts.append(
            f"【当前角色】{ctx.actor_name}"
            + (f"（{ctx.nickname}）" if ctx.nickname else "")
            + f" | 时间：{ctx.time_str or '当前'} | 地点：{ctx.location or '圣殿'}"
        )
        if ctx.world_rules_md.strip():
            head_parts.append(f"【世界法则】\n{ctx.world_rules_md.strip()}")

        tail_parts: list[str] = []
        briefing = (ctx.briefing_md or "").strip()
        if ctx.inbox_md.strip() and "私信收件箱" not in briefing:
            tail_parts.append(f"【星界私信收件箱】\n{ctx.inbox_md.strip()}")
        tail_parts.append(f"【本回合行动与神谕要求】\n{ctx.prompt.strip()}")
        tail_parts.append(
            "【硬性作答指令】完整简报与收件箱已全部附在上方。请**严禁调用任何本地工具、命令或读取/写入任何文件**，"
            "直接以第一人称纯中文口语输出你的神谕与决定（严禁 JSON、严禁括号舞台动作）。"
        )
        return _assemble_bounded_prompt(
            head_parts=head_parts,
            middle_label="【当前态势与领地简报】",
            middle_body=briefing,
            tail_parts=tail_parts,
            max_chars=_MAX_PROMPT_CHARS,
            ellipsis_note="\n\n…（中间简报已自动精简，核心台账与本回合指令均完整保留）",
        )

    def _build_encounter_prompt(self, ctx: EncounterContext) -> str:
        head_parts: list[str] = []
        if self.extra_system_prompt.strip():
            head_parts.append(self.extra_system_prompt.strip())
        parts_str = "、".join(ctx.participants) if ctx.participants else "在场诸圣女"
        head_parts.append(
            f"【星界圣殿议会】你是 {ctx.actor_name}"
            + (f"（{ctx.nickname}）" if ctx.nickname else "")
            + f" | 时间：{ctx.time_str or '当前'} | 地点：{ctx.location or '星界圣殿'} | 与会者：{parts_str}"
        )
        tail_parts = [
            f"【现场交锋记录】\n{_format_transcript(ctx.transcript)}",
            f"【轮到你发言】\n{ctx.prompt.strip()}",
            "【硬性作答指令】请**严禁调用任何本地工具、命令或读取/写入任何文件**，"
            "直接以第一人称纯中文口语开口交锋（严禁 JSON、严禁括号舞台动作）。",
        ]
        return _assemble_bounded_prompt(
            head_parts=head_parts,
            middle_label="【当前态势简报】",
            middle_body=(ctx.briefing_md or "").strip(),
            tail_parts=tail_parts,
            max_chars=_MAX_PROMPT_CHARS,
            ellipsis_note="\n\n…（中间简报已精简，现场交锋记录与发言要求均完整保留）",
        )

    def _wait_for_background(self) -> None:
        if self.foreground_wait_sec <= 0:
            return
        deadline = time.monotonic() + self.foreground_wait_sec
        while _is_doubao_foreground_windows():
            if time.monotonic() >= deadline:
                raise SeatPausedError(
                    self.actor_id,
                    "Doubao Work remained in the OS foreground (desktop_in_use); minimize it and --resume.",
                )
            time.sleep(1.5)

    def _invoke_bridge(self, actor_id: str, sandbox_dir: pathlib.Path, prompt_text: str) -> tuple[str, int, dict[str, Any]]:
        node_bin = shutil.which("node")
        if not node_bin:
            raise SeatPausedError(actor_id, "node binary not found on PATH for doubao_work bridge")
        if not self.bridge_script.is_file():
            raise SeatPausedError(actor_id, f"doubao_work bridge script missing: {self.bridge_script}")

        prompt_file = sandbox_dir / "DOUBAO_WORK_PROMPT.txt"
        prompt_file.write_text(prompt_text, encoding="utf-8")

        cmd = [
            node_bin,
            str(self.bridge_script),
            "--port",
            str(self.port),
            "--model",
            self.model,
            "--effort",
            self.effort,
            "--prompt-file",
            str(prompt_file),
            "--timeout-ms",
            str(int(self.timeout_sec * 1000)),
        ]

        env = os.environ.copy()
        env.setdefault("PYTHONIOENCODING", "utf-8")
        # Direct local CDP connection to 127.0.0.1 must bypass any system proxy
        for pk in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env.pop(pk, None)

        total_attempts = 1 + self.retries
        prompt_chars = len(prompt_text)

        for attempt in range(1, total_attempts + 1):
            self._wait_for_background()
            t0 = time.monotonic()
            try:
                proc = subprocess.run(
                    cmd,
                    cwd=str(self.bridge_script.parent),
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=self.timeout_sec + 25,
                    creationflags=SUBPROCESS_CREATION_FLAGS,
                    env=env,
                )
            except subprocess.TimeoutExpired as exc:
                latency_ms = int((time.monotonic() - t0) * 1000)
                self._record_usage(prompt_chars, 0, latency_ms, ok=False)
                if attempt < total_attempts:
                    time.sleep(self.retry_delay_sec)
                    continue
                raise SeatPausedError(actor_id, f"doubao_work timed out after {self.timeout_sec}s") from exc
            except OSError as exc:
                latency_ms = int((time.monotonic() - t0) * 1000)
                self._record_usage(prompt_chars, 0, latency_ms, ok=False)
                raise SeatPausedError(actor_id, f"doubao_work launch failed: {exc}") from exc

            latency_ms = int((time.monotonic() - t0) * 1000)
            try:
                parsed = parse_doubao_work_output(
                    proc.stdout or "",
                    proc.stderr or "",
                    proc.returncode,
                    actor_id=actor_id,
                )
            except SeatPausedError as exc:
                self._record_usage(prompt_chars, 0, latency_ms, ok=False)
                msg_low = exc.reason.lower()
                non_retryable = any(
                    tok in msg_low
                    for tok in ("econnrefused", "额度", "quota", "not empty", "model selector did not confirm")
                )
                if (not non_retryable) and attempt < total_attempts:
                    time.sleep(self.retry_delay_sec)
                    continue
                raise

            reply_text = str(parsed["text"]).strip()
            self._record_usage(prompt_chars, len(reply_text), latency_ms, ok=True)
            return reply_text, latency_ms, parsed

        raise SeatPausedError(actor_id, "doubao_work exhausted all retry attempts")

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        aid = ctx.actor_id or self.actor_id
        sandbox_dir = self._resolve_sandbox(ctx.sandbox_dir, aid)
        prompt_text = self._build_turn_prompt(ctx)
        reply_text, latency_ms, meta = self._invoke_bridge(aid, sandbox_dir, prompt_text)
        return ParticipantReply(
            actor_id=aid,
            raw_text=reply_text,
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=latency_ms,
            meta={
                "port": self.port,
                "ui_model": meta.get("model"),
                "thinking_len": meta.get("thinking_len", 0),
                "bridge_elapsed_ms": meta.get("elapsed_ms", latency_ms),
            },
        )

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        aid = ctx.actor_id or self.actor_id
        sandbox_dir = self._resolve_sandbox(ctx.sandbox_dir, aid)
        prompt_text = self._build_encounter_prompt(ctx)
        reply_text, latency_ms, meta = self._invoke_bridge(aid, sandbox_dir, prompt_text)
        return ParticipantReply(
            actor_id=aid,
            raw_text=reply_text,
            mode=self.mode,
            model_used=self.model_label,
            latency_ms=latency_ms,
            meta={
                "port": self.port,
                "ui_model": meta.get("model"),
                "thinking_len": meta.get("thinking_len", 0),
                "bridge_elapsed_ms": meta.get("elapsed_ms", latency_ms),
                "phase": "encounter",
            },
        )
