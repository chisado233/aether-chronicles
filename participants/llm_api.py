# -*- coding: utf-8 -*-
"""
Universal HTTP/SSE LLM client (`Local9100Client` / `LLMClient`) and `LLMAPIDriver`.

Supports BOTH:
- **Anthropic Messages API** (`/v1/messages`, SSE streaming & JSON)
- **OpenAI Chat Completions API** (`/v1/chat/completions`, SSE streaming & JSON —
  compatible with OpenAI, OpenRouter, DeepSeek, SiliconFlow, vLLM, Ollama, LiteLLM, etc.)

Design invariants:
- Python standard library only (zero external HTTP dependencies).
- Automatically bypasses system proxies for loopback gateways (`127.0.0.1`, `localhost`, `::1`),
  while respecting standard `HTTP_PROXY` / `HTTPS_PROXY` environment variables for remote APIs.
- Loads auth tokens dynamically from environment variables (`AETHER_API_KEY`, `OPENAI_API_KEY`,
  `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`) with optional local fallback (never hardcoded,
  never printed, never recorded into logs or exception messages).
- Tracks per-model call counts and character usage for run auditing.
"""
from __future__ import annotations

import http.client
import json
import os
import pathlib
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from .base import (
    EncounterContext,
    ParticipantReply,
    SeatPausedError,
    TurnContext,
)

DEFAULT_9100_ENDPOINT = "http://127.0.0.1:9100/v1/messages"
DEFAULT_ANTHROPIC_VERSION = "2023-06-01"
RETRYABLE_HTTP_CODES = frozenset({408, 425, 429, 500, 502, 503, 504, 529})

_TURN_SYSTEM_PROMPT = (
    "你正在以第一人称身份亲身扮演《星骸纪元：九圣女文明史》中的一位文明圣女。\n"
    "请严格遵守以下表达规范：\n"
    "1. 直接用 100% 纯自然语言降下你的神谕、真实心声与战略决定。\n"
    "2. 严禁使用任何括号或星号动作描写（禁止出现（冷笑）、*挥杖*、【神谕】、[...] 等舞台旁白）。\n"
    "3. 严禁输出 JSON、YAML、代码块或机器格式字段。\n"
    "4. 说话鲜活有情绪、极具你的大小姐人设与种族底色；提到 AI 时保留原声「AI」，不要替换成「智能体」。\n"
    "5. 行动意图要说清楚：种族演化与内政方向、向哪块行省扩张或开战、争夺哪件圣物、拉拢或征讨中立土著、给谁发星界密信、是否冲击下一阶位、本次降临后打算圣眠多少年以及什么危急情况下允许祭司敲响圣钟把你提前唤醒——全部自由发挥，不受固定菜单限制。\n"
    "6. 仅基于你当前视野内掌握的本族实况与情报做决策，严禁编造视野外未知敌情或不存在的圣物。"
)

_ENCOUNTER_SYSTEM_PROMPT = (
    "你正在《星骸纪元：九圣女文明史》的「星界圣殿议会」与同期苏醒的其他文明圣女面对面交锋议事。\n"
    "请严格遵守以下表达规范：\n"
    "1. 直接用 100% 纯自然语言向在场诸位圣女开口发言，简练犀利、充满性格反差与压迫感。\n"
    "2. 严禁使用任何括号或星号动作描写（禁止出现（挑眉）、*拍案*、【内心】等舞台旁白）。\n"
    "3. 严禁输出 JSON、YAML 或代码块。\n"
    "4. 如果涉及建交、结盟、互不侵犯、圣物交易、纳贡附庸、联军讨伐世界毁灭者或当场撕破脸宣战，请直接在口语中把条件、边界与筹码说清楚。\n"
    "5. 提到 AI 时保留原声「AI」，不要替换成「智能体」。"
)


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").strip().lower()
        return host in ("127.0.0.1", "localhost", "::1")
    except Exception:
        return False


