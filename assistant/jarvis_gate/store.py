"""The gate's database: requests, standing permissions, messages, and the audit log.

Every audit row includes the hash of the row before it, so editing or deleting history
breaks the chain and `python -m jarvis_gate verify-log` reports where. (Cutting off only
the newest rows can't be seen this way; the real protection is that the AI can't open this file.)
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from pathlib import Path

_TABLES = """
CREATE TABLE IF NOT EXISTS requests(
  id TEXT PRIMARY KEY, created REAL, expires REAL, action TEXT, args TEXT, digest TEXT, files TEXT,
  reason TEXT, preview TEXT, why TEXT, status TEXT, via TEXT, decided REAL, result TEXT, ai_waits INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS runs(action TEXT, scope TEXT, ts REAL);
CREATE TABLE IF NOT EXISTS grants(
  id INTEGER PRIMARY KEY, target TEXT, scope TEXT, label TEXT, created REAL, expires REAL, uses INTEGER DEFAULT 0, revoked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, ts REAL, event TEXT, data TEXT, prev TEXT, hash TEXT);
CREATE TABLE IF NOT EXISTS inbox(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS outbox(id INTEGER PRIMARY KEY, ts REAL, kind TEXT, text TEXT);
CREATE TABLE IF NOT EXISTS urls(url TEXT PRIMARY KEY, ts REAL);
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
"""


def canonical(value) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def digest(value) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Store:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_TABLES)
        self.changed = threading.Condition(self._lock)

    def query(self, sql: str, *args) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self._db.execute(sql, args).fetchall()]

    def run(self, sql: str, *args) -> int:
        """Execute a write; returns how many rows it changed."""
        with self._lock:
            count = self._db.execute(sql, args).rowcount
            self.changed.notify_all()
            return count

    def insert(self, table: str, **values) -> int:
        with self._lock:
            columns, marks = ",".join(values), ",".join("?" * len(values))
            row = self._db.execute(f"INSERT INTO {table}({columns}) VALUES({marks})", tuple(values.values()))
            self.changed.notify_all()
            return row.lastrowid

    def get(self, key: str, default: str = "") -> str:
        rows = self.query("SELECT v FROM kv WHERE k=?", key)
        return rows[0]["v"] if rows else default

    def set(self, key: str, value: str) -> None:
        self.run("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, value)

    # --- audit ---------------------------------------------------------------
    def audit(self, event: str, **data) -> None:
        with self._lock:
            last = self.query("SELECT hash FROM audit ORDER BY seq DESC LIMIT 1")
            prev = last[0]["hash"] if last else ""
            ts, text = time.time(), canonical(data)
            self.insert("audit", ts=ts, event=event, data=text, prev=prev, hash=digest([prev, ts, event, text]))

    def verify_audit(self) -> tuple[int, int | None]:
        """(rows checked, sequence number of the first bad row or None)."""
        prev, count = "", 0
        for row in self.query("SELECT * FROM audit ORDER BY seq"):
            count += 1
            good = row["prev"] == prev and row["seq"] == count
            if not good or row["hash"] != digest([prev, row["ts"], row["event"], row["data"]]):
                return count, row["seq"]
            prev = row["hash"]
        return count, None

    # --- messages ---------------------------------------------------------------
    def say(self, text: str, kind: str = "reply") -> None:
        self.insert("outbox", ts=time.time(), kind=kind, text=text)
        self.run("DELETE FROM outbox WHERE id <= (SELECT MAX(id) FROM outbox) - 2000")

    def put_event(self, kind: str, **data) -> None:
        self.insert("inbox", ts=time.time(), kind=kind, data=canonical(data))
