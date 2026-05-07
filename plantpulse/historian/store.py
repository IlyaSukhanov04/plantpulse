"""SQLite storage for samples, alarm events and the audit log."""

from __future__ import annotations

import sqlite3
import threading
from typing import Any, Dict, Iterator, List, Mapping, Optional, Sequence, Tuple

from ..alarms.model import AlarmEvent
from ..tags import TagDef, TagValue
from .compression import DeadbandFilter
from .trend import RESOLUTIONS, TrendPoint, auto_resolution, downsample, mark_gaps

SCHEMA = """
CREATE TABLE IF NOT EXISTS tags (
    id   INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS samples (
    tag_id  INTEGER NOT NULL REFERENCES tags(id),
    ts      REAL NOT NULL,
    value   REAL NOT NULL,
    quality TEXT NOT NULL,
    PRIMARY KEY (tag_id, ts)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS alarm_events (
    id       INTEGER PRIMARY KEY,
    ts       REAL NOT NULL,
    alarm_id TEXT NOT NULL,
    event    TEXT NOT NULL,
    state    TEXT NOT NULL,
    priority TEXT NOT NULL,
    value    REAL NOT NULL,
    operator TEXT,
    note     TEXT
);
CREATE INDEX IF NOT EXISTS alarm_events_ts ON alarm_events(ts);
CREATE TABLE IF NOT EXISTS audit (
    id        INTEGER PRIMARY KEY,
    ts        REAL NOT NULL,
    operator  TEXT NOT NULL,
    source    TEXT NOT NULL,
    action    TEXT NOT NULL,
    target    TEXT NOT NULL,
    old_value TEXT,
    new_value TEXT,
    note      TEXT
);
CREATE INDEX IF NOT EXISTS audit_ts ON audit(ts);
"""


class Historian:
    """Thread-safe: the scan loop writes while API worker threads read.

    Reads use their own connection. In WAL mode that keeps a long export from
    holding up the scan loop.
    """

    def __init__(
        self,
        path: str,
        definitions: Sequence[TagDef],
        heartbeat: float = 60.0,
        flush_every: float = 1.0,
    ) -> None:
        self.path = path
        self._heartbeat = heartbeat
        self._lock = threading.RLock()
        self._read_lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=NORMAL")
        self._db.executescript(SCHEMA)
        self._db.executemany(
            "INSERT OR IGNORE INTO tags(name) VALUES (?)", [(d.name,) for d in definitions]
        )
        self._db.commit()
        self._ids: Dict[str, int] = dict(self._db.execute("SELECT name, id FROM tags").fetchall())
        self._reader = sqlite3.connect(path, check_same_thread=False)
        self._reader.row_factory = sqlite3.Row
        self._filters = {d.name: DeadbandFilter(d.deadband, heartbeat) for d in definitions}
        self._pending: List[Tuple[int, float, float, str]] = []
        self._flush_every = flush_every
        self._last_flush = 0.0
        self.offered = 0
        self.stored = 0

    # -- writes ---------------------------------------------------------------

    def record(self, snapshot: Mapping[str, TagValue], now: float) -> None:
        with self._lock:
            for name, sample in snapshot.items():
                self.offered += 1
                for kept in self._filters[name].offer(sample):
                    self._pending.append((self._ids[name], kept.ts, kept.value, kept.quality.value))
            if now - self._last_flush >= self._flush_every:
                self.flush()
                self._last_flush = now

    def flush(self) -> None:
        with self._lock:
            if self._pending:
                self._db.executemany(
                    "INSERT OR REPLACE INTO samples VALUES (?, ?, ?, ?)", self._pending
                )
                self.stored += len(self._pending)
                self._pending.clear()
            self._db.commit()

    def log_alarm_event(self, event: AlarmEvent) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO alarm_events(ts, alarm_id, event, state, priority, value, operator, "
                "note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    event.ts,
                    event.alarm_id,
                    event.event,
                    event.state.value,
                    event.priority.value,
                    event.value,
                    event.operator,
                    event.note,
                ),
            )

    def log_audit(
        self,
        ts: float,
        operator: str,
        source: str,
        action: str,
        target: str,
        old_value: object = None,
        new_value: object = None,
        note: Optional[str] = None,
    ) -> None:
        """Audit rows are committed at once; they must survive a crash."""
        with self._lock:
            self._db.execute(
                "INSERT INTO audit(ts, operator, source, action, target, old_value, new_value, "
                "note) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    ts,
                    operator,
                    source,
                    action,
                    target,
                    None if old_value is None else str(old_value),
                    None if new_value is None else str(new_value),
                    note or None,
                ),
            )
            self._db.commit()

    def prune(self, before: float) -> int:
        """Drop samples older than ``before``. Events and audit rows are kept."""
        with self._lock:
            removed = self._db.execute("DELETE FROM samples WHERE ts < ?", (before,)).rowcount
            self._db.commit()
            return removed

    # -- reads ----------------------------------------------------------------

    def _query(self, sql: str, params: Sequence[object] = ()) -> List[sqlite3.Row]:
        self.flush()
        with self._read_lock:
            return self._reader.execute(sql, params).fetchall()

    def raw(self, tag: str, start: float, end: float) -> List[Dict[str, Any]]:
        rows = self._query(
            "SELECT ts, value, quality FROM samples WHERE tag_id = ? AND ts >= ? AND ts <= ? "
            "ORDER BY ts",
            (self._ids[tag], start, end),
        )
        return [dict(row) for row in rows]

    def trend(
        self, tag: str, start: float, end: float, resolution: Optional[str] = None
    ) -> Tuple[str, List[TrendPoint]]:
        """Downsampled history as ``(resolution, points)``."""
        chosen = resolution or auto_resolution(end - start)
        # Reach back far enough to find the value in force at ``start``.
        max_hold = self._heartbeat * 1.5
        samples = [(row["ts"], row["value"]) for row in self.raw(tag, start - max_hold, end)]
        marked = mark_gaps(samples, end, max_hold)
        return chosen, downsample(marked, start, end, RESOLUTIONS[chosen])

    def export_rows(
        self, tags: Sequence[str], start: float, end: float
    ) -> Iterator[Tuple[str, float, float, str]]:
        for tag in tags:
            for row in self.raw(tag, start, end):
                yield tag, row["ts"], row["value"], row["quality"]

    def alarm_events(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM alarm_events ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in rows]

    def audit_log(self, limit: int = 100) -> List[Dict[str, Any]]:
        rows = self._query("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,))
        return [dict(row) for row in rows]

    def last_sample_ts(self) -> Optional[float]:
        return self._query("SELECT MAX(ts) FROM samples")[0][0]

    def stats(self) -> Dict[str, Any]:
        rows, oldest, newest = self._query("SELECT COUNT(*), MIN(ts), MAX(ts) FROM samples")[0]
        return {
            "rows": rows,
            "oldest": oldest,
            "newest": newest,
            "offered": self.offered,
            "stored": self.stored,
            "compression_ratio": round(self.offered / self.stored, 1) if self.stored else None,
        }

    def close(self) -> None:
        with self._lock, self._read_lock:
            self.flush()
            self._db.close()
            self._reader.close()
