import secrets
import time
from collections import OrderedDict
from threading import Lock


MAX_SESSIONS = 10_000
SESSION_TTL_SECONDS = 2 * 60 * 60


class SessionStore:
    def __init__(self, *, clock=time.monotonic, max_sessions=MAX_SESSIONS):
        self._clock = clock
        self._max_sessions = max_sessions
        self._sessions = OrderedDict()
        self._lock = Lock()

    def start(self):
        with self._lock:
            now = self._clock()
            while self._sessions:
                _, expires_at = next(iter(self._sessions.values()))
                if expires_at > now:
                    break
                self._sessions.popitem(last=False)
            if len(self._sessions) >= self._max_sessions:
                self._sessions.popitem(last=False)
            token = secrets.token_urlsafe(32)
            self._sessions[token] = (object(), now + SESSION_TTL_SECONDS)
            return token

    def owner_for(self, token):
        with self._lock:
            session = self._sessions.get(token)
            if session is None:
                return None
            owner, expires_at = session
            if expires_at <= self._clock():
                del self._sessions[token]
                return None
            return owner


_store = SessionStore()


def start_session():
    return {"token": _store.start()}


def resolve_owner(authorization):
    if len(authorization) == 1:
        parts = authorization[0].split()
        if len(parts) == 2 and parts[0].lower() == "bearer":
            return _store.owner_for(parts[1])
    return None
