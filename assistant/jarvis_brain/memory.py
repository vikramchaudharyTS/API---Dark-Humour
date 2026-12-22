"""Long-term memory: facts Jarvis was told to keep, searchable, in a local file.

Facts saved by the local model are marked private and never shown to the cloud model.
"""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path


class Memory:
    def __init__(self, path: Path | str):
        self._lock = threading.Lock()
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.executescript(
            "CREATE VIRTUAL TABLE IF NOT EXISTS facts USING fts5(text, private UNINDEXED, saved UNINDEXED);"
            "CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);"
        )

    def _all(self, sql, *args):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    def save(self, text: str, private: bool) -> str:
        self._all("INSERT INTO facts(text,private,saved) VALUES(?,?,?)", text, int(private), time.strftime("%Y-%m-%d"))
        return "saved"

    def search(self, query: str, include_private: bool) -> list[dict]:
        words = re.findall(r"\w+", query)
        hidden = "" if include_private else " AND private=0"
        columns = "SELECT rowid,text,saved FROM facts"
        if words:
            rows = self._all(f"{columns} WHERE facts MATCH ?{hidden} ORDER BY rank LIMIT 20", " OR ".join(f'"{w}"' for w in words))
        else:
            rows = self._all(f"{columns} WHERE 1{hidden} ORDER BY rowid DESC LIMIT 50")
        return [{"id": r[0], "fact": r[1], "saved": r[2]} for r in rows]

    def forget(self, id: int, include_private: bool) -> str:
        found = self._all("SELECT private FROM facts WHERE rowid=?", id)
        if not found or (found[0][0] and not include_private):
            return "no such memory"
        self._all("DELETE FROM facts WHERE rowid=?", id)
        return "forgotten"

    def get(self, key: str) -> str:
        rows = self._all("SELECT v FROM kv WHERE k=?", key)
        return rows[0][0] if rows else ""

    def set(self, key: str, value: str) -> None:
        self._all("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, value)
