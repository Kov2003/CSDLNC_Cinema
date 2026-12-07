import logging

from redis import Redis
from redis.backoff import NoBackoff
from redis.exceptions import RedisError
from redis.retry import Retry
from redis.sentinel import Sentinel, SentinelConnectionPool

from scripts import db


LOGGER = logging.getLogger(__name__)
LUA_DIR = db.ROOT / "infra" / "redis"
ACQUIRE_HOLD = (LUA_DIR / "acquire_hold.lua").read_text(encoding="utf-8")
RELEASE_HOLD = (LUA_DIR / "release_hold.lua").read_text(encoding="utf-8")
SENTINEL_SERVICE = "cinema-redis"


def hold_keys(showtime_id, seat_ids):
    return [f"hold:{showtime_id}:{seat_id}" for seat_id in seat_ids]


def connection_options(settings, username, password_field):
    return dict(
        username=username,
        password=db.require(settings, password_field),
        socket_connect_timeout=0.7,
        socket_timeout=0.7,
        retry=Retry(NoBackoff(), 0),
        decode_responses=True,
        protocol=2,
        driver_info=None,
    )


def redis_client(settings, node, username, password_field):
    prefix = f"REDIS_{node.upper()}"
    default_port = 6379 if node == "primary" else 6380
    return Redis(
        host=settings.get(f"{prefix}_CLIENT_HOST") or "127.0.0.1",
        port=db.port(settings, f"{prefix}_HOST_PORT", default_port),
        **connection_options(settings, username, password_field),
    )


class PrimaryConnectionPool(SentinelConnectionPool):
    def get_connection(self, *args, **kwargs):
        # An idle socket may still be connected to the old primary after failover.
        self.get_master_address()
        return super().get_connection(*args, **kwargs)


class LoopbackSentinel(Sentinel):
    def discover_master(self, service_name):
        host, port = super().discover_master(service_name)
        return ("127.0.0.1" if host == "host.docker.internal" else host), port


def redis_sentinel(settings):
    hosts = [settings.get(name) for name in ("NODE_A_IP", "NODE_REDIS_PRIMARY_IP", "NODE_REDIS_REPLICA_IP")]
    endpoints = [
        (host or "127.0.0.1", db.port(settings, f"REDIS_SENTINEL_{index}_PORT", 26378 + index))
        for index, host in enumerate(hosts, 1)
    ]
    # A native local API reaches the ports published on Windows loopback.
    sentinel_class = Sentinel if any(hosts) else LoopbackSentinel
    return sentinel_class(
        endpoints,
        min_other_sentinels=1,
        sentinel_kwargs=connection_options(settings, "cinema_health", "REDIS_HEALTH_PASSWORD"),
    )


class RedisStore:
    def __init__(self, settings):
        self.sentinel = redis_sentinel(settings)
        self.probes = {
            node: redis_client(settings, node, "cinema_health", "REDIS_HEALTH_PASSWORD")
            for node in ("primary", "replica")
        }
        self.primary = self.sentinel.master_for(
            SENTINEL_SERVICE,
            connection_pool_class=PrimaryConnectionPool,
            **connection_options(settings, "cinema_api", "REDIS_APP_PASSWORD"),
        )
        self.primary_probe = self.sentinel.master_for(
            SENTINEL_SERVICE,
            connection_pool_class=PrimaryConnectionPool,
            **connection_options(settings, "cinema_health", "REDIS_HEALTH_PASSWORD"),
        )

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
            if node == "primary":
                result = self.primary_probe.info("replication")
                self.primary.ping()
            else:
                result = self._replica_info()
        except RedisError:
            return {"status": "down", "role": node}
        if result is None:
            return {"status": "down", "role": node, "replication_link": "down"}
        status = {"status": "up", "role": node}
        if result.get("role") != expected_role:
            status["status"] = "degraded"
        if node == "replica":
            link = result.get("master_link_status", "down")
            status["replication_link"] = link
            if link != "up" or result.get("master_sync_in_progress") != 0:
                status["status"] = "degraded"
        return status

    def _replica_info(self):
        for probe in self.probes.values():
            try:
                result = probe.info("replication")
            except RedisError:
                continue
            if result.get("role") == "slave":
                return result
        return None

    def close(self):
        self.primary.close()
        for probe in self.probes.values():
            probe.close()
        self.primary_probe.close()
        self.sentinel.close()
