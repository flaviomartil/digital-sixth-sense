"""SQLite WAL event log and canonical JSON-LD provenance export."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from . import __version__
from .models import (
    ActionIntent,
    BaselineProfile,
    FeedbackRecord,
    IncidentVerdict,
    MuteRule,
    TelemetryEvent,
)
from .policy import canonical_digest, verify_action_intent


class SixthStorage:
    """Local-first SQLite WAL store for telemetry, baselines, incidents, and audit trails."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def _tx(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._tx() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    timestamp REAL NOT NULL,
                    service TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    value REAL NOT NULL,
                    sensor_id TEXT NOT NULL,
                    hyperedge TEXT NOT NULL,
                    correlation_group TEXT NOT NULL,
                    metadata_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_events_stream_ts
                    ON events(service, metric, sensor_id, timestamp);

                CREATE TABLE IF NOT EXISTS baselines (
                    service TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    sensor_id TEXT NOT NULL,
                    median REAL NOT NULL,
                    mad_scaled REAL NOT NULL,
                    iqr REAL NOT NULL,
                    baseline_slope REAL NOT NULL,
                    sample_count INTEGER NOT NULL,
                    missing_ratio REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (service, metric, sensor_id)
                );

                CREATE TABLE IF NOT EXISTS incidents (
                    incident_id TEXT PRIMARY KEY,
                    hyperedge TEXT NOT NULL,
                    timestamp REAL NOT NULL,
                    verdict TEXT NOT NULL,
                    priority_score REAL NOT NULL,
                    hysteresis_state TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS feedback (
                    feedback_id TEXT PRIMARY KEY,
                    incident_id TEXT NOT NULL,
                    label TEXT NOT NULL,
                    note TEXT NOT NULL,
                    timestamp REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS mutes (
                    rule_id TEXT PRIMARY KEY,
                    target TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS calibration (
                    key TEXT PRIMARY KEY,
                    weight REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS audit_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    action TEXT NOT NULL,
                    target TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    intent_digest TEXT NOT NULL,
                    payload_digest TEXT NOT NULL,
                    timestamp TEXT NOT NULL
                );
                """
            )

    def _record_audit(self, conn: sqlite3.Connection, intent: ActionIntent) -> None:
        conn.execute(
            """
            INSERT INTO audit_log (action, target, actor, intent_digest, payload_digest, timestamp)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                intent.action,
                intent.target,
                intent.actor,
                intent.intent_digest,
                intent.payload_digest,
                intent.timestamp,
            ),
        )

    def insert_events(self, events: list[TelemetryEvent], intent: ActionIntent) -> int:
        payload = [e.to_dict() for e in events]
        verify_action_intent(intent, payload)
        if intent.dry_run:
            return len(events)
        with self._tx() as conn:
            conn.executemany(
                """
                INSERT INTO events (
                    timestamp, service, metric, value, sensor_id,
                    hyperedge, correlation_group, metadata_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        e.timestamp,
                        e.service,
                        e.metric,
                        e.value,
                        e.sensor_id,
                        e.hyperedge,
                        e.correlation_group,
                        json.dumps(e.metadata, sort_keys=True),
                    )
                    for e in events
                ],
            )
            self._record_audit(conn, intent)
        return len(events)

    def load_events(self, limit: int | None = None) -> list[TelemetryEvent]:
        sql = "SELECT * FROM events ORDER BY timestamp ASC, id ASC"
        params: tuple[Any, ...] = ()
        if limit is not None:
            sql += " LIMIT ?"
            params = (limit,)
        with self._tx() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            TelemetryEvent(
                timestamp=float(r["timestamp"]),
                service=str(r["service"]),
                metric=str(r["metric"]),
                value=float(r["value"]),
                sensor_id=str(r["sensor_id"]),
                hyperedge=str(r["hyperedge"]),
                correlation_group=str(r["correlation_group"]),
                metadata=json.loads(r["metadata_json"]),
            )
            for r in rows
        ]

    def save_baselines(self, profiles: list[BaselineProfile], intent: ActionIntent) -> int:
        payload = [p.to_dict() for p in profiles]
        verify_action_intent(intent, payload)
        if intent.dry_run:
            return len(profiles)
        now = time.time()
        with self._tx() as conn:
            conn.executemany(
                """
                INSERT INTO baselines (
                    service, metric, sensor_id, median, mad_scaled,
                    iqr, baseline_slope, sample_count, missing_ratio, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(service, metric, sensor_id) DO UPDATE SET
                    median = excluded.median,
                    mad_scaled = excluded.mad_scaled,
                    iqr = excluded.iqr,
                    baseline_slope = excluded.baseline_slope,
                    sample_count = excluded.sample_count,
                    missing_ratio = excluded.missing_ratio,
                    updated_at = excluded.updated_at
                """,
                [
                    (
                        p.service,
                        p.metric,
                        p.sensor_id,
                        p.median,
                        p.mad_scaled,
                        p.iqr,
                        p.baseline_slope,
                        p.sample_count,
                        p.missing_ratio,
                        now,
                    )
                    for p in profiles
                ],
            )
            self._record_audit(conn, intent)
        return len(profiles)

    def load_baselines(self) -> dict[tuple[str, str, str], BaselineProfile]:
        with self._tx() as conn:
            rows = conn.execute("SELECT * FROM baselines").fetchall()
        result: dict[tuple[str, str, str], BaselineProfile] = {}
        for r in rows:
            prof = BaselineProfile(
                service=str(r["service"]),
                metric=str(r["metric"]),
                sensor_id=str(r["sensor_id"]),
                median=float(r["median"]),
                mad_scaled=float(r["mad_scaled"]),
                iqr=float(r["iqr"]),
                baseline_slope=float(r["baseline_slope"]),
                sample_count=int(r["sample_count"]),
                missing_ratio=float(r["missing_ratio"]),
            )
            result[(prof.service, prof.metric, prof.sensor_id)] = prof
        return result

    def save_incidents(self, verdicts: list[IncidentVerdict], intent: ActionIntent) -> int:
        payload = [v.to_dict() for v in verdicts]
        verify_action_intent(intent, payload)
        if intent.dry_run:
            return len(verdicts)
        with self._tx() as conn:
            conn.executemany(
                """
                INSERT INTO incidents (
                    incident_id, hyperedge, timestamp, verdict,
                    priority_score, hysteresis_state, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(incident_id) DO UPDATE SET
                    verdict = excluded.verdict,
                    priority_score = excluded.priority_score,
                    hysteresis_state = excluded.hysteresis_state,
                    payload_json = excluded.payload_json
                """,
                [
                    (
                        v.incident_id,
                        v.hyperedge,
                        v.timestamp,
                        v.verdict,
                        v.priority_score,
                        v.hysteresis_state,
                        json.dumps(v.to_dict(), sort_keys=True),
                    )
                    for v in verdicts
                ],
            )
            self._record_audit(conn, intent)
        return len(verdicts)

    def load_incident(self, incident_id: str) -> dict[str, Any] | None:
        with self._tx() as conn:
            row = conn.execute(
                "SELECT payload_json FROM incidents WHERE incident_id = ?",
                (incident_id,),
            ).fetchone()
        if row is None:
            return None
        return json.loads(row["payload_json"])

    def list_incidents(self) -> list[dict[str, Any]]:
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT payload_json FROM incidents ORDER BY timestamp DESC"
            ).fetchall()
        return [json.loads(r["payload_json"]) for r in rows]

    def add_mute(self, mute: MuteRule, intent: ActionIntent) -> MuteRule:
        payload = mute.to_dict()
        verify_action_intent(intent, payload)
        if intent.dry_run:
            return mute
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO mutes (rule_id, target, reason, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(rule_id) DO UPDATE SET
                    target = excluded.target,
                    reason = excluded.reason,
                    expires_at = excluded.expires_at
                """,
                (mute.rule_id, mute.target, mute.reason, mute.created_at, mute.expires_at),
            )
            self._record_audit(conn, intent)
        return mute

    def active_mutes(self, now_ts: float | None = None) -> list[MuteRule]:
        ts = time.time() if now_ts is None else now_ts
        with self._tx() as conn:
            rows = conn.execute(
                "SELECT * FROM mutes WHERE expires_at > ? ORDER BY expires_at ASC",
                (ts,),
            ).fetchall()
        return [
            MuteRule(
                rule_id=str(r["rule_id"]),
                target=str(r["target"]),
                reason=str(r["reason"]),
                created_at=float(r["created_at"]),
                expires_at=float(r["expires_at"]),
            )
            for r in rows
        ]

    def add_feedback(self, record: FeedbackRecord, intent: ActionIntent) -> FeedbackRecord:
        payload = record.to_dict()
        verify_action_intent(intent, payload)
        if intent.dry_run:
            return record
        with self._tx() as conn:
            conn.execute(
                """
                INSERT INTO feedback (feedback_id, incident_id, label, note, timestamp)
                VALUES (?, ?, ?, ?, ?)
                """,
                (
                    record.feedback_id,
                    record.incident_id,
                    record.label,
                    record.note,
                    record.timestamp,
                ),
            )
            self._record_audit(conn, intent)
        return record

    def save_calibration_weights(self, weights: dict[str, float], intent: ActionIntent) -> None:
        verify_action_intent(intent, weights)
        if intent.dry_run:
            return
        now = time.time()
        with self._tx() as conn:
            conn.executemany(
                """
                INSERT INTO calibration (key, weight, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET weight = excluded.weight, updated_at = excluded.updated_at
                """,
                [(k, float(v), now) for k, v in weights.items()],
            )
            self._record_audit(conn, intent)

    def load_calibration_weights(self) -> dict[str, float]:
        with self._tx() as conn:
            rows = conn.execute("SELECT key, weight FROM calibration").fetchall()
        return {str(r["key"]): float(r["weight"]) for r in rows}

    def audit_count(self) -> int:
        with self._tx() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM audit_log").fetchone()
        return int(row["c"]) if row else 0

    def stats(self) -> dict[str, int]:
        with self._tx() as conn:
            counts = {}
            for tbl in ("events", "baselines", "incidents", "feedback", "mutes", "audit_log"):
                row = conn.execute(f"SELECT COUNT(*) AS c FROM {tbl}").fetchone()
                counts[tbl] = int(row["c"]) if row else 0
        return counts


def build_jsonld_bundle(verdicts: list[IncidentVerdict], source_label: str = "local-stream") -> dict[str, Any]:
    """Export canonical JSON-LD provenance bundle for incidents."""
    graph = [
        {
            "@id": f"urn:sixth:incident:{v.incident_id}",
            "@type": "sixth:IncidentVerdict",
            "sixth:hyperedge": v.hyperedge,
            "sixth:timestamp": v.timestamp,
            "sixth:verdict": v.verdict,
            "sixth:priorityScore": v.priority_score,
            "sixth:hysteresisState": v.hysteresis_state,
            "sixth:rawVotes": v.raw_votes,
            "sixth:effectiveVotes": v.effective_votes,
            "sixth:duplicateDiscountSaved": v.duplicate_discount_saved,
            "sixth:missingTelemetryStreams": v.missing_telemetry_streams,
            "sixth:fuzzyEvaluation": v.fuzzy.to_dict(),
            "sixth:explanation": v.explanation,
            "sixth:recommendedChecks": v.recommended_checks,
        }
        for v in verdicts
    ]
    core_doc = {
        "@context": {
            "sixth": "https://digital-sixth-sense.local/vocab#",
            "prov": "http://www.w3.org/ns/prov#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
        },
        "@type": "sixth:TelemetryDossier",
        "prov:wasGeneratedBy": {
            "@type": "prov:Activity",
            "sixth:tool": "digital-sixth-sense",
            "sixth:version": __version__,
            "sixth:source": source_label,
        },
        "@graph": graph,
    }
    core_doc["sixth:integrityDigest"] = canonical_digest(core_doc)
    return core_doc
