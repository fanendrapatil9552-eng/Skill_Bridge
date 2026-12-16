"""Shared and in-memory login attempt rate limiters."""

import hashlib
import hmac
import ipaddress
import threading
import time


_RECORD_ATTEMPT_SCRIPT = """
local account_count = tonumber(redis.call('GET', KEYS[1]) or '0')
local ip_count = tonumber(redis.call('GET', KEYS[2]) or '0')
if account_count >= tonumber(ARGV[1]) or ip_count >= tonumber(ARGV[2]) then
    return 0
end
for _, key in ipairs(KEYS) do
    local count = redis.call('INCR', key)
    if count == 1 then
        redis.call('EXPIRE', key, tonumber(ARGV[3]))
    end
end
return 1
"""


def _digest_key(secret_key, value):
    return hmac.new(
        secret_key.encode("utf-8"),
        value.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _account_key(secret_key, account_identifier):
    normalized_identifier = account_identifier.strip().casefold()
    digest = _digest_key(secret_key, normalized_identifier)
    return f"skillbridge:login:{{skillbridge}}:account:{digest}"


def _ip_key(secret_key, client_ip):
    try:
        normalized_ip = ipaddress.ip_address(client_ip).compressed
    except (TypeError, ValueError):
        normalized_ip = "unknown"
    digest = _digest_key(secret_key, normalized_ip)
    return f"skillbridge:login:{{skillbridge}}:ip:{digest}"


class MemoryLoginRateLimiter:
    """Thread-safe fixed-window limiter isolated to one application process."""

    def __init__(
        self,
        account_attempts,
        ip_attempts,
        window_seconds,
        secret_key,
        clock=time.monotonic,
    ):
        self.account_attempts = account_attempts
        self.ip_attempts = ip_attempts
        self.window_seconds = window_seconds
        self.secret_key = secret_key
        self._clock = clock
        self._counters = {}
        self._lock = threading.Lock()

    def allow_attempt(self, client_ip, account_identifier):
        """Atomically consume an attempt if neither window is exhausted."""
        keys = (
            _account_key(self.secret_key, account_identifier),
            _ip_key(self.secret_key, client_ip),
        )
        now = self._clock()

        with self._lock:
            for key in keys:
                counter = self._counters.get(key)
                if counter is not None and counter[1] <= now:
                    del self._counters[key]

            account_count = self._counters.get(keys[0], (0, 0))[0]
            ip_count = self._counters.get(keys[1], (0, 0))[0]
            if (
                account_count >= self.account_attempts
                or ip_count >= self.ip_attempts
            ):
                return False

            for key in keys:
                count, expires_at = self._counters.get(key, (0, 0))
                if count == 0:
                    expires_at = now + self.window_seconds
                self._counters[key] = (count + 1, expires_at)

        return True

    def record_success(self, account_identifier):
        """Clear failures for a successfully authenticated account."""
        with self._lock:
            self._counters.pop(
                _account_key(self.secret_key, account_identifier),
                None,
            )


class RedisLoginRateLimiter:
    """Atomic fixed-window limiter backed by a shared Redis instance."""

    def __init__(
        self,
        redis_client,
        account_attempts,
        ip_attempts,
        window_seconds,
        secret_key,
    ):
        self.redis_client = redis_client
        self.account_attempts = account_attempts
        self.ip_attempts = ip_attempts
        self.window_seconds = window_seconds
        self.secret_key = secret_key

    def allow_attempt(self, client_ip, account_identifier):
        """Atomically consume an attempt if neither window is exhausted."""
        return bool(
            self.redis_client.eval(
                _RECORD_ATTEMPT_SCRIPT,
                2,
                _account_key(self.secret_key, account_identifier),
                _ip_key(self.secret_key, client_ip),
                self.account_attempts,
                self.ip_attempts,
                self.window_seconds,
            )
        )

    def record_success(self, account_identifier):
        """Clear failures for a successfully authenticated account."""
        self.redis_client.delete(
            _account_key(self.secret_key, account_identifier)
        )
