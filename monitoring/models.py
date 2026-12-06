import uuid

from django.db import models
from django.db.models import Q
from django.utils import timezone

from base.constants import Decision, ModelStatus, Plan, RuleCode, WebhookStatus


class Partner(models.Model):
    name = models.CharField(max_length=200)
    webhook_url = models.URLField()
    webhook_secret = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class ApiKey(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="api_keys")
    key_hash = models.CharField(max_length=64, unique=True)
    plan = models.CharField(max_length=16, choices=Plan.choices)
    created_at = models.DateTimeField(auto_now_add=True)


class Rule(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="rules")
    code = models.CharField(max_length=32, choices=RuleCode.choices)
    enabled = models.BooleanField(default=True)
    action = models.CharField(max_length=16, choices=Decision.choices)
    params = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["partner", "code"], name="unique_rule_per_partner"),
        ]


class BlocklistEntry(models.Model):
    partner = models.ForeignKey(Partner, on_delete=models.CASCADE, related_name="blocklist")
    account_number = models.CharField(max_length=10)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["partner", "account_number"], name="unique_blocklist_entry_per_partner"
            ),
        ]


class Transaction(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    api_key = models.ForeignKey(ApiKey, on_delete=models.PROTECT, related_name="transactions")
    idempotency_key = models.CharField(max_length=255)
    request_hash = models.CharField(max_length=64)

    amount = models.DecimalField(max_digits=18, decimal_places=2)
    currency = models.CharField(max_length=3)
    sender_account = models.CharField(max_length=10)
    receiver_account = models.CharField(max_length=10)

    rules_decision = models.CharField(max_length=16, choices=Decision.choices)
    model_status = models.CharField(
        max_length=16, choices=ModelStatus.choices, default=ModelStatus.PENDING
    )
    model_score = models.FloatField(null=True)
    model_decision = models.CharField(max_length=16, choices=Decision.choices, null=True)
    model_version = models.CharField(max_length=32, null=True)
    final_decision = models.CharField(max_length=16, choices=Decision.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["api_key", "idempotency_key"], name="unique_idempotency_key_per_api_key"
            ),
        ]
        indexes = [
            models.Index(fields=["api_key", "created_at"], name="txn_key_created_idx"),
            models.Index(fields=["sender_account", "created_at"], name="txn_sender_created_idx"),
            models.Index(
                fields=["created_at"],
                condition=Q(model_status=ModelStatus.PENDING),
                name="txn_pending_created_idx",
            ),
        ]

    @property
    def decision_basis(self) -> str:
        return "rules_and_model" if self.model_status == ModelStatus.SCORED else "rules"


class RuleHit(models.Model):
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name="rule_hits")
    rule_code = models.CharField(max_length=32, choices=RuleCode.choices)
    action = models.CharField(max_length=16, choices=Decision.choices)
    params = models.JSONField()


class WebhookDelivery(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    transaction = models.OneToOneField(
        Transaction, on_delete=models.CASCADE, related_name="webhook_delivery"
    )
    payload = models.JSONField()
    status = models.CharField(
        max_length=16, choices=WebhookStatus.choices, default=WebhookStatus.PENDING
    )
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    last_status_code = models.PositiveSmallIntegerField(null=True)
    last_error = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(
                fields=["next_attempt_at"],
                condition=Q(status="pending"),
                name="webhook_due_idx",
            ),
        ]
