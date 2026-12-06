import hashlib
import hmac
import json
from datetime import timedelta

import pytest
import time_machine
from django.utils import timezone

from monitoring import tasks
from monitoring.models import WebhookDelivery
from monitoring.scoring import record_model_outcome
from tests.conftest import MODEL_URL, WEBHOOK_URL, model_answers, post_payment


@pytest.fixture
def delivery(client, http, django_capture_on_commit_callbacks):
    model_answers(http, decision="review", risk_score=0.7)
    with django_capture_on_commit_callbacks(execute=True):
        txn_id = post_payment(client, "key-1").json()["id"]
    http.reset()
    return WebhookDelivery.objects.get(transaction_id=txn_id)


def parse_signature(header):
    parts = dict(item.split("=", 1) for item in header.split(","))
    return parts["t"], parts["v1"]


@pytest.mark.django_db
def test_scored_payment_queues_webhook_after_commit(delivery, queued):
    assert queued["deliver_webhook"] == [str(delivery.id)]
    assert delivery.status == "pending"
    assert delivery.payload["type"] == "transaction.scored"
    assert delivery.payload["id"] == str(delivery.id)
    assert delivery.payload["data"]["decision"] == "review"
    assert delivery.payload["data"]["decision_basis"] == "rules_and_model"


@pytest.mark.django_db
def test_nothing_is_queued_before_the_database_commits(client, http, queued):
    model_answers(http)

    post_payment(client, "key-1")

    # nothing committed yet inside the test transaction
    assert queued["deliver_webhook"] == []
    assert WebhookDelivery.objects.count() == 1


@pytest.mark.django_db
def test_no_webhook_while_pending(client, http):
    http.post(MODEL_URL, status=500)
    txn_id = post_payment(client, "key-1").json()["id"]

    assert WebhookDelivery.objects.count() == 0

    tasks.score_transaction.apply(args=[txn_id])

    event = WebhookDelivery.objects.get(transaction_id=txn_id).payload
    assert event["data"]["model_status"] == "unavailable"
    assert event["data"]["decision"] == "approve"


@pytest.mark.django_db
def test_settling_twice_still_writes_one_event(delivery):
    record_model_outcome(delivery.transaction_id, None)

    assert WebhookDelivery.objects.count() == 1


@pytest.mark.django_db
def test_webhook_hmac_signature(delivery, partner, http):
    http.post(WEBHOOK_URL, status=200)

    tasks.deliver_webhook.apply(args=[str(delivery.id)])

    sent = http.calls[0].request
    timestamp, signature = parse_signature(sent.headers["Vantrace-Signature"])
    expected = hmac.new(
        partner["webhook_secret"].encode(), f"{timestamp}.".encode() + sent.body, hashlib.sha256
    ).hexdigest()
    assert hmac.compare_digest(signature, expected)
    assert sent.headers["Vantrace-Event-Id"] == str(delivery.id)
    assert json.loads(sent.body) == delivery.payload
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert delivery.attempts == 1


@pytest.mark.django_db
def test_webhook_retry_resigns_but_keeps_event_id(delivery, http, queued):
    http.post(WEBHOOK_URL, status=500)
    http.post(WEBHOOK_URL, status=200)
    start = timezone.now()

    with time_machine.travel(start, tick=False):
        tasks.deliver_webhook.apply(args=[str(delivery.id)])
    delivery.refresh_from_db()
    assert delivery.status == "pending"
    assert delivery.last_status_code == 500
    assert delivery.next_attempt_at == start + timedelta(seconds=30)

    queued["deliver_webhook"].clear()
    with time_machine.travel(start + timedelta(seconds=29), tick=False):
        tasks.dispatch_due_webhooks.apply()
    assert queued["deliver_webhook"] == []

    with time_machine.travel(start + timedelta(seconds=31), tick=False):
        tasks.dispatch_due_webhooks.apply()
        assert queued["deliver_webhook"] == [str(delivery.id)]
        tasks.deliver_webhook.apply(args=[str(delivery.id)])

    first, second = (call.request for call in http.calls)
    assert first.headers["Vantrace-Event-Id"] == second.headers["Vantrace-Event-Id"]
    assert first.headers["Vantrace-Signature"] != second.headers["Vantrace-Signature"]
    delivery.refresh_from_db()
    assert delivery.status == "delivered"
    assert delivery.attempts == 2


@pytest.mark.django_db
def test_delivery_is_marked_failed_after_eight_attempts(delivery, http):
    # no response registered -> connection error every time
    now = timezone.now()
    for _ in range(8):
        with time_machine.travel(now, tick=False):
            tasks.deliver_webhook.apply(args=[str(delivery.id)])
        now += timedelta(hours=7)

    delivery.refresh_from_db()
    assert delivery.status == "failed"
    assert delivery.attempts == 8
    assert delivery.last_error == "ConnectionError"


@pytest.mark.django_db
def test_redirect_counts_as_a_failure_and_is_not_followed(delivery, http):
    http.post(WEBHOOK_URL, status=302, headers={"Location": "http://169.254.169.254/"})

    tasks.deliver_webhook.apply(args=[str(delivery.id)])

    delivery.refresh_from_db()
    assert len(http.calls) == 1
    assert delivery.status == "pending"
    assert delivery.last_status_code == 302


@pytest.mark.django_db
def test_delivered_event_is_not_sent_again(delivery, http):
    http.post(WEBHOOK_URL, status=204)
    tasks.deliver_webhook.apply(args=[str(delivery.id)])

    tasks.deliver_webhook.apply(args=[str(delivery.id)])

    assert len(http.calls) == 1


@pytest.mark.django_db
def test_dispatch_recovers_lost_first_attempt(delivery, queued):
    queued["deliver_webhook"].clear()

    tasks.dispatch_due_webhooks.apply()
    assert queued["deliver_webhook"] == []

    with time_machine.travel(timezone.now() + timedelta(seconds=61), tick=False):
        tasks.dispatch_due_webhooks.apply()
        tasks.dispatch_due_webhooks.apply()

    assert queued["deliver_webhook"] == [str(delivery.id)]