def _detect_api_format(endpoint: str, api_format: str = "auto") -> str:
    fmt = str(api_format or "auto").strip().lower()
    if fmt in ("openai", "anthropic"):
        return fmt
    path = urllib.parse.urlparse(endpoint).path.lower().rstrip("/")
    if path.endswith("/chat/completions") or "/openai" in path:
        return "openai"
    return "anthropic"


def _load_local_9100_token(
    settings_path: str | pathlib.Path | None = None,
    *,
    api_format: str = "anthropic",
) -> str:
    """Safely load auth token from standard env vars (or optional local settings file) without logging."""
    env_order = (
        ("AETHER_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")
        if api_format == "openai"
        else ("AETHER_API_KEY", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY")
    )
    if settings_path is None:
        for key in env_order:
            val = os.environ.get(key, "").strip()
            if val:
                return val

    path = pathlib.Path(settings_path) if settings_path else (pathlib.Path.home() / ".claude" / "settings.json")
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="ignore"))
            if isinstance(data, dict):
                env_map = data.get("env")
                if isinstance(env_map, dict):
                    token = env_map.get("ANTHROPIC_AUTH_TOKEN") or env_map.get("ANTHROPIC_API_KEY")
                    if isinstance(token, str) and token.strip():
                        return token.strip()
                token = data.get("ANTHROPIC_AUTH_TOKEN") or data.get("ANTHROPIC_API_KEY")
                if isinstance(token, str) and token.strip():
                    return token.strip()
        except Exception:
            pass
    for key in env_order:
        val = os.environ.get(key, "").strip()
        if val:
            return val
    return ""


def _try_parse_json_dict(candidate: str) -> dict[str, Any] | None:
    """Attempt to parse a JSON object, tolerating minor trailing commas."""
    text = candidate.strip()
    if not text:
        return None
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except json.JSONDecodeError:
        pass
    repaired = re.sub(r",\s*([}\]])", r"\1", text)
    if repaired != text:
        try:
            obj = json.loads(repaired)
            if isinstance(obj, dict):
                return obj
        except json.JSONDecodeError:
            pass
    return None


def extract_json_object(raw: str) -> dict[str, Any]:
    """Robustly extract the first valid JSON object (``dict``) from model output."""
    text = (raw or "").strip()
    if not text:
        raise ValueError("empty response")

    # 1. Try direct parse first.
    if text.startswith("{") and text.endswith("}"):
        parsed = _try_parse_json_dict(text)
        if parsed is not None:
            return parsed

    # 2. Try fenced markdown blocks (```json ... ``` or ``` ... ```).
    for match in re.finditer(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE):
        block = match.group(1).strip()
        parsed = _try_parse_json_dict(block)
        if parsed is not None:
            return parsed

    # 3. Balanced-brace scan across the whole string.
    idx = 0
    length = len(text)
    found_brace = False
    while idx < length:
        start = text.find("{", idx)
        if start == -1:
            break
        found_brace = True
        depth = 0
        in_str = False
        escaped = False
        closed_at = -1
        for pos in range(start, length):
            ch = text[pos]
            if in_str:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif ch == '"':
                    in_str = False
            else:
                if ch == '"':
                    in_str = True
                elif ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        closed_at = pos
                        break
        if closed_at != -1:
            candidate = text[start : closed_at + 1]
            parsed = _try_parse_json_dict(candidate)
            if parsed is not None:
                return parsed
            idx = closed_at + 1
        else:
            break

    snippet = text[:160].replace("\n", " ")
    if not found_brace:
        raise ValueError(f"no JSON object found in response: {snippet}")
    raise ValueError(f"unable to parse valid JSON object from response: {snippet}")


def _format_transcript(transcript: list[dict[str, Any]]) -> str:
    """Format encounter transcript entries into readable natural dialogue."""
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


