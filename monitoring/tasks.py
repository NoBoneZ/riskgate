import logging

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from base.constants import (
    DISPATCH_LEASE,
    MODEL_MAX_RETRIES,
    MODEL_TIMEOUT_SECONDS,
    STALE_PENDING_AFTER,
    ModelStatus,
    WebhookStatus,
)
from monitoring import scoring_model, webhooks
from monitoring.models import Transaction, WebhookDelivery
from monitoring.scoring import record_model_outcome

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=MODEL_MAX_RETRIES)
def score_transaction(self, transaction_id):
    txn = Transaction.objects.get(pk=transaction_id)
    if txn.model_status != ModelStatus.PENDING:
        return
    try:
        prediction = scoring_model.predict(txn, timeout=MODEL_TIMEOUT_SECONDS)
    except scoring_model.ModelUnavailable as exc:
        if self.request.retries < self.max_retries:
            raise self.retry(exc=exc, countdown=2**self.request.retries) from exc
        logger.warning("Giving up on the model for transaction %s: %s", transaction_id, exc)
        prediction = None
    record_model_outcome(transaction_id, prediction)


@shared_task
def requeue_stale_pending_scores():
    cutoff = timezone.now() - STALE_PENDING_AFTER
    stale = Transaction.objects.filter(model_status=ModelStatus.PENDING, created_at__lt=cutoff)
    for transaction_id in stale.values_list("pk", flat=True):
        score_transaction.delay(str(transaction_id))


@shared_task
def deliver_webhook(delivery_id):
    webhooks.attempt_delivery(delivery_id)


@shared_task
def dispatch_due_webhooks():

    now = timezone.now()
    with transaction.atomic():
        due = list(
            WebhookDelivery.objects.select_for_update(skip_locked=True)
            .filter(status=WebhookStatus.PENDING, next_attempt_at__lte=now)
            .values_list("pk", flat=True)[:500]
        )
        WebhookDelivery.objects.filter(pk__in=due).update(next_attempt_at=now + DISPATCH_LEASE)
    for delivery_id in due:
        deliver_webhook.delay(str(delivery_id))
