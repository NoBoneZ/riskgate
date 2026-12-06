from datetime import timedelta

import pytest
import time_machine
from django.utils import timezone
from kombu.exceptions import OperationalError

from monitoring import tasks
from monitoring.models import Transaction
from tests.conftest import MODEL_URL, model_answers, post_payment


@pytest.fixture
def pending_id(client, http, queued):
    http.post(MODEL_URL, status=500)
    txn_id = post_payment(client, "key-1", amount="6000000.00").json()["id"]
    http.reset()
    return txn_id


@pytest.mark.django_db
def test_payment_the_model_missed_is_queued_for_scoring(pending_id, queued):
    assert queued["score_transaction"] == [pending_id]


@pytest.mark.django_db
def test_payment_the_model_answered_inline_is_not_queued(client, http, queued):
    model_answers(http)

    post_payment(client, "key-1")

    assert queued["score_transaction"] == []


@pytest.mark.django_db
def test_task_settles_decision(pending_id, http):
    model_answers(http, decision="decline", risk_score=0.9)

    tasks.score_transaction.apply(args=[pending_id])

    txn = Transaction.objects.get(pk=pending_id)
    assert txn.model_status == "scored"
    assert txn.model_score == 0.9
    assert txn.final_decision == "decline"


@pytest.mark.django_db
def test_task_retries_a_failure_then_succeeds(pending_id, http):
    http.post(MODEL_URL, status=500)
    model_answers(http, decision="approve")

    tasks.score_transaction.apply(args=[pending_id])

    txn = Transaction.objects.get(pk=pending_id)
    assert len(http.calls) == 2
    assert txn.model_status == "scored"
    assert txn.final_decision == "review"  # the amount rule still holds


@pytest.mark.django_db
def test_task_gives_up_after_five_tries(pending_id, http):
    http.post(MODEL_URL, status=500)

    tasks.score_transaction.apply(args=[pending_id])

    txn = Transaction.objects.get(pk=pending_id)
    assert len(http.calls) == 5
    assert txn.model_status == "unavailable"
    assert txn.model_decision is None
    assert txn.final_decision == "review"


@pytest.mark.django_db
def test_task_skips_settled(pending_id, http):
    model_answers(http)
    tasks.score_transaction.apply(args=[pending_id])

    tasks.score_transaction.apply(args=[pending_id])

    assert len(http.calls) == 1


@pytest.mark.django_db
def test_payment_is_still_answered_when_the_broker_is_down(client, monkeypatch):
    def broker_down(transaction_id):
        raise OperationalError("Connection refused")

    monkeypatch.setattr(tasks.score_transaction, "delay", broker_down)

    response = post_payment(client, "key-1")

    assert response.status_code == 201
    assert response.json()["model_status"] == "pending"


@pytest.mark.django_db
def test_requeue_stale_pending(client, http, queued):
    now = timezone.now()
    with time_machine.travel(now - timedelta(minutes=5), tick=False):
        stale = post_payment(client, "stale").json()["id"]
        model_answers(http)
        post_payment(client, "scored")
        http.reset()
    fresh = post_payment(client, "fresh").json()["id"]
    queued["score_transaction"].clear()

    tasks.requeue_stale_pending_scores.apply()

    assert queued["score_transaction"] == [stale]
    assert fresh not in queued["score_transaction"]
