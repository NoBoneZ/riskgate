from datetime import UTC, datetime, timedelta

import pytest
import redis
import time_machine

from monitoring import throttling
from tests.conftest import client_for, create_partner

START_OF_MINUTE = datetime(2026, 12, 5, 12, 0, 0, tzinfo=UTC)


def hit(client, times):
    return [client.get("/v1/rules").status_code for _ in range(times)]


@pytest.mark.django_db
def test_starter_limit_60_per_minute(client):
    with time_machine.travel(START_OF_MINUTE + timedelta(seconds=20), tick=False):
        assert hit(client, 60) == [200] * 60
        blocked = client.get("/v1/rules")

    assert blocked.status_code == 429
    assert blocked["Retry-After"] == "40"

    with time_machine.travel(START_OF_MINUTE + timedelta(minutes=1), tick=False):
        assert client.get("/v1/rules").status_code == 200


@pytest.mark.django_db
def test_growth_key_is_not_limited_at_61():
    client = client_for(create_partner(plan="growth"))

    with time_machine.travel(START_OF_MINUTE, tick=False):
        assert hit(client, 61) == [200] * 61


@pytest.mark.django_db
def test_each_key_has_its_own_counter(client):
    other = client_for(create_partner(name="Other Pay"))

    with time_machine.travel(START_OF_MINUTE, tick=False):
        hit(client, 60)
        assert client.get("/v1/rules").status_code == 429
        assert other.get("/v1/rules").status_code == 200


@pytest.mark.django_db
def test_limiter_fails_open_when_redis_is_unreachable(client, monkeypatch, caplog):
    unreachable = redis.Redis(host="127.0.0.1", port=1, socket_connect_timeout=0.05, retry=None)
    monkeypatch.setattr(throttling, "rate_limit_store", unreachable)

    with time_machine.travel(START_OF_MINUTE, tick=False):
        assert hit(client, 61) == [200] * 61

    assert "Rate limiter unavailable" in caplog.text
