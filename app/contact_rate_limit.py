from uuid import uuid4

from flask import current_app
from redis.exceptions import RedisError

from app.extensions import redis_client

# Check and reserve both limits atomically so concurrent pods cannot exceed either limit.
_RESERVE_SUBMISSION = """
local now = redis.call('TIME')
local timestamp = tonumber(now[1]) + tonumber(now[2]) / 1000000
local window = tonumber(ARGV[1])
local limit = tonumber(ARGV[2])
for _, key in ipairs(KEYS) do
    redis.call('ZREMRANGEBYSCORE', key, '-inf', timestamp - window)
    if redis.call('ZCARD', key) >= limit then
        return 0
    end
end
for _, key in ipairs(KEYS) do
    redis.call('ZADD', key, timestamp, ARGV[3])
    redis.call('EXPIRE', key, window)
end
return 1
"""


def contact_rate_limit_exceeded(ip_address: str | None, user_id: str | None) -> bool:
    if not redis_client.active:
        current_app.logger.warning("Contact rate limit unavailable: Redis is disabled")
        return False

    keys = [f"contact-rate-limit:ip:{ip_address}"]
    if user_id is not None:
        keys.append(f"contact-rate-limit:user:{user_id}")

    try:
        allowed = redis_client.redis_store.eval(
            _RESERVE_SUBMISSION,
            len(keys),
            *keys,
            current_app.config["CONTACT_RATE_LIMIT_WINDOW_SECONDS"],
            current_app.config["CONTACT_RATE_LIMIT_COUNT"],
            uuid4().hex,
        )
    except RedisError:
        current_app.logger.warning("Contact rate limit unavailable: Redis failed", exc_info=True)
        return False

    if not allowed:
        current_app.logger.warning("Contact rate limit exceeded: ip=%s user_id=%s", ip_address, user_id)
        return True
    return False
