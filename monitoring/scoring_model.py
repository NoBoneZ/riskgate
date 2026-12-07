import requests
from django.conf import settings
from rest_framework import serializers

from base.constants import Decision

session = requests.Session()


class ModelUnavailable(Exception):
    """Timeout, connection error, 5xx or a malformed answer."""


class PredictionSerializer(serializers.Serializer):
    risk_score = serializers.FloatField(min_value=0, max_value=1)
    decision = serializers.ChoiceField(choices=Decision.choices)
    model_version = serializers.CharField(max_length=32)


def predict(txn, timeout):
    payload = {
        "amount": float(txn.amount),
        "currency": txn.currency,
        "sender_account": txn.sender_account,
        "receiver_account": txn.receiver_account,
    }
    try:
        response = session.post(
            f"{settings.SCORING_MODEL_URL}/predict", json=payload, timeout=timeout
        )
    except (requests.Timeout, requests.ConnectionError) as exc:
        raise ModelUnavailable(type(exc).__name__) from exc
    # a 4xx is probably our bug, but the payment is already saved, so treat it like a 5xx
    if not response.ok:
        raise ModelUnavailable(f"HTTP {response.status_code}")

    try:
        prediction = PredictionSerializer(data=response.json())
    except requests.JSONDecodeError as exc:
        raise ModelUnavailable("answer was not JSON") from exc
    if not prediction.is_valid():
        raise ModelUnavailable(f"unexpected answer: {prediction.errors}")
    return prediction.validated_data
