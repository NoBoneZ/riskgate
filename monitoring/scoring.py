import hashlib
import json
import time

from django.db import connection, transaction

from base.constants import RESPONSE_BUDGET_SECONDS, RESPONSE_RESERVE_SECONDS, ModelStatus
from monitoring import scoring_model, webhooks
from monitoring.decisions import final_decision, rules_decision
from monitoring.models import RuleHit, Transaction
from monitoring.rules import evaluate_rules


def hash_request(payment):
    canonical = json.dumps(payment, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def record_payment(api_key, payment, idempotency_key, request_hash):
    partner = api_key.partner
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                [f"{partner.pk}:{payment['sender_account']}"],
            )
        hits = evaluate_rules(partner, payment)
        decision = rules_decision(hits)
        txn = Transaction.objects.create(
            api_key=api_key,
            idempotency_key=idempotency_key,
            request_hash=request_hash,
            rules_decision=decision,
            final_decision=decision,
            **payment,
        )
        for hit in hits:
            hit.transaction = txn
        RuleHit.objects.bulk_create(hits)
    return txn


def score_inline(txn, received_at):
    seconds_left = (
        RESPONSE_BUDGET_SECONDS - RESPONSE_RESERVE_SECONDS - (time.monotonic() - received_at)
    )
    if seconds_left <= 0:
        raise scoring_model.ModelUnavailable("response budget already spent")
    prediction = scoring_model.predict(txn, timeout=seconds_left)
    return record_model_outcome(txn.pk, prediction)


def record_model_outcome(transaction_id, prediction):
    with transaction.atomic():
        txn = Transaction.objects.select_for_update().get(pk=transaction_id)
        if txn.model_status != ModelStatus.PENDING:
            return txn
        if prediction is None:
            txn.model_status = ModelStatus.UNAVAILABLE
        else:
            txn.model_status = ModelStatus.SCORED
            txn.model_score = prediction["risk_score"]
            txn.model_decision = prediction["decision"]
            txn.model_version = prediction["model_version"]
        txn.final_decision = final_decision(txn.rules_decision, txn.model_decision)
        txn.save()
        webhooks.create_delivery(txn)
    return txn
