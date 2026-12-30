# -*- coding: utf-8 -*-
"""
Core participant driver abstractions for the dual-mode simulation engine.

Both ``llm_api`` and ``agent_cli`` drivers implement the same plain-text
``ParticipantDriver`` protocol so the simulation kernel remains completely
agnostic to how each actor thinks behind the scenes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable


class SeatPausedError(RuntimeError):
    """Raised when a participant seat cannot respond and the run must seal."""

    def __init__(self, actor_id: str, reason: str) -> None:
        self.actor_id: str = str(actor_id)
        self.reason: str = str(reason)
        super().__init__(f"[{self.actor_id}] PAUSED_SEALED: {self.reason}")

    @property
    def seat_id(self) -> str:
        """Backward-compatible alias for ``actor_id``."""
        return self.actor_id


@dataclass
class TurnContext:
    """Fog-of-war-filtered context delivered to a participant on a turn wake-up."""

    actor_id: str
    actor_name: str
    nickname: str = ""
    time_str: str = ""
    location: str = ""
    briefing_md: str = ""
    prompt: str = ""
    recent_events_md: str = ""
    world_rules_md: str = ""
    inbox_md: str = ""
    sandbox_dir: str = ""


@dataclass
class EncounterContext:
    """Fog-of-war-filtered context delivered during a face-to-face encounter."""

    actor_id: str
    actor_name: str
    nickname: str = ""
    time_str: str = ""
    location: str = ""
    participants: list[str] = field(default_factory=list)
    briefing_md: str = ""
    transcript: list[dict[str, Any]] = field(default_factory=list)
    prompt: str = ""
    sandbox_dir: str = ""


@dataclass
class ParticipantReply:
    """Unified plain-text response returned by any participant driver."""

    actor_id: str
    raw_text: str
    mode: str
    model_used: str
    latency_ms: int = 0
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "actor_id": self.actor_id,
            "raw_text": self.raw_text,
            "mode": self.mode,
            "model_used": self.model_used,
            "latency_ms": self.latency_ms,
            "meta": dict(self.meta),
        }


@runtime_checkable
class ParticipantDriver(Protocol):
    """Unified plain-text driver contract for ``llm_api`` and ``agent_cli`` seats."""

    mode: str
    model_label: str

    def decide_turn(self, ctx: TurnContext) -> ParticipantReply:
        """Produce a natural-language decision and speech for the current turn."""
        ...

    def speak_encounter(self, ctx: EncounterContext) -> ParticipantReply:
        """Produce a natural-language line during a live face-to-face encounter."""
        ...
