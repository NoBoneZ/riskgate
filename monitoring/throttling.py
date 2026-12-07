import logging
import time

import redis
from django.conf import settings
from rest_framework.throttling import AnonRateThrottle, BaseThrottle

from base.constants import PLAN_REQUESTS_PER_MINUTE

logger = logging.getLogger(__name__)

rate_limit_store = redis.Redis.from_url(
    settings.REDIS_URL, socket_timeout=0.05, socket_connect_timeout=0.05, retry=None
)


class PlanRateThrottle(BaseThrottle):
    def allow_request(self, request, view):
        now = time.time()
        self.seconds_left = 60 - now % 60
        counter = f"ratelimit:{request.auth.pk}:{int(now // 60)}"
        try:
            pipe = rate_limit_store.pipeline()
            pipe.incr(counter)
            pipe.expire(counter, 60)
            count, _ = pipe.execute()
        except (redis.ConnectionError, redis.TimeoutError):
            logger.warning("Rate limiter unavailable, allowing the request")
            return True
        return count <= PLAN_REQUESTS_PER_MINUTE[request.auth.plan]

    def wait(self):
        return self.seconds_left


class SandboxKeyThrottle(AnonRateThrottle):
    # per-IP limit on key creation; like scoring, fail open if redis is down
    def allow_request(self, request, view):
        try:
            return super().allow_request(request, view)
        except redis.RedisError:
            logger.warning("Key creation throttle unavailable, allowing the request")
            return True
