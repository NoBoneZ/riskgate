import pytest
import responses
from django.core.cache import cache
from rest_framework.test import APIClient

MODEL_URL = "http://scoring-model.test/predict"
WEBHOOK_URL = "https://partner.example/hooks"


@pytest.fixture(autouse=True)
def clear_redis():
    # throttle counters live in redis
    cache.clear()


@pytest.fixture(autouse=True)
def http(settings):
    # all outbound HTTP is mocked; unregistered URLs raise, so the model is 'down' by default
    settings.SCORING_MODEL_URL = "http://scoring-model.test"
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


def model_answers(http, decision="approve", risk_score=0.1):
    http.post(
        MODEL_URL,
        json={"risk_score": risk_score, "decision": decision, "model_version": "v1.3.0"},
    )


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    # .delay() just records ids; tests run the task with .apply()
    from monitoring import tasks

    calls = {"score_transaction": [], "deliver_webhook": []}
    for name, ids in calls.items():
        monkeypatch.setattr(getattr(tasks, name), "delay", ids.append)
    return calls


@pytest.fixture
def anon_client():
    return APIClient()


def create_partner(plan="starter", name="Acme Pay"):
    response = APIClient().post(
        "/v1/sandbox/keys",
        {"partner_name": name, "plan": plan, "webhook_url": WEBHOOK_URL},
        format="json",
    )
    assert response.status_code == 201, response.content
    return response.json()


def client_for(partner):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {partner['api_key']}")
    return client


@pytest.fixture
def partner(db):
    return create_partner()


@pytest.fixture
def client(partner):
    return client_for(partner)


PAYMENT = {
    "amount": "250000.00",
    "currency": "NGN",
    "sender_account": "0123456789",
    "receiver_account": "9876543210",
}


def post_payment(client, idempotency_key, **overrides):
    return client.post(
        "/v1/transactions",
        {**PAYMENT, **overrides},
        format="json",
        HTTP_IDEMPOTENCY_KEY=idempotency_key,
    )
