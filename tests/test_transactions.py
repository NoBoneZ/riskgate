from datetime import UTC, datetime, timedelta

import pytest
import time_machine

from monitoring.models import Transaction
from tests.conftest import client_for, create_partner, post_payment

NOON = datetime(2026, 12, 5, 12, 0, tzinfo=UTC)


@pytest.mark.django_db
def test_payment_with_no_rule_fired_is_approved(client):
    response = post_payment(client, "key-1")

    assert response.status_code == 201
    body = response.json()
    assert body["decision"] == "approve"
    assert body["rules_decision"] == "approve"
    assert body["rule_hits"] == []
    assert body["amount"] == "250000.00"


@pytest.mark.django_db
def test_large_amount_goes_to_review(client):
    response = post_payment(client, "key-1", amount="5000000.01")

    body = response.json()
    assert body["decision"] == "review"
    assert body["rule_hits"] == [
        {"rule_code": "amount_over", "action": "review", "params": {"threshold": "5000000.00"}}
    ]


@pytest.mark.django_db
def test_blocklisted_receiver_is_declined(client):
    client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")

    body = post_payment(client, "key-1").json()

    assert body["decision"] == "decline"
    assert [hit["rule_code"] for hit in body["rule_hits"]] == ["blocklisted_receiver"]


@pytest.mark.django_db
def test_most_severe_rule_wins_when_several_fire(client):
    client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")

    body = post_payment(client, "key-1", amount="9000000.00").json()

    assert body["decision"] == "decline"
    assert {hit["rule_code"] for hit in body["rule_hits"]} == {
        "amount_over",
        "blocklisted_receiver",
    }


@pytest.mark.django_db
def test_velocity_sixth_payment_reviewed(client):
    with time_machine.travel(NOON, tick=False):
        decisions = [post_payment(client, f"key-{i}").json()["decision"] for i in range(5)]
    with time_machine.travel(NOON + timedelta(minutes=9), tick=False):
        sixth = post_payment(client, "key-6").json()
    with time_machine.travel(NOON + timedelta(minutes=10, seconds=1), tick=False):
        after_window = post_payment(client, "key-7").json()

    assert decisions == ["approve"] * 5
    assert sixth["decision"] == "review"
    assert [hit["rule_code"] for hit in sixth["rule_hits"]] == ["sender_velocity"]
    # Only key-6 is still inside the window, so key-7 is the second payment, not the seventh.
    assert after_window["decision"] == "approve"


@pytest.mark.django_db
def test_velocity_counts_only_this_partners_payments(client):
    other = client_for(create_partner(name="Other Pay"))
    for i in range(5):
        post_payment(other, f"other-{i}")

    assert post_payment(client, "key-1").json()["decision"] == "approve"


@pytest.mark.django_db
def test_rule_hit_snapshots_params(client):
    txn_id = post_payment(client, "key-1", amount="6000000.00").json()["id"]
    client.patch("/v1/rules/amount_over", {"params": {"threshold": "8000000"}}, format="json")

    body = client.get(f"/v1/transactions/{txn_id}").json()

    assert body["decision"] == "review"
    assert body["rule_hits"][0]["params"] == {"threshold": "5000000.00"}
    assert post_payment(client, "key-2", amount="6000000.00").json()["decision"] == "approve"


@pytest.mark.django_db
def test_replay_returns_original(client):
    first = post_payment(client, "key-1")
    second = post_payment(client, "key-1")

    assert first.status_code == 201
    assert second.status_code == 200
    assert second["Idempotent-Replayed"] == "true"
    assert second.json()["id"] == first.json()["id"]
    assert Transaction.objects.count() == 1


@pytest.mark.django_db
def test_amount_format_is_normalised(client):
    post_payment(client, "key-1", amount="250000")

    assert post_payment(client, "key-1", amount="250000.00").status_code == 200


@pytest.mark.django_db
def test_reusing_a_key_with_a_different_body_is_422(client):
    post_payment(client, "key-1")

    response = post_payment(client, "key-1", amount="999.00")

    assert response.status_code == 422
    assert Transaction.objects.count() == 1


@pytest.mark.django_db
def test_idempotency_key_scoped_to_partner(client):
    other = client_for(create_partner(name="Other Pay"))

    assert post_payment(client, "key-1").status_code == 201
    assert post_payment(other, "key-1").status_code == 201


@pytest.mark.django_db
@pytest.mark.parametrize("idempotency_key", ["", "k" * 256])
def test_missing_or_oversized_idempotency_key_is_400(client, idempotency_key):
    response = post_payment(client, idempotency_key)

    assert response.status_code == 400
    assert "Idempotency-Key" in response.json()
    assert Transaction.objects.count() == 0


@pytest.mark.django_db
@pytest.mark.parametrize(
    "overrides",
    [
        {"amount": "0"},
        {"amount": "12.345"},
        {"currency": "USD"},
        {"sender_account": "12345"},
        {"receiver_account": "abcdefghij"},
    ],
)
def test_invalid_payment_is_400_and_not_stored(client, overrides):
    response = post_payment(client, "key-1", **overrides)

    assert response.status_code == 400
    assert Transaction.objects.count() == 0


@pytest.mark.django_db
def test_rejected_request_frees_idempotency_key(client):
    post_payment(client, "key-1", currency="USD")

    assert post_payment(client, "key-1").status_code == 201


@pytest.mark.django_db
def test_partner_cannot_read_another_partners_transaction(client):
    txn_id = post_payment(client, "key-1").json()["id"]
    other = client_for(create_partner(name="Other Pay"))

    assert other.get(f"/v1/transactions/{txn_id}").status_code == 404
    assert client.get(f"/v1/transactions/{txn_id}").status_code == 200
