# -*- coding: utf-8 -*-
"""
Participant driver factory supporting mixed ``llm_api`` + ``agent_cli`` casts
and strict ``pilot_9100`` vs ``official_cast`` profile routing.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from .agent_cli import AgentCLIDriver, SandboxManager
from .base import ParticipantDriver
from .doubao_work import DEFAULT_DOUBAO_WORK_PORT, DoubaoWorkDriver
from .llm_api import DEFAULT_9100_ENDPOINT, LLMAPIDriver, Local9100Client

PILOT_9100_ALLOWED_MODELS: frozenset[str] = frozenset({"glm-5.4", "deepseek-flash"})

_RESERVED_PARTICIPANT_KEYS: frozenset[str] = frozenset(
    {
        "profile",
        "profiles",
        "seats",
        "roster",
        "actors",
        "defaults",
        "gateway_url",
        "base_url",
        "endpoint",
        "api_format",
        "arbiter_model",
        "arbiter_effort",
        "arbiter_effort_official",
        "npc_model",
        "narrator_model",
        "narrator_model_official",
        "narrator_effort",
        "narrator_effort_official",
        "pilot_allowed_models",
    }
)


def _extract_seats_config(config: dict[str, Any], profile: str) -> dict[str, dict[str, Any]]:
    """Extract per-actor seat definitions from flexible YAML/dict config layouts."""
    participants_cfg = config.get("participants") or {}
    seats: dict[str, dict[str, Any]] = {}

    if isinstance(participants_cfg, dict):
        # 1. Explicit `seats` / `roster` mapping.
        for container_key in ("seats", "roster"):
            container = participants_cfg.get(container_key)
            if isinstance(container, dict):
                for actor_id, seat_cfg in container.items():
                    if isinstance(seat_cfg, dict):
                        seats[str(actor_id)] = dict(seat_cfg)

        # 2. Direct seat entries under `participants.<actor_id>`.
        for key, val in participants_cfg.items():
            if key in _RESERVED_PARTICIPANT_KEYS:
                continue
            if isinstance(val, dict):
                merged = dict(seats.get(str(key), {}))
                merged.update(val)
                seats[str(key)] = merged

        # 3. Profile-scoped overrides under `participants.profiles.<profile>`.
        profiles_map = participants_cfg.get("profiles")
        if isinstance(profiles_map, dict) and isinstance(profiles_map.get(profile), dict):
            prof_seats = profiles_map[profile]
            # Support either `profiles.<profile>.seats.<actor_id>` or `profiles.<profile>.<actor_id>`.
            nested = prof_seats.get("seats") if isinstance(prof_seats.get("seats"), dict) else prof_seats
            for actor_id, seat_cfg in nested.items():
                if actor_id in _RESERVED_PARTICIPANT_KEYS or not isinstance(seat_cfg, dict):
                    continue
                merged = dict(seats.get(str(actor_id), {}))
                merged.update(seat_cfg)
                seats[str(actor_id)] = merged

    # 4. Fallback to top-level `actors` if no explicit `participants` seats were declared.
    if not seats:
        actors_cfg = config.get("actors")
        if isinstance(actors_cfg, dict):
            for actor_id, actor_cfg in actors_cfg.items():
                if isinstance(actor_cfg, dict):
                    seats[str(actor_id)] = dict(actor_cfg)
        elif isinstance(actors_cfg, list):
            for item in actors_cfg:
                if isinstance(item, dict):
                    aid = item.get("actor_id") or item.get("id")
                    if aid:
                        seats[str(aid)] = dict(item)

    return seats


def create_driver(
    actor_id: str,
    seat_cfg: dict[str, Any],
    *,
    profile: str = "pilot_9100",
    client: Local9100Client | None = None,
    sandbox_manager: SandboxManager | None = None,
    defaults: dict[str, Any] | None = None,
) -> ParticipantDriver:
    """Instantiate a single ``ParticipantDriver`` (``llm_api`` or ``agent_cli``)."""
    merged_cfg: dict[str, Any] = dict(defaults or {})
    merged_cfg.update(seat_cfg or {})

    is_pilot = profile == "pilot_9100"

    if is_pilot:
        mode = str(merged_cfg.get("pilot_mode") or merged_cfg.get("mode") or "llm_api").strip().lower()
    else:
        mode = str(merged_cfg.get("official_mode") or merged_cfg.get("mode") or "llm_api").strip().lower()

    if mode == "llm_api":
        if client is None:
            client = Local9100Client()
        if is_pilot:
            model = str(merged_cfg.get("pilot_model") or merged_cfg.get("model") or "").strip()
            if model not in PILOT_9100_ALLOWED_MODELS:
                raise ValueError(
                    f"Seat {actor_id!r} resolved to model {model!r}, which is forbidden in "
                    f"'pilot_9100' profile (allowed: {sorted(PILOT_9100_ALLOWED_MODELS)})"
                )
        else:
            model = str(
                merged_cfg.get("official_model")
                or merged_cfg.get("model")
                or merged_cfg.get("pilot_model")
                or "glm-5.4"
            ).strip()

        return LLMAPIDriver(
            actor_id=actor_id,
            model=model,
            client=client,
            temperature=float(merged_cfg.get("temperature", 0.85)),
            max_tokens=int(merged_cfg.get("max_tokens", 1024)),
            timeout=int(merged_cfg.get("timeout_sec", merged_cfg.get("timeout", 90))),
            retries=int(merged_cfg.get("retries", 2)),
            extra_system_prompt=str(merged_cfg.get("extra_system_prompt", "")),
            effort=str(merged_cfg.get("effort", "")).strip(),
        )

    if mode == "agent_cli":
        cli_provider = str(
            merged_cfg.get("cli_provider")
            or merged_cfg.get("provider")
            or ("custom_cmd" if merged_cfg.get("custom_cmd") else "claude")
        ).strip().lower()

        if is_pilot:
            model = str(merged_cfg.get("pilot_model") or merged_cfg.get("model") or "").strip()
            if cli_provider != "custom_cmd" and model and model not in PILOT_9100_ALLOWED_MODELS:
                raise ValueError(
                    f"Seat {actor_id!r} (agent_cli/{cli_provider}) model {model!r} is forbidden in "
                    f"'pilot_9100' profile (allowed: {sorted(PILOT_9100_ALLOWED_MODELS)})"
                )
        else:
            model = str(
                merged_cfg.get("official_model")
                or merged_cfg.get("model")
                or merged_cfg.get("pilot_model")
                or ""
            ).strip()

        return AgentCLIDriver(
            actor_id=actor_id,
            cli_provider=cli_provider,
            model=model,
            sandbox_manager=sandbox_manager,
            sandbox_dir=merged_cfg.get("sandbox_dir"),
            timeout_sec=int(merged_cfg.get("timeout_sec", merged_cfg.get("timeout", 120))),
            retries=int(merged_cfg.get("retries", 0)),
            no_tools_hint=bool(merged_cfg.get("no_tools_hint", False)),
            custom_cmd=merged_cfg.get("custom_cmd"),
            extra_args=merged_cfg.get("extra_args"),
            allow_sandbox_notes=bool(merged_cfg.get("allow_sandbox_notes", True)),
            env_overrides=merged_cfg.get("env_overrides"),
            effort=str(merged_cfg.get("effort", "")).strip(),
        )

    if mode == "doubao_work":
        model = str(
            merged_cfg.get("official_model")
            or merged_cfg.get("model")
            or "Qwen 4 Max"
        ).strip()
        return DoubaoWorkDriver(
            actor_id=actor_id,
            model=model,
            effort=str(merged_cfg.get("effort", "高")).strip() or "高",
            port=int(merged_cfg.get("port", DEFAULT_DOUBAO_WORK_PORT)),
            sandbox_manager=sandbox_manager,
            sandbox_dir=merged_cfg.get("sandbox_dir"),
            timeout_sec=int(merged_cfg.get("timeout_sec", merged_cfg.get("timeout", 240))),
            retries=int(merged_cfg.get("retries", 2)),
            extra_system_prompt=str(merged_cfg.get("extra_system_prompt", "")),
        )

    raise ValueError(f"Unsupported participant mode {mode!r} for actor {actor_id!r}")


def build_drivers(
    config: dict[str, Any],
    run_dir: Path | str,
    shared_client: Local9100Client | None = None,
) -> tuple[dict[str, ParticipantDriver], Local9100Client]:
    """Build all configured participant drivers and return ``(drivers, shared_client)``."""
    participants_cfg = config.get("participants") or {}
    profile = str(
        (participants_cfg.get("profile") if isinstance(participants_cfg, dict) else None)
        or config.get("profile")
        or "pilot_9100"
    ).strip()

    endpoint = DEFAULT_9100_ENDPOINT
    api_format = "auto"
    if isinstance(participants_cfg, dict):
        endpoint = str(
            participants_cfg.get("gateway_url")
            or participants_cfg.get("endpoint")
            or participants_cfg.get("base_url")
            or endpoint
        ).strip()
        api_format = str(participants_cfg.get("api_format") or "auto").strip()
        # Allow per-profile gateway/api_format override (e.g. openai_compatible / anthropic_compatible)
        profiles_map = participants_cfg.get("profiles")
        if isinstance(profiles_map, dict) and isinstance(profiles_map.get(profile), dict):
            prof_cfg = profiles_map[profile]
            prof_ep = prof_cfg.get("gateway_url") or prof_cfg.get("endpoint") or prof_cfg.get("base_url")
            if prof_ep:
                endpoint = str(prof_ep).strip()
            if prof_cfg.get("api_format"):
                api_format = str(prof_cfg["api_format"]).strip()
    elif config.get("gateway_url"):
        endpoint = str(config["gateway_url"]).strip()

    # CLI or environment variable overrides take highest precedence when explicitly provided
    if config.get("_endpoint_override"):
        endpoint = str(config["_endpoint_override"]).strip()
    elif os.environ.get("AETHER_API_ENDPOINT", "").strip():
        endpoint = os.environ["AETHER_API_ENDPOINT"].strip()
    if config.get("_api_format_override"):
        api_format = str(config["_api_format_override"]).strip()
    elif os.environ.get("AETHER_API_FORMAT", "").strip():
        api_format = os.environ["AETHER_API_FORMAT"].strip()

    client = (
        shared_client
        if shared_client is not None
        else Local9100Client(endpoint=endpoint, api_format=api_format)
    )
    sandbox_manager = SandboxManager(Path(run_dir))

    defaults = (
        dict(participants_cfg.get("defaults") or {})
        if isinstance(participants_cfg, dict) and isinstance(participants_cfg.get("defaults"), dict)
        else {}
    )
    seats = _extract_seats_config(config, profile=profile)

    drivers: dict[str, ParticipantDriver] = {}
    for actor_id, seat_cfg in seats.items():
        drivers[actor_id] = create_driver(
            actor_id=actor_id,
            seat_cfg=seat_cfg,
            profile=profile,
            client=client,
            sandbox_manager=sandbox_manager,
            defaults=defaults,
        )

    return drivers, client


create_all_drivers = build_drivers
