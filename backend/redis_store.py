import logging

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry

from scripts import db


LOGGER = logging.getLogger(__name__)
LUA_DIR = db.ROOT / "infra" / "redis"
ACQUIRE_HOLD = (LUA_DIR / "acquire_hold.lua").read_text(encoding="utf-8")
RELEASE_HOLD = (LUA_DIR / "release_hold.lua").read_text(encoding="utf-8")


def hold_keys(showtime_id, seat_ids):
    return [f"hold:{showtime_id}:{seat_id}" for seat_id in seat_ids]


def redis_client(settings, node, username, password_field):
    prefix = f"REDIS_{node.upper()}"
    default_port = 6379 if node == "primary" else 6380
    return Redis(
        host=settings.get(f"{prefix}_CLIENT_HOST") or "127.0.0.1",
        port=db.port(settings, f"{prefix}_HOST_PORT", default_port),
        username=username,
        password=db.require(settings, password_field),
        socket_connect_timeout=0.7,
        socket_timeout=0.7,
        retry=Retry(NoBackoff(), 0),
        decode_responses=True,
        protocol=2,
        driver_info=None,
    )


class RedisStore:
    def __init__(self, settings):
        self.primary = redis_client(settings, "primary", "cinema_api", "REDIS_APP_PASSWORD")
        self.probes = {
            node: redis_client(settings, node, "cinema_health", "REDIS_HEALTH_PASSWORD")
            for node in ("primary", "replica")
        }

    def claim(self, showtime_id, seat_ids, token, ttl_seconds) -> bool:
        keys = hold_keys(showtime_id, seat_ids)
        return self.primary.eval(ACQUIRE_HOLD, len(keys), *keys, str(token), ttl_seconds) == 1

    def release(self, showtime_id, seat_ids, token) -> bool:
        keys = hold_keys(showtime_id, seat_ids)
        try:
            self.primary.eval(RELEASE_HOLD, len(keys), *keys, str(token))
        except RedisError:
            LOGGER.warning("Redis hold cleanup pending for showtime %s", showtime_id)
            return False
        return True

    def health(self, node) -> dict:
        expected_role = "master" if node == "primary" else "slave"
        try:
            result = self.probes[node].info("replication")
            if node == "primary":
                self.primary.ping()
        except RedisError:
            return {"status": "down", "role": node}
        status = {"status": "up", "role": node}
        if result.get("role") != expected_role:
            status["status"] = "degraded"
        if node == "replica":
            link = result.get("master_link_status", "down")
            status["replication_link"] = link
            if link != "up" or result.get("master_sync_in_progress") != 0:
                status["status"] = "degraded"
        return status

    def close(self):
        self.primary.close()
        for probe in self.probes.values():
            probe.close()
