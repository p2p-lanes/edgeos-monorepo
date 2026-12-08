"""Redis client module for caching and rate limiting.

Configure via REDIS_URL environment variable:
- Local: redis://redis:6379
"""

import hmac
import threading
import time
import uuid
from collections.abc import Iterable
from datetime import timedelta
from enum import Enum

import redis
from loguru import logger

from app.core.config import settings

# Redis client singleton (lazy initialization)
_redis_client: redis.Redis | None = None


def get_redis() -> redis.Redis | None:
    """Get Redis client instance. Returns None if Redis is not configured."""
    global _redis_client

    if not settings.REDIS_URL:
        return None

    if _redis_client is None:
        try:
            _redis_client = redis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
            )
            # Test connection
            _redis_client.ping()
            logger.info("Redis connection established")
        except redis.ConnectionError as e:
            logger.warning(f"Failed to connect to Redis: {e}")
            _redis_client = None

    return _redis_client


class RateLimiter:
    """Rate limiter using Redis sliding window with in-memory fallback."""

    def __init__(self, prefix: str, max_requests: int, window_seconds: int):
        self.prefix = prefix
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        # In-memory fallback (half the normal limit)
        self._memory: dict[str, list[float]] = {}
        self._lock = __import__("threading").Lock()

    def _get_key(self, identifier: str) -> str:
        return f"ratelimit:{self.prefix}:{identifier}"

    def _is_allowed_memory(self, identifier: str) -> tuple[bool, int]:
        """In-memory sliding window fallback (half the normal limit)."""
        import time

        now = time.time()
        memory_limit = max(1, self.max_requests // 2)

        with self._lock:
            if identifier not in self._memory:
                self._memory[identifier] = []

            # Remove expired entries
            window_start = now - self.window_seconds
            self._memory[identifier] = [
                t for t in self._memory[identifier] if t > window_start
            ]

            current_count = len(self._memory[identifier])
            if current_count >= memory_limit:
                return False, 0

            self._memory[identifier].append(now)
            return True, memory_limit - current_count - 1

    def is_allowed(self, identifier: str) -> tuple[bool, int]:
        """
        Check if request is allowed for the given identifier.

        Returns:
            tuple: (is_allowed, remaining_requests)
        """
        client = get_redis()
        if client is None:
            return self._is_allowed_memory(identifier)

        key = self._get_key(identifier)

        try:
            current = client.get(key)
            if current is None:
                # First request, set counter with expiration
                client.setex(key, self.window_seconds, 1)
                return True, self.max_requests - 1

            current_count = int(current)  # type: ignore[arg-type]
            if current_count >= self.max_requests:
                # Get TTL for retry-after header
                return False, 0

            # Increment counter
            client.incr(key)
            return True, self.max_requests - current_count - 1

        except redis.RedisError as e:
            logger.warning(f"Redis error in rate limiter: {e}")
            return self._is_allowed_memory(identifier)

    def get_ttl(self, identifier: str) -> int:
        """Get remaining TTL for the rate limit window."""
        client = get_redis()
        if client is None:
            return 0

        key = self._get_key(identifier)
        try:
            ttl = client.ttl(key)
            return max(0, ttl)  # type: ignore[type-var]
        except redis.RedisError:
            return 0


class AuthCodeStore:
    """Store authentication codes in Redis with automatic expiration."""

    PREFIX_USER = "authcode:user"
    PREFIX_HUMAN = "authcode:human"
    PREFIX_PENDING = "authcode:pending"
    PREFIX_TRIAL = "authcode:trial"

    def __init__(self, expiration_minutes: int = 15, max_attempts: int = 5):
        self.expiration = timedelta(minutes=expiration_minutes)
        self.max_attempts = max_attempts

    def _get_key(self, prefix: str, identifier: str) -> str:
        return f"{prefix}:{identifier}"

    def _get_attempts_key(self, prefix: str, identifier: str) -> str:
        return f"{prefix}:{identifier}:attempts"

    def store_user_code(self, user_id: uuid.UUID, code: str) -> bool:
        """Store auth code for a user."""
        return self._store_code(self.PREFIX_USER, str(user_id), code)

    def store_human_code(
        self,
        tenant_id: uuid.UUID,
        email: str,
        code: str,
        is_pending: bool = False,
        origin: str = "portal",
    ) -> bool:
        """Store auth code for a human (existing or pending).

        `origin` segments the key so codes emitted by different flows
        (portal, third_party) live in separate slots and cannot be
        redeemed cross-flow. Pending codes always use portal-origin (the
        third-party flow rejects unknown emails before reaching the
        pending path).
        """
        prefix = self.PREFIX_PENDING if is_pending else self.PREFIX_HUMAN
        identifier = f"{origin}:{tenant_id}:{email.lower()}"
        return self._store_code(prefix, identifier, code)

    def store_trial_code(self, email: str, code: str) -> bool:
        """Store auth code for a self-serve trial signup (keyed by email only —
        no tenant exists yet)."""
        return self._store_code(self.PREFIX_TRIAL, email.lower(), code)

    def verify_trial_code(self, email: str, code: str) -> tuple[bool, str]:
        """Verify auth code for a self-serve trial signup."""
        return self._verify_code(self.PREFIX_TRIAL, email.lower(), code)

    def _store_code(self, prefix: str, identifier: str, code: str) -> bool:
        """Store an auth code with expiration."""
        client = get_redis()
        if client is None:
            return False

        key = self._get_key(prefix, identifier)
        attempts_key = self._get_attempts_key(prefix, identifier)

        try:
            pipe = client.pipeline()
            pipe.setex(key, self.expiration, code)
            pipe.setex(attempts_key, self.expiration, 0)
            pipe.execute()
            return True
        except redis.RedisError as e:
            logger.warning(f"Failed to store auth code in Redis: {e}")
            return False

    def verify_user_code(self, user_id: uuid.UUID, code: str) -> tuple[bool, str]:
        """Verify auth code for a user."""
        return self._verify_code(self.PREFIX_USER, str(user_id), code)

    def delete_user_code(self, user_id: uuid.UUID) -> None:
        """Delete a user's pending auth code and attempt counter."""
        self.delete_code(self.PREFIX_USER, str(user_id))

    def delete_user_codes(self, user_ids: Iterable[uuid.UUID]) -> None:
        """Delete pending auth state for multiple users in one Redis call."""
        identifiers = [str(user_id) for user_id in user_ids]
        if not identifiers:
            return

        client = get_redis()
        if client is None:
            return

        keys = [
            key
            for identifier in identifiers
            for key in (
                self._get_key(self.PREFIX_USER, identifier),
                self._get_attempts_key(self.PREFIX_USER, identifier),
            )
        ]
        try:
            client.delete(*keys)
        except redis.RedisError as e:
            logger.warning(f"Failed to delete user auth codes: {e}")

    def verify_human_code(
        self,
        tenant_id: uuid.UUID,
        email: str,
        code: str,
        is_pending: bool = False,
        origin: str = "portal",
    ) -> tuple[bool, str]:
        """Verify auth code for a human against the given origin slot.

        Codes are stored per-origin (see `store_human_code`); reading the
        portal slot will not see a code emitted by the third-party flow.
        """
        prefix = self.PREFIX_PENDING if is_pending else self.PREFIX_HUMAN
        identifier = f"{origin}:{tenant_id}:{email.lower()}"
        return self._verify_code(prefix, identifier, code)

    def _verify_code(self, prefix: str, identifier: str, code: str) -> tuple[bool, str]:
        """
        Verify an auth code.

        Returns:
            tuple: (is_valid, error_message)
        """
        client = get_redis()
        if client is None:
            return False, "Authentication service unavailable"

        key = self._get_key(prefix, identifier)
        attempts_key = self._get_attempts_key(prefix, identifier)

        try:
            # Check attempts first
            attempts = client.get(attempts_key)
            if attempts is not None and int(attempts) >= self.max_attempts:  # type: ignore[arg-type]
                return (
                    False,
                    "Maximum authentication attempts exceeded. Please request a new code.",
                )

            # Get stored code
            stored_code = client.get(key)
            if stored_code is None:
                return False, "No authentication code pending or code has expired"

            # Constant-time compare so response latency does not leak how many
            # leading digits matched. decode_responses=True, so both are str.
            if not hmac.compare_digest(stored_code, code):
                # Increment attempts
                client.incr(attempts_key)
                return False, "Invalid authentication code"

            # Code is valid, delete it
            pipe = client.pipeline()
            pipe.delete(key)
            pipe.delete(attempts_key)
            pipe.execute()
            return True, ""

        except redis.RedisError as e:
            logger.warning(f"Redis error verifying auth code: {e}")
            return False, "Authentication service error"

    def delete_code(
        self,
        prefix: str,
        identifier: str,
    ) -> None:
        """Delete an auth code (used when creating human from pending)."""
        client = get_redis()
        if client is None:
            return

        key = self._get_key(prefix, identifier)
        attempts_key = self._get_attempts_key(prefix, identifier)

        try:
            client.delete(key, attempts_key)
        except redis.RedisError as e:
            logger.warning(f"Failed to delete auth code: {e}")


class PendingHumanStore:
    """Store pending human data in Redis."""

    PREFIX = "pending_human"

    def __init__(self, expiration_minutes: int = 15):
        self.expiration = timedelta(minutes=expiration_minutes)

    def _get_key(self, tenant_id: uuid.UUID, email: str) -> str:
        return f"{self.PREFIX}:{tenant_id}:{email.lower()}"

    def store(
        self,
        tenant_id: uuid.UUID,
        email: str,
        picture_url: str | None = None,
        red_flag: bool = False,
    ) -> bool:
        """Store pending human data."""
        client = get_redis()
        if client is None:
            return False

        key = self._get_key(tenant_id, email)
        data = {
            "tenant_id": str(tenant_id),
            "email": email.lower(),
            "picture_url": picture_url or "",
            "red_flag": "1" if red_flag else "0",
        }

        try:
            client.hset(key, mapping=data)
            client.expire(key, self.expiration)
            return True
        except redis.RedisError as e:
            logger.warning(f"Failed to store pending human: {e}")
            return False

    def get(self, tenant_id: uuid.UUID, email: str) -> dict | None:
        """Get pending human data."""
        client = get_redis()
        if client is None:
            return None

        key = self._get_key(tenant_id, email)

        try:
            data = client.hgetall(key)
            if not data:
                return None

            # With decode_responses=True, hgetall returns dict[str, str]
            str_data: dict[str, str] = data  # type: ignore[assignment]
            return {
                "tenant_id": uuid.UUID(str_data["tenant_id"]),
                "email": str_data["email"],
                "picture_url": str_data["picture_url"] or None,
                "red_flag": str_data["red_flag"] == "1",
            }
        except (redis.RedisError, KeyError, ValueError) as e:
            logger.warning(f"Failed to get pending human: {e}")
            return None

    def delete(self, tenant_id: uuid.UUID, email: str) -> None:
        """Delete pending human data."""
        client = get_redis()
        if client is None:
            return

        key = self._get_key(tenant_id, email)
        try:
            client.delete(key)
        except redis.RedisError as e:
            logger.warning(f"Failed to delete pending human: {e}")


class PendingTrialStore:
    """Store pending self-serve trial signups in Redis.

    Mirrors PendingHumanStore but is keyed by email only — the tenant does
    not exist until the OTP is verified.
    """

    PREFIX = "pending_trial"

    def __init__(self, expiration_minutes: int = 15):
        self.expiration = timedelta(minutes=expiration_minutes)

    def _get_key(self, email: str) -> str:
        return f"{self.PREFIX}:{email.lower()}"

    def store(self, email: str, gathering_name: str) -> bool:
        """Store pending trial data."""
        client = get_redis()
        if client is None:
            return False

        key = self._get_key(email)
        data = {
            "email": email.lower(),
            "gathering_name": gathering_name,
        }

        try:
            client.hset(key, mapping=data)
            client.expire(key, self.expiration)
            return True
        except redis.RedisError as e:
            logger.warning(f"Failed to store pending trial: {e}")
            return False

    def get(self, email: str) -> dict | None:
        """Get pending trial data."""
        client = get_redis()
        if client is None:
            return None

        key = self._get_key(email)

        try:
            data = client.hgetall(key)
            if not data:
                return None

            str_data: dict[str, str] = data  # type: ignore[assignment]
            return {
                "email": str_data["email"],
                "gathering_name": str_data["gathering_name"],
            }
        except (redis.RedisError, KeyError) as e:
            logger.warning(f"Failed to get pending trial: {e}")
            return None

    def delete(self, email: str) -> None:
        """Delete pending trial data."""
        client = get_redis()
        if client is None:
            return

        key = self._get_key(email)
        try:
            client.delete(key)
        except redis.RedisError as e:
            logger.warning(f"Failed to delete pending trial: {e}")


# Pre-configured rate limiters
login_rate_limiter = RateLimiter(
    prefix="login",
    max_requests=5,
    window_seconds=15 * 60,  # 5 requests per 15 minutes
)

# Auth code store
auth_code_store = AuthCodeStore(expiration_minutes=15, max_attempts=5)

# Pending human store
pending_human_store = PendingHumanStore(expiration_minutes=15)

# Pending trial store (self-serve trial signups awaiting OTP verification)
pending_trial_store = PendingTrialStore(expiration_minutes=15)


def is_redis_available() -> bool:
    """Check if Redis is configured and available."""
    return get_redis() is not None


class WebhookClaim(str, Enum):
    """Outcome of :meth:`WebhookCache.claim`."""

    # This caller holds the processing lock and must process the event.
    ACQUIRED = "acquired"
    # Another worker is processing the same event right now.
    IN_PROGRESS = "in_progress"
    # The event was already processed and committed successfully.
    DONE = "done"


# Compare-and-delete: only the holder of the lock token may release it.
_RELEASE_LOCK_SCRIPT = """
if redis.call("get", KEYS[1]) == ARGV[1] then
    return redis.call("del", KEYS[1])
end
return 0
"""


class WebhookCache:
    """Short processing lock + "already processed" marker for webhook events.

    This is an optimisation only: the database (row locks and state checks in
    each handler) is the source of truth for idempotency. Therefore:

    - :meth:`claim` takes a short-lived lock (``SET NX`` with a TTL) so two
      deliveries of the same event are not processed in parallel;
    - :meth:`release` drops the lock when processing fails, so the provider's
      retry is processed instead of being acknowledged as a duplicate;
    - :meth:`mark_done` records the event as processed and must only be called
      after the work has been committed.

    Any Redis error fails open (the event is processed and the database
    guards against double application). Without Redis it falls back to an
    in-process store, which is not shared across instances.
    """

    PREFIX = "webhook"

    def __init__(self, lock_ttl_seconds: int = 60, done_ttl_seconds: int = 3600):
        self.lock_ttl_seconds = lock_ttl_seconds
        self.done_ttl_seconds = done_ttl_seconds
        self._memory: dict[str, tuple[str, float]] = {}
        self._memory_lock = threading.Lock()

    def _lock_key(self, fingerprint: str) -> str:
        return f"{self.PREFIX}:lock:{fingerprint}"

    def _done_key(self, fingerprint: str) -> str:
        return f"{self.PREFIX}:done:{fingerprint}"

    def claim(self, fingerprint: str) -> tuple[WebhookClaim, str]:
        """Try to take the processing lock for ``fingerprint``.

        Returns the claim outcome and the lock token to pass back to
        :meth:`release` / :meth:`mark_done`.
        """
        token = uuid.uuid4().hex
        client = get_redis()
        if client is None:
            return self._claim_memory(fingerprint, token), token
        try:
            if client.exists(self._done_key(fingerprint)):
                return WebhookClaim.DONE, token
            acquired = client.set(
                self._lock_key(fingerprint),
                token,
                nx=True,
                ex=self.lock_ttl_seconds,
            )
        except redis.RedisError as e:
            logger.warning(f"Redis error in webhook cache: {e}")
            return WebhookClaim.ACQUIRED, token
        if acquired:
            return WebhookClaim.ACQUIRED, token
        return WebhookClaim.IN_PROGRESS, token

    def release(self, fingerprint: str, token: str) -> None:
        """Drop the processing lock without marking the event as processed."""
        client = get_redis()
        if client is None:
            self._release_memory(self._lock_key(fingerprint), token)
            return
        try:
            client.eval(_RELEASE_LOCK_SCRIPT, 1, self._lock_key(fingerprint), token)
        except redis.RedisError as e:
            logger.warning(f"Redis error releasing webhook lock: {e}")

    def mark_done(self, fingerprint: str, token: str) -> None:
        """Record a successfully committed event and drop the processing lock."""
        client = get_redis()
        if client is None:
            with self._memory_lock:
                self._memory[self._done_key(fingerprint)] = (
                    token,
                    time.monotonic() + self.done_ttl_seconds,
                )
            self._release_memory(self._lock_key(fingerprint), token)
            return
        try:
            client.set(self._done_key(fingerprint), "1", ex=self.done_ttl_seconds)
        except redis.RedisError as e:
            logger.warning(f"Redis error marking webhook as processed: {e}")
        self.release(fingerprint, token)

    def _claim_memory(self, fingerprint: str, token: str) -> WebhookClaim:
        now = time.monotonic()
        lock_key = self._lock_key(fingerprint)
        with self._memory_lock:
            self._memory = {k: v for k, v in self._memory.items() if v[1] > now}
            if self._done_key(fingerprint) in self._memory:
                return WebhookClaim.DONE
            if lock_key in self._memory:
                return WebhookClaim.IN_PROGRESS
            self._memory[lock_key] = (token, now + self.lock_ttl_seconds)
            return WebhookClaim.ACQUIRED

    def _release_memory(self, key: str, token: str) -> None:
        with self._memory_lock:
            entry = self._memory.get(key)
            if entry is not None and entry[0] == token:
                del self._memory[key]


# Webhook processing lock / processed marker
webhook_cache = WebhookCache()


class DomainCache:
    """Cache for tenant-by-domain lookups.

    Stores serialized anonymous public tenant JSON (or the sentinel string ``"null"``
    for non-existent / inactive domains) with a 5-minute TTL.

    All methods are silent no-ops when Redis is unavailable so that the
    absence of Redis never breaks the request path.
    """

    PREFIX = "tenant:by-domain"
    TTL = 300  # 5 minutes

    def _key(self, domain: str) -> str:
        return f"{self.PREFIX}:{domain}"

    def get(self, domain: str) -> str | None:
        """Return cached JSON string, the sentinel ``"null"``, or ``None`` on miss."""
        client = get_redis()
        if client is None:
            return None
        try:
            return client.get(self._key(domain))  # type: ignore[return-value]
        except redis.RedisError as e:
            logger.warning(f"DomainCache.get error for {domain}: {e}")
            return None

    def set(self, domain: str, value: str) -> None:
        """Cache a JSON string or the sentinel ``"null"`` for 404 responses."""
        client = get_redis()
        if client is None:
            return
        try:
            client.setex(self._key(domain), self.TTL, value)
        except redis.RedisError as e:
            logger.warning(f"DomainCache.set error for {domain}: {e}")

    def invalidate(self, domain: str) -> None:
        """Remove the cached entry for a domain."""
        client = get_redis()
        if client is None:
            return
        try:
            client.delete(self._key(domain))
        except redis.RedisError as e:
            logger.warning(f"DomainCache.invalidate error for {domain}: {e}")


# Singleton — used by tenant router and PATCH handler
domain_cache = DomainCache()
