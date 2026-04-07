"""In-memory session store for multi-turn conversation history.

LRU eviction, TTL expiry, thread-safe.
"""

import threading
import time
import uuid
from collections import OrderedDict
from typing import Dict, List, Optional

DEFAULT_MAX_SESSIONS = 100
DEFAULT_TTL_SECONDS = 30 * 60  # 30 minutes
DEFAULT_MAX_MESSAGES = 20      # 최근 N개 메시지만 유지 (토큰 초과 방지)


class _Session:
    __slots__ = ("session_id", "history", "last_access")

    def __init__(self, session_id: str) -> None:
        self.session_id = session_id
        self.history: List[Dict[str, str]] = []
        self.last_access: float = time.time()

    def touch(self) -> None:
        self.last_access = time.time()

    def is_expired(self, ttl: float) -> bool:
        return (time.time() - self.last_access) > ttl


class SessionStore:
    """Thread-safe, LRU-evicting, TTL-expiring session store."""

    def __init__(
        self,
        max_sessions: int = DEFAULT_MAX_SESSIONS,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        max_messages: int = DEFAULT_MAX_MESSAGES,
    ) -> None:
        self._max_sessions = max_sessions
        self._ttl = ttl_seconds
        self._max_messages = max_messages
        self._sessions: OrderedDict[str, _Session] = OrderedDict()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Internal helpers (caller must hold _lock)
    # ------------------------------------------------------------------

    def _evict_expired(self) -> None:
        expired = [
            sid for sid, s in self._sessions.items() if s.is_expired(self._ttl)
        ]
        for sid in expired:
            del self._sessions[sid]

    def _enforce_max(self) -> None:
        while len(self._sessions) > self._max_sessions:
            self._sessions.popitem(last=False)  # remove oldest (LRU)

    def _touch(self, session_id: str) -> None:
        """Move session to end (most-recently-used) and refresh timestamp."""
        self._sessions.move_to_end(session_id)
        self._sessions[session_id].touch()

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def get_or_create(self, session_id: Optional[str] = None) -> str:
        """Return an existing or new session id.

        If *session_id* is ``None``, a new UUID is generated.
        """
        if session_id is None:
            session_id = uuid.uuid4().hex

        with self._lock:
            self._evict_expired()

            if session_id in self._sessions:
                self._touch(session_id)
            else:
                self._sessions[session_id] = _Session(session_id)
                self._enforce_max()

        return session_id

    def add_message(self, session_id: str, role: str, content: str) -> None:
        """Append a message to the session history.

        Creates the session if it does not exist.
        """
        with self._lock:
            self._evict_expired()

            if session_id not in self._sessions:
                self._sessions[session_id] = _Session(session_id)
                self._enforce_max()

            self._touch(session_id)
            history = self._sessions[session_id].history
            history.append({"role": role, "content": content})
            # 최근 max_messages개만 유지 (토큰 초과 방지)
            if len(history) > self._max_messages:
                del history[: len(history) - self._max_messages]

    def get_history(self, session_id: str) -> List[Dict[str, str]]:
        """Return a copy of the conversation history, or empty list if expired/missing."""
        with self._lock:
            self._evict_expired()

            session = self._sessions.get(session_id)
            if session is None:
                return []

            self._touch(session_id)
            return list(session.history)

    def clear(self, session_id: str) -> None:
        """Remove a session entirely."""
        with self._lock:
            self._sessions.pop(session_id, None)


# ------------------------------------------------------------------
# Singleton accessor
# ------------------------------------------------------------------

_store_instance: Optional[SessionStore] = None
_store_lock = threading.Lock()


def get_session_store(
    max_sessions: int = DEFAULT_MAX_SESSIONS,
    ttl_seconds: float = DEFAULT_TTL_SECONDS,
) -> SessionStore:
    """Return the global singleton :class:`SessionStore`."""
    global _store_instance
    if _store_instance is None:
        with _store_lock:
            if _store_instance is None:
                _store_instance = SessionStore(
                    max_sessions=max_sessions, ttl_seconds=ttl_seconds
                )
    return _store_instance
