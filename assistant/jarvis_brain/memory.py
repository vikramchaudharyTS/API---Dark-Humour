"""Long-term memory in one local file: facts about the owner, and what goes on in Jarvis's own head.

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
            "CREATE TABLE IF NOT EXISTS talks(id INTEGER PRIMARY KEY, ts REAL, owner TEXT, jarvis TEXT);"  # not thought about yet
            "CREATE TABLE IF NOT EXISTS mind(id INTEGER PRIMARY KEY, kind TEXT, text TEXT, ts REAL, due REAL DEFAULT 0, done INTEGER DEFAULT 0);"
        )

    def _all(self, sql, *args):
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # --- facts about the owner --------------------------------------------------------
    def save(self, text: str, private: bool) -> str:
        words = self._words(text)
        for id, known in self._all("SELECT rowid,text FROM facts WHERE private=?", int(private)):
            if words and self._words(known) == words:  # said before
                self._all("DELETE FROM facts WHERE rowid=?", id)
        self._all("INSERT INTO facts(text,private,saved) VALUES(?,?,?)", text, int(private), time.strftime("%Y-%m-%d"))
        return "saved"

    @staticmethod
    def _words(text: str) -> list[str]:
        return re.findall(r"\w+", text.casefold())

    def search(self, query: str, include_private: bool, limit: int = 20) -> list[dict]:
        words = re.findall(r"\w+", query)
        hidden = "" if include_private else " AND private=0"
        columns = "SELECT rowid,text,saved FROM facts"
        if words:
            rows = self._all(f"{columns} WHERE facts MATCH ?{hidden} ORDER BY rank LIMIT {int(limit)}", " OR ".join(f'"{w}"' for w in words))
        else:
            rows = self._all(f"{columns} WHERE 1{hidden} ORDER BY rowid DESC LIMIT {int(limit)}")
        return [{"id": r[0], "fact": r[1], "saved": r[2]} for r in rows]

    def forget(self, id: int, include_private: bool) -> str:
        found = self._all("SELECT private FROM facts WHERE rowid=?", id)
        if not found or (found[0][0] and not include_private):
            return "no such memory"
        self._all("DELETE FROM facts WHERE rowid=?", id)
        return "forgotten"

    # --- conversations he hasn't thought about yet ------------------------------------
    def talked(self, owner: str, jarvis: str) -> None:
        self._all("INSERT INTO talks(ts,owner,jarvis) VALUES(?,?,?)", time.time(), owner[:2000], jarvis[:2000])

    def talks(self) -> list[tuple]:
        return self._all("SELECT id,ts,owner,jarvis FROM talks ORDER BY id")

    def thought_about(self, last_id: int) -> None:
        self._all("DELETE FROM talks WHERE id<=?", last_id)

    # --- his own head: view, talk (what a conversation was about), plan (ask later), thought (to tell), topic ------
    def think(self, kind: str, text: str, due: float = 0) -> None:
        self._all("INSERT INTO mind(kind,text,ts,due) VALUES(?,?,?,?)", kind, text, time.time(), due)

    def thoughts(self, kind: str, limit: int, open_only: bool = False) -> list[dict]:
        """The newest ones, oldest first."""
        rows = self._all(f"SELECT id,text,ts,due FROM mind WHERE kind=?{' AND done=0' if open_only else ''} ORDER BY id DESC LIMIT ?", kind, limit)
        return [{"id": r[0], "text": r[1], "ts": r[2], "due": r[3]} for r in reversed(rows)]

    def done(self, id: int) -> None:
        self._all("UPDATE mind SET done=1 WHERE id=?", id)

    # --- small notes to himself ---------------------------------------------------------
    def get(self, key: str) -> str:
        rows = self._all("SELECT v FROM kv WHERE k=?", key)
        return rows[0][0] if rows else ""

    def set(self, key: str, value: str) -> None:
        self._all("INSERT INTO kv(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key, value)
