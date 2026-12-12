"""Security, privacy, path containment, and digest-bound ActionIntent policy."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .models import ActionIntent

FORBIDDEN_HUMAN_SURVEILLANCE_KEYS = frozenset(
    {
        "keystroke",
        "keystrokes",
        "webcam",
        "camera_frame",
        "screen_capture",
        "screenshot",
        "mouse_jiggle",
        "employee_id",
        "worker_id",
        "biometric",
        "heart_rate",
        "gps_person",
        "audio_mic",
    }
)


class PolicyViolationError(ValueError):
    """Raised when a path, telemetry schema, or ActionIntent check fails."""


def resolve_safe_path(base_dir: str | Path, candidate: str | Path) -> Path:
    """Contain paths within base_dir to prevent directory traversal."""
    base = Path(base_dir).resolve()
    raw = Path(candidate)
    target = (base / raw).resolve() if not raw.is_absolute() else raw.resolve()
    try:
        target.relative_to(base)
    except ValueError as exc:
        raise PolicyViolationError(
            f"Path '{candidate}' escapes workspace boundary '{base}'. Nice try, though."
        ) from exc
    return target


def validate_telemetry_record(record: dict[str, Any]) -> None:
    """Enforce software/workflow-only telemetry; block human surveillance fields."""
    lowered = {str(k).strip().lower() for k in record.keys()}
    forbidden = lowered.intersection(FORBIDDEN_HUMAN_SURVEILLANCE_KEYS)
    if forbidden:
        joined = ", ".join(sorted(forbidden))
        raise PolicyViolationError(
            f"Rejected human-surveillance telemetry field(s): {joined}. "
            "Digital Sixth Sense watches services, queues, and logs—never people."
        )
    meta = record.get("metadata")
    if isinstance(meta, dict):
        meta_lower = {str(k).strip().lower() for k in meta.keys()}
        meta_forbidden = meta_lower.intersection(FORBIDDEN_HUMAN_SURVEILLANCE_KEYS)
        if meta_forbidden:
            joined = ", ".join(sorted(meta_forbidden))
            raise PolicyViolationError(
                f"Rejected human-surveillance metadata field(s): {joined}."
            )


def canonical_digest(payload: Any) -> str:
    """Compute deterministic SHA-256 hex digest of a JSON-serializable payload."""
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_action_intent(
    action: str,
    target: str,
    payload: Any,
    actor: str = "cli-operator",
    dry_run: bool = False,
) -> ActionIntent:
    """Create a digest-bound ActionIntent for any mutating operation."""
    ts = datetime.now(timezone.utc).isoformat()
    p_digest = canonical_digest(payload)
    intent_body = {
        "action": action,
        "target": target,
        "actor": actor,
        "timestamp": ts,
        "payload_digest": p_digest,
        "dry_run": dry_run,
    }
    i_digest = canonical_digest(intent_body)
    return ActionIntent(
        action=action,
        target=target,
        actor=actor,
        timestamp=ts,
        payload_digest=p_digest,
        intent_digest=i_digest,
        dry_run=dry_run,
    )


def verify_action_intent(intent: ActionIntent, payload: Any) -> None:
    """Verify that an ActionIntent matches the payload and has an untampered digest."""
    expected_payload = canonical_digest(payload)
    if intent.payload_digest != expected_payload:
        raise PolicyViolationError(
            "ActionIntent payload digest mismatch. Mutation aborted before touching state."
        )
    intent_body = {
        "action": intent.action,
        "target": intent.target,
        "actor": intent.actor,
        "timestamp": intent.timestamp,
        "payload_digest": intent.payload_digest,
        "dry_run": intent.dry_run,
    }
    expected_intent = canonical_digest(intent_body)
    if intent.intent_digest != expected_intent:
        raise PolicyViolationError(
            "ActionIntent signature verification failed. Refusing to mutate state."
        )
