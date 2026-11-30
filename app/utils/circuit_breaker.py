import logging
import sqlite3
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)

DB_PATH = Path("data/circuit_breaker_state.db")


def _init_db():
    """Initialize the SQLite database for circuit breaker state persistence."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.execute(
        "CREATE TABLE IF NOT EXISTS circuit_breaker ("
        "provider TEXT PRIMARY KEY, "
        "failures INTEGER DEFAULT 0, "
        "open_until REAL, "
        "last_failure_time REAL)"
    )
    conn.commit()
    conn.close()


_init_db()


class CircuitBreaker:
    def __init__(self, max_failures: int = 3, cooldown_seconds: int = 600):
        self._max_failures = max_failures
        self._cooldown_seconds = cooldown_seconds
        self._lock = threading.Lock()

    def _load_state(self, provider_name: str) -> dict:
        conn = sqlite3.connect(str(DB_PATH))
        row = conn.execute(
            "SELECT failures, open_until, last_failure_time FROM circuit_breaker WHERE provider = ?",
            (provider_name,)
        ).fetchone()
        conn.close()
        if row:
            return {"failures": row[0], "open_until": row[1], "last_failure_time": row[2]}
        return {"failures": 0, "open_until": None, "last_failure_time": None}

    def _save_state(self, provider_name: str, state: dict):
        conn = sqlite3.connect(str(DB_PATH))
        conn.execute(
            "INSERT OR REPLACE INTO circuit_breaker (provider, failures, open_until, last_failure_time) "
            "VALUES (?, ?, ?, ?)",
            (provider_name, state["failures"], state["open_until"], state["last_failure_time"])
        )
        conn.commit()
        conn.close()

    def record_success(self, provider_name: str) -> None:
        with self._lock:
            state = self._load_state(provider_name)
            state["failures"] = 0
            state["open_until"] = None
            state["last_failure_time"] = time.monotonic()
            self._save_state(provider_name, state)
            logger.info("Circuit breaker reset for %s (success recorded)", provider_name)

    def record_failure(self, provider_name: str) -> None:
        now = time.monotonic()
        with self._lock:
            state = self._load_state(provider_name)
            state["failures"] = state.get("failures", 0) + 1
            state["last_failure_time"] = now
            if state["failures"] >= self._max_failures:
                state["open_until"] = now + self._cooldown_seconds
                logger.warning(
                    "Circuit BREAKER OPEN for %s (%d failures, cooldown %ds)",
                    provider_name, state["failures"], self._cooldown_seconds
                )
            else:
                logger.info(
                    "Failure %d/%d for %s", state["failures"], self._max_failures, provider_name
                )
            self._save_state(provider_name, state)

    def is_allowed(self, provider_name: str) -> bool:
        now = time.monotonic()
        with self._lock:
            state = self._load_state(provider_name)
            open_until = state.get("open_until")
            if open_until is not None:
                if now < open_until:
                    return False
                # Cooldown elapsed, reset
                state["open_until"] = None
                self._save_state(provider_name, state)
                logger.info("Circuit RESET for %s (cooldown elapsed)", provider_name)
            return True

    def state(self, provider_name: str) -> dict:
        with self._lock:
            state = self._load_state(provider_name)
            return {
                "failures": state.get("failures", 0),
                "open_until": state.get("open_until"),
            }

    def get_all_states(self) -> dict:
        import time as _time
        with self._lock:
            result = {}
            conn = sqlite3.connect(str(DB_PATH))
            rows = conn.execute("SELECT provider, failures, open_until FROM circuit_breaker").fetchall()
            conn.close()
            now = _time.monotonic()
            for provider, failures, open_until in rows:
                result[provider] = {
                    "failures": failures,
                    "open_until": open_until,
                    "open": bool(open_until and open_until > now),
                }
            return result


circuit_breaker = CircuitBreaker()
