import json
import logging
import time

from app.utils.redis_lock import get_redis

logger = logging.getLogger(__name__)

CACHE_TTL = 3600
KEY_PREFIX = "suggest"
INDEX_PREFIX = "suggest:idx"


def _cache_key(user_id, occasion, include_items: list | None = None) -> str:
    if include_items:
        items_part = ":".join(sorted(str(i) for i in include_items))
        return f"{KEY_PREFIX}:{user_id}:{occasion}:{items_part}"
    return f"{KEY_PREFIX}:{user_id}:{occasion}"


def _index_key(user_id, occasion) -> str:
    return f"{INDEX_PREFIX}:{user_id}:{occasion}"


async def push_suggestions(
    user_id, occasion, suggestions: list[dict], include_items: list | None = None
) -> None:
    try:
        redis = await get_redis()
        key = _cache_key(user_id, occasion, include_items=include_items)
        pipe = redis.pipeline()
        for s in suggestions:
            pipe.rpush(key, json.dumps(s))
        pipe.expire(key, CACHE_TTL)
        # Every base-item variant gets its own list key, so the set records which ones
        # exist. Clearing by SCAN instead would walk the whole keyspace, and this Redis
        # db also carries the arq tagging queues.
        pipe.sadd(_index_key(user_id, occasion), key)
        pipe.expire(_index_key(user_id, occasion), CACHE_TTL)
        await pipe.execute()
    except Exception:
        logger.warning("Failed to push suggestions to cache", exc_info=True)


async def pop_suggestion(user_id, occasion, include_items: list | None = None) -> dict | None:
    try:
        redis = await get_redis()
        key = _cache_key(user_id, occasion, include_items=include_items)
        raw = await redis.lpop(key)
        if raw is None:
            return None
        return json.loads(raw)
    except Exception:
        logger.warning("Failed to pop suggestion from cache", exc_info=True)
        return None


async def clear_suggestions(user_id, occasion, include_items: list | None = None) -> None:
    try:
        redis = await get_redis()
        index_key = _index_key(user_id, occasion)
        if include_items:
            key = _cache_key(user_id, occasion, include_items=include_items)
            await redis.delete(key)
            await redis.srem(index_key, key)
            return

        # Wardrobe-wide invalidation: every base-item variant is stale too, because the
        # item the caller just changed can appear in any of them.
        keys = await redis.smembers(index_key) or set()
        await redis.delete(_cache_key(user_id, occasion), index_key, *keys)
    except Exception:
        logger.warning("Failed to clear suggestion cache", exc_info=True)


async def has_cached(user_id, occasion, include_items: list | None = None) -> bool:
    try:
        redis = await get_redis()
        key = _cache_key(user_id, occasion, include_items=include_items)
        length = await redis.llen(key)
        return length > 0
    except Exception:
        logger.warning("Failed to check suggestion cache", exc_info=True)
        return False


# Suggestions the user waved away ("Try another") are deleted, so nothing about them is left
# in the database. Their pieces are kept here for a while, so the next suggestions still avoid
# repeating them, as they did when the rows stayed around.
DISMISSED_PREFIX = "suggest:dismissed"
DISMISSED_TTL = 12 * 3600
DISMISSED_KEEP = 10


def _dismissed_key(user_id) -> str:
    return f"{DISMISSED_PREFIX}:{user_id}"


async def remember_dismissed(user_id, item_ids: list, now: float | None = None) -> None:
    if len(item_ids) < 2:
        return
    now = time.time() if now is None else now
    member = ",".join(sorted(str(i) for i in item_ids))
    try:
        redis = await get_redis()
        key = _dismissed_key(user_id)
        pipe = redis.pipeline()
        pipe.zadd(key, {member: now})
        pipe.zremrangebyscore(key, "-inf", now - DISMISSED_TTL)
        pipe.zremrangebyrank(key, 0, -(DISMISSED_KEEP + 1))
        pipe.expire(key, DISMISSED_TTL)
        await pipe.execute()
    except Exception:
        logger.warning("Failed to remember a dismissed suggestion", exc_info=True)


async def recent_dismissed(user_id, hours: int, now: float | None = None) -> list[list[str]]:
    """Item id sets of suggestions dismissed in the last hours, newest first."""
    if hours <= 0:
        return []
    now = time.time() if now is None else now
    try:
        redis = await get_redis()
        members = await redis.zrevrangebyscore(_dismissed_key(user_id), "+inf", now - hours * 3600)
    except Exception:
        logger.warning("Failed to read dismissed suggestions", exc_info=True)
        return []
    result = []
    for m in members:
        text = m.decode() if isinstance(m, bytes) else m
        result.append([part for part in text.split(",") if part])
    return result
