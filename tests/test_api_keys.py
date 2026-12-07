import pytest

from monitoring.models import ApiKey
from tests.conftest import create_partner


@pytest.mark.django_db
def test_key_stored_hashed():
    body = create_partner(plan="growth")

    assert body["api_key"].startswith("vt_test_")
    assert body["plan"] == "growth"
    assert len(body["webhook_secret"]) >= 32
    stored = ApiKey.objects.get(partner_id=body["partner_id"])
    assert stored.key_hash != body["api_key"]
    assert len(stored.key_hash) == 64


@pytest.mark.django_db
def test_a_new_partner_starts_with_the_three_default_rules(client):
    response = client.get("/v1/rules")

    assert response.status_code == 200
    rules = {rule["code"]: rule for rule in response.json()}
    assert rules["amount_over"]["params"] == {"threshold": "5000000.00"}
    assert rules["amount_over"]["action"] == "review"
    assert rules["sender_velocity"]["params"] == {"max_count": 5, "window_minutes": 10}
    assert rules["blocklisted_receiver"]["action"] == "decline"
    assert all(rule["enabled"] for rule in rules.values())


@pytest.mark.django_db
def test_key_creation_rejects_an_unknown_plan(anon_client):
    response = anon_client.post(
        "/v1/sandbox/keys",
        {"partner_name": "Acme", "plan": "platinum", "webhook_url": "https://a.example"},
        format="json",
    )

    assert response.status_code == 400
    assert "plan" in response.json()


@pytest.mark.django_db
def test_missing_key_is_401_with_bearer_challenge(anon_client):
    response = anon_client.get("/v1/rules")

    assert response.status_code == 401
    assert response["WWW-Authenticate"] == "Bearer"


@pytest.mark.django_db
def test_wrong_key_is_401(anon_client, partner):
    anon_client.credentials(HTTP_AUTHORIZATION="Bearer vt_test_not-a-real-key")

    response = anon_client.get("/v1/rules")

    assert response.status_code == 401


@pytest.mark.django_db
def test_key_creation_is_throttled_per_client_ip(anon_client):
    payload = {"partner_name": "Acme", "plan": "starter", "webhook_url": "https://a.example"}
    statuses = [
        anon_client.post("/v1/sandbox/keys", payload, format="json").status_code for _ in range(11)
    ]

    assert statuses[:10] == [201] * 10
    assert statuses[10] == 429


@pytest.mark.django_db
def test_key_creation_works_when_redis_is_down(anon_client, settings, caplog):
    settings.CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": "redis://127.0.0.1:1/0",
        }
    }
    payload = {"partner_name": "Acme", "plan": "starter", "webhook_url": "https://a.example"}

    assert anon_client.post("/v1/sandbox/keys", payload, format="json").status_code == 201
    assert "Key creation throttle unavailable" in caplog.text
