import hashlib
import hmac
import json
import time

import requests
from django.db import transaction
from django.utils import timezone

from base.constants import DISPATCH_LEASE, EVENT_TYPE, RETRY_DELAYS, WebhookStatus
from monitoring.models import WebhookDelivery
from monitoring.serializers import TransactionSerializer


def create_delivery(txn):
    from monitoring.tasks import deliver_webhook

    delivery = WebhookDelivery(transaction=txn, next_attempt_at=timezone.now() + DISPATCH_LEASE)
    delivery.payload = {
        "id": str(delivery.id),
        "type": EVENT_TYPE,
        "created_at": timezone.now().isoformat(),
        "data": TransactionSerializer(txn).data,
    }
    delivery.save()
    transaction.on_commit(lambda: deliver_webhook.delay(str(delivery.id)), robust=True)


def signature_header(secret, timestamp, body):
    signed = f"{timestamp}.".encode() + body
    digest = hmac.new(secret.encode(), signed, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={digest}"


def attempt_delivery(delivery_id):
    with transaction.atomic():
        delivery = (
            WebhookDelivery.objects.select_for_update(of=("self",))
            .select_related("transaction__api_key__partner")
            .get(pk=delivery_id)
        )
        if delivery.status != WebhookStatus.PENDING:
            return
        partner = delivery.transaction.api_key.partner
        body = json.dumps(delivery.payload, separators=(",", ":")).encode()
        headers = {
            "Content-Type": "application/json",
            "Vantrace-Event-Id": str(delivery.id),
            "Vantrace-Signature": signature_header(partner.webhook_secret, int(time.time()), body),
        }
        try:
            response = requests.post(
                partner.webhook_url,
                data=body,
                headers=headers,
                timeout=(2, 5),
                allow_redirects=False,
            )
        except (requests.Timeout, requests.ConnectionError) as exc:
            record_attempt(delivery, status_code=None, error=type(exc).__name__)
        else:
            record_attempt(delivery, status_code=response.status_code)


def record_attempt(delivery, status_code, error=""):
    delivery.attempts += 1
    delivery.last_status_code = status_code
    delivery.last_error = error
    if status_code is not None and 200 <= status_code < 300:
        delivery.status = WebhookStatus.DELIVERED
    elif delivery.attempts > len(RETRY_DELAYS):
        delivery.status = WebhookStatus.FAILED
    else:
        delivery.next_attempt_at = timezone.now() + RETRY_DELAYS[delivery.attempts - 1]
    delivery.save()