class Local9100Client:
    """Direct HTTP/SSE client supporting Anthropic `/v1/messages` and OpenAI `/v1/chat/completions`."""

    def __init__(
        self,
        endpoint: str = DEFAULT_9100_ENDPOINT,
        settings_path: str | pathlib.Path | None = None,
        retry_base_delay: float = 2.0,
        anthropic_version: str = DEFAULT_ANTHROPIC_VERSION,
        api_format: str = "auto",
        api_key: str | None = None,
    ) -> None:
        self.endpoint: str = endpoint.strip() or DEFAULT_9100_ENDPOINT
        self.api_format: str = _detect_api_format(self.endpoint, api_format)
        self.retry_base_delay: float = max(0.0, float(retry_base_delay))
        self.anthropic_version: str = anthropic_version
        self._token: str = (
            str(api_key).strip()
            if api_key is not None and str(api_key).strip()
            else _load_local_9100_token(settings_path=settings_path, api_format=self.api_format)
        )
        # Bypass proxies ONLY for loopback gateways; respect system proxy for remote cloud APIs.
        if _is_loopback_url(self.endpoint):
            self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        else:
            self._opener = urllib.request.build_opener()
        self._lock = threading.Lock()
        self._model_stats: dict[str, dict[str, int]] = {}

    def __repr__(self) -> str:
        return (
            f"Local9100Client(endpoint={self.endpoint!r}, "
            f"api_format={self.api_format!r}, "
            f"has_token={bool(self._token)}, "
            f"models_called={sorted(self._model_stats.keys())})"
        )

    def _record_usage(
        self,
        model: str,
        prompt_chars: int,
        response_chars: int,
        latency_ms: int,
        success: bool,
    ) -> None:
        with self._lock:
            bucket = self._model_stats.setdefault(
                model,
                {
                    "calls": 0,
                    "errors": 0,
                    "prompt_chars": 0,
                    "response_chars": 0,
                    "total_chars": 0,
                    "total_latency_ms": 0,
                },
            )
            if success:
                bucket["calls"] += 1
                bucket["prompt_chars"] += prompt_chars
                bucket["response_chars"] += response_chars
                bucket["total_chars"] += prompt_chars + response_chars
                bucket["total_latency_ms"] += latency_ms
            else:
                bucket["errors"] += 1

    def get_stats(self) -> dict[str, Any]:
        """Return a snapshot of per-model call counts and estimated character usage."""
        with self._lock:
            by_model: dict[str, dict[str, int]] = {}
            total_calls = 0
            total_errors = 0
            total_prompt_chars = 0
            total_response_chars = 0
            for model, data in sorted(self._model_stats.items()):
                entry = dict(data)
                entry["estimated_tokens"] = int(round(entry["total_chars"] / 1.8)) if entry["total_chars"] else 0
                by_model[model] = entry
                total_calls += entry["calls"]
                total_errors += entry["errors"]
                total_prompt_chars += entry["prompt_chars"]
                total_response_chars += entry["response_chars"]
            return {
                "endpoint": self.endpoint,
                "total_calls": total_calls,
                "total_errors": total_errors,
                "total_prompt_chars": total_prompt_chars,
                "total_response_chars": total_response_chars,
                "total_chars": total_prompt_chars + total_response_chars,
                "models_used": sorted(by_model.keys()),
                "by_model": by_model,
            }

    @property
    def stats(self) -> dict[str, Any]:
        """Convenience property returning ``get_stats()``."""
        return self.get_stats()

    def reset_stats(self) -> None:
        with self._lock:
            self._model_stats.clear()

    def health_check(self, timeout: int = 5) -> bool:
        """Check local gateway ``/health`` endpoint without proxy."""
        base = self.endpoint.split("/v1/", 1)[0].rstrip("/")
        health_url = f"{base}/health"
        req = urllib.request.Request(health_url, method="GET")
        try:
            with self._opener.open(req, timeout=timeout) as resp:
                return 200 <= getattr(resp, "status", 200) < 300
        except Exception:
            return False

    def _post_messages(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        temperature: float | None,
        timeout: int,
        effort: str | None = None,
    ) -> str:
        if self.api_format == "openai":
            return self._post_openai_chat(
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                timeout=timeout,
                effort=effort,
            )

        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "anthropic-version": self.anthropic_version,
        }
        if self._token:
            headers["x-api-key"] = self._token
            headers["Authorization"] = f"Bearer {self._token}"

        body: dict[str, Any] = {
            "model": model,
            "max_tokens": int(max_tokens),
            "stream": True,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if temperature is not None:
            body["temperature"] = float(temperature)
        if effort:
            body["output_config"] = {"effort": str(effort).strip()}

        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers=headers,
            method="POST",
        )

        with self._opener.open(req, timeout=timeout) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "application/json" in content_type and "text/event-stream" not in content_type:
                raw_body = resp.read().decode("utf-8", errors="replace")
                return self._parse_non_stream_json(raw_body)
            return self._parse_sse_stream(resp)

    def _post_openai_chat(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int,
        temperature: float | None,
        timeout: int,
        effort: str | None = None,
    ) -> str:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": user_prompt})

        body: dict[str, Any] = {
            "model": model,
            "max_tokens": int(max_tokens),
            "stream": True,
            "messages": messages,
        }
        if temperature is not None:
            body["temperature"] = float(temperature)
        if effort:
            body["reasoning_effort"] = str(effort).strip()

        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.endpoint,
            data=payload,
            headers=headers,
            method="POST",
        )

        with self._opener.open(req, timeout=timeout) as resp:
            content_type = (resp.headers.get("Content-Type") or "").lower()
            if "application/json" in content_type and "text/event-stream" not in content_type:
                raw_body = resp.read().decode("utf-8", errors="replace")
                return self._parse_openai_json(raw_body)
            return self._parse_openai_sse_stream(resp)

    @staticmethod
    def _parse_openai_json(raw_body: str) -> str:
        data = json.loads(raw_body)
        if not isinstance(data, dict):
            raise RuntimeError("OpenAI-compatible response JSON is not an object")
        if "error" in data and data["error"]:
            raise RuntimeError(f"OpenAI-compatible response error: {data['error']}")
        choices = data.get("choices")
        if isinstance(choices, list) and choices:
            msg = choices[0].get("message") if isinstance(choices[0], dict) else None
            if isinstance(msg, dict):
                content = msg.get("content")
                if isinstance(content, str):
                    return content.strip()
                if isinstance(content, list):
                    parts = [
                        str(b.get("text") or "")
                        for b in content
                        if isinstance(b, dict) and b.get("type") in ("text", "output_text")
                    ]
                    return "".join(parts).strip()
        return ""

    @staticmethod
    def _parse_openai_sse_stream(resp: Any) -> str:
        text_parts: list[str] = []
        raw_lines: list[str] = []
        saw_data_prefix = False

        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            raw_lines.append(line)
            if not line.startswith("data:"):
                continue
            saw_data_prefix = True
            data_str = line[5:].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                ev = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            if "error" in ev and ev["error"]:
                raise RuntimeError(f"OpenAI-compatible stream error: {ev['error']}")
            choices = ev.get("choices")
            if isinstance(choices, list) and choices:
                delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
                if isinstance(delta, dict) and isinstance(delta.get("content"), str):
                    text_parts.append(delta["content"])

        if not saw_data_prefix and raw_lines:
            joined = "\n".join(raw_lines)
            if joined.startswith("{"):
                return Local9100Client._parse_openai_json(joined)

        return "".join(text_parts).strip()

    @staticmethod
    def _parse_non_stream_json(raw_body: str) -> str:
        data = json.loads(raw_body)
        if not isinstance(data, dict):
            raise RuntimeError("9100 response JSON is not an object")
        if data.get("type") == "error" or "error" in data:
            err = data.get("error")
            raise RuntimeError(f"9100 response error: {err}")
        parts: list[str] = []
        content = data.get("content")
        if isinstance(content, list):
            for block in content:
                if isinstance(block, dict) and block.get("type") == "text":
                    parts.append(str(block.get("text") or ""))
        elif isinstance(content, str):
            parts.append(content)
        return "".join(parts).strip()

    @staticmethod
    def _parse_sse_stream(resp: Any) -> str:
        text_parts: list[str] = []
        raw_lines: list[str] = []
        saw_data_prefix = False

        for raw_line in resp:
            line = raw_line.decode("utf-8", errors="replace").strip()
            if not line:
                continue
            raw_lines.append(line)
            if not line.startswith("data:"):
                continue
            saw_data_prefix = True
            data_str = line[5:].strip()
            if not data_str or data_str == "[DONE]":
                continue
            try:
                ev = json.loads(data_str)
            except json.JSONDecodeError:
                continue
            if not isinstance(ev, dict):
                continue
            etype = ev.get("type")
            if etype == "content_block_delta":
                delta = ev.get("delta") or {}
                if isinstance(delta, dict) and delta.get("type") == "text_delta":
                    text_parts.append(str(delta.get("text") or ""))
            elif etype == "content_block_start":
                cb = ev.get("content_block") or {}
                if isinstance(cb, dict) and cb.get("type") == "text" and cb.get("text"):
                    text_parts.append(str(cb["text"]))
            elif etype == "error":
                err_info = ev.get("error") or ev
                raise RuntimeError(f"9100 stream error: {err_info}")

        # Fallback if a local server returned plain JSON without SSE Content-Type.
        if not saw_data_prefix and raw_lines:
            joined = "\n".join(raw_lines)
            if joined.startswith("{"):
                return Local9100Client._parse_non_stream_json(joined)

        return "".join(text_parts).strip()

    def call_text(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 1024,
        temperature: float = 0.8,
        retries: int = 2,
        timeout: int = 90,
        actor_id: str = "system",
        effort: str | None = None,
    ) -> str:
        """Call local 9100 gateway and return plain text with backoff retry."""
        total_attempts = 1 + max(0, int(retries))
        prompt_chars = len(system_prompt or "") + len(user_prompt or "")
        last_err = "unknown error"

        for attempt in range(1, total_attempts + 1):
            t0 = time.monotonic()
            try:
                text = self._post_messages(
                    model=model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    max_tokens=max_tokens,
                    temperature=temperature,
                    timeout=timeout,
                    effort=effort,
                )
                latency_ms = int((time.monotonic() - t0) * 1000)
                if not text:
                    raise RuntimeError("empty text response from 9100 gateway")
                self._record_usage(
                    model=model,
                    prompt_chars=prompt_chars,
                    response_chars=len(text),
                    latency_ms=latency_ms,
                    success=True,
                )
                return text
            except urllib.error.HTTPError as exc:
                self._record_usage(model, prompt_chars, 0, int((time.monotonic() - t0) * 1000), False)
                code = int(getattr(exc, "code", 0) or 0)
                try:
                    err_body = exc.read().decode("utf-8", errors="replace")[:200]
                except Exception:
                    err_body = ""
                last_err = f"HTTP {code}: {err_body or exc.reason}"
                if code not in RETRYABLE_HTTP_CODES:
                    raise SeatPausedError(actor_id, f"9100 model={model} non-retryable {last_err}") from exc
                if attempt < total_attempts:
                    delay = self._compute_backoff(attempt, heavy=(code in (429, 529, 502, 503)))
                    if delay > 0:
                        time.sleep(delay)
            except (
                urllib.error.URLError,
                TimeoutError,
                socket.timeout,
                ConnectionError,
                http.client.HTTPException,
                RuntimeError,
                OSError,
            ) as exc:
                self._record_usage(model, prompt_chars, 0, int((time.monotonic() - t0) * 1000), False)
                last_err = f"{type(exc).__name__}: {str(exc)[:220]}"
                if attempt < total_attempts:
                    heavy = any(tag in last_err for tag in ("429", "529", "502", "503"))
                    delay = self._compute_backoff(attempt, heavy=heavy)
                    if delay > 0:
                        time.sleep(delay)

        raise SeatPausedError(
            actor_id,
            f"9100 model={model} failed after {total_attempts} attempts ({last_err})",
        )

    def _compute_backoff(self, attempt: int, heavy: bool = False) -> float:
        if self.retry_base_delay <= 0:
            return 0.0
        multiplier = 2.5 if heavy else 1.0
        return min(30.0, self.retry_base_delay * multiplier * attempt)

    def call_json(
        self,
        model: str,
        system_prompt: str,
        user_prompt: str,
        max_tokens: int = 2048,
        temperature: float = 0.2,
        retries: int = 2,
        timeout: int = 120,
        actor_id: str = "arbiter",
        effort: str | None = None,
    ) -> dict[str, Any]:
        """Call local 9100 gateway and extract a valid JSON dict with repair retries."""
        total_attempts = 1 + max(0, int(retries))
        cur_prompt = user_prompt
        last_parse_err = "unknown json error"

        for attempt in range(1, total_attempts + 1):
            raw = self.call_text(
                model=model,
                system_prompt=system_prompt,
                user_prompt=cur_prompt,
                max_tokens=max_tokens,
                temperature=temperature,
                retries=retries,
                timeout=timeout,
                actor_id=actor_id,
                effort=effort,
            )
            try:
                return extract_json_object(raw)
            except ValueError as exc:
                last_parse_err = str(exc)
                if attempt < total_attempts:
                    cur_prompt = (
                        f"{user_prompt}\n\n"
                        f"【格式修正提示】你上一次输出未能解析为合法 JSON 对象（错误：{last_parse_err}）。"
                        "请严格只输出一个完整、合法的 JSON 对象（以 `{` 开头、`}` 结尾），不要附带多余说明或注释。"
                    )

        raise ValueError(
            f"Failed to parse JSON from model={model} after {total_attempts} attempts: {last_parse_err}"
        )


