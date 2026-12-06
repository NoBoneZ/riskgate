from decimal import Decimal

import pytest

from monitoring.models import Partner
from monitoring.rules import evaluate_rules
from tests.conftest import client_for, create_partner


def payment(**overrides):
    return {
        "amount": Decimal("1000.00"),
        "currency": "NGN",
        "sender_account": "0123456789",
        "receiver_account": "9876543210",
        **overrides,
    }


def fired(partner_id, **overrides):
    partner = Partner.objects.get(pk=partner_id)
    return [hit.rule_code for hit in evaluate_rules(partner, payment(**overrides))]


@pytest.mark.django_db
def test_amount_rule_is_strictly_above(partner):
    assert fired(partner["partner_id"], amount=Decimal("5000000.00")) == []
    assert fired(partner["partner_id"], amount=Decimal("5000000.01")) == ["amount_over"]


@pytest.mark.django_db
def test_blocklist_add_list_and_remove(client, partner):
    added = client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")
    assert added.status_code == 201
    assert fired(partner["partner_id"]) == ["blocklisted_receiver"]

    listed = client.get("/v1/blocklist").json()
    assert [entry["account_number"] for entry in listed["results"]] == ["9876543210"]

    assert client.delete("/v1/blocklist/9876543210").status_code == 204
    assert fired(partner["partner_id"]) == []
    assert client.delete("/v1/blocklist/9876543210").status_code == 404


@pytest.mark.django_db
def test_adding_the_same_account_twice_keeps_one_entry(client):
    for _ in range(2):
        response = client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")
        assert response.status_code == 201

    assert client.get("/v1/blocklist").json()["count"] == 1


@pytest.mark.django_db
def test_blocklist_validates_nuban(client):
    response = client.post("/v1/blocklist", {"account_number": "12345"}, format="json")

    assert response.status_code == 400
    assert "account_number" in response.json()


@pytest.mark.django_db
def test_threshold_change_takes_effect_without_code_change(client, partner):
    response = client.patch(
        "/v1/rules/amount_over", {"params": {"threshold": "1000000"}}, format="json"
    )

    assert response.status_code == 200
    assert response.json()["params"] == {"threshold": "1000000.00"}
    assert fired(partner["partner_id"], amount=Decimal("1000000.01")) == ["amount_over"]


@pytest.mark.django_db
def test_disabled_rule_does_not_fire(client, partner):
    client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")

    response = client.patch("/v1/rules/blocklisted_receiver", {"enabled": False}, format="json")

    assert response.status_code == 200
    assert fired(partner["partner_id"]) == []


@pytest.mark.django_db
def test_rule_action_can_be_changed_but_not_to_approve(client):
    to_decline = client.patch("/v1/rules/amount_over", {"action": "decline"}, format="json")
    to_approve = client.patch("/v1/rules/amount_over", {"action": "approve"}, format="json")

    assert to_decline.status_code == 200
    assert to_decline.json()["action"] == "decline"
    assert to_approve.status_code == 400


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("code", "params"),
    [
        ("amount_over", {"threshold": "abc"}),
        ("amount_over", {"threshold": "-1"}),
        ("sender_velocity", {"max_count": 0, "window_minutes": 10}),
        ("sender_velocity", {"max_count": 5}),
    ],
)
def test_invalid_rule_params_are_rejected_at_the_boundary(client, code, params):
    response = client.patch(f"/v1/rules/{code}", {"params": params}, format="json")

    assert response.status_code == 400
    assert "params" in response.json()


@pytest.mark.django_db
def test_unknown_rule_code_is_404(client):
    response = client.patch("/v1/rules/no_such_rule", {"enabled": False}, format="json")

    assert response.status_code == 404


@pytest.mark.django_db
def test_rules_are_per_partner(client):
    other = create_partner(name="Other Pay")
    client.patch("/v1/rules/amount_over", {"params": {"threshold": "10"}}, format="json")
    client.post("/v1/blocklist", {"account_number": "9876543210"}, format="json")

    assert fired(other["partner_id"]) == []
    assert client_for(other).get("/v1/blocklist").json()["count"] == 0
    assert client_for(other).delete("/v1/blocklist/9876543210").status_code == 404
