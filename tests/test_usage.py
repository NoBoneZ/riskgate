from datetime import UTC, datetime

import pytest
import time_machine

from tests.conftest import client_for, create_partner, post_payment


@pytest.mark.django_db
def test_usage_counts_this_months_payments_once_each(client):
    with time_machine.travel(datetime(2026, 11, 20, 12, 0, tzinfo=UTC), tick=False):
        post_payment(client, "last-month")
    with time_machine.travel(datetime(2026, 12, 5, 12, 0, tzinfo=UTC), tick=False):
        for key in ["a", "b", "c", "a"]:  # the second "a" is a replay
            post_payment(client, key)
        post_payment(client, "bad", currency="USD")  # rejected, so not billed

        response = client.get("/v1/usage")

    assert response.status_code == 200
    assert response.json() == {"month": "2026-12", "plan": "starter", "transactions_scored": 3}


@pytest.mark.django_db
def test_billing_month_starts_at_midnight_lagos_time(client):
    # 23:30 UTC on 30 November is 00:30 on 1 December in Lagos (UTC+1).
    with time_machine.travel(datetime(2026, 11, 30, 23, 30, tzinfo=UTC), tick=False):
        post_payment(client, "first-of-december")
    with time_machine.travel(datetime(2026, 11, 30, 22, 30, tzinfo=UTC), tick=False):
        post_payment(client, "last-of-november")

    with time_machine.travel(datetime(2026, 12, 1, 8, 0, tzinfo=UTC), tick=False):
        body = client.get("/v1/usage").json()

    assert body["transactions_scored"] == 1


@pytest.mark.django_db
def test_usage_is_per_key(client):
    other = client_for(create_partner(name="Other Pay", plan="growth"))
    post_payment(other, "x")

    other_usage = other.get("/v1/usage").json()

    assert client.get("/v1/usage").json()["transactions_scored"] == 0
    assert other_usage["transactions_scored"] == 1
    assert other_usage["plan"] == "growth"