class LLMAPIDriver:
    """Participant driver backed by ``Local9100Client`` with 100% plain-text output."""

    mode: str = "llm_api"

    def __init__(
        self,
        actor_id: str,
        model: str,
        client: Local9100Client,
        *,
        temperature: float = 0.85,
        max_tokens: int = 1024,
        timeout: int = 90,
        retries: int = 2,
        extra_system_prompt: str = "",
        effort: str = "",
    ) -> None:
        self.actor_id: str = actor_id
        self.model: str = model
        self.model_label: str = model
        self.client: Local9100Client = client
        self.temperature: float = float(temperature)
        self.max_tokens: int = int(max_tokens)
        self.timeout: int = int(timeout)
        self.retries: int = int(retries)
        self.extra_system_prompt: str = extra_system_prompt.strip()
        self.effort: str = str(effort or "").strip()

    def _build_system_prompt(self, base_prompt: str, ctx_name: str, ctx_nickname: str) -> str:
        identity = f"你的角色名：{ctx_name}" + (f"（外号：{ctx_nickname}）" if ctx_nickname else "")
        parts = [base_prompt, identity]
        if self.extra_system_prompt:
            parts.append(self.extra_system_prompt)
        return "\n\n".join(parts)

    @staticmethod
    def _extract_unread_inbox_lines(inbox_md: str, max_lines: int = 10) -> str:
        unread = [
            line.strip()
            for line in (inbox_md or "").splitlines()
            if "[未读]" in line
        ]
        if not unread:
            return ""
        return "\n".join(unread[-max_lines:])

    @staticmethod
    def _build_turn_user_prompt(ctx: TurnContext) -> str:
        sections: list[str] = []
        header_bits = [f"当前时间：{ctx.time_str}" if ctx.time_str else "", f"当前位置：{ctx.location}" if ctx.location else ""]
        header = " | ".join(bit for bit in header_bits if bit)
        if header:
            sections.append(header)
        if ctx.world_rules_md.strip():
            sections.append(f"## 世界公开规则\n{ctx.world_rules_md.strip()}")
        briefing = (ctx.briefing_md or "").strip()
        if briefing:
            sections.append(f"## 你的当前状态与情报简报\n{briefing}")
        briefing_has_events = "可见近期事件" in briefing
        briefing_has_inbox = "私信收件箱" in briefing
        if ctx.recent_events_md.strip() and not briefing_has_events:
            sections.append(f"## 近期动态\n{ctx.recent_events_md.strip()}")
        if ctx.inbox_md.strip():
            if briefing_has_inbox:
                unread_only = LLMAPIDriver._extract_unread_inbox_lines(ctx.inbox_md)
                if unread_only:
                    sections.append(f"## 未读私信提醒\n{unread_only}")
            else:
                sections.append(f"## 收件箱与私信\n{ctx.inbox_md.strip()}")
        sections.append(
            f"## 当前回合问题\n{ctx.prompt.strip()}\n\n"
            "请直接用纯自然语言说出你的想法、行动打算与要说的话（严禁括号动作描写、严禁 JSON 格式）。"
        )
        return "\n\n".join(sections)

    @staticmethod
    def _build_encounter_user_prompt(ctx: EncounterContext) -> str:
        sections: list[str] = []
        participants_str = "、".join(ctx.participants) if ctx.participants else "现场众人"
        sections.append(f"当前时间：{ctx.time_str} | 地点：{ctx.location} | 在场人物：{participants_str}")
        if ctx.briefing_md.strip():
            sections.append(f"## 你的当前状态与简报\n{ctx.briefing_md.strip()}")
        sections.append(f"## 现场已发生对话\n{_format_transcript(ctx.transcript)}")
        sections.append(
            f"## 轮到你发言\n{ctx.prompt.strip()}\n\n"
            "请直接用纯自然语言开口回应（严禁括号动作描写、严禁 JSON 格式）。"
        )
        return "\n\n".join(sections)

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        t0 = time.monotonic()
        sys_prompt = self._build_system_prompt(_TURN_SYSTEM_PROMPT, ctx.actor_name, ctx.nickname)
        user_prompt = self._build_turn_user_prompt(ctx)
        call_kwargs: dict[str, Any] = {
            "model": self.model,
            "system_prompt": sys_prompt,
            "user_prompt": user_prompt,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "retries": self.retries,
            "timeout": self.timeout,
            "actor_id": ctx.actor_id,
        }
        if self.effort:
            call_kwargs["effort"] = self.effort
        raw_text = self.client.call_text(**call_kwargs)
        latency_ms = int((time.monotonic() - t0) * 1000)
        return ParticipantReply(
            actor_id=ctx.actor_id,
            raw_text=raw_text.strip(),
            mode=self.mode,
            model_used=self.model,
            latency_ms=latency_ms,
            meta={
                "phase": "turn",
                "time_str": ctx.time_str,
                "location": ctx.location,
            },
        )

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        t0 = time.monotonic()
        sys_prompt = self._build_system_prompt(_ENCOUNTER_SYSTEM_PROMPT, ctx.actor_name, ctx.nickname)
        user_prompt = self._build_encounter_user_prompt(ctx)
        call_kwargs: dict[str, Any] = {
            "model": self.model,
            "system_prompt": sys_prompt,
            "user_prompt": user_prompt,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "retries": self.retries,
            "timeout": self.timeout,
            "actor_id": ctx.actor_id,
        }
        if self.effort:
            call_kwargs["effort"] = self.effort
        raw_text = self.client.call_text(**call_kwargs)
        latency_ms = int((time.monotonic() - t0) * 1000)
        return ParticipantReply(
            actor_id=ctx.actor_id,
            raw_text=raw_text.strip(),
            mode=self.mode,
            model_used=self.model,
            latency_ms=latency_ms,
            meta={
                "phase": "encounter",
                "time_str": ctx.time_str,
                "location": ctx.location,
                "participants": list(ctx.participants),
            },
        )


LLMClient = Local9100Client
