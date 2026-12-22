"""The owner's PIN: stored only as a salted scrypt hash, with a lockout on guessing."""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time

MIN_LENGTH = 6
MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60


class Pin:
    def __init__(self, store):
        self._store = store
        self._lock = threading.Lock()

    @staticmethod
    def _hash(pin: str, salt: bytes) -> str:
        return hashlib.scrypt(pin.encode(), salt=salt, n=2**14, r=8, p=1).hex()

    def is_set(self) -> bool:
        return bool(self._store.get("pin"))

    def set(self, pin: str) -> None:
        if len(pin) < MIN_LENGTH:
            raise ValueError(f"PIN must have at least {MIN_LENGTH} characters")
        salt = os.urandom(16)
        self._store.set("pin", f"{salt.hex()}:{self._hash(pin, salt)}")
        self._store.set("pin_failures", "0")

    def locked_for(self) -> int:
        return max(0, int(float(self._store.get("pin_locked_until", "0")) - time.time()))

    def check(self, pin: str) -> bool:
        with self._lock:  # one guess at a time, or parallel guesses would beat the counter
            stored = self._store.get("pin")
            if not stored or self.locked_for() or not isinstance(pin, str):
                return False
            salt, want = stored.split(":")
            if hmac.compare_digest(self._hash(pin[:200], bytes.fromhex(salt)), want):
                self._store.set("pin_failures", "0")
                return True
            failures = int(self._store.get("pin_failures", "0")) + 1
            if failures >= MAX_FAILURES:
                self._store.set("pin_locked_until", str(time.time() + LOCK_SECONDS))
                self._store.audit("pin_locked", seconds=LOCK_SECONDS)
                failures = 0
            self._store.set("pin_failures", str(failures))
            return False
