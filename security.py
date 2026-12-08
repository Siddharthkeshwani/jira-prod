"""Supabase authentication and shared request protection."""

import hashlib
import json
import re
from dataclasses import dataclass
from functools import cache
from threading import Lock
from time import monotonic, time
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from fastapi import HTTPException
from redis import Redis
from redis.exceptions import RedisError

SESSION_COOKIE = "workboard_session"
ROLES = {"viewer", "member", "editor", "admin"}
IDEMPOTENCY_KEY = re.compile(r"[A-Za-z0-9._-]{8,128}")


@dataclass(frozen=True)
class Actor:
    id: UUID
    role: str


def secure_cookie(request):
    return request.url.scheme == "https" or request.url.hostname not in {"localhost", "127.0.0.1", "::1"}


def check_origin(request):
    origin = request.headers.get("origin")
    scheme = "https" if secure_cookie(request) else request.url.scheme
    if request.headers.get("sec-fetch-site") == "cross-site" or (
        origin and origin != f"{scheme}://{request.url.netloc}"
    ):
        raise HTTPException(403, "Cross-origin requests are not allowed.")


def supabase_call(settings, method, path, token=None, **kwargs):
    url = (settings.get("SUPABASE_URL") or "").rstrip("/")
    key = settings.get("SUPABASE_PUBLISHABLE_KEY")
    parsed = urlsplit(url)
    if not key or parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.path or parsed.query or parsed.fragment:
        raise HTTPException(503, "Supabase Auth is not configured.")
    headers = {"apikey": key}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = httpx.request(method, f"{url}/auth/v1/{path}", headers=headers, timeout=5, **kwargs)
        if response.status_code == 429:
            raise HTTPException(429, "Too many sign-in attempts. Try again shortly.")
        if response.status_code in {400, 401, 403}:
            raise HTTPException(401, "Invalid sign-in credentials or expired session.")
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError("Unexpected auth response")
        return data
    except (httpx.HTTPError, ValueError):
        raise HTTPException(503, "Supabase Auth is unavailable.") from None


def verified_user(settings, token, bootstrap_role):
    if not token or len(token) > 8192:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    data = supabase_call(settings, "GET", "user", token=token)
    if data.get("is_anonymous") is True:
        raise HTTPException(403, "Anonymous users cannot access Workboard.")
    try:
        user_id = UUID(data["id"])
    except (KeyError, TypeError, ValueError, AttributeError):
        raise HTTPException(401, "Invalid Supabase user.") from None
    metadata = data.get("app_metadata")
    role = metadata.get("workboard_role") if isinstance(metadata, dict) else None
    if role is None:
        role = bootstrap_role(user_id)
    if not isinstance(role, str) or role not in ROLES:
        raise HTTPException(403, "This account has no valid Workboard role.")
    return Actor(user_id, role)


# Check and reserve in one Redis operation. Replays never start a second write.
CLAIM = """
local value = redis.call('GET', KEYS[1])
if value then return value end
redis.call('SET', KEYS[1], ARGV[1], 'EX', ARGV[2])
return false
"""
FINISH = """
if redis.call('GET', KEYS[1]) ~= ARGV[1] then return 0 end
if ARGV[2] == '' then return redis.call('DEL', KEYS[1]) end
return redis.call('SET', KEYS[1], ARGV[2], 'EX', ARGV[3])
"""
INCREMENT = """
local n = redis.call('INCR', KEYS[1])
if n == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return n
"""


class Guard:
    def __init__(self, url):
        self.redis = Redis.from_url(url, decode_responses=True, socket_timeout=2, socket_connect_timeout=2) if url else None
        self.lock = Lock()
        self.entries = {}

    def evaluate(self, script, key, *args):
        try:
            return self.redis.eval(script, 1, key, *args)
        except RedisError:
            raise HTTPException(503, "Request protection is temporarily unavailable.") from None

    def memory_value(self, key):
        entry = self.entries.get(key)
        if entry and entry[0] > monotonic():
            return entry[1]
        self.entries.pop(key, None)
        return None

    def memory_store(self, key, value, ttl):
        if key not in self.entries and len(self.entries) >= 4096:
            now = monotonic()
            for expired in [k for k, (until, _) in self.entries.items() if until <= now]:
                self.entries.pop(expired, None)
            if len(self.entries) >= 4096:
                raise HTTPException(503, "Request protection is at capacity.")
        self.entries[key] = (monotonic() + ttl, value)

    def limit(self, scope, maximum):
        minute = int(time() // 60)
        key = f"workboard:rate:{scope}:{minute}"
        if self.redis is not None:
            count = self.evaluate(INCREMENT, key, 60)
        else:
            with self.lock:
                count = (self.memory_value(key) or 0) + 1
                self.memory_store(key, count, 60)
        if count > maximum:
            raise HTTPException(429, "Rate limit reached. Try again shortly.", headers={"Retry-After": str(60 - int(time()) % 60)})

    def submit(self, actor, operation, key, payload, run):
        if not key or not IDEMPOTENCY_KEY.fullmatch(key):
            raise HTTPException(400, "Provide a valid Idempotency-Key.")
        key = f"workboard:submit:{actor.id}:{operation}:{key}"
        digest = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        pending = json.dumps({"digest": digest, "owner": str(uuid4())})
        if self.redis is not None:
            existing = self.evaluate(CLAIM, key, pending, 120)
        else:
            with self.lock:
                existing = self.memory_value(key)
                if existing is None:
                    self.memory_store(key, pending, 120)
        if existing:
            state = json.loads(existing)
            if state["digest"] != digest:
                raise HTTPException(409, "This Idempotency-Key was already used for a different request.")
            if "result" in state:
                return state["result"]
            raise HTTPException(409, "This request is already in progress.", headers={"Retry-After": "2"})
        try:
            result = run()
        except Exception:
            try:
                self.finish(key, pending, "")
            except HTTPException:
                pass
            raise
        self.finish(key, pending, json.dumps({"digest": digest, "result": result}))
        return result

    def finish(self, key, pending, result):
        if self.redis is not None:
            self.evaluate(FINISH, key, pending, result, 900)
        else:
            with self.lock:
                if self.memory_value(key) == pending:
                    if result:
                        self.memory_store(key, result, 900)
                    else:
                        self.entries.pop(key, None)


@cache
def guard(redis_url):
    try:
        return Guard(redis_url)
    except (ValueError, RedisError):
        raise HTTPException(503, "Request protection is not configured correctly.") from None
